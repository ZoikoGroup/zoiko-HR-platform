"""Which notice period applies to a person: one answer for the exit screens and the employee record.

Order: the notice written on the employee record, the notice on the offer they accepted, the company's notice rules (for
their employee category, legal entity and work location), the offboarding default. The rules themselves live in the Company
Profile (company_profile.notice_rules)."""
from __future__ import annotations

import logging
from typing import Optional

from app.modules.hr import company_profile as CP

logger = logging.getLogger("zoiko.notice_terms")

UNIT_LABELS = {"calendar_days": ("day", "days"), "business_days": ("working day", "working days"), "weeks": ("week", "weeks"),
               "months": ("month", "months")}
# the employee record's worker category -> the employment type an engagement profile stands for
CATEGORY_KINDS = {"intern": "internship", "apprentice": "internship", "contractor": "contract", "casual": "casual"}


def label(value: int, unit: str) -> str:
    one, many = UNIT_LABELS.get(unit, UNIT_LABELS["calendar_days"])
    return f"{value} {one if value == 1 else many}"


def _value(v):
    return getattr(v, "value", v)


def entity_or_default(db, organization_id: int, entity_id: Optional[int]) -> Optional[int]:
    if entity_id:
        return entity_id
    from app.modules.doc_templates.preflight import default_entity
    e = default_entity(db, organization_id)
    return e.id if e is not None else None


def where_for_hire(db, hire, offer=None) -> dict:
    """Where a new hire will work and who employs them, for the notice rules."""
    return {"country": getattr(hire, "work_country", None) or getattr(offer, "work_country", None),
            "region": getattr(hire, "work_region", None) or getattr(offer, "work_region", None),
            "entity_id": entity_or_default(db, hire.organization_id, getattr(offer, "employer_entity_id", None))}


def where_for_employee(db, emp) -> dict:
    return {"country": emp.work_country, "region": emp.work_region,
            "entity_id": entity_or_default(db, emp.organization_id, emp.employing_entity_id)}


def accepted_offer(db, emp):
    """The offer this employee accepted, through their onboarding record (None for people added directly)."""
    from app.modules.hr.models import OfferStatus, OnboardingNewHire, RecruitmentCandidate, RecruitmentOffer
    return (db.query(RecruitmentOffer)
            .join(RecruitmentCandidate, RecruitmentCandidate.id == RecruitmentOffer.candidate_id)
            .join(OnboardingNewHire, OnboardingNewHire.id == RecruitmentCandidate.onboarding_new_hire_id)
            .filter(OnboardingNewHire.employee_id == emp.id, OnboardingNewHire.organization_id == emp.organization_id,
                    RecruitmentOffer.organization_id == emp.organization_id, RecruitmentOffer.status == OfferStatus.ACCEPTED)
            .order_by(RecruitmentOffer.id.desc()).first())


def category_of(db, emp, profile: dict, offer=None) -> Optional[str]:
    """The employee category (engagement profile) the rules are read for: the one on the employee record, the accepted
    offer's, one named exactly like the worker category or employment type, else the profile made for that employment type
    (the same choice the onboarding documents make)."""
    from app.modules.hr import onboarding_profiles as PR
    if emp.engagement_profile_slug:
        return emp.engagement_profile_slug
    offer_slug = getattr(offer, "engagement_profile_slug", None)
    etype = _value(emp.employment_type)
    if not offer_slug:
        ruled = {r["employee_type"] for r in CP.active_rules(profile)}
        exact = next((k for k in (emp.worker_category, etype) if k and k in ruled), None)
        if exact:
            return exact
    kind = CATEGORY_KINDS.get(emp.worker_category or "") or ("internship" if etype == "intern" else etype)
    eng, _source = PR.engagement_for_hire(db, emp.organization_id, None, offer_slug, kind)
    return (eng or {}).get("slug")


def rule_label(db, organization_id: int, rule: dict) -> str:
    """"the company rule for Full-time permanent employee, Karnataka, India"."""
    from app.core import regions
    from app.modules.doc_templates.models import EmployerEntity
    from app.modules.hr import onboarding_profiles as PR
    if rule["employee_type"] == CP.NOTICE_RULE_TYPE_ALL:
        who = "all employees"
    else:
        eng = PR.engagement_for(db, organization_id, rule["employee_type"])
        who = (eng or {}).get("name") or rule["employee_type"]
    parts = [who]
    if rule.get("entity_id"):
        e = db.get(EmployerEntity, rule["entity_id"])
        parts.append((e.legal_name if e is not None else None) or f"legal entity {rule['entity_id']}")
    if rule.get("region"):
        parts.append(rule["region"])
    if rule.get("country"):
        parts.append(regions.country_name(rule["country"]) or rule["country"])
    return "the company rule for " + ", ".join(parts)


def for_employee(db, emp) -> Optional[dict]:
    """{"value", "unit", "source", "source_label", "warnings"} or None when neither the person's own terms nor any company
    rule gives a notice (the caller then uses the offboarding default)."""
    if emp.notice_period_value is not None:
        return {"value": int(emp.notice_period_value), "unit": emp.notice_period_unit or "calendar_days", "source": "employee",
                "source_label": "their employee record", "warnings": []}
    offer = accepted_offer(db, emp)
    if offer is not None and offer.notice_period_days is not None:
        return {"value": int(offer.notice_period_days), "unit": "calendar_days", "source": "offer",
                "source_label": "their accepted offer", "warnings": []}
    profile = CP.get_profile(db, emp.organization_id)
    where = where_for_employee(db, emp)
    warnings = []
    if not where["country"] and any(r.get("country") for r in CP.active_rules(profile)):
        warnings.append("No work country is recorded for this person, so notice rules for a country were not used.")
    elif not where["region"] and any(r.get("region") and r.get("country") == str(where["country"] or "").upper()
                                     for r in CP.active_rules(profile)):
        warnings.append("No work region is recorded for this person, so notice rules for a region were not used.")
    slug = category_of(db, emp, profile, offer)
    rules = CP.rules_for(profile, slug, where)
    during = _value(emp.employment_type) == "probation"
    order = ("during", "after") if during else ("after", "during")
    rule = next((rules[k] for k in order if rules[k]), None)
    if rule is not None:
        return {"value": int(rule["value"]), "unit": rule["unit"], "source": "rule",
                "source_label": rule_label(db, emp.organization_id, rule), "warnings": warnings}
    single = CP.notice_for(profile, slug, where)["after"]
    if single:
        return {"value": int(single[0]), "unit": single[1], "source": "company", "source_label": "the company's notice period",
                "warnings": warnings}
    return {"value": None, "unit": None, "source": "default", "source_label": "the offboarding default", "warnings": warnings}
