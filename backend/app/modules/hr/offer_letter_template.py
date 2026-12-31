"""Recruitment › Settings › "Your offer letter": an organisation's own offer letter, made from a sample it uploads.

1. Upload: a Word (.docx) or PDF sample letter, usually one already sent to someone (real name, address, dates, pay).
2. Details found: the sample's details are detected (the name after "Dear", the recipient block, dates, the role, pay amounts,
   the company's own name, and lines the letterhead already prints) and a fill-in field is suggested for each. A person
   confirms or changes each one, and may add their own ("replace this text with that field"). Nothing is guessed silently:
   only what is confirmed becomes a fill-in field, everything else stays exactly as written.
3. Preview: the letter on the organisation's letterhead with each fill-in spot shown.
4. Use this letter: from then on every offer letter (all offer types, HR-HIR-011/012/014/015/016) is generated from it,
   filled from the offer and the candidate. "Stop using" returns to the standard letter. Letters already sent never change.

Stored in one organization_configs row (CONFIG_KEY): {"draft": {...}, "active": {...}}. The original file is kept in the
document store. Every value is plain text; the renderer escapes on output.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import uuid
from datetime import datetime
from typing import Callable, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.doc_templates import access

logger = logging.getLogger("zoiko.recruitment.offer_template")

router = APIRouter(prefix="/hr/recruitment/offer-letter-template", tags=["Offer letter template"])

CONFIG_KEY = "recruitment.custom_offer_letter"
# the offer letters an organisation's own letter replaces (amendment, withdrawal and acceptance keep the standard wording)
LETTER_IDS = ("HR-HIR-011", "HR-HIR-012", "HR-HIR-014", "HR-HIR-015", "HR-HIR-016", "HR-HIR-017")
MAX_BYTES = 10 * 1024 * 1024
MAX_MAPPINGS = 80
REMOVE = "__remove__"                    # a mapping that drops the text (it is printed by the letterhead already)

# the fields an offer letter can be filled with, grouped as the person choosing sees them
FIELD_GROUPS = [
    ("Candidate", ["candidate.full_name", "candidate.first_name", "candidate.postal_address", "candidate.email"]),
    ("Offer", ["employment.position_title", "employment.start_date", "employment.pay_summary", "offer.pay_monthly", "offer.pay_annual", "offer.pay_amount",
               "offer.currency", "offer.pay_period_label", "employment.employment_type_label", "employment.work_location", "employment.work_country_name",
               "offer.work_arrangement_label", "employment.department", "employment.manager_name", "employment.manager_title",
               "offer.probation_months",
               "offer.notice_period_days", "offer.hours_per_week", "offer.internship_end_date", "offer.contract_end_date", "offer.benefits_summary",
               "offer.reference", "offer.response_deadline"]),
    ("Letter", ["document.date", "document.number"]),
    ("Company", ["employer.legal_name", "employer.trading_name", "employer.registered_address", "employer.phone",
                 "employer.email", "employer.website", "employer.registration_number", "employer.signatory_name", "employer.signatory_title",
                 "employer.hr_contact_name", "employer.hr_contact_email"]),
]
FIELD_KEYS = {k for _g, keys in FIELD_GROUPS for k in keys}


# ── storage ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _row(db, organization_id: int):
    from app.modules.hr.models import OrganizationConfig
    return (db.query(OrganizationConfig)
              .filter(OrganizationConfig.organization_id == organization_id, OrganizationConfig.key == CONFIG_KEY).first())


def _load(db, organization_id: int) -> dict:
    row = _row(db, organization_id)
    if row is None or not row.value:
        return {}
    try:
        data = json.loads(row.value)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        logger.warning("offer letter template of org %s is not valid JSON", organization_id)
        return {}


def _save(db, organization_id: int, data: dict) -> None:
    from app.modules.hr.models import OrganizationConfig
    row = _row(db, organization_id)
    value = json.dumps(data, ensure_ascii=False, default=str)
    if row is None:
        db.add(OrganizationConfig(organization_id=organization_id, key=CONFIG_KEY, value=value, category="recruitment",
                                  description="The organisation's own offer letter (Recruitment settings)"))
    else:
        row.value = value
    db.commit()


# ── used when a letter is generated ──────────────────────────────────────────────────────────────────────────────────
def active_template(db, organization_id: Optional[int]) -> Optional[dict]:
    if not organization_id:
        return None
    active = _load(db, organization_id).get("active")
    return active if isinstance(active, dict) and active.get("blocks") else None


def offer_of(db, organization_id: Optional[int], source_ref: Optional[str]):
    """The offer a letter is made for ("recruitment_offer:12"), or None."""
    kind, _, rid = str(source_ref or "").partition(":")
    if kind != "recruitment_offer" or not rid.isdigit():
        return None
    from app.modules.hr.models import RecruitmentOffer
    offer = db.get(RecruitmentOffer, int(rid))
    return offer if offer is not None and offer.organization_id == organization_id else None


def edit_of(offer) -> dict:
    """What was changed on this offer's letter only: {document, signature_key, signatory_name, signatory_title}."""
    edit = getattr(offer, "letter_edit", None) if offer is not None else None
    return edit if isinstance(edit, dict) else {}


def template_for(db, organization_id: Optional[int], offer=None) -> Optional[dict]:
    """The letter in use for this offer: the organisation's, or this offer's own edited copy of it. Its checksum also covers
    the signature and signatory chosen for the offer, so an unsent letter is made again when any of them changes."""
    active = active_template(db, organization_id)
    edit = edit_of(offer)
    if not active or not edit:
        return active
    t = {**active, **(edit.get("document") or {})}
    signer = {k: edit[k] for k in SIGNER_KEYS if edit.get(k)}
    if signer:
        t["checksum"] = hashlib.sha256(json.dumps([t.get("checksum"), signer], sort_keys=True).encode()).hexdigest()
    return t


SIGNER_KEYS = ("signature_key", "signatory_name", "signatory_title")


def blocks_for(db, organization_id: Optional[int], canonical_id: Optional[str], offer=None) -> Optional[list]:
    """The organisation's own offer letter blocks for this letter type (as edited on `offer`), or None (the standard letter
    is used)."""
    if canonical_id not in LETTER_IDS:
        return None
    try:
        active = template_for(db, organization_id, offer)
    except Exception:
        logger.warning("offer letter template of org %s could not be read", organization_id, exc_info=True)
        return None
    if not active:
        return None
    blocks = json.loads(json.dumps(active["blocks"]))
    return apply_mapping(blocks, completed_mappings([], _texts(blocks)))


def tokens_in(blocks: list) -> list[str]:
    seen: list[str] = []
    for text in _texts(blocks):
        for m in re.finditer(r"\{\{\s*([a-z_]+\.[a-z_]+)\s*\}\}", text or ""):
            if m.group(1) not in seen:
                seen.append(m.group(1))
    return seen


def _texts(blocks: list):
    for b in blocks or []:
        t = b.get("type")
        if t in ("paragraph", "heading") and isinstance(b.get("text"), str):
            yield b["text"]
        elif t == "list":
            for i in b.get("items") or []:
                if isinstance(i, str):
                    yield i
        elif t == "table":
            for c in b.get("columns") or []:
                yield c
            for r in b.get("rows") or []:
                for c in r:
                    if isinstance(c, str):
                        yield c


# ── reading the sample ───────────────────────────────────────────────────────────────────────────────────────────────
def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", str(text or "").replace("**", "")).strip()


def _blocks_from_docx(data: bytes) -> tuple[list, list]:
    from app.modules.hr import docx_import
    try:
        out = docx_import.convert(data)
    except Exception:
        raise HTTPException(422, "The Word file could not be read. Save it again as .docx and upload it.")
    blocks = []
    for b in out["blocks"]:
        b = {k: v for k, v in b.items() if k in ("type", "text", "level", "items", "style", "columns", "rows")}
        if b["type"] in ("paragraph", "heading"):
            b["text"] = _clean(b.get("text"))
            b.pop("style", None) if b["type"] == "heading" else None
        elif b["type"] == "list":
            b["items"] = [_clean(i) for i in b.get("items") or []]
            b["style"] = b.get("style") if b.get("style") in ("bullet", "number") else "bullet"
        elif b["type"] == "table":
            b["columns"] = [_clean(c) for c in b.get("columns") or []]
            b["rows"] = [[_clean(c) for c in r] for r in b.get("rows") or []]
        blocks.append(b)
    warnings = [w for w in out.get("warnings") or [] if "Placeholder" not in w]
    return blocks, warnings


def _blocks_from_pdf(data: bytes) -> tuple[list, list]:
    from app.modules.hr import docs_setup
    notes: list = []
    try:
        chunks = docs_setup._pdf_chunks(data, lambda code, msg: notes.append(msg))
    except Exception:
        raise HTTPException(422, "The PDF could not be read. Upload the letter as a Word (.docx) file instead.")
    blocks = [{"type": "paragraph", "text": _clean(c["text"])} for c in chunks if _clean(c.get("text"))]
    if not blocks:
        raise HTTPException(422, "No text was found in the PDF (a scanned image). Upload the letter as a Word (.docx) file.")
    notes.append("A PDF keeps the words but not the layout (headings, lists, tables). A Word file keeps more of it.")
    return blocks, notes


IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")


def _is_image(name: str, data: bytes) -> bool:
    head = data[:12]
    return (name.endswith(IMAGE_TYPES) or head.startswith(bytes([0x89, 0x50, 0x4E, 0x47])) or head.startswith(bytes([0xFF, 0xD8]))
            or head[8:12] == b"WEBP")


def _blocks_from_image(data: bytes) -> tuple[list, list]:
    """A photo or screenshot of a letter: its words are read with OCR (layout is not kept)."""
    from app.modules.hr import docs_setup
    try:
        text = docs_setup.ocr_image(data)
    except RuntimeError:
        raise HTTPException(422, "Pictures cannot be read on this server (text recognition is not installed). "
                                 "Upload the letter as a Word (.docx) or PDF file.")
    except Exception:
        raise HTTPException(422, "The picture could not be read. Upload the letter as a Word (.docx) or PDF file.")
    blocks = [{"type": "paragraph", "text": _clean(t)} for t in docs_setup._pdf_paragraphs(text) if _clean(t)]
    if len(" ".join(b["text"] for b in blocks)) < 40:
        raise HTTPException(422, "Too little text could be read from the picture. Upload a clearer picture, or the "
                                 "letter as a Word (.docx) or PDF file.")
    return blocks, ["The words were read from a picture. Check them in the preview: text recognition can misread "
                    "some characters, and headings, lists and tables are not kept. A Word file keeps more of the layout."]


def _org_names(db, organization_id: int) -> list[str]:
    names = []
    try:
        from app.modules.hr import company_profile as CP
        p = CP.get_profile(db, organization_id)
        names += [p.get("legal_name"), p.get("short_name")]
    except Exception:
        pass
    from app.modules.hr.models import Organization
    org = db.get(Organization, organization_id)
    if org is not None:
        names += [getattr(org, "organization_name", None), getattr(org, "display_name", None)]
    out = []
    for n in names:
        n = _clean(n)
        if len(n) >= 3 and n.lower() not in [o.lower() for o in out]:
            out.append(n)
    return sorted(out, key=len, reverse=True)


_MONTHS = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_DATE = re.compile(rf"\b(?:{_MONTHS}\.? \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}|\d{{1,2}}(?:st|nd|rd|th)? {_MONTHS}\.?,? \d{{4}}|\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})\b", re.I)
_MONEY = re.compile(r"(?:(?:INR|Rs\.?|₹|USD|US\$|\$|GBP|£|EUR|€|AUD|CAD|AED|SGD)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:/-|lakhs?|LPA|k))?"
                    r"(?:\s*(?:per|/|a)\s*(?:month|annum|year|week|day|hour))?)", re.I)
_ROLE = re.compile(r"\b(?:role|position|post|designation)\s+of\s+(?:an?\s+|the\s+)?(.{3,90}?)(?=\s*(?:[.;]|,\s|\bat\b|\bwith\b|\bin our\b|\bin the\b|\bwithin the\b|$))", re.I)
_DEAR = re.compile(r"^\s*Dear\s+(?:Mr\.?|Ms\.?|Mrs\.?|Miss|Dr\.?)?\s*([^,:\n]{2,60})[,:]?\s*$", re.I)
_LABEL_LINE = re.compile(r"^\s*[A-Za-z][\w .'/&()-]{0,40}:\s*$")     # "Candidate Name:" (a label with nothing after it)
_TO_LINE = re.compile(r"^\s*(?:to|the)\s*[,:]?\s*$", re.I)
_TO_NAME = re.compile(r"^\s*(?:to|name|candidate(?:'s)? name|employee name)\s*[:\-–]\s*(?=\S)", re.I)
_HONORIFIC = re.compile(r"^(?:Mr|Ms|Mrs|Miss|Dr)\.?\s+", re.I)
_ICON_LINE = re.compile(r"^\s*\S{1,2}\s*\|\s+\S")      # an icon read as one or two characters, then "|"
_CONTACT = re.compile(r"(?:\+?\d[\d\s()-]{7,}\d|[\w.+-]+@[\w-]+\.[\w.]+|\bwww\.[\w.-]+|https?://\S+)")


# a template's own fill-in spots: [Job Title], {{ Candidate Name }}, «Address», <<Start Date>>
PLACEHOLDER = _PLACEHOLDER = re.compile(r"\[([^\[\]\n]{2,60})\]|\{\{\s*([^{}\n]{2,60}?)\s*\}\}|«([^»\n]{2,60})»|<<([^<>\n]{2,60})>>")
# a placeholder's label → the detail that fills it (first match wins: the specific before the general)
_LABEL_FIELDS = [
    # the company's and the sender's own details first: "[Company Address]" and "[Your Email]" are never the candidate's
    (("company website", "website", "web site", "web address", "url"), "employer.website"),
    (("company street", "company address", "company's address", "office address", "registered address", "registered office",
      "employer address", "business address", "head office"), "employer.registered_address"),
    (("hr email", "hr e-mail", "company email", "company e-mail", "your email", "your e-mail", "sender email", "recruiter email",
      "contact email", "hr contact email"), "employer.hr_contact_email"),
    (("email address", "e-mail address", "email id"), "candidate.email"),          # before "address"
    (("company phone", "your phone", "office phone", "hr phone", "telephone", "phone", "contact number"), "employer.phone"),
    (("your name", "sender name", "sender's name"), "employer.signatory_name"),
    (("your title", "your designation", "your position", "your role", "sender title", "sender's title"), "employer.signatory_title"),
    (("manager title", "manager's title", "manager designation", "manager's designation", "manager position", "manager job title",
      "manager role"), "employment.manager_title"),
    (("first name", "given name"), "candidate.first_name"),
    (("full name", "candidate name", "employee name", "name of candidate", "name of employee", "candidate full"), "candidate.full_name"),
    (("address",), "candidate.postal_address"),
    (("e-mail", "email"), "candidate.email"),
    (("job title", "designation", "position", "role", "job role"), "employment.position_title"),
    (("start date", "joining", "date of joining", "commencement", "date of start"), "employment.start_date"),
    (("date of issue", "issue date", "offer date", "letter date", "date of offer", "date of letter"), "document.date"),
    (("deadline", "accept by", "respond by", "response", "expiry", "expiration", "valid until"), "offer.response_deadline"),
    (("manager", "reporting", "reports to", "supervisor"), "employment.manager_name"),
    (("work country", "country of work", "country"), "employment.work_country_name"),
    (("location", "office", "work place", "workplace", "city"), "employment.work_location"),
    (("salary", "amount", "ctc", "compensation", "stipend", "remuneration", "pay"), "employment.pay_summary"),
    (("department", "team", "division"), "employment.department"),
    (("employment type", "type of employment", "contract type"), "employment.employment_type_label"),
    (("probation",), "offer.probation_months"),
    (("notice",), "offer.notice_period_days"),
    (("hours",), "offer.hours_per_week"),
    (("benefit",), "offer.benefits_summary"),
    (("recruiter", "hr contact", "hr name", "hr manager", "contact person"), "employer.hr_contact_name"),
    (("signatory", "signed by", "authorised", "authorized", "signer"), "employer.signatory_name"),
    (("legal entity", "company name", "entity name", "employer name", "organisation name", "organization name", "company"), "employer.legal_name"),
    (("reference", "ref no", "ref."), "offer.reference"),
    (("title",), "employer.signatory_title"),
    (("date",), "document.date"),
    (("name",), "candidate.full_name"),
]

# a spot that offers a choice ("[monthly / bi-weekly]", "[Full-time/Part-time]"): its options are written inside it
_EMPLOYMENT_TYPES = re.compile(r"^(full[- ]?time|part[- ]?time|contract(?:or)?|fixed[- ]term|temporary|permanent|intern(?:ship)?|"
                               r"freelance|casual|seasonal)$", re.I)


def choices_in(label: str) -> list[str]:
    """The options of a choice spot ("monthly / bi-weekly" -> ["monthly", "bi-weekly"]), or [] when it is not one. A date
    format ("DD/MM/YYYY") is not a choice."""
    text = " ".join(str(label or "").split())
    if "/" not in text or re.search(r"\b(dd|mm|yy|yyyy)\b", text, re.I) or re.search(r"\d\s*/\s*\d", text):
        return []
    parts = [p.strip(" .,;") for p in re.split(r"\s*/\s*", text)]
    if len(parts) < 2 or any(not p or not re.search(r"[A-Za-z]", p) or len(p) > 40 for p in parts):
        return []
    return parts


# the onboarding documents' name of a detail -> the offer letter's (codes are read the same way in both)
_FROM_DOCUMENT = {
    "company.legal_name": "employer.legal_name", "company.short_name": "employer.trading_name",
    "company.address_inline": "employer.registered_address", "company.cin": "employer.registration_number",
    "company.website": "employer.website", "company.phone": "employer.phone",
    "company.onboarding_return_email": "employer.hr_contact_email", "employer.signatory_name": "employer.signatory_name",
    "employer.signatory_title": "employer.signatory_title", "worker.full_name": "candidate.full_name",
    "worker.email": "candidate.email", "worker.address_inline": "candidate.postal_address",
    "employment.position_title": "employment.position_title", "employment.department": "employment.department",
    "employment.reports_to": "employment.manager_name", "employment.start_date_long": "employment.start_date",
    "employment.work_location": "employment.work_location", "employment.employment_type": "employment.employment_type_label",
    "employment.pay_amount": "offer.pay_annual", "employment.probation_period": "offer.probation_months",
    "employment.notice_text": "offer.notice_period_days", "engagement.work_schedule": "offer.hours_per_week",
    "offer.response_deadline": "offer.response_deadline", "document.issue_date": "document.date",
    "document.reference": "offer.reference",
}


def _code_field(code: str) -> str:
    """The detail of a spot written as a code ("[COMPANY_CIN]"); "" when the offer does not hold it ("[BASIC_SALARY]")."""
    from app.modules.hr import docs_setup
    from app.modules.hr import offer_letter_spots as S
    words = code.lower().replace("_", " ")
    known = docs_setup._CODED.get(words)
    if known:
        return _FROM_DOCUMENT.get(known, "")
    if S.is_component(code, 1) or docs_setup._NOT_THE_HIRE.search(words):
        return ""
    field = _label_field(words, code)
    # "[PROJECT_NAME]", "[EXAM_DATE]": a last word that says nothing about whose name or which date
    return "" if field in ("candidate.full_name", "document.date") or words.endswith(" title") else field


_CITY_LINE = (r"(?:city|town|state|province|county|pin(?: ?code)?|zip(?: ?code)?|post(?:al)? ?code|country)"
              r"(?:\s*[,/&-]\s*(?:and )?(?:city|town|state|province|county|pin(?: ?code)?|zip(?: ?code)?|post(?:al)? ?code|country))+")


def field_for_label(label: str, before: str = "") -> str:
    """The detail a placeholder's label asks for ("" when it is not clear: the person chooses)."""
    from app.modules.hr import offer_letter_spots as S
    if str(label or "").strip() in FIELD_KEYS:
        return str(label).strip()                   # "{{employment.start_date}}": inserted in the Word editor
    if S.is_code(label):
        return _code_field(str(label).strip())
    low = " ".join(str(label or "").lower().replace("_", " ").split())
    if re.fullmatch(_CITY_LINE, low):
        return BLANK                                # "[City, State, PIN Code]" under "[Address]": the address has them already
    if re.search(r"\b(months?|days?|weeks?)\b", low) and not re.search(r"\bdate\b", low):
        near = (before or "").lower()[-60:]
        if re.search(r"\bprobation", near):
            return "offer.probation_months"        # "The probation period is [six months]"
        if re.search(r"\bnotice\b", near):
            return "offer.notice_period_days"
    if "date" in low and re.search(r"\b(by|before|until)\s*$", (before or "").lower()):
        return "offer.response_deadline"            # "… return it by [Date]"
    person = S.person_field(low)
    if person:
        return person                               # "[Signatory Designation]", "[Reporting Manager Name / Designation]"
    options = choices_in(label)
    if options:
        if all(_EMPLOYMENT_TYPES.match(o) for o in options):
            return "employment.employment_type_label"
        if re.search(r"\b(location|office|city)\b", low):
            return "employment.work_location"       # "[Office Location / Hybrid / Remote]"
        named = {_label_field(o, "") for o in options}
        if len(named) == 1 and "" not in named:
            return named.pop()                      # "[Recruiter / HR Contact]": two names for the same detail
        return ""                                   # "[monthly / bi-weekly]", "[DocuSign / email reply to HR]": HR chooses
    return _label_field(low, label)


def _label_field(low: str, label: str) -> str:
    low = " ".join(str(low or "").lower().replace("_", " ").split())
    theirs = bool(re.search(r"\b(candidate|employee|applicant|recipient|addressee)\b", low))
    for keys, field in _LABEL_FIELDS:
        if theirs and field.startswith("employer."):
            continue                                # "[Candidate Phone]" is never the company's phone
        # whole words from their start: "candidate" is not a "date", "personal" is not "person"
        if any(re.search(r"(?<![a-z])" + re.escape(k), low) for k in keys):
            return field
    return ""


BLANK = "__blank__"          # a placeholder whose label names no detail: it is removed from the letter
KEEP = "keep|"               # "keep|<label>|<field>": a blank line after a label; the label stays, the blank gets the value

# a label followed by a blank line to write on: "Date: ________", "Name of the candidate ..........", "Salary: …"
_BLANK_LINE = re.compile(r"([A-Za-z][A-Za-z0-9 .'/&()\-]{1,48}?)\s*[:\-–]?\s*(_{3,}|\.{6,}|…{2,})")
# lines that are for the candidate's own hand (signing, accepting): their blanks are left to write on
_HAND = re.compile(r"\b(sign|signature|signed|signatory|accept|acceptance|witness|place)\b", re.I)


def under_acceptance(lines: list) -> bool:
    """Do the short lines just above ("Candidate Acceptance:", the person's name) say this is where someone signs?"""
    near = [t for t in (" ".join(str(x or "").split()) for x in lines) if t][-3:]
    return any(len(t.split()) <= 8 and _HAND.search(t) for t in near)


def keep_field(key: str) -> tuple[str, str]:
    """(label, field) of a "keep|label|field" key; ("", key) for any other key."""
    if isinstance(key, str) and key.startswith(KEEP):
        _k, label, field = key.split("|", 2)
        return label, field
    return "", key


def _blank_lines(text: str):
    """[(whole "Label: ____" text, label, field)] for each blank line in `text` whose label names a detail."""
    out = []
    if not text or _HAND.search(text):
        return out
    for m in _BLANK_LINE.finditer(text):
        label = m.group(1).strip()
        field = field_for_label(label, text[: m.start()])
        if field:
            out.append((m.group(0).strip(), text[m.start(): m.start(2)].rstrip(), field))
    return out


_PLACEHOLDER_WHY = "A placeholder in your template"
_RECIPIENT_WHY = ("The first line of the recipient block", "The recipient's address lines")


def current_suggestions(mappings: list[dict]) -> list[dict]:
    """Stored details as today's rules read them. A placeholder's suggested detail that nobody changed ("chosen") follows
    the current rules ("[Company Address]" was once filled with the candidate's address), and a "recipient block" read from
    a template's own labels ("Candidate Name:" above "[Candidate Full Name]") is dropped: the placeholders fill it."""
    out = []
    for m in mappings or []:
        text, why = str(m.get("text") or "").strip(), str(m.get("why") or "")
        if not m.get("chosen") and why.startswith(_RECIPIENT_WHY) and (
                _PLACEHOLDER.search(text) or ("," not in text and field_for_label(text).startswith("candidate."))):
            continue
        spot = _PLACEHOLDER.fullmatch(text)
        if spot and not m.get("chosen") and why.startswith(_PLACEHOLDER_WHY) and m.get("field") != "offer.response_deadline":
            m = {**m, "field": field_for_label(next(g for g in spot.groups() if g))}   # "[Date]" after "by" stays the deadline
        out.append(m)
    return out


def completed_mappings(mappings: list[dict], texts) -> list[dict]:
    """The confirmed details plus every other placeholder in the template (not confirmed, or kept as written), each
    filled from the detail its label names or removed: no letter ever prints a placeholder."""
    mappings = current_suggestions(mappings)
    out = [m for m in mappings if not (_PLACEHOLDER.fullmatch(str(m.get("text") or "").strip()) and not m.get("field"))]
    have = {str(m.get("text") or "").strip().lower() for m in out if m.get("field")}
    for t in texts:
        for m in _PLACEHOLDER.finditer(t or ""):
            if m.group(0).lower() in have:
                continue
            label = next(g for g in m.groups() if g)
            out.append({"text": m.group(0), "field": field_for_label(label, (t or "")[: m.start()]) or BLANK, "auto": True})
            have.add(m.group(0).lower())
        for whole, label, field in _blank_lines(t or ""):
            if whole.lower() in have:
                continue
            out.append({"text": whole, "field": f"{KEEP}{label}|{field}", "auto": True})
            have.add(whole.lower())
    return out


# the example candidate the settings preview is filled with (never a real person)
EXAMPLE_VALUES = {
    "candidate.full_name": "Priya Sharma", "candidate.first_name": "Priya", "candidate.email": "priya.sharma@example.com",
    "candidate.postal_address": "Flat 12B, Lake View Apartments, Banjara Hills, Hyderabad 500034",
    "employment.position_title": "Data Analyst", "employment.pay_summary": "INR 12,00,000 per year", "offer.pay_amount": "12,00,000",
    "offer.pay_monthly": "INR 1,00,000 per month", "offer.pay_annual": "INR 12,00,000 per year", "offer.notice_period_days": "30",
    "offer.currency": "INR", "offer.pay_period_label": "per year", "employment.employment_type_label": "Full-time",
    "employment.work_location": "Hyderabad office", "offer.work_arrangement_label": "Hybrid", "employment.department": "Analytics",
    "employment.manager_name": "Anita Rao", "offer.probation_months": "6", "offer.hours_per_week": "40",
    "offer.benefits_summary": "Health insurance and 24 days of paid leave", "offer.reference": "OFR-00042",
    "employer.hr_contact_name": "Rahul Verma", "employer.hr_contact_email": "hr@example.com",
    "employer.signatory_name": "Meera Nair", "employer.signatory_title": "Head of People", "document.number": "TA-2026-000042",
}


def example_value(key: str, organization_name: str = "") -> str:
    from datetime import date, timedelta
    today = date.today()
    dates = {"document.date": today, "employment.start_date": today + timedelta(days=30), "offer.response_deadline": today + timedelta(days=7),
             "offer.internship_end_date": today + timedelta(days=210), "offer.contract_end_date": today + timedelta(days=395)}
    if key in dates:
        return f"{dates[key].day} {dates[key].strftime('%B %Y')}"
    if key in ("employer.legal_name", "employer.trading_name"):
        return organization_name or "Your Company Ltd"
    if key == "employer.registered_address":
        return "Your registered office address"
    return EXAMPLE_VALUES.get(key, "")


def _suggest_date(index: int) -> str:
    return "document.date" if index == 0 else "employment.start_date"


_LABEL_VALUE = re.compile(r"^\s*([A-Za-z][A-Za-z .'/&-]{2,32}?)\s*:\s+(\S.*)$")
_IN_WORDS = re.compile(r"\(\s*(?:(?:Indian\s+)?Rupees|INR|US\s+Dollars|Dollars|Pounds|Euros?)\s+[A-Za-z ,-]{3,120}?\s*(?:only)?\s*\)", re.I)


def _labelled_recipient(block: list, add) -> list:
    """The recipient's lines that say what they are ("To: Alex Morgan", "Email: …", "Address: …"), each filled by its own
    detail; the lines that are left are the name and the address."""
    left = []
    for i, t in block:
        if _TO_NAME.match(t):
            left.insert(0, (i, _TO_NAME.sub("", t).strip()))
            continue
        email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]*\w", t)
        if email:
            add(email.group(0), "candidate.email", "The recipient's e-mail address.")
            continue
        labelled = re.match(r"^\s*(address|phone|mobile|contact(?: no\.?| number)?)\s*[:\-–]\s*(\S.*)$", t, re.I)
        if labelled:
            if labelled.group(1).lower() == "address":
                add(labelled.group(2), "candidate.postal_address", "The recipient's address lines.")
            continue
        left.append((i, t))
    return left


_NAME = r"[A-Z][\w'’-]*\.?(?:\s+[A-Z][\w'’-]*\.?){0,3}"
# terms written into a sentence, not on a "Label: value" line: (what the sentence is about, the value, its detail, why)
_SENTENCE_TERMS = (
    (re.compile(r"\bprobation", re.I), re.compile(r"\b\d{1,2}\s*(?:\([A-Za-z -]{2,20}\)\s*)?months?\b", re.I),
     "offer.probation_months", "The length of probation."),
    (re.compile(r"\bnotice\b", re.I), re.compile(r"\b\d{1,3}\s*(?:\([A-Za-z -]{2,20}\)\s*)?(?:calendar\s+|working\s+)?days?\b", re.I),
     "offer.notice_period_days", "The notice period."),
)
_REPORTS_TO = re.compile(rf"\b(?:[Rr]eport(?:ing)?|[Rr]eports)\s+(?:directly\s+)?to\s+(?:(?:Mr|Ms|Mrs|Miss|Dr)\.?\s+)?({_NAME})")
_WORK_PLACE = re.compile(r"\b(?:(?:work(?:ing)?|job|office)\s+location|place\s+of\s+work|location\s+of\s+work)\s+(?:will\s+be|shall\s+be|is)\s+(?:(?:at|in|our)\s+)*"
                         r"([A-Z][\w ,&'’/-]{2,60}?)(?=\s*(?:[.;]|\band\b|$))")
_IN_DEPARTMENT = re.compile(r"\b(?:in|within|of|to)\s+(?:the|our)\s+([A-Z][\w &/-]{1,50}?)\s+(?:[Dd]epartment|[Tt]eam|[Dd]ivision)\b")


def _sentence_terms(texts: list, add) -> None:
    """Probation, notice, manager, place of work and department named inside a sentence. A value is offered only when every
    place it appears is about that term: "30 days" is the notice period, but not if the letter also says "within 30 days"."""
    from app.modules.hr import offer_letter_spots as S
    sentences = [x for t in texts if not _PLACEHOLDER.search(t or "") for x in re.split(r"(?<=[.;!?])\s+", t or "")]
    everything = "\n".join(t or "" for t in texts)

    def times(value: str) -> int:
        return len(re.findall(rf"(?<!\w){re.escape(value)}(?!\w)", everything, re.I))

    for about, value_re, field, why in _SENTENCE_TERMS:
        counted: dict[str, int] = {}
        for x in sentences:
            if about.search(x) and sum(1 for a, *_rest in _SENTENCE_TERMS if a.search(x)) == 1:
                for m in value_re.finditer(x):
                    counted[m.group(0)] = counted.get(m.group(0), 0) + 1
        if len(counted) == 1:                            # two different lengths are a rule of their own, not one value
            value, n = next(iter(counted.items()))
            if times(value) == n:
                add(value, field, why)
    for x in sentences:
        m = _REPORTS_TO.search(x)
        if m:
            name = m.group(1).rstrip(".")
            title = bool(S._TITLE_WORD.search(name))
            if (title or " " in name) and len(name) >= 4:
                add(name, "employment.manager_title" if title else "employment.manager_name", "The person after “report to”.")
        m = _WORK_PLACE.search(x)
        if m and times(m.group(1).strip()) == 1:         # a city that is also in an address stays as it is
            add(m.group(1), "employment.work_location", "The place of work.")
        m = _IN_DEPARTMENT.search(x)
        if m and times(m.group(1).strip()) == 1:
            add(m.group(1), "employment.department", "The department or team named in the letter.")


def fixed_term_conflicts(db, organization_id: Optional[int], canonical_id: Optional[str], offer) -> list[str]:
    """Where the letter in use states a probation or notice period in its own fixed words and the offer says another one:
    the candidate would sign a letter that contradicts the offer. One sentence per difference."""
    blocks = blocks_for(db, organization_id, canonical_id, offer)
    if not blocks:
        return []
    fixed: dict[str, str] = {}
    _sentence_terms(list(_texts(blocks)), lambda text, field, _why: fixed.setdefault(field, text))
    out = []
    for field, value, unit, name in (("offer.probation_months", getattr(offer, "probation_months", None), "month", "probation"),
                                     ("offer.notice_period_days", getattr(offer, "notice_period_days", None), "day", "notice period")):
        words = fixed.get(field)
        number = re.match(r"\d+", words or "")
        if number and value is not None and int(number.group()) != int(value):
            out.append(f"The letter says {words} for the {name}, but this offer says {int(value)} {unit}{'' if int(value) == 1 else 's'}. "
                       "Change the offer, or open Recruitment Settings, choose Edit letter and fill that spot from the offer.")
    return out


def detect(blocks: list, org_names: list[str], *, keep_design: bool = False) -> list[dict]:
    """What in the sample looks like a detail of one person's offer, with a suggested field. [{id, text, field, why}]"""
    from app.modules.hr import offer_letter_spots as S
    found: dict[str, dict] = {}

    def add(text: str, field: str, why: str, *, paragraph_ids: Optional[list] = None):
        text = _clean(text).strip(" ,;:")
        if len(text) < 2 or text.lower() in found:
            return
        found[text.lower()] = {"id": uuid.uuid4().hex[:10], "text": text, "field": field, "why": why,
                               **({"paragraphs": paragraph_ids} if paragraph_ids else {})}

    paras = [(i, b.get("text") or "") for i, b in enumerate(blocks) if b.get("type") in ("paragraph", "heading")]
    texts = list(_texts(blocks))
    # the template's own placeholders first: each is filled by the detail its label names
    for t in texts:
        for m in _PLACEHOLDER.finditer(t or ""):
            label = next(g for g in m.groups() if g)
            field = field_for_label(label, (t or "")[: m.start()])
            add(m.group(0), field, "A placeholder in your template." if field else
                "A placeholder in your template: choose the detail that fills it, or leave it out of the letter.")
    # a table of "label | value" rows in a filled-in sample: the label says which detail the value is
    for b in blocks:
        if b.get("type") == "table":
            for row in [b.get("columns") or [], *(b.get("rows") or [])]:
                cells = [_clean(str(c or "")) for c in row]
                for label, value in zip(cells[::2], cells[1::2]) if len(cells) % 2 == 0 else ():
                    field = field_for_label(label) if label and len(label) <= 60 and not S.is_component(label) else ""
                    amount = bool(_MONEY.fullmatch(value))
                    if amount and S.for_period(field, "") not in S.PAY:
                        continue                         # "Other Benefits | ₹26,000"
                    if S.for_period(field, "") in S.PAY and not re.search(r"\d", value):
                        continue                         # "Component | Annual Allocation": a heading, not an amount
                    if field and 4 <= len(value) <= 80 and re.search(r"[A-Za-z]|\d[/.,-]\d", value) and not _PLACEHOLDER.search(value) \
                            and "__" not in value:
                        add(value, S.for_period(field, label), f"The value beside “{label}”.")
    # the person's name, from "Dear …"
    dear_index = None
    for i, t in paras:
        m = _DEAR.match(t)
        if m and not _PLACEHOLDER.search(m.group(1)):
            name = m.group(1).strip()
            whole = re.search(r"(?i)\bDear\s+((?:Mr|Ms|Mrs|Miss|Dr)\.?\s+" + re.escape(name) + ")", t)
            if whole:                                    # "Dear Mr. Kumar": the next person may not be a "Mr."
                add(whole.group(1), "candidate.full_name", "The name after “Dear”.")
            add(name, "candidate.full_name" if " " in name else "candidate.first_name", "The name after “Dear”.")
            dear_index = i
            break
    # the recipient block: the short lines between the letter's date and the greeting / title
    first_date_at = next((i for i, t in paras if _DATE.search(t) and len(t) < 60), None)
    if first_date_at is not None:
        block = []
        for i, t in paras:
            if i <= first_date_at:
                continue
            if (dear_index is not None and i >= dear_index) or len(t) > 70 or t.isupper() or t.lower().startswith(("sub", "re:")):
                break
            if _TO_LINE.match(t):                        # "To," above the name
                continue
            block.append((i, t))
        # a template's recipient block holds its own spots and labels ("Candidate Name: [Candidate Full Name]"): those
        # spots fill it, and a label is never the person's name
        if any(_PLACEHOLDER.search(t) or _LABEL_LINE.match(t) for _i, t in block):
            block = []
        block = _labelled_recipient(block, add)
        if block:
            name_line = block[0][1]
            if len(name_line.split()) <= 6 and not any(ch.isdigit() for ch in name_line):
                add(name_line, "candidate.full_name", "The first line of the recipient block.")
                if _HONORIFIC.match(name_line):
                    add(_HONORIFIC.sub("", name_line), "candidate.full_name", "The first line of the recipient block.")
                block = block[1:]
            if block:
                address = ", ".join(t.strip(" ,") for _i, t in block)
                add(address, "candidate.postal_address", "The recipient's address lines.", paragraph_ids=[i for i, _t in block])
    # dates: the first one is the letter's date, later ones usually the start date
    dates, deadlines = [], set()
    for t in texts:
        inside = [(p.start(), p.end()) for p in _PLACEHOLDER.finditer(t or "")]
        for m in _DATE.finditer(t):
            if any(a <= m.start() < b for a, b in inside):
                continue                                 # "[Expiration Date, e.g., December 29, 2026]": an example
            if m.group(0) not in dates:
                dates.append(m.group(0))
            if re.search(r"\b(?:by|before|until|till|no later than|on or before|latest by)\s*$", t[: m.start()], re.I):
                deadlines.add(m.group(0))                # "… return it by 28 February 2026": the date to reply by
    for n, d in enumerate(dates):
        if d in deadlines and n:
            add(d, "offer.response_deadline", "The date to reply by.")
            continue
        add(d, _suggest_date(n), "The letter's date." if n == 0 else "A date in the letter (often the start date).")
    # the role
    for t in texts:
        m = _ROLE.search(t)
        if m and not _PLACEHOLDER.search(m.group(1)):
            add(m.group(1), "employment.position_title", "The words after “role of” / “position of”.")
            break
    # "Department: Technology", "Employment Type: Full-Time": a line that says which detail its value is
    everything = " ".join(t or "" for t in texts).lower()
    for t in texts:
        m = _LABEL_VALUE.match(t or "")
        if not m or _PLACEHOLDER.search(t) or "__" in t or _MONEY.search(t):
            continue
        field = field_for_label(m.group(1))
        value = m.group(2).strip()
        if field.startswith("employment.") and field not in S.PAY and 4 <= len(value) <= 60 and not value.endswith(".") \
                and (" " in value or everything.count(value.lower()) == 1):
            add(value, field, f"The value after “{m.group(1).strip()}”.")
    _sentence_terms(texts, add)
    # pay
    for t in texts:
        for m in _MONEY.finditer(t):
            add(m.group(0), "employment.pay_summary", "An amount of pay.")
        for m in _IN_WORDS.finditer(t):
            add(m.group(0), BLANK, "The amount in words: it would not match the pay of the next offer.")
    # the company's own name
    for name in org_names:
        if any(name.lower() in (t or "").lower() for t in texts):
            add(name, "employer.legal_name", "Your company's name.")
    if keep_design:                                      # the page is kept as it is: nothing is removed from it
        return list(found.values())[:MAX_MAPPINGS]
    # the letterhead's own words above the letter's date (a logo read as text, the company name line)
    if first_date_at is not None:
        for i, t in paras:
            if i >= first_date_at:
                break
            if len(t) <= 60:
                add(t, REMOVE, "Above the letter's date: your letterhead prints your logo and name on every page.")
    # lines the letterhead prints already (phone, e-mail, website, address in a footer)
    for i, t in paras:
        if len(t) < 120 and _CONTACT.search(t) and not _DEAR.match(t) and len(_CONTACT.sub("", t).strip()) < 40:
            add(t, REMOVE, "Contact details: your letterhead prints them on every page.")
        elif len(t) < 140 and _ICON_LINE.match(t):       # a footer line read from a picture: "9 | 17, 2nd floor, …"
            add(t, REMOVE, "A footer line with an icon: your letterhead prints your contact details.")
    return list(found.values())[:MAX_MAPPINGS]


# ── applying the mapping ─────────────────────────────────────────────────────────────────────────────────────────────
def apply_mapping(blocks: list, mappings: list[dict]) -> list:
    """The sample's blocks with each confirmed text replaced by its {{field}} (or removed). Longest texts first, so a name
    inside an address line is not replaced before the address line itself."""
    out = json.loads(json.dumps(blocks))
    live = [m for m in mappings if m.get("field") and _clean(m.get("text"))]
    # whole-paragraph mappings (the address block): the first paragraph becomes the field, the rest are dropped
    drop: set = set()
    for m in live:
        ids = [i for i in (m.get("paragraphs") or []) if isinstance(i, int) and 0 <= i < len(out)]
        if ids:
            if m["field"] != REMOVE:
                out[ids[0]] = {"type": "paragraph", "text": "{{" + m["field"] + "}}"}
                drop |= set(ids[1:])
            else:
                drop |= set(ids)
    inline = sorted([m for m in live if not m.get("paragraphs")], key=lambda m: len(_clean(m["text"])), reverse=True)

    def sub(text: str) -> Optional[str]:
        if not isinstance(text, str):
            return text
        for m in inline:
            needle = _clean(m["text"])
            if m["field"] == BLANK:
                text = re.sub(re.escape(needle), "", text, flags=re.I)
                continue
            if m["field"] == REMOVE:
                if _clean(text) == needle:
                    return None
                continue
            label, field = keep_field(m["field"])
            text = re.sub(re.escape(needle), lambda _m: (label + " " if label else "") + "{{" + field + "}}", text, flags=re.I)
        return text

    result = []
    for i, b in enumerate(out):
        if i in drop:
            continue
        t = b.get("type")
        if t in ("paragraph", "heading"):
            new = sub(b.get("text"))
            if new is None:
                continue
            b["text"] = new
        elif t == "list":
            b["items"] = [x for x in (sub(x) for x in b.get("items") or []) if x is not None]
            if not b["items"]:
                continue
        elif t == "table":
            b["columns"] = [sub(c) or "" for c in b.get("columns") or []]
            b["rows"] = [[sub(c) or "" for c in r] for r in b.get("rows") or []]
        result.append(b)
    return result


def _field_options() -> list[dict]:
    from app.modules.doc_templates import fields
    out = []
    for group, keys in FIELD_GROUPS:
        for k in keys:
            if k in fields.REGISTRY:
                out.append({"key": k, "label": fields.REGISTRY[k].label, "group": group})
    out.append({"key": REMOVE, "label": "Remove (the letterhead prints it)", "group": "Other"})
    out.append({"key": BLANK, "label": "Leave it out of the letter", "group": "Other"})
    return out


def _clean_mappings(raw) -> list[dict]:
    out = []
    for m in (raw or [])[:MAX_MAPPINGS]:
        if not isinstance(m, dict):
            continue
        text = _clean(m.get("text"))[:500]
        field = str(m.get("field") or "")
        if not text:
            continue
        if field and field not in (REMOVE, BLANK) and field not in FIELD_KEYS:
            raise HTTPException(422, f"“{field}” is not a field an offer letter can be filled with.")
        item = {"id": str(m.get("id") or uuid.uuid4().hex[:10])[:20], "text": text, "field": field,
                "why": _clean(m.get("why"))[:200], **({"chosen": True} if m.get("chosen") else {})}
        paragraphs = [int(i) for i in (m.get("paragraphs") or []) if isinstance(i, int) or str(i).isdigit()]
        if paragraphs:
            item["paragraphs"] = paragraphs[:20]
        out.append(item)
    return out


# ── keeping the template's design (pictures and PDFs) ───────────────────────────────────────────────────────────────
KEEP_DESIGN_KINDS = ("image", "pdf")


def _layout_of(kind: str, data: bytes) -> Optional[dict]:
    from app.modules.hr import offer_letter_overlay as O
    try:
        layout = O.layout_from_image(data) if kind == "image" else O.layout_from_pdf(data)
    except Exception:
        logger.warning("offer letter template: the page layout could not be read", exc_info=True)
        return None
    _find_logos(kind, data, layout)
    return layout


def _find_logos(kind: str, data: bytes, layout: dict) -> None:
    """Where the sample's own logo sits (page["logos"]): every letter shows the organisation's logo there instead. The words
    drawn inside a picture's logo (its name) belong to the logo and are taken out of the page's words."""
    from app.modules.hr import offer_letter_company as C
    try:
        if kind == "pdf":
            for page, logos in zip(layout.get("pages") or [], C.pdf_logos(data)):
                page["logos"] = logos
        elif kind == "image" and layout.get("pages"):
            page = layout["pages"][0]
            page["logos"] = C.image_logos(data, page.get("words") or [])
            page["words"] = C.words_outside(page.get("words") or [], page["logos"])
    except Exception:
        logger.warning("offer letter template: the sample's logo could not be located", exc_info=True)


def logo_count(t: Optional[dict]) -> int:
    """How many logo pictures of the sample are replaced by the organisation's logo."""
    if not t:
        return 0
    if t.get("kind") == "docx":
        if "docx_logos" in t:
            return int(t.get("docx_logos") or 0)
        return 0
    return sum(len(p.get("logos") or []) for p in (t.get("layout") or {}).get("pages") or [])


def _visual_lines(layout: dict) -> list:
    """The template's lines as it shows them, top to bottom, as paragraph blocks (for finding its details)."""
    out = []
    for page in layout.get("pages") or []:
        lines: dict = {}
        for w in page.get("words") or []:
            lines.setdefault(w["line"], []).append(w)
        for words in sorted(lines.values(), key=lambda ws: (min(w["y0"] for w in ws), min(w["x0"] for w in ws))):
            text = _clean(" ".join(w["t"] for w in sorted(words, key=lambda w: w["x0"])))
            if text:
                out.append({"type": "paragraph", "text": text})
    return out


def _original(t: dict, key: str = "original_key") -> Optional[bytes]:
    from app.modules.doc_templates import storage
    if not t.get(key):
        return None
    try:
        return storage.get_store().get(t[key])
    except Exception:
        logger.warning("offer letter template: the stored %s file is missing", key, exc_info=True)
        return None


def printed_fields(db, organization_id: Optional[int], canonical_id: Optional[str], offer=None) -> Optional[list]:
    """Every detail the organisation's letter prints, in order (None: its letter is not in use for this type). The {{tokens}}
    of its wording plus, for a letter kept as designed, each detail mapped onto the page (an address spread over several
    lines included), so the send check sees every value the letter will show."""
    blocks = blocks_for(db, organization_id, canonical_id, offer)
    if blocks is None:
        return None
    out = list(tokens_in(blocks))
    active = template_for(db, organization_id, offer)
    if keeps_design(active):
        texts = list(_texts(active.get("blocks") or [])) + (
            [b["text"] for b in _visual_lines(active["layout"])] if active.get("layout") else [])
        from app.modules.hr import offer_letter_spots as S
        spots = letter_spots(active)
        fields = [keep_field(m.get("field") or "")[1] for m in completed_mappings(active.get("mappings") or [], texts)]
        for field in fields + [s["field"] for s in spots]:
            if field and field not in (REMOVE, BLANK, S.NOT_OFFERED) and not field.startswith((S.ASK, S.TEXT)) and field not in out:
                out.append(field)
        out = list(dict.fromkeys(S.BASE_FIELD.get(f, f) for f in out))
    return out


# bumped when the way spots are filled changes: a letter that was made before and not sent yet is made again
RENDER_VERSION = 9
_SPOTS: dict = {}                        # (original file, its details) -> its spots; the file never changes under its key


def letter_spots(t: Optional[dict]) -> list[dict]:
    """Every fill-in spot of a letter kept as designed: [{key, label, own, snippet, choices, field, component}]; field
    "ask:<key>" when it is typed on each offer, "text:<words>" when Recruitment Settings set its words, "" when nothing
    fills it (a Word letter's spot)."""
    if not keeps_design(t):
        return []
    from app.modules.hr import offer_letter_overlay as O, offer_letter_spots as S
    mappings = t.get("mappings") or []
    spot_fields = t.get("spot_fields") or {}
    key = (t.get("original_key"), hashlib.sha256(json.dumps([mappings, spot_fields], sort_keys=True, default=str).encode()).hexdigest())
    if key in _SPOTS:
        return _SPOTS[key]
    out: list = []
    try:
        if t.get("kind") == "docx":
            data = _original(t)
            if data is None:
                return []
            out = O.docx_spots(data, mappings, spot_fields)
        elif t.get("layout"):
            lines = [b["text"] for b in _visual_lines(t["layout"])]
            for slot in O.slots(t["layout"], completed_mappings(mappings, lines), spot_fields=spot_fields):
                if slot.get("own") is not None:
                    out.append({"key": slot.get("key"), "snippet": slot.get("snippet"), "line": slot.get("line"),
                                "label": S.context_label(slot.get("before") or "") or slot["own"], "own": slot["own"],
                                "field": slot["field"], "component": slot["field"] == S.NOT_OFFERED})
        seen: set = set()
        for spot in out:
            spot["choices"] = choices_in(spot.get("own") or "") or S.example_choice(spot.get("own") or "")
            if spot.get("key") in seen:
                spot["repeat"] = True                    # the same words in the same place again (a page's footer)
            seen.add(spot.get("key"))
    except Exception:
        logger.warning("offer letter template: its fill-in spots could not be read", exc_info=True)
        return []
    if len(_SPOTS) > 200:
        _SPOTS.clear()
    _SPOTS[key] = out
    return out


def offer_values(offer) -> dict:
    """What HR typed on this offer for its letter's spots ({spot key: text})."""
    return usable_values(getattr(offer, "letter_values", None) if offer is not None else None)


def usable_values(values) -> dict:
    """Typed spots without the ones that cannot be right (a bare "40" as the working days and timings, saved before that was
    checked): those are asked for again."""
    from app.modules.hr import offer_letter_spots as S
    if not isinstance(values, dict):
        return {}
    return {str(k): str(v) for k, v in values.items() if str(v or "").strip() and not S.wrong_value(k, v)}


def with_pattern(typed: dict, spots: list[dict], pattern) -> dict:
    """The typed spots, with the offer's Working pattern in a "[Working Days and Timings]" spot nobody typed anything in: the
    offer already holds it, so it is not asked for twice. What was typed on the offer wins."""
    from app.modules.hr import offer_letter_spots as S
    text = S.timings_of(pattern)
    if not text:
        return typed
    known = {s["field"][len(S.ASK):]: text for s in spots
             if (s.get("field") or "").startswith(S.ASK) and S.asks_timings(s.get("own"))}
    return {**known, **typed}


def open_spots(db, organization_id: Optional[int], canonical_id: Optional[str], offer=None, value_of=None) -> list[dict]:
    """The spots of the letter in use that nothing fills for this offer, one per place: each is typed on the offer (or
    given fixed words for every letter) before the letter can be sent. [{key, label, own, snippet, choices}].
    With `value_of` (the offer's details) each snippet reads as the letter does, its filled-in spots showing their values."""
    if canonical_id not in LETTER_IDS:
        return []
    from app.modules.hr import offer_letter_spots as S
    spots = letter_spots(template_for(db, organization_id, offer))
    typed = with_pattern(offer_values(offer), spots, getattr(offer, "work_pattern", None))
    out = open_in(spots, typed)
    duties = _duties(db, offer) if any(S.is_duty(s["own"]) for s in out) else []
    fill = _filler(value_of, typed) if value_of is not None else None
    by_key = {s.get("key"): s for s in reversed(spots)}
    for s in out:
        s["example"] = S.example_for(s["own"])
        if S.is_duty(s["own"]):
            s["choices"] = duties                        # the role's real responsibilities, never the placeholder's words
        source = by_key.get(s["key"])
        if fill is not None and source and source.get("line"):
            try:
                s["snippet"] = S.filled_snippet(source, spots, fill)
            except Exception:
                logger.warning("offer letter: a spot's sentence could not be filled in", exc_info=True)
    return out


def _duties(db, offer) -> list[str]:
    """The role's responsibilities from the offer's job description or requisition, each short enough for a spot."""
    from app.modules.hr import onboarding_package
    try:
        return [d for d in onboarding_package.offer_duties(db, offer) if len(d) <= MAX_SPOT_TEXT]
    except Exception:
        logger.warning("offer letter: the role's responsibilities could not be read", exc_info=True)
        return []


def open_in(spots: list[dict], have: dict) -> list[dict]:
    """Which of a letter's spots nothing fills, given what was typed on the offer ({spot key: text})."""
    from app.modules.hr import offer_letter_spots as S
    out, seen = [], set()
    for s in spots:
        field = s["field"] or ""
        if s["component"] or s.get("dropped") or S.EXEMPT.search(f"{s['own']} {s['label']}"):
            continue
        if field and not field.startswith(S.ASK):
            continue
        key = field[len(S.ASK):] if field else (s.get("key") or s["label"])
        if key in seen or (field and have.get(key)):
            continue
        seen.add(key)
        out.append({"key": key, "label": s["label"], "own": s["own"], "snippet": s.get("snippet") or f"[{s['own']}]",
                    "choices": s.get("choices") or []})
    return out


def unfilled_spots(db, organization_id: Optional[int], canonical_id: Optional[str], offer=None) -> list[str]:
    """Labels of the spots in the letter in use that nothing fills: they would be sent blank, so sending waits."""
    return list(dict.fromkeys(s["label"] for s in open_spots(db, organization_id, canonical_id, offer)))


# There is no default offer letter (2026-12-02): an organisation's offer letters are only ever made from the letter it uploaded
# in Recruitment › Settings. Tests of the letter engine itself turn this off (tests/conftest.py).
REQUIRE_OWN = os.getenv("HR_OFFER_LETTER_REQUIRE_OWN_TEMPLATE", "1") != "0"
TEMPLATE_REQUIRED = {"code": "OFFER_LETTER_TEMPLATE_REQUIRED",
                     "message": "Upload your offer letter in Recruitment › Settings first. Offer letters are only made from "
                                "your own uploaded letter design.",
                     "fix": {"label": "Set up offer letters in Recruitment Settings", "href": "/zoiko-hr/recruitment/settings#own-offer-letter"}}


def required_missing(db, organization_id: Optional[int], canonical_id: Optional[str]) -> bool:
    """Is this an offer letter the organisation cannot make yet (no uploaded letter in use)?"""
    return REQUIRE_OWN and canonical_id in LETTER_IDS and active_template(db, organization_id) is None


def require_own(db, organization_id: Optional[int], canonical_id: Optional[str]) -> None:
    """409 OFFER_LETTER_TEMPLATE_REQUIRED unless the organisation's uploaded letter is in use (offer letters only)."""
    if required_missing(db, organization_id, canonical_id):
        raise HTTPException(409, TEMPLATE_REQUIRED)


def keeps_design(t: Optional[dict]) -> bool:
    """Is this template one whose own page design every letter must carry? Every uploaded letter is (2026-12-02)."""
    return bool(t) and (t.get("mode") == "keep_design" or bool(t.get("original_key")))


def needs_employer_signature(t: Optional[dict]) -> bool:
    """Does this uploaded letter have a block where the company signs (offer_letter_signing.has_employer_spot)?"""
    if not keeps_design(t):
        return False
    from app.modules.hr import offer_letter_signing as S
    lines = list(_texts(t.get("blocks") or [])) + ([b["text"] for b in _visual_lines(t["layout"])] if t.get("layout") else [])
    return S.has_employer_spot(lines, t.get("mappings") or [])


def has_signing_place(t: Optional[dict]) -> bool:
    """Is there a place in this letter where an uploaded signature is printed (also "For <company>," above the signer's name)?"""
    if not keeps_design(t):
        return False
    from app.modules.hr import offer_letter_signing as S
    lines = list(_texts(t.get("blocks") or [])) + ([b["text"] for b in _visual_lines(t["layout"])] if t.get("layout") else [])
    mappings = [*(t.get("mappings") or []), {"text": "{{employer.signatory_name}}", "field": "employer.signatory_name"}]
    return S.has_employer_spot(lines, mappings, for_company=True)


def _filler(value_of, typed: dict):
    """What a detail's key is filled with: the offer's value, the words typed on it, or the words fixed in Settings."""
    from app.modules.hr import offer_letter_spots as S

    def fill(key):
        if key == BLANK:
            return ""
        if key.startswith(S.TEXT):
            return key[len(S.TEXT):]                  # the same words in every letter (Recruitment Settings)
        if key.startswith(S.ASK):
            return str(typed.get(key[len(S.ASK):]) or "").strip()      # typed on this offer
        label, field = keep_field(key)
        value = value_of(field) or ""
        return f"{label} {value}".strip() if label else value
    return fill


def _must_fill(db, organization_id: Optional[int], canonical_id: Optional[str], offer=None) -> set:
    """The details the letter prints that it is never sent without (recruitment_documents.offer_letter_missing_details)."""
    from app.modules.doc_templates import fields
    from app.modules.hr.recruitment_documents import OFFER_COMPANY_OPTIONAL, OFFER_SYSTEM_FIELDS
    return {k for k in printed_fields(db, organization_id, canonical_id, offer) or []
            if k in fields.REGISTRY and fields.REGISTRY[k].type not in ("signature", "image")
            and k not in OFFER_SYSTEM_FIELDS and k not in OFFER_COMPANY_OPTIONAL}


def _marking(fill, value_of, typed: dict, spots: list[dict], must_fill: set, marks: list):
    """`fill`, but what is still missing is shown as "[Working Days and Timings]" instead of a blank, and noted in `marks`
    so it is highlighted on the page. Only what sending waits for is shown: a letter that goes out never has one."""
    from app.modules.doc_templates import fields
    from app.modules.hr import offer_letter_spots as S
    waiting = {s["key"]: s["own"] for s in open_in(spots, typed)}

    def marked(key):
        value = fill(key)
        if str(value or "").strip() and not keep_field(key)[0]:
            return value
        words = ""
        if key.startswith(S.ASK):
            words = waiting.get(key[len(S.ASK):], "")
        elif key != BLANK and not key.startswith(S.TEXT):
            label, field = keep_field(key)
            base = S.BASE_FIELD.get(field, field)
            if base in must_fill and not value_of(field) and not value_of(base):
                words = fields.REGISTRY[base].label
                if label:
                    marks.append(f"[{words}]")
                    return f"{label} [{words}]"
        if not words:
            return value
        marks.append(f"[{words}]")
        return f"[{words}]"
    return marked


def _render_kept(t: dict, value_of, title: str, logo: Optional[bytes] = None,
                 employer_signature: Optional[bytes] = None, must_fill: Optional[set] = None) -> Optional[tuple]:
    """(PDF, HTML) of the uploaded letter on its own design with its details filled by value_of, the sample's logo
    replaced by `logo` (the organisation's; its name instead when it has none) and its signing spots prepared
    (offer_letter_signing: the company's signature on its block, the candidate's line marked), or None (not drawable).
    With `must_fill` (an offer's letter) what is still missing is highlighted on the page instead of left blank."""
    made = _render_kept_design(t, value_of, title, logo, must_fill)
    if made is None:
        return None
    from app.modules.hr import offer_letter_overlay as O
    from app.modules.hr import offer_letter_signing as S
    try:
        pdf, _info = S.prepare(made[0], signer_name=value_of("employer.signatory_name") or "",
                               employer_signature=employer_signature, candidate_name=value_of("candidate.full_name") or "",
                               employer_date=str(value_of("document.date") or ""))
    except Exception:
        logger.warning("offer letter: the signing spots could not be prepared", exc_info=True)
        return made
    return pdf, O.html_of(O._pdf_page_images(pdf), title)


def _render_kept_design(t: dict, value_of, title: str, logo: Optional[bytes] = None,
                        must_fill: Optional[set] = None) -> Optional[tuple]:
    if not keeps_design(t):
        return None
    data = _original(t)
    if data is None:
        return None
    from app.modules.hr import offer_letter_overlay as O
    texts = list(_texts(t.get("blocks") or [])) + ([b["text"] for b in _visual_lines(t["layout"])] if t.get("layout") else [])
    mappings = completed_mappings(t.get("mappings") or [], texts)
    spot_fields = t.get("spot_fields") or {}
    try:
        typed = json.loads(value_of("offer.letter_values") or "{}")
    except (TypeError, ValueError):
        typed = {}
    spots = letter_spots(t)
    typed = with_pattern(usable_values(typed), spots, value_of("employment.work_pattern"))
    fill = _filler(value_of, typed)
    marks: Optional[list] = None
    if must_fill is not None:
        marks = []
        fill = _marking(fill, value_of, typed, spots, must_fill, marks)
    name = value_of("employer.trading_name") or value_of("employer.legal_name") or ""
    if t.get("kind") == "docx":
        made = None
        try:                                          # the Word file itself, filled and converted (best fidelity)
            made = O.render_word(data, mappings, fill, title=title, logo=logo, org_name=name, spot_fields=spot_fields, marks=marks)
        except Exception:
            logger.warning("offer letter template: the Word file could not be filled and converted", exc_info=True)
        if made is None and t.get("pdf_layout"):      # no converter here (or it failed): its PDF copy made at upload
            pdf = _original(t, "pdf_key")
            if pdf is not None:
                made = O.render("pdf", pdf, t["pdf_layout"], mappings, fill, title=title, logo=logo, org_name=name,
                                spot_fields=spot_fields, marks=marks)
        return made
    layout = t.get("layout") or (_layout_of(t.get("kind"), data) if t.get("kind") in KEEP_DESIGN_KINDS else None)
    if not layout:
        return None
    return O.render(t.get("kind"), data, layout, mappings, fill, title=title, logo=logo, org_name=name, spot_fields=spot_fields,
                    marks=marks)


def signature_for(db, organization_id: Optional[int], offer=None) -> Optional[bytes]:
    """The signature printed for the company: the one uploaded for this offer, else the Company Profile's."""
    from app.modules.hr import onboarding_package
    own = _original(edit_of(offer), "signature_key")
    return own or onboarding_package.signature_bytes(db, organization_id)


def signature_mark(db, organization_id: Optional[int], offer=None) -> str:
    """Which company signature a letter made now carries ("" when none is printed). A letter made with another one, or with
    none, is out of date until it is sent."""
    if not has_signing_place(template_for(db, organization_id, offer)):
        return ""
    data = signature_for(db, organization_id, offer)
    return hashlib.sha256(data).hexdigest()[:16] if data else ""


def render_active(db, organization_id: Optional[int], canonical_id: Optional[str], value_of, title: str = "Offer letter", offer=None):
    """(PDF, HTML) of this offer letter on the organisation's own page (picture / PDF template), or None (not set up, or a
    Word template, which is drawn from its wording). With `offer`, as edited and signed for that offer."""
    if canonical_id not in LETTER_IDS:
        return None
    active = template_for(db, organization_id, offer)
    if not active:
        return None
    from app.modules.hr import offer_letter_company as C
    try:
        signature = signature_for(db, organization_id, offer)
    except Exception:
        signature = None
    return _render_kept(active, value_of, title, logo=C.org_logo(db, organization_id), employer_signature=signature,
                        must_fill=_must_fill(db, organization_id, canonical_id, offer))


# ── the screens ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _can_edit(actor) -> bool:
    return access.role_of(actor) in ("admin", "hr_admin", "super_admin")


def _require_edit(actor) -> None:
    if not _can_edit(actor):
        raise HTTPException(403, "Only an organization admin or HR admin can set up the offer letter.")


def _summary(t: Optional[dict]) -> Optional[dict]:
    if not t:
        return None
    from app.modules.doc_templates import fields
    toks = tokens_in(t.get("blocks") or [])
    return {k: t.get(k) for k in ("id", "name", "filename", "uploaded_at", "uploaded_by_name", "activated_at",
                                  "activated_by_name", "warnings", "kind", "mode")} | {
        "fields": [{"key": k, "label": fields.REGISTRY[k].label if k in fields.REGISTRY else k} for k in toks],
        "applies_to": list(LETTER_IDS)}


COMPANY_PROFILE_HREF = "/zoiko-hr/onboarding/settings#company-profile"
LOGO_HREF = COMPANY_PROFILE_HREF             # the logo is uploaded at the top of the company profile


def company_swap(db, organization_id: int, t: Optional[dict]) -> Optional[dict]:
    """What of the sample's own company every letter shows as the organisation's: its logo and each company detail found
    in it, beside the organisation's value (empty: not in the Company Profile yet, so the letter would print it blank)."""
    if not t:
        return None
    from app.modules.doc_templates import fields
    from app.modules.hr import offer_letter_company as C
    own = C.org_details(db, organization_id)
    details, seen = [], set()
    for m in t.get("mappings") or []:
        field = str(m.get("field") or "")
        if not field.startswith("employer.") or (field, str(m.get("text") or "").lower()) in seen:
            continue
        seen.add((field, str(m.get("text") or "").lower()))
        value = own.get(field) or ""
        if field == "employer.hr_contact_email":
            value = value or "the e-mail of the person who prepares the offer"
        if field == "employer.hr_contact_name":
            value = "the name of the person who prepares the offer"
        details.append({"field": field, "label": fields.REGISTRY[field].label if field in fields.REGISTRY else field,
                        "sample": m.get("text"), "value": value, "missing": not value})
    return {"logos_found": logo_count(t), "has_logo": bool(own.get("logo")), "details": details,
            "profile_href": COMPANY_PROFILE_HREF, "logo_href": LOGO_HREF}


def view(db, actor) -> dict:
    access.require_hr(actor)
    data = _load(db, actor.organization_id)
    draft = data.get("draft")
    active = data.get("active")
    return {
        "can_edit": _can_edit(actor),
        "active": (_summary(active) | {"company": company_swap(db, actor.organization_id, active),
                                       "spots": spots_view(active)}) if active else None,
        "draft": (_summary(draft) | {"word": draft.get("word") or {"docx": "uploaded", "pdf": "pdf"}.get(draft.get("kind"), "none"),
                                     "mappings": current_suggestions(draft.get("mappings") or []),
                                     "company": company_swap(db, actor.organization_id, draft),
                                     "text": [b.get("text") for b in draft.get("blocks") or [] if b.get("type") in ("paragraph", "heading")][:200]})
        if draft else None,
        "field_options": [o for o in _field_options() if not (draft and draft.get("mode") == "keep_design" and o["key"] == REMOVE)],
        "accepts": [".docx", ".pdf", ".png", ".jpg", ".jpeg", ".webp"],
    }


def upload(db, actor, data: bytes, filename: str) -> dict:
    _require_edit(actor)
    if not data:
        raise HTTPException(422, "The file is empty.")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 10 MB.")
    name = (filename or "offer-letter").strip()[:200]
    lower = name.lower()
    if lower.endswith(".docx") or data[:2] == b"PK":
        blocks, warnings, kind = *_blocks_from_docx(data), "docx"
    elif lower.endswith(".pdf") or data[:4] == b"%PDF":
        blocks, warnings, kind = *_blocks_from_pdf(data), "pdf"
    elif _is_image(lower, data):
        blocks, warnings, kind = *_blocks_from_image(data), "image"
    elif lower.endswith(".doc"):
        raise HTTPException(422, "Old Word (.doc) files cannot be read. Open it in Word and save it as .docx.")
    else:
        raise HTTPException(422, "Upload the letter as a Word (.docx) or PDF file, or a picture (PNG or JPG) of it.")
    if not any(_clean(t) for t in _texts(blocks)):
        raise HTTPException(422, "No text was found in the file.")
    from app.modules.doc_templates import storage
    if kind == "docx":
        data = _with_pay_spots(data)
        blocks = _blocks_from_docx(data)[0]
    if kind == "pdf" and (_nameless_pdf(data) or _pay_rows(blocks)):
        # printed from a browser (its fonts have no names, so values could not be written in the letter's own look), or with
        # a table of the parts of the pay, which a Word file can hold as spots typed on each offer
        word = _converted(data)
        if word:
            return _start_word_draft(db, actor, word, name, source=data)
    key = None
    try:
        ext = kind if kind != "image" else (lower.rsplit(".", 1)[-1] if "." in lower else "png")
        key = storage.get_store().put(actor.organization_id, f"offer-letter-sample-{uuid.uuid4().hex[:12]}.{ext}", data, encrypt=True)
    except Exception:
        logger.warning("offer letter sample of org %s was not stored", actor.organization_id, exc_info=True)
    from app.modules.doc_templates import content
    state = _load(db, actor.organization_id)
    # Only the uploaded letter's own design is ever used (2026-12-02): a file whose design cannot be kept is refused here
    # with the reason, instead of becoming its wording on the standard letterhead.
    if not key:
        raise HTTPException(503, "Your letter could not be stored just now. Please upload it again.")
    layout = _layout_of(kind, data) if kind in KEEP_DESIGN_KINDS else None
    pdf_key = pdf_layout = None
    if kind == "docx":
        from app.modules.hr import offer_letter_overlay as O
        as_pdf = None
        try:
            as_pdf = O.docx_to_pdf(data) if O.docx_converter_available() else None
        except Exception:
            logger.warning("offer letter sample of org %s: the Word file could not be converted", actor.organization_id, exc_info=True)
        pdf_layout = _layout_of("pdf", as_pdf) if as_pdf else None
        if not pdf_layout:
            raise HTTPException(422, "This Word file could not be opened. Save it again in Word as a .docx (or as a PDF: "
                                     "File › Save As › PDF) and upload that.")
        pdf_key = storage.get_store().put(actor.organization_id, f"offer-letter-sample-{uuid.uuid4().hex[:12]}.pdf",
                                          as_pdf, encrypt=True)
    elif not (layout and any(p.get("words") for p in layout["pages"])):
        raise HTTPException(422, "The text on this letter could not be read, so its details cannot be filled in on its own "
                                 "design. Upload the letter as a PDF saved from Word or Google Docs (not a scan), or a sharper picture.")
    mode = "keep_design"
    if mode == "keep_design":
        drop = ("layout", "headings", "letterhead", "header and footer", "images in the file", "columns")
        warnings = [w for w in warnings if not any(d in w for d in drop)] + [
            "Only your sample's design and wording are used: the candidate's details, and its company's name, logo, "
            "address and contacts, are replaced in every offer by the candidate's and your organisation's own."]
    org_names = _org_names(db, actor.organization_id)
    docx_logos = None
    if mode == "keep_design":
        # the page's own lines (not the extracted paragraphs, which a PDF often runs together) show where details sit
        source = blocks if kind == "docx" else _visual_lines(layout)
        mappings = [{k: v for k, v in m.items() if k != "paragraphs"}
                    for m in detect(source, org_names, keep_design=True)]
    else:
        mappings = detect(blocks, org_names)
    # only the sample's design is used: its company's name, address, contacts and signer become the organisation's
    lines = _company_lines(kind, data, source if mode == "keep_design" else blocks)
    mappings = _with_company(mappings, lines, org_names)
    if kind == "docx":
        docx_logos = _docx_logo_count(data)
    state["draft"] = {
        "id": uuid.uuid4().hex[:12], "name": re.sub(r"\.[A-Za-z0-9]+$", "", name) or "Offer letter", "filename": name,
        "kind": kind, "original_key": key, "blocks": blocks, "warnings": warnings, "mode": mode, "layout": layout,
        "pdf_key": pdf_key, "pdf_layout": pdf_layout, "mappings": mappings, "docx_logos": docx_logos,
        "uploaded_at": datetime.utcnow().isoformat(timespec="seconds"), "uploaded_by": actor.id,
        "uploaded_by_name": content._name(actor),
    }
    _save(db, actor.organization_id, state)
    return view(db, actor)


# ── the letter as a Word document that can be edited ────────────────────────────────────────────────────────────────
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_WORD_KEYS = ("word", "source_key", "source_kind")       # how the letter became Word, and the file first uploaded
WORD_NOTE = "Your PDF was converted to Word so it can be edited and filled in with its own fonts. Check it in the preview."


_TOTAL = re.compile(r"\b(total|ctc|cost to company|gross|net|take[- ]home|annual (?:base )?salary|monthly (?:base )?salary|base salary|package)\b", re.I)


def _amount_only(text: str) -> bool:
    return bool(re.fullmatch(r"\s*(?:₹|■|Rs\.?|INR|US\$|USD|[$£€]|GBP|EUR|AED|SGD|AUD|CAD)?\s*\d[\d,]*(?:\.\d+)?(?:\s*/-)?\s*(?:(?:per|/)\s*\w+)?\s*", text or "", re.I)) \
        and sum(c.isdigit() for c in text) >= 3


def _part_rows(rows: list) -> list:
    """The rows of a pay table that are a part of the pay with its sample amount: [(row number, label)]. [] when the table is
    not one (no "Basic", "HRA", "Allowance" … in it)."""
    from app.modules.hr import offer_letter_spots as S
    out, known = [], 0
    for n, cells in enumerate(rows):
        label = _clean(cells[0]) if cells else ""
        if len(cells) < 2 or not label or not any(_amount_only(c) for c in cells[1:]):
            continue
        part = S.is_component(label, 1)
        if _TOTAL.search(label) and not part:
            continue
        known += part
        out.append((n, label))
    return out if known else []


def _pay_rows(blocks: list) -> bool:
    return any(_part_rows([[str(c or "") for c in r] for r in [b.get("columns") or [], *(b.get("rows") or [])]])
               for b in blocks if b.get("type") == "table")


def _with_pay_spots(word: bytes) -> bytes:
    """The Word file with the sample amounts of the parts of the pay ("Basic Salary | ₹2,00,000") as spots typed on each
    offer: another person's basic salary or allowance is never printed, nor the whole pay in every row."""
    import docx as _docx
    from app.modules.hr import offer_letter_overlay as O, offer_letter_spots as S
    try:
        doc, changed = _docx.Document(io.BytesIO(word)), False
        for table in O._tables(doc):
            grid = [list(row.cells) for row in table.rows]
            for n, label in _part_rows([[c.text for c in cells] for cells in grid]):
                amounts = [c for c in grid[n][1:] if _amount_only(c.text)]
                for k, cell in enumerate(amounts):
                    p = next((p for p in cell.paragraphs if p.text.strip()), None)
                    if p is None or not p.runs:
                        continue
                    monthly = len(amounts) > 1 and k == 0 and any(re.search(r"month", c.text, re.I) for c in grid[0])
                    p.runs[0].text = S.component_code(f"{label} monthly" if monthly else label)
                    for r in p.runs[1:]:
                        r.text = ""
                    changed = True
        if not changed:
            return word
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()
    except Exception:
        logger.warning("offer letter: its pay table could not be read", exc_info=True)
        return word


def _nameless_pdf(data: bytes) -> bool:
    import fitz
    try:
        with fitz.open("pdf", data) as doc:
            if any(not (f[3] or "").strip() for page in doc for f in page.get_fonts()):
                return True
            # "■4,50,000": its font had no "₹", so every amount shows a black block. The Word version writes the sign
            return any("dingbats" in s["font"].lower() and re.match(r"\s*[\d\[]", b) for page in doc for blk in page.get_text("dict")["blocks"]
                       for ln in blk.get("lines") or [] for s, b in zip(ln["spans"], [x["text"] for x in ln["spans"][1:]] + [""]))
    except Exception:
        return False


def _converted(data: bytes) -> Optional[bytes]:
    from app.modules.hr import pdf_to_docx
    return pdf_to_docx.word_of(data)


def _put(actor, data: bytes, ext: str) -> str:
    from app.modules.doc_templates import storage
    try:
        return storage.get_store().put(actor.organization_id, f"offer-letter-sample-{uuid.uuid4().hex[:12]}.{ext}", data, encrypt=True)
    except Exception:
        logger.warning("offer letter of org %s was not stored", actor.organization_id, exc_info=True)
        raise HTTPException(503, "Your letter could not be stored just now. Please try again.")


def _word_parts(actor, word: bytes) -> dict:
    """What a draft holds about its Word file: the file, its PDF copy, its wording and its logos."""
    from app.modules.hr import offer_letter_overlay as O
    blocks, warnings = _blocks_from_docx(word)
    if not any(_clean(t) for t in _texts(blocks)):
        raise HTTPException(422, "No text was found in the Word file.")
    try:
        as_pdf = O.docx_to_pdf(word)
    except Exception:
        logger.warning("offer letter: the Word file could not be converted", exc_info=True)
        as_pdf = None
    layout = _layout_of("pdf", as_pdf) if as_pdf else None
    if not layout:
        raise HTTPException(422, "This Word file could not be opened. Save it again in Word as a .docx and upload that.")
    return {"kind": "docx", "mode": "keep_design", "layout": None, "original_key": _put(actor, word, "docx"),
            "pdf_key": _put(actor, as_pdf, "pdf"), "pdf_layout": layout, "blocks": blocks, "docx_logos": _docx_logo_count(word),
            "warnings": warnings}


def _found_in(db, actor, word: bytes, blocks: list) -> list:
    org_names = _org_names(db, actor.organization_id)
    found = [{k: v for k, v in m.items() if k != "paragraphs"} for m in detect(blocks, org_names, keep_design=True)]
    return _with_company(found, _company_lines("docx", word, blocks), org_names)


def _start_word_draft(db, actor, word: bytes, name: str, *, source: bytes) -> dict:
    """An uploaded PDF as a draft whose design is its Word version; the PDF itself is kept to go back to."""
    from app.modules.doc_templates import content
    word = _with_pay_spots(word)
    parts = _word_parts(actor, word)
    state = _load(db, actor.organization_id)
    state["draft"] = {**parts, "id": uuid.uuid4().hex[:12], "name": re.sub(r"\.[A-Za-z0-9]+$", "", name) or "Offer letter",
                      "filename": name, "warnings": [WORD_NOTE], "mappings": _found_in(db, actor, word, parts["blocks"]),
                      "word": "converted", "source_key": _put(actor, source, "pdf"), "source_kind": "pdf",
                      "uploaded_at": datetime.utcnow().isoformat(timespec="seconds"), "uploaded_by": actor.id,
                      "uploaded_by_name": content._name(actor)}
    _save(db, actor.organization_id, state)
    return view(db, actor)


def _draft_word(db, actor) -> tuple:
    """(settings row, draft, its Word file): the Word file itself, or the uploaded PDF converted now (nothing is saved)."""
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    draft = state.get("draft")
    if not draft:
        raise HTTPException(409, "Upload your offer letter first.")
    if draft.get("kind") == "image":
        raise HTTPException(409, "A picture cannot be turned into a Word document. Upload the letter as a PDF or Word file to edit it.")
    data = _original(draft)
    if data is None:
        raise HTTPException(409, "The original file is not available. Upload the letter again to edit it.")
    word = data if draft.get("kind") == "docx" else _converted(data)
    if not word:
        raise HTTPException(422, "This PDF could not be converted to Word. Save it as a Word (.docx) file and upload that.")
    return state, draft, word


def _version(draft: dict) -> str:
    return hashlib.sha256(str(draft.get("original_key")).encode()).hexdigest()[:16]


def draft_document(db, actor) -> dict:
    """The letter's wording for the page editor."""
    from app.modules.hr import docx_import
    _state, draft, word = _draft_word(db, actor)
    try:
        blocks = _labelled(docx_import.convert(word)["blocks"], draft, word)[0]
    except Exception:
        logger.exception("offer letter of org %s: its wording could not be read for the editor", actor.organization_id)
        raise HTTPException(422, "The Word file could not be read. Upload the letter again.")
    return {"blocks": blocks, "version": _version(draft)}


_TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


def _each_text(b: dict, fn) -> dict:
    """A block with `fn` applied to each of its texts (a table's cells, a list's items)."""
    b = dict(b)
    if b.get("type") == "list":
        b["items"] = [fn(str(x or "")) for x in b.get("items") or []]
    elif b.get("type") == "table":
        b["columns"] = [fn(str(c or "")) for c in b.get("columns") or []]
        b["rows"] = [[fn(str(c or "")) for c in r or []] for r in b.get("rows") or []]
    elif isinstance(b.get("text"), str):
        b["text"] = fn(b["text"])
    return b


def _labelled(blocks: list, draft: dict, word: bytes, also: Optional[Callable] = None) -> tuple:
    """The letter for the page editor: every text that is filled in for each offer shown as its {{field}}, which the editor
    draws as a blue label ("Dear {{candidate.full_name}},"), as in the onboarding documents. With it, by block id, the letter's
    own words behind those labels in their order: _unlabelled puts them back, so a part nobody edited is left untouched.
    `also(field)`: more spots to show as labels (an offer's letter: the ones already filled in on the offer)."""
    from app.modules.hr import offer_letter_overlay as O, offer_letter_spots as S
    lines = [b.get("text") or "" for b in blocks if b.get("type") in ("paragraph", "heading")]
    mappings = [m for m in completed_mappings(draft.get("mappings") or [], lines) if m.get("field") in FIELD_KEYS]
    parts = []
    for m in sorted(mappings, key=lambda m: len(str(m.get("text") or "")), reverse=True):
        words = str(m.get("text") or "").split()
        if not words or _PLACEHOLDER.fullmatch(" ".join(words)):
            continue
        body = r"(?:\s|,?<br\s*/?>)+".join(re.escape(w) for w in words)
        parts.append((re.compile((r"(?<!\w)" if words[0][0].isalnum() else "") + body + (r"(?!\w)" if words[-1][-1].isalnum() else ""), re.I), m["field"]))
    places: dict = {}                                    # a bracketed spot is told by its place ("[Date]" after "joining on")
    try:
        for s in O.docx_spots(word, draft.get("mappings") or [], draft.get("spot_fields") or {}):
            if s.get("needle") and (s.get("field") in FIELD_KEYS | set(S.BASE_FIELD) or (also is not None and s.get("field") and also(s["field"]))):
                places.setdefault(s["needle"].lower(), []).append(S.BASE_FIELD.get(s["field"], s["field"]))
    except Exception:
        logger.warning("offer letter: its spots could not be read for the editor", exc_info=True)
    same = {k: v[0] for k, v in places.items() if len(set(v)) == 1}
    behind: dict = {}

    def show(block: dict) -> dict:
        own = behind.setdefault(block.get("id"), [])

        def fn(text: str) -> str:
            found = []

            def keep(field, words):
                found.append((field, words))
                return f"\ue010{len(found) - 1}\ue011"
            text = _PLACEHOLDER.sub(lambda m: keep(same[m.group(0).lower()], m.group(0)) if m.group(0).lower() in same else m.group(0), text)
            for pattern, field in parts:
                text = pattern.sub(lambda m, f=field: keep(f, m.group(0)) if m.group(0).count("**") % 2 == 0 else m.group(0), text)

            def token(m):
                own.append(found[int(m.group(1))])
                return "{{" + found[int(m.group(1))][0] + "}}"
            return re.sub("\ue010(\\d+)\ue011", token, text)
        return _each_text(block, fn)
    return [show(b) for b in blocks], behind


def _unlabelled(edited: list, behind: dict) -> list:
    """The edited letter with the letter's own words back in place of the labels it was shown with. A label added in the
    editor stays {{field}}: every letter fills it in."""
    left = {k: list(v) for k, v in behind.items()}

    def take(pool: list, field: str):
        at = next((i for i, (f, _w) in enumerate(pool) if f == field), None)
        return pool.pop(at)[1] if at is not None else None
    first = [_each_text(b, lambda t, b=b: _TOKEN.sub(lambda m: take(left.get(b.get("id")) or [], m.group(1)) or m.group(0), t)) for b in edited]
    rest = [x for v in left.values() for x in v]         # a part that was split or moved brings its labels along
    return [_each_text(b, lambda t: _TOKEN.sub(lambda m: take(rest, m.group(1)) or m.group(0), t)) for b in first]


def draft_docx(db, actor) -> tuple:
    _state, draft, word = _draft_word(db, actor)
    return word, f"{re.sub(r'[.][A-Za-z0-9]{1,5}$', '', draft.get('filename') or '') or 'Offer letter'}.docx"


def _use_word(db, actor, state: dict, draft: dict, word: bytes, how: str) -> dict:
    """The draft's design is now `word`. Details already chosen stay while their text is in the letter; only text that is new
    in the letter is looked through for more details, so one that was set to "keep as written" does not come back."""

    def wording(blocks, data, kind) -> str:
        return " ".join(" ".join([*_texts(blocks), *_company_lines(kind, data or b"", blocks)]).split()).lower()
    before = wording(draft.get("blocks") or [], _original(draft), draft.get("kind"))
    parts = _word_parts(actor, word)
    after = wording(parts["blocks"], word, "docx")
    norm = lambda m: " ".join(str(m.get("text") or "").split()).lower()   # noqa: E731
    spans_lines = lambda m: ", " in str(m.get("text") or "")              # noqa: E731  (an address over several lines)
    kept = [m for m in draft.get("mappings") or [] if norm(m) in after or spans_lines(m)]
    have = {norm(m) for m in kept}
    new = [m for m in _found_in(db, actor, word, parts["blocks"]) if norm(m) not in have and norm(m) not in before]
    source = {"source_key": draft.get("source_key") or draft.get("original_key"),
              "source_kind": draft.get("source_kind") or draft.get("kind")}
    warnings = [w for w in draft.get("warnings") or [] if w != WORD_NOTE]
    draft.update({**parts, **source, "word": how, "warnings": warnings, "mappings": (kept + new)[:MAX_MAPPINGS]})
    state["draft"] = draft
    _save(db, actor.organization_id, state)
    return view(db, actor)


def save_document(db, actor, blocks, version: Optional[str]) -> dict:
    """The letter as edited on the page, written into its Word file: only what was edited changes, the design stays."""
    from app.modules.hr import docs_setup, docx_edit, docx_import
    state, draft, word = _draft_word(db, actor)
    if version != _version(draft):
        raise HTTPException(409, "This letter was changed somewhere else. Close the editor and open it again.")
    edited = docs_setup.clean_edited_blocks(blocks)
    try:
        before = docx_import.convert(word)["blocks"]
        out = docx_edit.apply(word, before, _unlabelled(edited, _labelled(before, draft, word)[1]))
    except Exception:
        logger.exception("offer letter of org %s: the edits could not be written into the Word file", actor.organization_id)
        out = None
    if not out:
        raise HTTPException(422, "One of these changes cannot be made here without losing the letter's design. Download the "
                                 "Word file, change it in Word and upload it again.")
    return _use_word(db, actor, state, draft, out, "edited")


def replace_document(db, actor, data: bytes, filename: str) -> dict:
    """The letter edited in Word on a computer and uploaded again."""
    from app.modules.hr import docs_intake
    state, draft, _word = _draft_word(db, actor)
    docs_intake.check(data, filename or "letter.docx", max_bytes=MAX_BYTES, allowed=("docx",))
    return _use_word(db, actor, state, draft, data, "replaced")


def restore_upload(db, actor) -> dict:
    """Back to the letter as it was first uploaded: every edit of its wording is dropped."""
    _require_edit(actor)
    draft = _load(db, actor.organization_id).get("draft") or {}
    data = _original(draft, "source_key")
    if data is None:
        raise HTTPException(409, "The file you first uploaded is not available. Upload the letter again.")
    return upload(db, actor, data, draft.get("filename") or f"offer-letter.{draft.get('source_kind') or 'docx'}")


def _company_lines(kind: str, data: bytes, source: list) -> list[str]:
    """The sample's lines top to bottom, for finding its company's details (a Word file's header first, footer last)."""
    body = []
    for b in source:                                     # in the letter's own order: a pay table is not its footer
        if b.get("type") in ("paragraph", "heading"):
            body.append(b.get("text") or "")
        elif b.get("type") == "table":
            body += [" ".join(str(c or "") for c in r) for r in [b.get("columns") or [], *(b.get("rows") or [])]]
    if kind != "docx":
        return body
    head, foot = [], []
    try:
        import docx as _docx
        doc = _docx.Document(io.BytesIO(data))
        seen = set()
        for section in doc.sections:
            for part, into in ((section.first_page_header, head), (section.header, head),
                               (section.first_page_footer, foot), (section.footer, foot)):
                try:
                    if part is None or part.is_linked_to_previous or id(part._element) in seen:
                        continue
                    seen.add(id(part._element))
                    into += [p.text for p in part.paragraphs if (p.text or "").strip()]
                    for t in part.tables:
                        for r in t.rows:
                            into += [c.text for c in r.cells if (c.text or "").strip()]
                except Exception:
                    continue
    except Exception:
        logger.warning("offer letter sample: its header and footer could not be read", exc_info=True)
    return head + body + foot


def _with_company(mappings: list, lines: list[str], org_names: list[str]) -> list:
    """The detected details plus the sample company's own (name, address, contacts, signer), each replaced by the
    organisation's. A text found as the person's detail stays the person's."""
    from app.modules.hr import offer_letter_company as C
    taken = {str(m.get("text") or "").lower() for m in mappings if str(m.get("field") or "").startswith("candidate.")}
    have = {str(m.get("text") or "").lower() for m in mappings}
    out = list(mappings)
    for m in C.detect(lines, taken=taken, org_names=org_names):
        if m["text"].lower() in have:
            continue
        have.add(m["text"].lower())
        out.append({"id": uuid.uuid4().hex[:10], **m})
    return out[:MAX_MAPPINGS]


def _docx_logo_count(data: bytes) -> int:
    from app.modules.hr import offer_letter_company as C
    try:
        import docx as _docx
        return len(C.docx_logos(_docx.Document(io.BytesIO(data))))
    except Exception:
        logger.warning("offer letter sample: its pictures could not be read", exc_info=True)
        return 0


def save_mappings(db, actor, mappings) -> dict:
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    if not state.get("draft"):
        raise HTTPException(409, "Upload your sample letter first.")
    state["draft"]["mappings"] = _clean_mappings(mappings)
    _save(db, actor.organization_id, state)
    return view(db, actor)


def _brand(db, actor):
    try:
        from app.modules.doc_templates import letterhead_design
        from app.modules.hr import onboarding_package
        return onboarding_package.letterhead_brand(db, actor.organization_id) or letterhead_design.Brand()
    except Exception:
        logger.warning("offer letter preview: letterhead of org %s could not be built", actor.organization_id, exc_info=True)
        return None


def preview_html(db, actor, which: str = "draft") -> str:
    """The letter on the organisation's letterhead, with each fill-in spot shown as its field name in brackets."""
    access.require_hr(actor)
    from app.modules.doc_templates import fields, renderer
    state = _load(db, actor.organization_id)
    t = state.get(which)
    if not t:
        raise HTTPException(404, "There is no letter to preview.")
    blocks = apply_mapping(t["blocks"], t.get("mappings") or []) if which == "draft" else t["blocks"]

    org_name = next(iter(_org_names(db, actor.organization_id)), "")
    from app.modules.hr import offer_letter_company as C
    own = C.org_details(db, actor.organization_id)

    from app.modules.hr import offer_letter_spots as S
    typed = {s["field"][len(S.ASK):]: f"‹{s['label']}›" for s in letter_spots(t) if (s.get("field") or "").startswith(S.ASK)}

    def value_of(key):                                    # a spot typed on each offer is shown as the template has it
        if key == "offer.letter_values":
            return json.dumps(typed)
        if key.startswith("employer.") and own.get(key):
            return own[key]                               # the organisation's own details, as every letter prints them
        return example_value(key, org_name)

    if which == "draft":
        blocks = apply_mapping(t["blocks"], completed_mappings(t.get("mappings") or [], _texts(t["blocks"])))
    else:
        blocks = apply_mapping(blocks, completed_mappings([], _texts(blocks)))
    try:
        from app.modules.hr import onboarding_package
        signature = onboarding_package.signature_bytes(db, actor.organization_id)
    except Exception:
        signature = None
    kept = _render_kept(t, value_of, t.get("name") or "Offer letter", logo=own.get("logo"), employer_signature=signature)
    if kept is not None:
        return kept[1]
    if keeps_design(t):
        raise HTTPException(409, "Your letter's design could not be drawn here. Upload it again (a PDF keeps the design best).")

    inp = renderer.RenderInput(blocks=blocks, value_of=value_of, raw_values={}, clause_text=lambda k: "", required_clause_keys=[],
                               title=t.get("name") or "Offer letter", visual_profile="offer_letter", brand=_brand(db, actor),
                               letterhead={"legal_name": ""})
    return renderer.render_html(inp)


def activate(db, actor) -> dict:
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    draft = state.get("draft")
    if not draft:
        raise HTTPException(409, "Upload your sample letter first.")
    blocks = apply_mapping(draft["blocks"], completed_mappings(draft.get("mappings") or [], _texts(draft["blocks"])))
    toks = tokens_in(blocks)
    if not any(k in toks for k in ("candidate.full_name", "candidate.first_name")):
        raise HTTPException(422, "Choose where the candidate's name goes (map the name in your sample to "
                                 "“Candidate full name”) so every letter is addressed to the right person.")
    from app.modules.doc_templates import content
    checksum = _checksum(blocks, draft.get("mappings") or [], draft.get("spot_fields") or {}, _edited_file(draft))
    state["active"] = {**{k: draft.get(k) for k in ("id", "name", "filename", "kind", "original_key", "warnings",
                                                    "uploaded_at", "uploaded_by", "uploaded_by_name", "mode", "layout",
                                                    "pdf_key", "pdf_layout", "docx_logos", "spot_fields", *_WORD_KEYS)},
                       "blocks": blocks, "mappings": draft.get("mappings") or [], "checksum": checksum,
                       "activated_at": datetime.utcnow().isoformat(timespec="seconds"), "activated_by": actor.id,
                       "activated_by_name": content._name(actor)}
    history = state.get("history") or []
    history.append({"id": draft.get("id"), "name": draft.get("name"), "activated_at": state["active"]["activated_at"],
                    "activated_by": actor.id, "checksum": checksum})
    state["history"] = history[-20:]
    state.pop("draft", None)
    _save(db, actor.organization_id, state)
    _audit(db, actor, "recruitment.offer_letter_template.activated", {"name": draft.get("name"), "checksum": checksum})
    return view(db, actor)


def _edited_file(t: dict) -> Optional[str]:
    """The edited Word file's key: a change of its look alone (bold, alignment) also makes unsent letters again."""
    return t.get("original_key") if t.get("word") in ("edited", "replaced") else None


def _checksum(blocks: list, mappings: list, spot_fields: dict, edited_file: Optional[str] = None) -> str:
    """What a letter is made from: its wording and every choice (leaving a spot out changes the letter, its table row goes,
    though not its wording; so does the fixed text chosen for a spot)."""
    choices = [[m.get("text"), m.get("field")] for m in mappings or []]
    if spot_fields:
        choices.append(sorted(spot_fields.items()))
    if edited_file:
        choices.append(["file", edited_file])
    return hashlib.sha256(json.dumps([blocks, choices], sort_keys=True).encode()).hexdigest()


MAX_SPOT_TEXT = 300


def clean_spot_text(value) -> str:
    return " ".join(str(value or "").split())[:MAX_SPOT_TEXT]


def set_spot_fields(db, actor, changes: dict) -> dict:
    """Recruitment Settings: what fills some spots of the letter in use, in every letter ({spot key: "text:<words>" | ""};
    "" = typed on each offer again). The draft being edited, if any, gets the same choice. Unsent letters are then made again
    (the letter's checksum changes)."""
    from app.modules.hr import offer_letter_spots as S
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    active = state.get("active")
    if not active:
        raise HTTPException(409, "No letter of your own is in use.")
    known = {sp.get("key") for sp in letter_spots(active) if sp.get("key")}
    for t in [active] + ([state["draft"]] if state.get("draft") else []):
        fields_now = dict(t.get("spot_fields") or {})
        for key, choice in changes.items():
            if key not in known:
                raise HTTPException(422, "That spot is not in your offer letter any more. Reload the page.")
            choice = str(choice or "")
            if choice.startswith(S.TEXT):
                text = clean_spot_text(choice[len(S.TEXT):])
                if not text:
                    raise HTTPException(422, "Type the words for this spot, or let each offer fill it in.")
                fields_now[key] = S.TEXT + text
            elif choice in FIELD_KEYS or choice == BLANK:
                fields_now[key] = choice
            elif choice in ("", S.ASK):
                fields_now.pop(key, None)
            else:
                raise HTTPException(422, f"“{choice}” cannot fill a spot of an offer letter.")
        t["spot_fields"] = fields_now
    active["checksum"] = _checksum(active.get("blocks") or [], active.get("mappings") or [], active.get("spot_fields") or {},
                                   _edited_file(active))
    _save(db, actor.organization_id, state)
    _audit(db, actor, "recruitment.offer_letter_template.spots", {"keys": sorted(changes)})
    return view(db, actor)


def spots_view(t: Optional[dict]) -> list[dict]:
    """The letter's spots that no detail of the offer fills, for Recruitment Settings: each is typed on every offer or has
    fixed words. [{key, own, snippet, choices, fixed}]"""
    from app.modules.hr import offer_letter_spots as S
    out, seen = [], set()
    for sp in letter_spots(t):
        field, key = sp.get("field") or "", sp.get("key")
        if not key or key in seen or sp.get("component") or S.EXEMPT.search(f"{sp['own']} {sp['label']}"):
            continue
        if not (field.startswith(S.ASK) or field.startswith(S.TEXT)):
            continue
        seen.add(key)
        out.append({"key": key, "own": sp["own"], "snippet": sp.get("snippet") or f"[{sp['own']}]", "choices": sp.get("choices") or [],
                    "fixed": field[len(S.TEXT):] if field.startswith(S.TEXT) else ""})
    return out


def deactivate(db, actor) -> dict:
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    if state.pop("active", None) is not None:
        _save(db, actor.organization_id, state)
        _audit(db, actor, "recruitment.offer_letter_template.deactivated", {})
    return view(db, actor)


def discard_draft(db, actor) -> dict:
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    if state.pop("draft", None) is not None:
        _save(db, actor.organization_id, state)
    return view(db, actor)


def edit_active(db, actor) -> dict:
    """Change which details are filled in, on the letter in use: it comes back as a draft (the letter in use stays in use
    until the edited one is used)."""
    _require_edit(actor)
    state = _load(db, actor.organization_id)
    active = state.get("active")
    if not active:
        raise HTTPException(409, "No letter of your own is in use.")
    if not active.get("original_key"):
        raise HTTPException(409, "The original file is not available. Upload it again to change it.")
    from app.modules.doc_templates import storage
    data = storage.get_store().get(active["original_key"])
    reader = {"docx": _blocks_from_docx, "image": _blocks_from_image}.get(active.get("kind"), _blocks_from_pdf)
    blocks = reader(data)[0]
    state["draft"] = {**{k: active.get(k) for k in ("name", "filename", "kind", "original_key", "warnings", "uploaded_at",
                                                    "uploaded_by", "uploaded_by_name", "mode", "layout", "pdf_key",
                                                    "pdf_layout", "docx_logos", "spot_fields", *_WORD_KEYS)},
                      "id": uuid.uuid4().hex[:12], "blocks": blocks, "mappings": current_suggestions(active.get("mappings") or [])}
    _save(db, actor.organization_id, state)
    return view(db, actor)


def _audit(db, actor, action: str, detail: dict) -> None:
    logger.info("org %s: %s by %s %s", actor.organization_id, action, actor.id, detail)


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
class MappingBody(BaseModel):
    mappings: list[dict] = Field(default_factory=list)


class SpotBody(BaseModel):
    spots: dict[str, str] = Field(default_factory=dict)


@router.put("/spots", summary="Fixed words (or each offer) for the spots of the letter in use that no detail fills")
def put_spots(body: SpotBody, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return set_spot_fields(db, user, body.spots)


@router.get("", summary="The organisation's own offer letter: in use, draft, the fields it can be filled with")
def get_template(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return view(db, user)


# the offer form's own details that a letter can print (BUG-17): the form asks for each one the organisation's letter uses
OFFER_FORM_FIELDS = ("offer.hours_per_week", "offer.probation_months", "offer.notice_period_days",
                     "employment.employment_type_label", "offer.benefits_summary", "offer.work_arrangement_label",
                     "offer.contract_end_date", "offer.internship_end_date", "employment.work_pattern")


@router.get("/offer-fields", summary="Which of the offer form's details the organisation's own offer letter prints")
def offer_form_fields(db: Session = Depends(get_db), user=Depends(get_current_user)):
    printed = set()
    in_use = False
    try:                                              # the letter's "[Working Days and Timings]" prints the Working pattern
        from app.modules.hr import offer_letter_spots as S
        if any((s.get("field") or "").startswith(S.ASK) and S.asks_timings(s.get("own"))
               for s in letter_spots(active_template(db, user.organization_id))):
            printed.add("employment.work_pattern")
    except Exception:
        logger.warning("offer letter: its spots could not be read", exc_info=True)
    for cid in LETTER_IDS:
        try:
            got = printed_fields(db, user.organization_id, cid)
        except Exception:
            logger.warning("offer letter fields could not be read for %s", cid, exc_info=True)
            got = None
        if got is not None:
            in_use = True
            printed |= set(got)
    return {"letter_in_use": in_use, "printed": [k for k in OFFER_FORM_FIELDS if k in printed]}


@router.post("/upload", summary="Upload a sample offer letter (.docx or PDF); its details are found and suggested as fields")
def upload_template(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(get_current_user)):
    data = file.file.read(MAX_BYTES + 1)
    return upload(db, user, data, file.filename or "offer-letter")


@router.put("/draft/mappings", summary="Confirm which text in the sample is filled with which field")
def put_mappings(body: MappingBody, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return save_mappings(db, user, body.mappings)


class DocumentBody(BaseModel):
    blocks: list[dict] = Field(..., max_length=2000)
    version: Optional[str] = Field(None, max_length=40)


@router.get("/draft/document", summary="The draft letter's wording for the page editor (a PDF is converted to Word)")
def get_document(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return draft_document(db, user)


@router.put("/draft/document", summary="Save the letter edited on the page into its Word file")
def put_document(body: DocumentBody, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return save_document(db, user, body.blocks, body.version)


@router.get("/draft/document.docx", summary="The draft letter as a Word file")
def get_docx(db: Session = Depends(get_db), user=Depends(get_current_user)):
    data, name = draft_docx(db, user)
    return Response(content=data, media_type=WORD_TYPE,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


@router.post("/draft/document", summary="Upload the letter again after editing it in Word")
def post_document(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(get_current_user)):
    return replace_document(db, user, file.file.read(MAX_BYTES + 1), file.filename or "letter.docx")


@router.post("/draft/restore", summary="Go back to the letter as it was first uploaded")
def post_restore(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return restore_upload(db, user)


@router.get("/preview", summary="Preview the draft (or the letter in use) on the letterhead, fill-in spots shown")
def get_preview(which: str = "draft", db: Session = Depends(get_db), user=Depends(get_current_user)):
    if which not in ("draft", "active"):
        raise HTTPException(422, "which must be draft or active.")
    return {"html": preview_html(db, user, which)}


@router.post("/activate", summary="Use the draft for every offer letter from now on")
def post_activate(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return activate(db, user)


@router.post("/edit", summary="Change the fill-in fields of the letter in use (it comes back as a draft)")
def post_edit(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return edit_active(db, user)


@router.delete("/active", summary="Stop using the organisation's own letter (the standard letter is used again)")
def delete_active(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return deactivate(db, user)


@router.delete("/draft", summary="Discard the draft")
def delete_draft(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return discard_draft(db, user)
