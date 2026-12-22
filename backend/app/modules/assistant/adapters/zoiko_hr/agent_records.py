"""Workflow agent goal "update the employee record for <person>" (doc 01 §5: "creating and updating employee records",
"identify missing employee information").

  fill_from_onboarding     fill EMPTY fields of the employee record from what the person gave (and HR verified) during
                           onboarding: contact details, address, emergency contact, department and reporting manager.
                           Through the product's own employee update (employee.service.update_employee), so the same field
                           checks apply and the change is recorded field by field in the activity log.
  ask_for_missing_details  ask the person (in-app) to add the contact details still missing in My Profile: outward

The HR person sees exactly which fields will be filled before confirming. It never overwrites a value, and never touches
pay, job title, role, employment type, status, dates of employment or anything that is an employment decision: those
stay in Employee Management (and its approval flow). What only HR can set is listed in the plan's notes.
"""
from __future__ import annotations

import datetime as dt

from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.agent.registry import INTERNAL, OUTWARD, GoalSpec, PlanBlocked, StepCheck, StepSpec

# employee field -> words for the plan (only these are ever filled)
FILLABLE = {
    "phone": "phone", "personal_email": "personal e-mail", "current_address": "address", "city": "city", "state": "state",
    "country": "country", "pincode": "postal code", "emergency_contacts": "emergency contact", "language": "language",
    "date_of_birth": "date of birth (HR-verified)", "department_id": "department", "reporting_manager_id": "reporting manager",
}
ESSENTIAL = {"phone": "phone number", "current_address": "address", "emergency_contacts": "emergency contact"}
ASK_EVERY = dt.timedelta(days=7)
_GONE = ("terminated", "archived", "resigned", "inactive", "deactivated")


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _empty(value) -> bool:
    return value is None or (isinstance(value, (str, list, dict)) and not value)


def _status(emp) -> str:
    return str(getattr(emp.status, "value", emp.status) or "").lower()


def _name(emp) -> str:
    return " ".join(p for p in (emp.first_name, emp.last_name) if p and p != "Unknown") or emp.email


# ── subject ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _resolve(db, actor, employee_id: int):
    from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed
    from app.modules.employee.models import Employee
    if not _allowed(actor, "update", "employees"):
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    emp = db.query(Employee).filter(Employee.id == employee_id, Employee.organization_id == actor.organization_id).first()
    if emp is None:
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    if _status(emp) in _GONE:
        raise PlanBlocked("EMPLOYEE_NOT_CURRENT", f"{_name(emp)} is no longer a current employee, so the Copilot does not "
                                                  "update their record.")
    if emp.id == actor.id:
        raise PlanBlocked("OWN_RECORD", "The Copilot does not update your own record. Use My Profile.")
    return emp


def _label(emp) -> str:
    return f"{_name(emp)} ({emp.employee_code})"


def _hire(db, emp):
    from app.modules.hr.models import OnboardingNewHire as H
    return (db.query(H).filter(H.organization_id == emp.organization_id, H.employee_id == emp.id, H.is_deleted.is_(False))
            .order_by(H.id.desc()).first())


def _snapshot(db, actor, emp) -> dict:
    hire = _hire(db, emp)
    return {"employee": {f: str(getattr(emp, f, None)) for f in FILLABLE}, "status": _status(emp),
            "hire": hire.id if hire else None, "hire_updated": str(hire.updated_at) if hire else None}


def find(db, organization_id: int, name: str):
    """The one current employee of this organization the name points to: (id, None) or (None, what to say)."""
    from sqlalchemy import func

    from app.modules.employee.models import Employee as E
    n = (name or "").strip().lower()
    full = func.lower(func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, ""))
    q = db.query(E).filter(E.organization_id == organization_id)
    hits = [e for e in (q.filter(full == n).all() or q.filter(full.like(n + "%")).all()) if _status(e) not in _GONE]
    if not hits:
        return None, f"I couldn't find a current employee called \"{name}\". Check the name in Employee Management."
    if len(hits) > 1:
        listed = "; ".join(f"{_name(e)} ({e.employee_code})" for e in hits[:6])
        return None, f"More than one employee matches \"{name}\": {listed}. Ask again with the full name."
    return hits[0].id, None


# ── steps ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _gaps(db, emp) -> dict:
    """Empty fields of the record that onboarding has a value the employee record accepts for: {field: value}."""
    return _candidates(db, emp)[0]


def _valid(field: str, value) -> bool:
    """Whether the employee record's own rules accept this value (an onboarding emergency contact has no home address,
    for example): one that does not is never written, and the person is asked for it instead."""
    from pydantic import ValidationError

    from app.modules.employee.schema import EmployeeUpdate
    try:
        EmployeeUpdate(**{field: value})
        return True
    except (ValidationError, ValueError):
        return False


def _candidates(db, emp) -> tuple[dict, list[str]]:
    """({field: value} to fill, fields onboarding has a value for that the record's rules do not accept)."""
    from app.modules.employee.models import Employee
    from app.modules.hr.models import Department
    from app.modules.hr.service import _profile_fields
    hire = _hire(db, emp)
    if hire is None:
        return {}, []
    source = dict(_profile_fields(hire))
    source.setdefault("phone", hire.phone)
    if hire.department_id and db.query(Department.id).filter(Department.id == hire.department_id,
                                                              Department.organization_id == emp.organization_id).first():
        source["department_id"] = hire.department_id
    if hire.manager_id and hire.manager_id != emp.id:
        m = db.query(Employee).filter(Employee.id == hire.manager_id, Employee.organization_id == emp.organization_id).first()
        if m is not None and m.is_active is not False:
            source["reporting_manager_id"] = m.id
    wanted = {f: v for f, v in source.items() if f in FILLABLE and not _empty(v) and _empty(getattr(emp, f, None))}
    good = {f: v for f, v in wanted.items() if _valid(f, v)}
    for f in _rule_problems(db, emp, good):            # the organization's own rules (phone for its country...)
        good.pop(f, None)
    return good, [f for f in FILLABLE if f in wanted and f not in good]


def _rule_problems(db, emp, values: dict) -> set:
    """Fields the shared field rules reject, checked exactly as the employee update checks them (against the record as
    it is, so a phone is checked for the person's or the organization's country)."""
    from app.core import field_rules
    from app.modules.employee import service as employee_service
    checked = {k: v for k, v in values.items() if k in field_rules.EMPLOYEE_FIELDS}
    if not checked:
        return set()
    _, errors = field_rules.validate_record(checked, field_rules.EMPLOYEE_FIELDS,
                                            previous=employee_service._person_snapshot(db, emp), check_mail_domain=True)
    return set(errors)


def _check_fill(db, actor, emp) -> StepCheck:
    gaps = _gaps(db, emp)
    if not gaps:
        if _hire(db, emp) is None:
            return StepCheck(False, f"{_name(emp)} did not join through onboarding, so there is nothing to copy")
        return StepCheck(False, "Every field onboarding has a value for is already filled in the record")
    words = ", ".join(FILLABLE[f] for f in FILLABLE if f in gaps)
    return StepCheck(True, f"Fill the empty {words} from {_name(emp)}'s onboarding details (nothing already filled is changed)")


def _run_fill(db, actor, emp, key) -> dict:
    from app.modules.employee import service as employee_service
    from app.modules.employee.schema import EmployeeUpdate
    gaps = _gaps(db, emp)
    if not gaps:
        return {"filled": []}
    try:
        employee_service.update_employee(db, emp.id, EmployeeUpdate(**gaps), organization_id=emp.organization_id, actor=actor)
    except Exception as e:
        db.rollback()
        if e.__class__.__name__ == "RequestValidationError":           # the product's field rules: its own messages
            raise ActionRefused(" ".join(str(x.get("msg", "")) for x in e.errors()) or "The employee record refused it.") from e
        if getattr(e, "status_code", 500) < 500 or e.__class__.__name__ == "ValidationError":
            from app.modules.assistant.adapters.zoiko_hr.agent_onboarding import _refusal
            raise ActionRefused(_refusal(e)) from e
        raise
    return {"record_type": "employee", "record_id": emp.id, "filled": sorted(gaps)}


def _missing(db, emp, after_fill: bool = True) -> list[str]:
    filled = _gaps(db, emp) if after_fill else {}
    return [f for f in ESSENTIAL if _empty(getattr(emp, f, None)) and f not in filled]


def _asked_recently(db, emp) -> bool:
    from app.modules.assistant.models import ChatAgentPlan, ChatAgentStep
    return db.query(ChatAgentStep.id).join(ChatAgentPlan, ChatAgentPlan.id == ChatAgentStep.plan_id).filter(
        ChatAgentStep.organization_id == emp.organization_id, ChatAgentStep.step_id == "ask_for_missing_details",
        ChatAgentStep.state == "done", ChatAgentStep.finished_at >= _now() - ASK_EVERY,
        ChatAgentPlan.subject_id == emp.id, ChatAgentPlan.goal_id == "update_employee_record").first() is not None


def _check_ask(db, actor, emp) -> StepCheck:
    missing = _missing(db, emp)
    if not missing:
        return StepCheck(False, f"{_name(emp)}'s phone, address and emergency contact are on the record")
    words = ", ".join(ESSENTIAL[f] for f in missing)
    if not emp.is_active:
        return StepCheck(True, f"Ask {_name(emp)} to add their {words}",
                         unavailable=f"{_name(emp)} can't sign in yet, so they can't be asked in Zoiko HR.")
    if _asked_recently(db, emp):
        return StepCheck(False, f"{_name(emp)} was asked for their {words} in the last 7 days")
    return StepCheck(True, f"Ask {_name(emp)} (in Zoiko HR) to add their {words} in My Profile")


def _run_ask(db, actor, emp, key) -> dict:
    from app.modules.super_admin.admin_notifications import notify_users
    missing = _missing(db, emp, after_fill=False)
    if not missing:
        return {"asked_for": []}
    words = ", ".join(ESSENTIAL[f] for f in missing)
    link = "/employee/profile/emergency-contacts" if missing == ["emergency_contacts"] else "/employee/profile"
    with db.begin_nested():
        notify_users(db, org_id=emp.organization_id, user_ids=[emp.id], title="Please complete your profile",
                     message=f"HR asked you to add your {words} in My Profile.", notification_type="info", link=link)
    db.commit()
    return {"asked_for": missing, "employee_id": emp.id}


_HR_ONLY = {"department_id": "department", "reporting_manager_id": "reporting manager", "work_country": "work country"}


def _notes(db, actor, emp) -> list[str]:
    gaps, rejected = _candidates(db, emp)
    unset = [w for f, w in _HR_ONLY.items() if _empty(getattr(emp, f, None)) and f not in gaps]
    out = []
    if rejected:
        out.append(f"The {', '.join(FILLABLE[f] for f in rejected)} from onboarding {'is' if len(rejected) == 1 else 'are'} "
                   "not accepted by the employee record (for example a phone number not valid for the country, or an emergency "
                   "contact with no home address), so "
                   f"{'it is' if len(rejected) == 1 else 'they are'} not copied.")
    if unset:
        out.append(f"No {', '.join(unset)} on the record and nothing to copy it from: set it in Employee Management.")
    out.append("Pay, job title, role, employment type and status are never changed by the Copilot: use Employee "
               "Management.")
    return out


def screen(emp) -> str:
    return f"/zoiko-hr/employee-management/employees/{emp.id}"


UPDATE_EMPLOYEE_RECORD = GoalSpec(
    goal_id="update_employee_record", version="1", title="Update the employee record", subject_type="employee",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(
        StepSpec("fill_from_onboarding", "Fill empty fields from onboarding", INTERNAL, _check_fill, _run_fill),
        StepSpec("ask_for_missing_details", "Ask the employee for missing contact details", OUTWARD, _check_ask, _run_ask,
                 requires=("fill_from_onboarding",)),
    ),
    notes=_notes,
)

GOALS = {UPDATE_EMPLOYEE_RECORD.goal_id: UPDATE_EMPLOYEE_RECORD}
