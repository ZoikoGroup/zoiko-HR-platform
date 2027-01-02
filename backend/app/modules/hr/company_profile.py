"""Company Profile: every organisation's own employer particulars, kept in Settings.

It is the only source of employer details printed in generated documents (the onboarding package first). Stored as one
JSON row per organisation in `organization_configs` under PROFILE_KEY, next to the offer-package settings
(`onboarding_package.config`), which reads the employer fields it shares from here (see OWNED_BY_PROFILE).

Rules:
- Company particulars are only what HR entered or confirmed. A new organisation's profile starts empty; nothing is copied
  from the Organization record. `prefill()` only *proposes* values from that record for HR to review and save.
- Every read and write is scoped by organization_id.
- Every save writes one organisation-activity audit event (which keys changed; registration numbers are masked).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from fastapi import HTTPException

from app.modules.hr.models import Organization, OrganizationConfig

logger = logging.getLogger("zoiko.company_profile")

PROFILE_KEY = "company_profile.config"
LEGACY_KEY = "onboarding_package.config"        # where the employer fields lived before the Company Profile existed
VERSION = 1

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
URL = re.compile(r"^(https?://)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/\S*)?$")
NOTICE_UNITS = ("calendar_days", "business_days", "weeks", "months")
# Dropdown choices for "choice" fields. The value is the wording printed in the documents ("paid {pay_frequency}", "continue
# {confidentiality duration} after the engagement ends"). Free text stays valid so wording saved before the dropdown keeps working.
PAY_FREQUENCIES = ("monthly", "twice a month", "every two weeks", "weekly")
CONFIDENTIALITY_DURATIONS = ("indefinitely", "for one year", "for two years", "for three years", "for five years")
TIME_TRACKING_TOOLS = ("ZoikoTime", "Hubstaff", "Time Doctor", "Clockify", "Toggl Track")
# Employee notice period rules: one rule per employment type (the id of one of the organisation's own types, see
# employment_types.py, or "all") and stage of employment. A rule from before those types existed may still hold an engagement
# profile's slug; it applies to that profile's people until HR chooses a type. Rules are
# optionally only for one legal entity (entity_id) and/or work location (country, region). Those keys are stored only when set.
NOTICE_RULE_TYPE_ALL = "all"
NOTICE_RULE_STAGES = ("any", "probation", "post_probation")
NOTICE_RULES_MAX = 20

# key: (group, label, kind, options) — kind: text | choice | notice_rules | email | url | bool | int | enum | list | hex | country | currency | regid
# options: max length for text/list items, (min, max) for int, allowed values for enum, (max length, choices) for choice,
# ID type for regid
FIELDS: dict[str, tuple] = {
    # Identity
    "legal_name": ("identity", "Legal name", "text", 200),
    "short_name": ("identity", "Short name", "text", 200),
    "group_name": ("identity", "Group name", "text", 200),
    "header_label": ("identity", "Document header label", "text", 60),
    "associated_companies_clause": ("identity", "Add \"(and its associated companies)\" in agreements", "bool", None),
    "cin": ("identity", "CIN", "regid", "cin"),
    "gstin": ("identity", "GSTIN", "regid", "gstin"),
    "pan": ("identity", "PAN", "regid", "pan"),
    "other_registration_type": ("identity", "Other registration type", "text", 60),
    "other_registration_number": ("identity", "Other registration number", "text", 60),
    # Registered address (structured)
    "address_line1": ("address", "Address line 1", "text", 200),
    "address_line2": ("address", "Address line 2", "text", 200),
    "city": ("address", "City", "text", 100),
    "city_display": ("address", "City as printed", "text", 100),
    "district": ("address", "District", "text", 100),
    "state": ("address", "State / region", "text", 100),
    "postal_code": ("address", "Postal code", "text", 20),
    "country": ("address", "Country", "country", None),
    # Contacts
    "phone": ("contacts", "Phone", "text", 40),
    "website": ("contacts", "Website", "url", 255),
    "general_email": ("contacts", "General e-mail", "email", 255),
    # an employee chosen for the role: their name, e-mail and job title are read from their record (see PERSON_LINKS)
    "hr_contact_employee_id": ("contacts", "HR contact", "int", (1, 2**31 - 1)),
    "hr_contact_name": ("contacts", "HR contact name", "text", 200),
    "hr_contact_email": ("contacts", "HR contact e-mail", "email", 255),
    "onboarding_return_email": ("contacts", "Return signed documents to", "email", 255),
    "reports_email": ("contacts", "Daily report e-mail", "email", 255),
    "reports_channel_text": ("contacts", "Daily report channel", "text", 200),
    # Signatory
    "signatory_employee_id": ("signatory", "Signatory", "int", (1, 2**31 - 1)),
    "signatory_name": ("signatory", "Signatory name", "text", 200),
    "signatory_title": ("signatory", "Signatory title", "text", 200),
    "signatory_sign_off": ("signatory", "Sign-off", "text", 120),
    "signatory_id": ("signatory", "Authorised signatory record", "int", (1, 2**31 - 1)),
    # Legal & policy defaults
    "jurisdiction_country": ("legal", "Jurisdiction country", "country", None),
    "jurisdiction_city": ("legal", "Jurisdiction city", "text", 100),
    "governing_law_text": ("legal", "Governing law wording", "text", 500),
    "employment_types": ("employment", "Employment types", "employment_types", None),
    "notice_rules": ("legal", "Employee notice period rules", "notice_rules", NOTICE_RULES_MAX),
    # The fallback employee notice: kept in step with the notice rules on every save (see _sync_notice_fallback)
    "notice_period_value": ("legal", "Notice period (employee)", "int", (0, 365)),
    "notice_period_unit": ("legal", "Notice period unit (employee)", "enum", NOTICE_UNITS),
    "employer_notice_value": ("legal", "Notice period (employer)", "int", (0, 365)),
    "employer_notice_unit": ("legal", "Notice period unit (employer)", "enum", NOTICE_UNITS),
    "non_solicit_post_termination_months": ("legal", "Non-solicitation after the engagement ends (months)", "int", (0, 60)),
    "nda_non_solicit_months": ("legal", "NDA non-solicitation (months)", "int", (0, 60)),
    "nda_non_compete_months": ("legal", "NDA non-compete (months)", "int", (0, 60)),
    "nda_confidentiality_duration": ("legal", "NDA confidentiality duration", "choice", (120, CONFIDENTIALITY_DURATIONS)),
    "pay_day_of_month": ("legal", "Pay day of month", "int", (1, 28)),
    "pay_frequency": ("legal", "Pay frequency", "choice", (60, PAY_FREQUENCIES)),
    "stipend_gross_label": ("legal", "Print \"(gross)\" after pay", "bool", None),
    "time_tracking_tool_name": ("legal", "Time-tracking tool", "choice", (120, TIME_TRACKING_TOOLS)),
    "task_system_name": ("legal", "Task / project system", "text", 200),
    # printed when a new hire's offer names no work location (an offer's own location always wins)
    "default_work_location": ("legal", "Default work location", "text", 200),
    # printed when neither the offer, HR's entry for the hire nor the engagement profile names the employment type
    "default_employment_type": ("legal", "Default employment type", "choice",
                                (60, ("Full-time", "Part-time", "Contract", "Fixed-term", "Internship", "Temporary"))),
    "compliance_documents": ("legal", "Documents to submit before starting", "list", 120),
    "affidavit_submission_hours": ("legal", "Affidavit due within (hours)", "int", (1, 720)),
    "affidavit_requires_notary": ("legal", "Affidavit needs a notary", "bool", None),
    "affidavit_stamp_paper_note": ("legal", "Stamp paper note", "text", 500),
    "brands": ("legal", "Brands", "list", 80),
    "brand_label": ("legal", "Brand column label", "text", 60),
    "copyright_holder": ("legal", "Copyright holder", "text", 200),
    "velocity_motto": ("legal", "Velocity report motto", "text", 200),
    "velocity_deadline_text": ("legal", "Velocity report deadline", "text", 200),
    # Formatting
    "brand_primary": ("formatting", "Primary colour", "hex", None),
    "brand_accent": ("formatting", "Accent colour", "hex", None),
    "paper": ("formatting", "Paper size", "enum", ("A4", "LETTER")),
    "spelling": ("formatting", "Spelling", "enum", ("UK", "US")),
    "date_format": ("formatting", "Date format", "enum", ("DMY", "MDY")),
    "name_caps_in_address_block": ("formatting", "Employee name in capitals in address blocks", "bool", None),
    "currency": ("formatting", "Currency", "currency", None),
    "number_grouping": ("formatting", "Number grouping", "enum", ("indian", "international")),
}

# Clause details: values for the merge fields used inside counsel clause wording ({{speak_up_channel}}, ...). Blank fields
# print the hire's own data or standard wording (onboarding_clause_tokens.CATALOG); a merge field with neither holds the
# document back until it is entered here.
def _clause_fields() -> dict:
    from app.modules.hr import onboarding_clause_tokens as T
    out = {}
    for token, (label, _derive, _standard, kind) in T.CATALOG.items():
        out[T.profile_key(token)] = ("clauses", label, kind, 255 if kind in ("url", "email") else 300)
    return out


FIELDS.update(_clause_fields())
LIST_MAX_ITEMS = {"compliance_documents": 20, "brands": 30}
REGISTRATION_KEYS = {"cin", "gstin", "pan", "other_registration_number"}      # masked in the audit log

# required before documents can be issued (completeness)
REQUIRED = ("legal_name", "address_line1", "city", "state", "postal_code", "country", "hr_contact_name", "hr_contact_email",
            "signatory_name", "signatory_title", "jurisdiction_country", "jurisdiction_city", "notice_period_value",
            "notice_period_unit")

# The offer-package settings fields this profile owns: onboarding_package.get_config prints these from here, and a save of
# any of them through the offer-package settings API is written here.
OWNED_BY_PROFILE = ("legal_name", "header_label", "signatory_name", "signatory_title", "hr_contact_name", "hr_contact_email",
                    "brand_primary", "brand_accent", "paper", "spelling", "date_format", "pay_frequency")

_US = {"us", "usa", "united states", "united states of america"}
_CURRENCY_BY_COUNTRY = {"IN": "INR", "US": "USD", "GB": "GBP", "AE": "AED", "SG": "SGD", "AU": "AUD", "CA": "CAD",
                        "NZ": "NZD", "IE": "EUR", "DE": "EUR", "FR": "EUR", "NL": "EUR", "ES": "EUR", "IT": "EUR"}


# ── defaults ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _org_country_code(org) -> str:
    """The organisation's country as ISO-2, for formatting defaults only (never printed as a company particular)."""
    from app.core import regions
    raw = (getattr(org, "country", "") or "").strip()
    if raw.lower() in _US:
        return "US"
    return (regions.country_code(raw) or "").upper() if raw else ""


def defaults(org) -> dict:
    """An empty profile. Only the formatting defaults follow the organisation's country (paper, spelling, date format,
    currency, grouping); no company particular is ever taken from the Organization record."""
    cc = _org_country_code(org)
    us = cc == "US"
    currency = _CURRENCY_BY_COUNTRY.get(cc, "")
    out = {}
    for key, (_g, _l, kind, _o) in FIELDS.items():
        out[key] = [] if kind in ("list", "notice_rules", "employment_types") else (False if kind == "bool" else (None if kind == "int" else ""))
    out.update({
        "brand_primary": "#0B3D91", "brand_accent": "#00A3E0",
        "paper": "LETTER" if us else "A4", "spelling": "US" if us else "UK", "date_format": "MDY" if us else "DMY",
        "currency": currency, "number_grouping": "indian" if currency == "INR" else "international",
        "name_caps_in_address_block": True, "stipend_gross_label": False, "associated_companies_clause": False,
        "affidavit_requires_notary": False,
    })
    out["registered_address_text"] = ""          # a free-text address entered before addresses were structured
    return out


# ── storage ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _row(db, organization_id: int, key: str = PROFILE_KEY):
    return db.query(OrganizationConfig).filter(OrganizationConfig.organization_id == organization_id,
                                               OrganizationConfig.key == key).first()


def _load(row) -> dict:
    if row is None or not row.value:
        return {}
    try:
        stored = json.loads(row.value)
        return stored if isinstance(stored, dict) else {}
    except json.JSONDecodeError:
        logger.warning("company profile row %s is not valid JSON", getattr(row, "id", None))
        return {}


def _write(db, organization_id: int, profile: dict) -> None:
    row = _row(db, organization_id)
    if row is None:
        row = OrganizationConfig(organization_id=organization_id, key=PROFILE_KEY, category="company_profile",
                                 description="Company Profile: the employer particulars printed in generated documents")
        db.add(row)
    row.value = json.dumps({**profile, "_version": VERSION})
    db.commit()


def _migrate_legacy(db, organization_id: int, profile: dict) -> dict:
    """First read for an organisation that has no profile yet: carry over the employer fields it already saved in the
    offer-package settings (idempotent: runs only while no profile row exists)."""
    legacy = _load(_row(db, organization_id, LEGACY_KEY))
    carried = []
    for key in OWNED_BY_PROFILE:
        value = legacy.get(key)
        if value not in (None, ""):
            profile[key] = value
            carried.append(key)
    if (legacy.get("registered_address") or "").strip():
        profile["registered_address_text"] = legacy["registered_address"].strip()
        carried.append("registered_address")
    if carried:
        logger.info("company profile for org %s created from the offer-package settings: %s", organization_id, ", ".join(carried))
    return profile


def ensure_profile(db, organization_id: int) -> None:
    """Make sure the organisation has its profile row (new organisations, and the start-up backfill)."""
    if _row(db, organization_id) is None:
        get_profile(db, organization_id)


def backfill_all(db) -> int:
    """Create the profile row for every organisation that has none. Idempotent; returns how many were created."""
    have = {oid for (oid,) in db.query(OrganizationConfig.organization_id).filter(OrganizationConfig.key == PROFILE_KEY).all()}
    created = 0
    for (oid,) in db.query(Organization.id).all():
        if oid not in have:
            get_profile(db, oid)
            created += 1
    from app.modules.hr import employment_types
    for (oid,) in db.query(Organization.id).order_by(Organization.id).all():
        employment_types.try_seed(db, oid)
    return created


# the employee a role is linked to -> {profile field: what it prints}. Typing a name instead (somebody outside the
# organization) leaves the link empty.
PERSON_LINKS = {
    "hr_contact_employee_id": {"hr_contact_name": "name", "hr_contact_email": "email"},
    "signatory_employee_id": {"signatory_name": "name", "signatory_title": "job_title"},
}


def _person_values(db, organization_id: int, employee_id) -> Optional[dict]:
    """The linked employee's current details, or None once they no longer work here (the last saved details then stay)."""
    from app.modules.employee.models import Employee
    from app.modules.employee.ownership import WORKING_STATUSES
    e = db.query(Employee).filter(Employee.id == employee_id, Employee.organization_id == organization_id,
                                  Employee.status.in_(list(WORKING_STATUSES))).first() if employee_id else None
    if e is None:
        return None
    return {"name": f"{e.first_name or ''} {e.last_name or ''}".strip(), "email": e.work_email or e.email, "job_title": e.job_title}


def _fill_people(db, organization_id: int, profile: dict) -> None:
    for link, fields in PERSON_LINKS.items():
        person = _person_values(db, organization_id, profile.get(link))
        for field, source in fields.items():
            if person and person[source]:
                profile[field] = person[source]


def people_who_left(db, organization_id: int, profile: dict) -> list[str]:
    """The linked roles whose employee no longer works here: HR chooses somebody else."""
    return [k for k in PERSON_LINKS if profile.get(k) and _person_values(db, organization_id, profile[k]) is None]


def _save_people(db, organization_id: int, data: dict, before: dict, profile: dict, errors: dict) -> None:
    for link, fields in PERSON_LINKS.items():
        if link not in data and any(f in data and data[f] != before.get(f) for f in fields):
            profile[link] = None                                # another name was typed: no longer that employee
        elif link in data and profile.get(link) and profile[link] != before.get(link) and link not in errors \
                and _person_values(db, organization_id, profile[link]) is None:
            errors[link] = "Choose someone who works here now."
        if profile.get(link):
            for f in fields:
                errors.pop(f, None)                             # the employee's own details are used instead
    _fill_people(db, organization_id, profile)


def get_profile(db, organization_id: int) -> dict:
    """The organisation's profile: defaults, overlaid with what is stored. Creates the row on first read."""
    profile = defaults(db.get(Organization, organization_id))
    row = _row(db, organization_id)
    if row is None:
        profile = _migrate_legacy(db, organization_id, profile)
        # the list stays out of a new row: employment_types.try_seed fills it from the engagement profiles, if any
        _write(db, organization_id, {k: v for k, v in profile.items() if k != "employment_types"})
        return profile
    stored = _load(row)
    profile.update({k: v for k, v in stored.items() if k in profile and v is not None})
    if not profile.get("notice_rules") and profile.get("notice_period_value") is not None and profile.get("notice_period_unit"):
        # saved before notice rules existed: the single notice period reads as one rule for everyone
        profile["notice_rules"] = [{"employee_type": NOTICE_RULE_TYPE_ALL, "applies_when": "any",
                                    "value": profile["notice_period_value"], "unit": profile["notice_period_unit"],
                                    "active": True}]
    _fill_people(db, organization_id, profile)
    return profile


def organization_name(db, organization_id: Optional[int], *, default: str = "") -> str:
    """The organisation's name as Organization details shows it: what its e-mails and the new hire's portal call it. Only
    documents print the registered legal name (registered_name)."""
    org = db.get(Organization, organization_id) if organization_id and db is not None else None
    return (str(org.name or "").strip() if org is not None else "") or default


def registered_name(db, organization_id: Optional[int], entity=None, *, default: str = "") -> str:
    """The company name printed on its documents. E-mails and the portal use organization_name. The employer
    entity's legal name, else the Company Profile's, else the account's name. Same choice as the letter's
    employer.legal_name (doc_templates.fields._own_entity): an entity that only repeats the account's name does not count."""
    if not organization_id or db is None:
        return default
    org = db.get(Organization, organization_id)
    account = [str(getattr(org, k, None) or "").strip() for k in ("organization_name", "display_name")] if org is not None else []
    try:
        legal = str(get_profile(db, organization_id).get("legal_name") or "").strip()
        if isinstance(entity, int):
            from app.modules.doc_templates.models import EmployerEntity
            entity = db.get(EmployerEntity, entity)
        own = str(getattr(entity, "legal_name", None) or "").strip()
        if own and not (legal and own.casefold() in {a.casefold() for a in account if a}):
            return own
    except Exception:
        logger.warning("the registered name of org %s could not be read", organization_id, exc_info=True)
        legal = ""
    return legal or next((a for a in account if a), "") or default


# ── derived values used by the documents ─────────────────────────────────────────────────────────────────────────────

def address_parts(profile: dict) -> list[str]:
    """The registered address as printed lines: structured parts when entered, else the legacy free-text address."""
    if not (profile.get("address_line1") or "").strip():
        text = (profile.get("registered_address_text") or "").strip()
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    from app.core import regions
    city = (profile.get("city_display") or profile.get("city") or "").strip()
    postal = (profile.get("postal_code") or "").strip()
    country = regions.country_name(profile.get("country") or "") or (profile.get("country") or "")
    lines = [profile.get("address_line1"), profile.get("address_line2"),
             " ".join(p for p in (city, postal) if p) if (profile.get("country") or "").upper() != "IN"
             else "-".join(p for p in (city, postal) if p),
             profile.get("district"), profile.get("state"), country]
    return [str(p).strip().rstrip(".") for p in lines if p and str(p).strip()]


def registered_address(profile: dict) -> str:
    """The registered address on one line (the offer-package settings' `registered_address`)."""
    return ", ".join(address_parts(profile))


# ── validation and saving ────────────────────────────────────────────────────────────────────────────────────────────

def _clean(key: str, value, errors: dict):
    _g, label, kind, opt = FIELDS[key]
    if kind == "bool":
        return bool(value)
    if kind == "int":
        if value in (None, ""):
            return None
        try:
            n = int(value)
        except (TypeError, ValueError):
            errors[key] = f"{label} must be a whole number."
            return None
        lo, hi = opt
        if not lo <= n <= hi:
            errors[key] = f"{label} must be between {lo} and {hi}."
        return n
    if kind == "notice_rules":
        return _clean_notice_rules(value, label, opt, errors, key)
    if kind == "employment_types":
        from app.modules.hr import employment_types
        return employment_types.clean(value, errors)
    if kind == "list":
        items = value if isinstance(value, list) else []
        out = [str(i).strip()[:opt] for i in items if str(i or "").strip()]
        limit = LIST_MAX_ITEMS.get(key, 30)
        if len(out) > limit:
            errors[key] = f"{label}: at most {limit} entries."
        return out[:limit]
    text = str(value or "").strip()
    if kind == "choice":
        limit, choices = opt
        match = next((c for c in choices if c.lower() == text.lower()), None)
        if match:
            return match
        if len(text) > limit:
            errors[key] = f"{label} must be {limit} characters or fewer."
        return text[:limit]
    if kind == "text":
        if len(text) > opt:
            errors[key] = f"{label} must be {opt} characters or fewer."
        if key == "signatory_name" and text:
            from app.modules.hr.onboarding_package import real_person_name
            if real_person_name(text) is None:       # e.g. "Candidate Signature" copied from a template's signature block
                errors[key] = "Enter the authorised signatory's own name, not a label from the signature block."
        return text[:opt]
    if not text:
        return ""
    if kind == "email":
        if len(text) > opt or not EMAIL.match(text):
            errors[key] = f"{label} is not a valid e-mail address."
        return text
    if kind == "url":
        if len(text) > opt or not URL.match(text):
            errors[key] = f"{label} is not a valid web address."
        return text
    if kind == "hex":
        if not HEX.match(text):
            errors[key] = f"{label} must be a hex colour such as #0B3D91."
        return text.upper()
    if kind == "enum":
        v = text.upper() if opt[0].isupper() else text.lower()
        if v not in opt:
            errors[key] = f"{label} must be one of {', '.join(opt)}."
        return v
    if kind == "country":
        v = text.upper()
        from app.core import regions
        if not re.fullmatch(r"[A-Z]{2}", v) or not regions.country_name(v):
            errors[key] = f"{label} must be a 2-letter country code such as IN."
        return v
    if kind == "currency":
        v = text.upper()
        if not re.fullmatch(r"[A-Z]{3}", v):
            errors[key] = f"{label} must be a 3-letter currency code such as INR."
        return v
    if kind == "regid":
        from app.core import business_ids
        v = business_ids.clean(text)
        msg = business_ids.validate_id("IN", opt, v)
        if msg:
            errors[key] = msg
        return v
    return text


def _clean_notice_rules(value, label: str, limit: int, errors: dict, key: str) -> list[dict]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        errors[key] = f"{label} must be a list."
        return []
    if len(value) > limit:
        errors[key] = f"{label}: at most {limit} rules."
    out, seen = [], set()
    for n, item in enumerate(value[:limit], start=1):
        item = item if isinstance(item, dict) else {}
        etype = str(item.get("employee_type") or "").strip().lower()[:80]
        stage = str(item.get("applies_when") or "any").strip().lower()
        unit = str(item.get("unit") or "").strip().lower()
        if not etype:
            errors[key] = f"Rule {n}: choose All employees or an employment type."
        elif stage not in NOTICE_RULE_STAGES:
            errors[key] = f"Rule {n}: choose when the rule applies."
        elif unit not in NOTICE_UNITS:
            errors[key] = f"Rule {n}: choose the notice unit."
        try:
            v = int(item.get("value"))
            if not 0 <= v <= 365:
                raise ValueError
        except (TypeError, ValueError):
            errors[key] = f"Rule {n}: the notice period must be a whole number from 0 to 365."
            v = None
        scope = _clean_rule_scope(item, n, errors, key)
        active = item.get("active") is not False
        same = (etype, stage, scope.get("entity_id"), scope.get("country"), scope.get("region"))
        if active and same in seen:
            errors[key] = f"Rule {n}: there is already an active rule for this employment type and stage" \
                          + (" in the same place." if scope else ".")
        if active:
            seen.add(same)
        out.append({"employee_type": etype, "applies_when": stage, "value": v, "unit": unit, "active": active, **scope})
    return out


def _clean_rule_scope(item: dict, n: int, errors: dict, key: str) -> dict:
    """Where a notice rule applies: only the parts that are set. Nothing set = everywhere."""
    from app.core import business_ids, regions
    scope: dict = {}
    country = str(item.get("country") or "").strip().upper()
    region = " ".join(str(item.get("region") or "").split())[:100]
    if country:
        if not regions.country_name(country):
            errors[key] = f"Rule {n}: choose a country from the list."
        scope["country"] = country
    if region:
        if not country:
            errors[key] = f"Rule {n}: choose the country of {region}."
        known = business_ids.REGIONS.get(country)
        if known is not None:
            match = next((k for k in known if k.casefold() == region.casefold()), None)
            if match is None:
                errors[key] = f"Rule {n}: {region} is not a region of {regions.country_name(country) or country}."
            region = match or region
        scope["region"] = region
    if item.get("entity_id") not in (None, "", 0):
        try:
            scope["entity_id"] = int(item["entity_id"])
        except (TypeError, ValueError):
            errors[key] = f"Rule {n}: choose the legal entity from the list."
    return scope


def _check_rule_entities(db, organization_id: int, rules: list, errors: dict) -> None:
    wanted = {r["entity_id"] for r in rules if r.get("entity_id")}
    if not wanted:
        return
    from app.modules.doc_templates.models import EmployerEntity
    own = {i for (i,) in db.query(EmployerEntity.id).filter(EmployerEntity.organization_id == organization_id,
                                                            EmployerEntity.id.in_(wanted)).all()}
    for n, r in enumerate(rules, start=1):
        if r.get("entity_id") and r["entity_id"] not in own:
            errors["notice_rules"] = f"Rule {n}: choose a legal entity of your organisation."


def active_rules(profile: dict) -> list[dict]:
    return [r for r in profile.get("notice_rules") or [] if r.get("active") and r.get("value") is not None]


def applies_everywhere(rule: dict) -> bool:
    return not (rule.get("entity_id") or rule.get("country") or rule.get("region"))


def _in_place(rule: dict, where: Optional[dict]) -> bool:
    """Every place the rule names must match; a place that is not known for the person never matches."""
    where = where or {}
    if rule.get("entity_id") and rule["entity_id"] != where.get("entity_id"):
        return False
    if rule.get("country") and rule["country"] != str(where.get("country") or "").strip().upper():
        return False
    if rule.get("region") and rule["region"].casefold() != str(where.get("region") or "").strip().casefold():
        return False
    return True


def rules_for(profile: dict, engagement_slug: Optional[str], where: Optional[dict] = None, type_id: Optional[str] = None,
              type_first: bool = False) -> dict:
    """The rule for each stage: {"during": rule | None, "after": rule | None}. Rules for the person's own employment type
    (type_id) win over the all-employees rules. A rule still held by their engagement profile (engagement_slug, saved before
    employment types existed) keeps applying to them, unless the type was chosen for them (type_first) and has a rule. Among those, the most specific place wins (legal entity, then region, then country, then
    everywhere); in the same place a rule for the stage wins over an "any time" rule."""
    rules = [r for r in active_rules(profile) if _in_place(r, where)]
    of_type = [r for r in rules if type_id and r["employee_type"] == type_id]
    of_slug = [r for r in rules if engagement_slug and r["employee_type"] == engagement_slug]
    own = (of_type or of_slug) if type_first else (of_slug or of_type)
    pick = own or [r for r in rules if r["employee_type"] == NOTICE_RULE_TYPE_ALL]

    def best(stage):
        fits = [r for r in pick if r["applies_when"] in (stage, "any")]
        return max(fits, key=lambda r: (bool(r.get("entity_id")), bool(r.get("region")), bool(r.get("country")),
                                        r["applies_when"] == stage), default=None)
    return {"during": best("probation"), "after": best("post_probation")}


def _fallback_rule(rules) -> Optional[dict]:
    """The rule that also fills notice_period_value/unit: the active all-employees any-time rule, else the first active.
    A rule for one legal entity or location never stands in for everyone."""
    active = [r for r in active_rules({"notice_rules": rules}) if applies_everywhere(r)]
    exact = [r for r in active if r["employee_type"] == NOTICE_RULE_TYPE_ALL and r["applies_when"] == "any"]
    return (exact or active or [None])[0]


def _sync_notice_fallback(profile: dict) -> None:
    rule = _fallback_rule(profile.get("notice_rules"))
    profile["notice_period_value"] = rule["value"] if rule else None
    profile["notice_period_unit"] = rule["unit"] if rule else ""


def notice_for(profile: dict, engagement_slug: Optional[str], where: Optional[dict] = None, type_id: Optional[str] = None,
               type_first: bool = False) -> dict:
    """The employee's notice for a hire on this engagement profile: {"during": (value, unit) | None, "after": ...}, where
    "during" is the probation / assessment period. Rules for the hire's own employment type win over the all-employees rules;
    an "any" rule fills a stage that has no rule of its own. `where` is {"country", "region", "entity_id"} (see rules_for).
    With no rules, the single notice period applies throughout."""
    found = {k: (r["value"], r["unit"]) if r else None for k, r in rules_for(profile, engagement_slug, where, type_id, type_first).items()}
    if not any(found.values()):
        v, u = profile.get("notice_period_value"), profile.get("notice_period_unit")
        single = (v, u) if v is not None and u else None
        return {"during": single, "after": single}
    return found


def _validate_cross(profile: dict, errors: dict) -> None:
    from app.core import business_ids
    if profile.get("postal_code") and "postal_code" not in errors:
        msg = business_ids.validate_postal(profile.get("country") or None, profile["postal_code"])
        if msg:
            errors["postal_code"] = msg
    if bool(profile.get("employer_notice_value") is not None) != bool(profile.get("employer_notice_unit")):
        errors.setdefault("employer_notice_unit", "Enter both the employer's notice period and its unit, or neither.")


def _audit(db, actor, organization_id: int, before: dict, after: dict) -> None:
    changed = [k for k in after if k in FIELDS and before.get(k) != after.get(k)]
    if not changed:
        return
    try:
        from app.modules.super_admin.activity_service import record_activity
        changes = []
        for k in changed:
            masked = k in REGISTRATION_KEYS
            changes.append({"field": k, "label": FIELDS[k][1], "masked": masked,
                            "before": "••••" if masked and before.get(k) else before.get(k),
                            "after": "••••" if masked and after.get(k) else after.get(k)})
        record_activity(db, action_type="settings.company_profile_updated", actor=actor, organization_id=organization_id,
                        target_name="Company Profile", entity_type="company_profile", changes=changes,
                        details={"changed_keys": changed})
    except Exception:
        db.rollback()
        logger.exception("company profile audit event failed for org %s", organization_id)


def save_profile(db, actor, data: dict, *, partial_keys: Optional[set] = None) -> dict:
    """Validate and save. Raises 422 with {"message", "errors": {key: message}} when anything is invalid; nothing is saved
    then. `data` may hold any subset of the fields; unknown keys are rejected."""
    organization_id = actor.organization_id
    if not isinstance(data, dict):
        raise HTTPException(422, {"message": "The company profile must be an object.", "errors": {}})
    from app.modules.hr import employment_types
    if _row(db, organization_id) is None:
        get_profile(db, organization_id)
    employment_types.try_seed(db, organization_id)          # the save writes the whole profile, this list included
    before = get_profile(db, organization_id)
    profile = dict(before)
    errors: dict = {}
    for key, value in data.items():
        if key == "registered_address_text":
            profile[key] = str(value or "").strip()[:500]
            continue
        if key not in FIELDS:
            errors[key] = "Unknown field."
            continue
        profile[key] = _clean(key, value, errors)
    if "notice_rules" in data and "notice_rules" not in errors:
        _check_rule_entities(db, organization_id, profile["notice_rules"], errors)
        employment_types.check_rules(before, profile, errors)
    if "employment_types" in data and "employment_types" not in errors:
        employment_types.check_types(db, organization_id, before, profile, errors)
    if "notice_rules" in data and "notice_rules" not in errors:
        _sync_notice_fallback(profile)
    _save_people(db, organization_id, data, before, profile, errors)
    _validate_cross(profile, errors)
    if profile.get("signatory_id") and "signatory_id" not in errors:
        from app.modules.doc_templates.models import AuthorisedSignatory
        sig = db.get(AuthorisedSignatory, profile["signatory_id"])
        if sig is None or sig.organization_id != organization_id:
            errors["signatory_id"] = "That authorised signatory was not found."
    if errors:
        raise HTTPException(422, {"message": "Some company details need correcting.", "errors": errors})
    unseeded = "employment_types" not in data and "employment_types" not in _load(_row(db, organization_id))
    _write(db, organization_id, {k: v for k, v in profile.items() if not (unseeded and k == "employment_types")})
    _audit(db, actor, organization_id, before, profile)
    # Service callers (docs-setup apply, offer-package settings, tests) can save the profile without going through an
    # HTTP write, so the response cache middleware never sees it. Drop HR's cached onboarding reads here as well, or
    # Settings › Missing details keeps reporting values that were just cleared (CI runs Redis; local runs do not).
    from app.core.cache_middleware import invalidate_org_reads
    invalidate_org_reads(organization_id, "/hr/onboarding")
    invalidate_org_reads(organization_id, "/hr/recruitment")         # offer letters print these details
    return profile


def update_owned_fields(db, actor, values: dict) -> None:
    """Called by the offer-package settings save for the employer fields this profile owns (already validated there)."""
    data = {k: v for k, v in values.items() if k in OWNED_BY_PROFILE}
    if "registered_address" in values:
        data["registered_address_text"] = values["registered_address"]
    if data:
        save_profile(db, actor, data)


# ── views ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def completeness(profile: dict) -> dict:
    missing = []
    for key in REQUIRED:
        if key == "notice_period_unit":
            continue                                # the notice counts once: an active rule fills both value and unit
        v = profile.get(key)
        if v in (None, "", []):
            shown = "notice_rules" if key == "notice_period_value" else key
            missing.append({"key": shown, "label": FIELDS[shown][1]})
    total = len(REQUIRED) - 1
    done = total - len(missing)
    return {"percent": round(100 * done / total), "required": total, "missing": missing,
            "complete": not missing}


# one non-solicitation period (the NDA prints the post-termination one); the NDA-only value is kept for old profiles but no
# longer shown, so the two can never disagree again
HIDDEN = {"nda_non_solicit_months"}


def _hint(key: str) -> Optional[str]:
    from app.modules.hr import onboarding_clause_tokens as T
    if not key.startswith(T.PROFILE_PREFIX):
        return None
    token = key[len(T.PROFILE_PREFIX):]
    _label, derive, standard, _kind = T.CATALOG[token]
    if standard:
        return f"Blank prints: {standard}"
    if derive is not None:
        return "Blank uses the new hire's records or the HR contact"
    return "Needed when your documents use {{" + token + "}}"


def fields_spec() -> list[dict]:
    return [{"key": k, "group": g, "label": l, "kind": kind, "required": k in REQUIRED, "hint": _hint(k),
             "options": list(o) if kind == "enum" else list(o[1]) if kind == "choice" else None}
            for k, (g, l, kind, o) in FIELDS.items() if k not in HIDDEN]


def profile_view(db, organization_id: int) -> dict:
    from app.modules.hr import employment_types, onboarding_profiles, org_structure_service
    ensure_profile(db, organization_id)
    employment_types.try_seed(db, organization_id)
    profile = get_profile(db, organization_id)
    out = {k: v for k, v in profile.items() if not k.startswith("_")}
    from app.modules.hr import onboarding_package
    has_logo = bool(onboarding_package.logo_bytes(db, organization_id))
    has_sig = bool(onboarding_package.signature_bytes(db, organization_id))
    return {"profile": out, "completeness": completeness(profile), "fields": fields_spec(),
            "registered_address": registered_address(profile),
            "has_logo": has_logo, "has_signature": has_sig,
            "logo_size": onboarding_package.get_config(db, organization_id)["logo_size"],
            "structure": org_structure_service.summary(db, organization_id),
            "people_who_left": people_who_left(db, organization_id, profile),
            "employment_type_options": {**employment_types.options(), "usage": employment_types.usage(db, organization_id, profile)},
            # names for the rules that still belong to an engagement profile, shown next to them until HR chooses a type
            "engagement_profile_names": {p["slug"]: p.get("name") or p["slug"]
                                         for p in onboarding_profiles.engagement_profiles(db, organization_id)}}


def _offer_indian_id(offer, number) -> None:
    """Propose a tax / registration number under the field it is valid for (GSTIN, PAN or CIN)."""
    if not number:
        return
    from app.core import business_ids
    value = business_ids.clean(number)
    for key in ("gstin", "pan", "cin"):
        if not business_ids.validate_id("IN", key, value):
            offer(key, value)
            return


def prefill(db, organization_id: int) -> dict:
    """Proposed values from the Organization record and the default employer entity. Never saved here: HR reviews them in
    the form and saves. Only empty profile fields are proposed."""
    org = db.get(Organization, organization_id)
    profile = get_profile(db, organization_id)
    proposal: dict = {}

    def offer(key, value):
        if value not in (None, "") and profile.get(key) in (None, "", []) and key not in proposal:   # the entity wins
            proposal[key] = value

    entity = None
    try:
        from app.modules.doc_templates.preflight import default_entity
        entity = default_entity(db, organization_id)
    except Exception:
        entity = None
    if entity is not None:
        offer("legal_name", getattr(entity, "legal_name", None))
        raw = getattr(entity, "address_lines", None) or str(getattr(entity, "address", "") or "").splitlines()
        lines = [str(ln).strip() for ln in raw if str(ln or "").strip()]
        if lines:
            offer("address_line1", lines[0])
            offer("address_line2", ", ".join(lines[1:]) or None)
        offer("city", getattr(entity, "city", None))
        offer("state", getattr(entity, "region", None))
        offer("postal_code", getattr(entity, "postal_code", None))
        offer("country", (getattr(entity, "country", None) or "").upper() or None)
        _offer_indian_id(offer, getattr(entity, "tax_id", None))
        reg_type = (getattr(entity, "registration_type", "") or "").lower()
        if reg_type in ("cin", "gstin", "pan"):
            offer(reg_type, getattr(entity, "registration_number", None))
        elif getattr(entity, "registration_number", None):
            offer("other_registration_type", reg_type.replace("_", " ").title() or None)
            offer("other_registration_number", entity.registration_number)
        offer("phone", getattr(entity, "phone", None))
        offer("general_email", getattr(entity, "email", None))
    if org is not None:
        offer("legal_name", getattr(org, "organization_name", None) or getattr(org, "display_name", None))
        _offer_indian_id(offer, getattr(org, "tax_number", None))      # the number given at registration
        offer("website", getattr(org, "website", None))
        offer("city", getattr(org, "city", None))
        offer("state", getattr(org, "state", None))
        offer("address_line1", getattr(org, "address", None))
        cc = _org_country_code(org)
        offer("country", cc or None)
        offer("jurisdiction_country", cc or None)
    return {"proposal": proposal, "saved": False,
            "note": "Proposed from your organisation record. Review the values and save to use them in documents."}
