"""An organisation's own onboarding forms, filled in from the candidate.

An uploaded form usually has no blanks to map: its boxes only carry a label ("Employee full legal name", "Job title /
designation"), with room for the answer under it or beside it. When such a document is prepared for a new hire, every label
that names something Zoiko HR knows about them gets their detail; a box nobody has filled in yet stays empty, for HR to type
in (Onboarding › Documents › Edit) or for the new hire to complete.

Never filled: other people's boxes (emergency contact, nominee, referee, HR and witness parts, unless we hold that answer),
column headings of a list the person fills in, signatures and dates, bank details and identity numbers.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Callable, Optional

logger = logging.getLogger("zoiko.onboarding.autofill")

_BR = re.compile(r"(?i)<br\s*/?>|\n")
_BLANK = re.compile(r"^[\s_.…\-–—\u00a0]*$")
_WHO = re.compile(r"^(?:the )?(?:employee|candidate|new hire|new joiner|new starter|joinee|staff member|worker|intern|your|my)(?:['’]s)? ")
_NEVER = re.compile(r"\b(signature|signed?|initials|stamp|seal|bank|account|ifsc|iban|swift|branch|routing|passport|aadhaa?r|"
                    r"pan|ssn|national insurance|uan|esic?|pf|tax|licen[cs]e|visa|blood|password)\b")
_OTHER = re.compile(r"\b(nominee|referee|reference|witness|dependants?|dependents?|family|father|mother|spouse|guardian|bank|"
                    r"educat\w*|qualification|previous|former|last employer|hr use|office use|official use|for hr|hr representative|"
                    r"hr manager|hr department|verified|verification|approv\w*|reviewer|employer|company)\b")
_EMERGENCY = re.compile(r"\b(emergency|next of kin)\b")

# what a label says (without "Employee", brackets and punctuation) → what we know
_LABELS = {
    "full_name": "name|full name|full legal name|legal name|complete name|name in full|full name as per records",
    "first_name": "first name|given name|legal first name", "last_name": "last name|surname|family name|legal last name",
    "preferred_name": "preferred name|known as|preferred first name",
    "employee_id": "id|id number|number|no|code|employee id|employee number|employee no|employee code|staff id|staff number",
    "position": "job title|designation|position|role|title|position title|post|job role|position held",
    "department": "department|team|department name|function|business unit|division",
    "manager": "manager|reporting manager|line manager|supervisor|reports to|reporting to|manager name|reporting manager name|supervisor name",
    "location": "work location|location|place of work|office location|work site|base location|job location|workplace",
    "type": "employment type|type of employment|engagement type|employee type|nature of employment|employment status|contract type",
    "start_date": "date of joining|joining date|start date|doj|date of commencement|commencement date|employment start date|"
                  "date of hire|hire date|first day|first day of work|date joined",
    "work_email": "work email|official email|company email|office email|business email|corporate email|official email id",
    "email": "email|personal email|email id|personal email id|private email",
    "phone": "phone|mobile|mobile number|phone number|contact number|telephone|telephone number|personal phone|personal mobile|"
             "cell phone|mobile phone|contact no|mobile no|phone no|personal phone number|personal mobile number|primary phone",
    "address": "address|current address|residential address|home address|postal address|present address|communication address|"
               "mailing address|address for correspondence|correspondence address|full address|current residential address",
    "permanent_address": "permanent address", "city": "city|town|city / town", "state": "state|province|region|county",
    "postal_code": "postal code|pin code|pincode|zip code|zip|postcode|pin", "country": "country|country of residence",
    "date_of_birth": "date of birth|dob|birth date", "nationality": "nationality|citizenship", "gender": "gender|sex",
    "hours": "working hours|hours of work|weekly hours|work hours|hours per week",
    "schedule": "work schedule|working pattern|shift|shift timings|shift timing", "mode": "work mode|work arrangement|mode of work",
    "probation": "probation|probation period|probationary period", "notice": "notice period",
    "pay": "salary|base salary|basic salary|base pay|remuneration|compensation|stipend|monthly stipend",
    "experience": "total experience|years of experience|work experience|total work experience|experience",
    "relationship": "relationship|relation|relationship to employee|relationship to you|relationship with employee",
    "emergency": "emergency contact|emergency contact details|emergency contact name and number|emergency contact name and phone",
    "emergency_name": "emergency contact name|emergency contact person|name of emergency contact|contact name|contact person",
    "emergency_phone": "emergency contact number|emergency contact phone|emergency phone|emergency number|emergency contact no|"
                       "emergency contact phone number|emergency contact mobile",
    "emergency_relationship": "emergency contact relationship|emergency contact relation",
    "company": "company name|employer name|name of company|name of employer",
}
_KEY = {label: key for key, labels in _LABELS.items() for label in labels.split("|")}
# answers that are about one person: only the new hire's own when the form does not say it is about someone else
_PERSONAL = {"full_name", "first_name", "last_name", "preferred_name", "email", "phone", "address", "permanent_address", "city", "state",
             "postal_code", "country", "date_of_birth", "nationality", "gender", "employee_id", "position"}
_OF_CONTACT = {"full_name": "emergency_name", "emergency_name": "emergency_name", "phone": "emergency_phone",
               "relationship": "emergency_relationship"}
# the details that are fields of the documents: written as {{field}}, so a later correction shows in the draft
_FIELDS = {"full_name": "worker.full_name", "employee_id": "worker.employee_id", "position": "employment.position_title",
           "department": "employment.department", "manager": "employment.reports_to", "location": "employment.work_location",
           "type": "employment.employment_type", "start_date": "employment.start_date", "phone": "worker.phone",
           "address": "worker.address_inline", "hours": "employment.working_hours", "schedule": "employment.work_pattern",
           "mode": "employment.work_arrangement", "probation": "employment.probation_period", "notice": "employment.notice_text",
           "pay": "employment.base_pay", "company": "company.legal_name"}


def plain(label: str) -> str:
    """"Employee ID (HR to assign):" → "employee id"."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]|\*", " ", str(label or "")).replace("’", "'").lower().replace("e-mail", "email")
    t = re.sub(r"[:;,.]+\s*$", "", " ".join(t.split()))
    return " ".join(t.split()).replace(" address id", " id")


def key_of(label: str, context: str = "", strict: bool = False) -> Optional[str]:
    """What a label asks for, or None. `context`: the heading (and earlier labels) it stands under. `strict`: a part people sign,
    where "Name" alone may be anybody's."""
    text = plain(label)
    if not text or len(text) > 70 or _NEVER.search(text):
        return None
    mine = _WHO.sub("", text)
    own = mine != text
    found = None
    for t in (text, mine, *(p.strip() for p in re.split(r"\s*/\s*|\s+or\s+|\s*&\s*", mine))):
        found = _KEY.get(t) or _KEY.get(re.sub(r"\s+address$", "", t) if "email" in t else t)
        if found:
            break
    if found is None:
        return None
    if found.startswith("emergency"):
        return None if found == "emergency_name" and "emergency" not in text and not _EMERGENCY.search(context) else found
    if found == "relationship":
        return "emergency_relationship" if _EMERGENCY.search(context) else None
    if own or found not in _PERSONAL:
        return found if not (strict and not own and found in _PERSONAL) else None
    if _EMERGENCY.search(context):
        return _OF_CONTACT.get(found)
    return None if strict or _OTHER.search(context) else found


def _clean(value) -> str:
    """A value printed as text: nothing in it is read as markup or as a field."""
    text = str(value or "").replace("{{", "{ {").replace("}}", "} }").replace("**", "")
    return " ".join(re.sub(r"<[^>]*>", " ", text).split())


def values_for(db, hire, fields: dict) -> Callable[[str], str]:
    """`answer(key)`: how this new hire's detail is written in the form ("" when it is not known yet)."""
    from app.modules.employee.models import Employee
    from app.modules.hr import doc_formatting as F
    from app.modules.hr import onboarding_documents as OD
    from app.modules.hr import onboarding_package as P
    details = hire.profile_details or {}
    emp = db.get(Employee, hire.employee_id) if hire.employee_id else None
    try:
        sub = OD.starter_submission(db, hire)
        form = dict(sub.data or {}) if sub is not None else {}
    except Exception:
        logger.warning("the starter form of new hire %s could not be read", hire.id, exc_info=True)
        form = {}
    fmt = (P._config_for(db, hire.organization_id) or {}).get("date_format") or "DMY"
    contact = next((c for c in (getattr(emp, "emergency_contacts", None) or []) if isinstance(c, dict)), {})
    names = str(hire.candidate_name or "").split()

    def country(v):
        from app.core.regions import country_name
        return (country_name(v) or v) if v and len(str(v)) == 2 else v

    def day(v):
        d = v if isinstance(v, date) else F.to_date(str(v)[:10]) if v else None
        return F.format_date(d, fmt) if d else ""

    def years():
        cand = P._offer_for(db, hire)[0]
        n = getattr(cand, "experience", None)
        months = getattr(cand, "experience_months", None) or 0
        if n is None and not months:
            return ""
        return " ".join(x for x in (f"{n} year{'' if n == 1 else 's'}" if n else "",
                                    f"{months} month{'' if months == 1 else 's'}" if months else "") if x) or "None"
    e_name = form.get("emergency_contact_name") or details.get("emergency_contact_name") or contact.get("name")
    e_phone = form.get("emergency_contact_phone") or details.get("emergency_contact_phone") or contact.get("primaryPhone")
    e_rel = form.get("emergency_contact_relation") or details.get("emergency_contact_relation") or contact.get("relationship")
    known = {
        "first_name": form.get("legal_first_name") or getattr(emp, "first_name", None) or (names[0] if names else ""),
        "last_name": form.get("legal_last_name") or getattr(emp, "last_name", None) or (" ".join(names[1:])),
        "preferred_name": form.get("preferred_name"),
        "work_email": getattr(emp, "work_email", None),
        "email": form.get("personal_email") or getattr(emp, "personal_email", None) or hire.email,
        "permanent_address": getattr(emp, "permanent_address", None),
        "city": form.get("city") or details.get("city") or getattr(emp, "city", None),
        "state": form.get("region") or details.get("state") or getattr(emp, "state", None),
        "postal_code": form.get("postal_code") or details.get("postal_code") or getattr(emp, "pincode", None),
        "country": country(form.get("country") or details.get("country") or getattr(emp, "country", None)),
        "date_of_birth": day(form.get("date_of_birth") or getattr(emp, "date_of_birth", None)),
        "nationality": country(form.get("nationality")),
        "gender": str(getattr(getattr(emp, "gender", None), "value", None) or "").replace("_", " ").capitalize(),
        "emergency_name": e_name, "emergency_phone": e_phone, "emergency_relationship": e_rel,
        "emergency": ", ".join(str(x) for x in (e_name, e_rel, e_phone) if x),
    }

    def answer(key: str) -> str:
        field = _FIELDS.get(key)
        if field:
            return "{{%s}}" % field if str(fields.get(field) or "").strip(" _") else ""
        return _clean(years() if key == "experience" else known.get(key))
    return answer


def _label_cell(cell) -> Optional[tuple]:
    """(label, is there "Label: ____" on one line) of a cell that holds a label and nothing else."""
    if not isinstance(cell, str) or not cell.strip():
        return None
    lines = _BR.split(cell)
    if not all(_BLANK.match(x) for x in lines[1:]):
        return None
    m = re.match(r"^(.{2,70}?)\s*:\s*[_.…\s]*$", lines[0])
    label = m.group(1) if m else lines[0].strip()
    return (label, bool(m)) if not _BLANK.match(label) else None


def _open_end(text: str) -> str:
    """"Name: ____" without its line."""
    return re.sub(r"[_.…\s]+$", "", text)


def fill(blocks: list, answer: Callable[[str], str], only: Optional[set] = None) -> tuple[list, list]:
    """(blocks with the new hire's details in their boxes, labels of the boxes still empty). `blocks` are template blocks and
    are not changed. `only`: fill just these labels (the ones that were empty when HR last saved the document)."""
    empty: list = []

    def value(label, key) -> str:
        if only is not None and plain(label) not in only:
            return ""
        v = answer(key)
        if not v and label.strip(" :*") not in empty:
            empty.append(label.strip(" :*"))
        return v

    def grid_filled(grid: list, context: str) -> list:
        grid = [list(r) for r in grid]
        text = " ".join(str(c) for r in grid for c in r).lower()
        strict = bool(re.search(r"\bsignature\b|\bsigned\b", text))
        blank = lambda r, c: 0 <= r < len(grid) and c < len(grid[r]) and isinstance(grid[r][c], str) and _BLANK.match(grid[r][c])  # noqa: E731
        cells, about, form_rows = {}, context, set()
        for r, row in enumerate(grid):
            for c, cell in enumerate(row):
                lab = _label_cell(cell)
                if lab is None:
                    continue
                if _EMERGENCY.search(lab[0].lower()) or _OTHER.search(plain(lab[0])) and not _WHO.match(plain(lab[0])):
                    about = f"{context} {lab[0].lower()}"             # the boxes after it are about that person
                key = key_of(lab[0], about, strict)
                if key or _NEVER.search(plain(lab[0])) or _WHO.sub("", plain(lab[0])) in _KEY:
                    form_rows.add(r)
                if key:
                    cells[(r, c)] = (lab[0], lab[1], key)
        # boxes with their label inside, not the headings of a list: labels of a form on more than one line, or on the only line
        inside = len(form_rows) >= 2 or (len(grid) == 1 and len(cells) >= 1)
        for (r, c), (label, colon, key) in cells.items():
            if blank(r, c + 1):
                v = value(label, key)
                if v:
                    grid[r][c + 1] = v
            elif colon or (inside and not blank(r + 1, c)):
                v = value(label, key)
                if v:
                    first = _BR.split(grid[r][c])[0]
                    grid[r][c] = f"{_open_end(first)} {v}" if colon else f"{first.strip()}<br/>{v}"
        return grid

    def walk(items: list, context: str) -> list:
        out = []
        for b in items:
            if not isinstance(b, dict):
                out.append(b)
                continue
            t = b.get("type")
            if t == "heading" or (t == "paragraph" and re.fullmatch(r"\*\*[^*]{2,80}\*\*:?", str(b.get("text") or "").strip())):
                context = plain(b.get("text"))
            if t == "table" and not b.get("rows_from") and b.get("columns"):
                g = grid_filled([b["columns"], *(b.get("rows") or [])], context)
                b = {**b, "columns": g[0], "rows": g[1:]}
            elif t == "kv":
                b = {**b, "rows": grid_filled(b.get("rows") or [], context)}
            elif t == "paragraph":
                lab = _label_cell(b.get("text") or "")
                key = key_of(lab[0], context, strict=True) if lab and lab[1] else None
                v = value(lab[0], key) if key else ""
                if v:
                    b = {**b, "text": f"{_open_end(_BR.split(b['text'])[0])} {v}"}
            elif t == "section":
                b = {**b, "items": walk(b.get("items") or [], plain(b.get("title")) or context)}
            out.append(b)
        return out
    return walk(list(blocks or []), ""), empty
