"""
adapters/zoiko_hr/employee_action.py — "Change Jane Doe's job title to Senior Engineer" (AI-004; brief s.3, "update employee records").

The agent proposes ONE change to ONE employee record, in the asker's organization, through the same service the Employee
screen saves with (employee.service.update_employee: the department must belong to the organization, the change is recorded
with what moved). What the agent adds is the conversation and the safety around it:

    draft      the employee, the field and the new value, read from the message; nothing is guessed (an unknown or ambiguous
               name, department or manager asks again)
    validate   it must differ from today's value; a manager can't report to themselves or to their own report
    plan       "If you approve, I will change job title from A to B"
    confirm    the asker approves that exact plan
    approve    a department or reporting-manager change also needs a DIFFERENT HR admin to approve the same plan
               (assistant/action_service second-person approval) — people-structure changes are never one person's say-so
    execute    the screen's own update, once (idempotency key), with evidence and audit

Supported: job title, department, reporting manager, phone number. Pay (salary, CTC) is deliberately NOT here: it stays on the
Employee screen. HR admins and organization admins only (the privacy policy's update right on employees).
"""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed

NOT_ALLOWED = ("Changing employee records is for HR admins and organization admins. Ask your HR team, or use "
               "your own profile to update your own details.")
SENSITIVE = {"department", "reporting_manager"}
SECOND_REASON = "Changing someone's department or reporting manager needs a second person to approve it before I make the change."
LABEL = {"job_title": "job title", "department": "department", "reporting_manager": "reporting manager", "phone": "phone number"}

_VERB = r"(?:update|change|set|edit|correct|amend|move|transfer|reassign|assign|put)"
_HOW = re.compile(r"^\s*(?:how|where|why|when|what|which|can\s+you\s+explain|explain|is\s+it\s+possible)\b", re.I)
_FIELDS = [
    ("reporting_manager", re.compile(r"\b(?:reporting\s+manager|line\s+manager|manager|reports?\s+to|supervisor)\b", re.I)),
    ("department", re.compile(r"\b(?:department|dept)\b", re.I)),
    ("job_title", re.compile(r"\b(?:job\s+title|title|designation|position|role)\b", re.I)),
    ("phone", re.compile(r"\b(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact\s+number|telephone)\b", re.I)),
]
_PAY = re.compile(r"\b(?:salary|ctc|pay|compensation|wage|bonus|bank)\b", re.I)
_MOVE = re.compile(r"^\s*(?:please\s+)?(?:move|transfer|reassign|put)\b", re.I)
_TO = re.compile(r"\bto\b", re.I)
_NAME = r"[A-Za-z][\w.'\-]*(?:\s+[A-Za-z][\w.'\-]*){0,2}"
_WHO = [re.compile(rf"(?P<n>{_NAME})['’]s\s+(?:current\s+|new\s+)?(?:reporting|line|job|phone|mobile|department|dept|title|designation|"
                   rf"position|role|manager|contact|telephone)", re.I),
        re.compile(rf"\b(?:of|for)\s+(?P<n>{_NAME})\s+to\b", re.I),
        re.compile(rf"^\s*(?:please\s+)?{_VERB}\s+(?P<n>{_NAME})\s+to\b", re.I)]


def field_in(text: str) -> Optional[str]:
    if _MOVE.search(text) and not _FIELDS[0][1].search(text) and not _FIELDS[2][1].search(text) and not _FIELDS[3][1].search(text):
        return "department"
    for key, rx in _FIELDS:
        if rx.search(text):
            return key
    return None


def is_update_request(text: str) -> bool:
    text = text or ""
    if _HOW.match(text) or not re.search(rf"\b{_VERB}\b", text, re.I) or not _TO.search(text) or _PAY.search(text):
        return False
    if re.search(r"\b(?:my|me|myself|mine|our|us)\b", text, re.I) and not re.search(r"['’]s\b", text):
        return False                                      # "change my phone number": your own profile, not this action
    return field_in(text) is not None and person_phrase(text) is not None


def person_phrase(text: str) -> Optional[str]:
    for rx in _WHO:
        m = rx.search(text or "")
        if m:
            return m.group("n").strip()
    return None


def value_in(text: str) -> str:
    m = _TO.search(text or "")
    if not m:
        return ""
    v = text[m.end():].strip().strip(".!?").strip()
    v = re.sub(r"^(?:be\s+|the\s+)", "", v, flags=re.I)
    v = re.sub(r"\s+(?:department|dept|team)\s*$", "", v, flags=re.I)
    return v.strip(" \"'“”")


# ── who and what ─────────────────────────────────────────────────────────────────────────────────────────────────────
def authorize(db: Session, user) -> Optional[str]:
    return None if _allowed(user, "update", "employees") else NOT_ALLOWED


_LEAD = {"update", "change", "set", "edit", "correct", "amend", "move", "transfer", "reassign", "assign", "put", "the", "please",
         "job", "title", "phone", "number", "department", "manager", "reporting", "new", "current", "of", "for", "to", "be"}


def _people(db: Session, organization_id: int, phrase: str):
    """Active employees of this organization that the phrase names: the whole name, or one word that is a first or last name.
    A multi-word phrase never falls back to just its last word ("Olga User" is not every "User")."""
    from app.modules.employee.models import Employee as E
    words = [w.strip(".,'’\"“”") for w in phrase.split() if w.strip(".,'’\"“”")]
    while words and words[0].lower() in _LEAD:
        words.pop(0)
    if not words:
        return []
    name = " ".join(words).lower()
    full = func.lower(func.trim(func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, "")))
    cond = (full == name) if len(words) > 1 else ((full == name) | (func.lower(E.first_name) == name) | (func.lower(E.last_name) == name))
    return (db.query(E).filter(E.organization_id == organization_id, E.is_active.is_(True), cond).order_by(E.id).all())


def _label(e) -> str:
    return f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email


def draft(db: Session, user, text: str) -> tuple[dict, list[str]]:
    field = field_in(text)
    phrase = person_phrase(text)
    value = value_in(text)
    fields: dict = {"field": field}
    missing: list[str] = []
    found = _people(db, user.organization_id, phrase) if phrase else []
    if len(found) == 1:
        fields.update(employee_id=found[0].id, employee_name=_label(found[0]))
    elif not found:
        missing.append(f"which employee — I couldn't find \"{phrase}\" in your organization")
    else:
        missing.append("which of these employees you mean: " + "; ".join(f"{_label(e)} ({e.job_title})" for e in found[:5]))
    if not value:
        missing.append(f"the new {LABEL[field]}")
        return fields, missing
    fields["value"] = value
    if field == "department":
        from app.modules.hr.models import Department
        rows = (db.query(Department).filter(Department.organization_id == user.organization_id,
                                            func.lower(Department.name) == value.lower()).all()
                or db.query(Department).filter(Department.organization_id == user.organization_id,
                                               func.lower(Department.name).like(f"%{value.lower()}%")).all())
        if len(rows) == 1:
            fields.update(value=rows[0].name, value_id=rows[0].id)
        else:
            missing.append(f"which department — {'I found several' if rows else 'I could not find'} \"{value}\"")
    elif field == "reporting_manager":
        mgr = _people(db, user.organization_id, value)
        if len(mgr) == 1:
            fields.update(value=_label(mgr[0]), value_id=mgr[0].id)
        else:
            missing.append(f"which person is the new manager — {'several match' if mgr else 'I could not find'} \"{value}\"")
    elif field == "phone":
        if not re.fullmatch(r"\+?[\d][\d\s\-().]{5,19}", value):
            missing.append("a phone number in digits (for example +44 20 7946 0000)")
    elif len(value) > 120:
        missing.append("a shorter job title")
    return fields, missing


def _employee(db: Session, organization_id: int, employee_id):
    from app.modules.employee.models import Employee as E
    if not employee_id:
        return None
    return db.query(E).filter(E.id == int(employee_id), E.organization_id == organization_id, E.is_active.is_(True)).first()


def _current(db: Session, emp, field: str) -> str:
    if field == "job_title":
        return emp.job_title or ""
    if field == "phone":
        return emp.phone or ""
    if field == "department":
        from app.modules.hr.models import Department
        d = db.get(Department, emp.department_id) if emp.department_id else None
        return d.name if d else ""
    m = db.get(type(emp), emp.reporting_manager_id) if emp.reporting_manager_id else None
    return _label(m) if m else ""


def _same(db, emp, fields) -> bool:
    f = fields.get("field")
    if f in ("department", "reporting_manager"):
        return (emp.department_id if f == "department" else emp.reporting_manager_id) == fields.get("value_id")
    return _current(db, emp, f).strip().lower() == str(fields.get("value") or "").strip().lower()


def _cycle(db: Session, emp, manager_id: int) -> bool:
    seen, cur = set(), manager_id
    while cur and cur not in seen and len(seen) < 25:
        if cur == emp.id:
            return True
        seen.add(cur)
        up = db.get(type(emp), cur)
        cur = up.reporting_manager_id if up else None
    return False


def validate(db: Session, workflow, fields: dict) -> list[tuple[str, bool, str]]:
    emp = _employee(db, workflow.organization_id, fields.get("employee_id"))
    if emp is None:
        return [("employee_found", False, "Choose which employee to change (ask again with their full name).")]
    f = fields.get("field")
    checks = [("employee_found", True, "")]
    needs_id = f in SENSITIVE
    has_value = bool(fields.get("value")) and (not needs_id or bool(fields.get("value_id")))
    checks.append(("new_value", has_value, "" if has_value else f"Say what the new {LABEL.get(f, 'value')} should be (ask again with the full name)."))
    if not has_value:
        return checks
    checks.append(("is_a_change", not _same(db, emp, fields),
                   "" if not _same(db, emp, fields) else f"{_label(emp)}'s {LABEL[f]} is already {fields['value']}."))
    if f == "reporting_manager":
        bad = fields["value_id"] == emp.id or _cycle(db, emp, fields["value_id"])
        checks.append(("no_loop", not bad, "" if not bad else "A person can't report to themselves or to someone who reports to them."))
    if f == "department":
        from app.modules.hr.models import Department
        ok = db.query(Department).filter(Department.id == fields["value_id"], Department.organization_id == workflow.organization_id).first()
        checks.append(("department_in_organization", bool(ok), "" if ok else "That department isn't in your organization."))
    return checks


def describe(db: Session, workflow, fields: dict) -> dict:
    emp = _employee(db, workflow.organization_id, fields.get("employee_id"))
    f = fields.get("field")
    if emp is None or f not in LABEL:
        return {"summary": "", "plan": [], "notes": []}
    now = _current(db, emp, f) or "not set"
    plan = [f"Change {_label(emp)}'s {LABEL[f]} from {now} to {fields.get('value') or '…'}"]
    notes = [SECOND_REASON] if f in SENSITIVE else []
    notes.append("The change is recorded on their employee history with who made it.")
    return {"summary": f"{_label(emp)} — {emp.job_title}", "plan": plan, "notes": notes}


def second_approval(db: Session, workflow, fields: dict) -> Optional[str]:
    return SECOND_REASON if fields.get("field") in SENSITIVE else None


def execute(db: Session, workflow, fields: dict, employee_id: int):
    from app.modules.employee import service as emp_service
    from app.modules.employee.schema import EmployeeUpdate
    emp = _employee(db, workflow.organization_id, fields.get("employee_id"))
    if emp is None:
        raise ValueError("employee not found in this organization")
    f = fields["field"]
    change = {"job_title": {"job_title": fields["value"]}, "phone": {"phone": fields["value"]},
              "department": {"department_id": fields.get("value_id")},
              "reporting_manager": {"reporting_manager_id": fields.get("value_id")}}[f]
    actor = db.get(type(emp), employee_id)
    emp_service.update_employee(db, emp.id, EmployeeUpdate(**change), organization_id=workflow.organization_id, actor=actor)
    shown = "updated" if f == "phone" else f"now {fields['value']}"            # a phone number isn't repeated into the result
    return emp.id, [f"{_label(emp)}'s {LABEL[f]} is {shown}."]
