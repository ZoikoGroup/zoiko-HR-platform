"""
adapters/zoiko_hr/person_status.py — "What's left for Jane?" (M2, AI-003): one person's onboarding or exit, item by item.

New hire: each document not approved (and who it waits on), each open checklist item (with its owner and due date), and
what still blocks completing onboarding (onboarding_flow.completion_blockers). Leaver: each open clearance task, assets
not returned, the settlement, and what blocks closing the case (offboarding.service.close_blockers). The same functions
the New Hires and Exit Cases screens use.

Overdue items come first (M6.4): checklist or clearance items past their due date, and documents still awaited from a
new hire after the joining date. For a new hire it also says what is prepared but not issued yet (the welcome letter:
only a person issues it) and, for people who may use the workflow agent, what "Prepare the onboarding for …" would
still do (checked now, read only) and how their own last plan for this person went.

HR and organization admins only (the privacy policy's list rights on onboarding_new_hires / offboarding_cases, the same
people who can open those screens); the asker's organization only. No pay amounts, reasons or health details.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _day, _entitled, _name, _role, _screen

logger = logging.getLogger(__name__)

_DOC_STATE = {"requested": "waiting for {first} to upload it", "rejected": "rejected — waiting for {first} to upload it again",
              "submitted": "submitted — waiting for HR to review", "pending": "not sent yet", "draft": "not sent yet"}
_WAITING_ON_HIRE = ("requested", "rejected")
_NOT_COMPLETED = ("refused", "failed", "not_run", "blocked")             # agent step states that did not complete
_OPEN_PLAN = ("proposed", "confirmed")
_OWNER = {"hr": "HR", "manager": "manager", "it": "IT", "employee": "new hire", "finance": "Finance", "admin": "Admin"}


@dataclass
class PersonStatus:
    found: bool
    heading: str = ""
    screen: Optional[str] = None
    groups: list[tuple[str, list[str]]] = field(default_factory=list)    # (group title, lines)
    ambiguous: bool = False
    message: str = ""                                                      # when not found / not allowed / ambiguous


def _utcnow() -> dt.datetime:
    return dt.datetime.utcnow()


def _first(full: str) -> str:
    return (full or "").split(" ")[0] or "the new hire"


def _match(column, name: str):
    return func.lower(column).like(f"%{name.lower()}%")


_FACT_Q = re.compile(r"\b(?:manager|report\s+to|department|job\s+title|designation|role|joining\s+date|date\s+of\s+joining|start\s+date|join|start|probation|"
                     r"employment\s+type|work\s+details)\b", re.IGNORECASE)


def _exact_first(rows, name_of, name: str):
    """"Yaswanth Babu" means Yaswanth Babu, not Yaswanth Babu P: an exact full name wins over one that contains it."""
    wanted = " ".join(name.lower().split())
    exact = [r for r in rows if " ".join((name_of(r) or "").lower().split()) == wanted]
    return exact or rows


def _people(db: Session, user, name: str) -> list:
    """Current colleagues of that name whose work details the asker may see: everyone for HR and organization admins, direct
    reports for a manager, nobody for an employee."""
    from app.modules.employee.models import Employee as E, EmployeeStatus
    role = _role(user)
    if role not in ("hr_admin", "admin", "manager"):
        return []
    full = func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, "")
    q = db.query(E).filter(E.organization_id == user.organization_id, E.status == EmployeeStatus.ACTIVE, _match(full, name))
    if role == "manager":
        q = q.filter(E.reporting_manager_id == user.id)
    return _exact_first(q.limit(20).all(), lambda e: e.full_name, name)


def _summary(db: Session, user, person) -> PersonStatus:
    """Work details only: no pay, contact, date of birth or health information."""
    from app.modules.employee.models import Employee as E
    from app.modules.hr.models import Department
    dept = db.get(Department, person.department_id) if person.department_id else None
    boss = db.get(E, person.reporting_manager_id) if person.reporting_manager_id else None
    if boss is not None and boss.organization_id != user.organization_id:
        boss = None
    title = getattr(getattr(person, "designation", None), "title", None) or person.job_title
    kind = str(getattr(person.employment_type, "value", person.employment_type) or "").replace("_", " ")
    facts = [("Job title", title), ("Department", getattr(dept, "name", None) or "not set"),
             ("Reporting manager", _name(boss) if boss is not None else "not set"),
             ("Joining date", _day_year(person.date_of_joining)), ("Employment type", kind.capitalize() or None)]
    return PersonStatus(True, f"{person.full_name} — active employee", None,
                        [("Work details", [f"{k}: {v}" for k, v in facts if v]),
                         ("In progress", ["No onboarding or exit in progress."])])


def _day_year(d) -> Optional[str]:
    return f"{d.day} {d:%b %Y}" if d else None


def lookup(db: Session, user, name: str, today: Optional[dt.date] = None, question: str = "") -> PersonStatus:
    people = _people(db, user, name)
    if _FACT_Q.search(question or ""):                 # "who is Omar's manager": the fact, not the onboarding list
        if len(people) == 1:
            return _summary(db, user, people[0])
        if len(people) > 1:
            return PersonStatus(False, message=f"More than one person matches \"{name}\": " + "; ".join(p.full_name for p in people[:6])
                                               + ". Ask again with the full name.")
        if _role(user) not in ("hr_admin", "admin"):
            return PersonStatus(False, message="I can show a person's work details to HR, organization admins and that person's own manager only.")
    status = _process_status(db, user, name, today)
    if status.found or len(people) != 1 or status.ambiguous:
        return status
    return _summary(db, user, people[0])


def _process_status(db: Session, user, name: str, today: Optional[dt.date] = None) -> PersonStatus:
    today = today or dt.date.today()
    may_onboarding = _allowed(user, "list", "onboarding_new_hires") and _entitled(db, user.organization_id, "hr.lifecycle.onboarding")
    may_offboarding = _allowed(user, "list", "offboarding_cases") and _entitled(db, user.organization_id, "hr.lifecycle.offboarding")
    if not (may_onboarding or may_offboarding):
        return PersonStatus(False, message="I can show a person's onboarding or exit details to HR and admins only. "
                                           "Ask your HR team, or ask \"What needs to be done next?\" for your own items.")
    hires, cases = [], []
    if may_onboarding:
        from app.modules.hr import onboarding_flow
        from app.modules.hr.models import OnboardingNewHire as H
        hires = (db.query(H).filter(H.organization_id == user.organization_id, H.is_deleted == False,  # noqa: E712
                                    H.status.in_(onboarding_flow.ACTIVE_STATUSES), _match(H.candidate_name, name)).all())
    if may_offboarding:
        from app.modules.employee.models import Employee as E
        from app.modules.hr.offboarding.models import OPEN_STATUSES, OffboardingCase as C
        full = func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, "")
        cases = (db.query(C).join(E, E.id == C.employee_id)
                 .filter(C.organization_id == user.organization_id, E.organization_id == user.organization_id,
                         C.status.in_(OPEN_STATUSES), _match(full, name)).all())
    hires = _exact_first(hires, lambda h: h.candidate_name, name)
    cases = _exact_first(cases, lambda c: _case_name(db, c), name)
    found = len(hires) + len(cases)
    if found == 0:
        return PersonStatus(False, message=f"I couldn't find anyone called \"{name}\" with an onboarding or exit in progress "
                                           "in your organization. Check the spelling, or open New Hires or Exit Cases.")
    if found > 1:
        names = [f"{h.candidate_name} (new hire)" for h in hires] + [f"{_case_name(db, c)} (leaving)" for c in cases]
        return PersonStatus(False, ambiguous=True, message=f"More than one person matches \"{name}\": " + "; ".join(names[:6])
                                           + ". Ask again with the full name.")
    return _hire_status(db, user, hires[0], today) if hires else _case_status(db, user, cases[0], today)


def _case_name(db, case) -> str:
    from app.modules.employee.models import Employee
    return _name(db.get(Employee, case.employee_id))


def _hire_status(db: Session, user, hire, today: dt.date) -> PersonStatus:
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingChecklist, OnboardingChecklistItem, OnboardingDocument
    from app.modules.hr.onboarding_package import is_blocking
    p = onboarding_flow.progress(db, hire)
    first = _first(hire.candidate_name)
    when = "no joining date yet" if not hire.joining_date else \
        (f"joined {_day(hire.joining_date)}" if hire.joining_date < today else f"joins {_day(hire.joining_date)}")
    docs = (db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id,
                                                OnboardingDocument.is_deleted == False).all())  # noqa: E712
    started = bool(hire.joining_date and hire.joining_date < today)
    doc_lines, overdue = [], []
    for d in docs:
        if not is_blocking(d) or d.status == "approved":
            continue
        line = f"{d.title}: " + _DOC_STATE.get(d.status, d.status.replace("_", " ")).format(first=first)
        if started and d.status in _WAITING_ON_HIRE:                   # still awaited after the first day
            overdue.append(line + " (joining date has passed)")
        else:
            doc_lines.append(line)
    items = (db.query(OnboardingChecklistItem)
             .join(OnboardingChecklist, OnboardingChecklistItem.checklist_id == OnboardingChecklist.id)
             .filter(OnboardingChecklist.onboarding_new_hire_id == hire.id, OnboardingChecklist.is_deleted == False,  # noqa: E712
                     OnboardingChecklistItem.is_deleted == False, OnboardingChecklistItem.completed == False)  # noqa: E712
             .order_by(OnboardingChecklistItem.due_date.is_(None), OnboardingChecklistItem.due_date).all())
    item_lines = []
    for it in items:
        bits = [_OWNER.get(it.owner_role or "", it.owner_role or "")] if it.owner_role else []
        if it.due_date:
            bits.append(("overdue since " if it.due_date < today else "due ") + _day(it.due_date))
        if it.mandatory:
            bits.append("required")
        line = it.title + (f" ({', '.join(b for b in bits if b)})" if bits else "")
        (overdue if it.due_date and it.due_date < today else item_lines).append(line)
    groups = []
    if overdue:
        groups.append((f"Overdue ({len(overdue)})", overdue))
    if doc_lines:
        groups.append((f"Documents not approved ({len(doc_lines)})", doc_lines))
    if item_lines:
        groups.append((f"Checklist items open ({len(item_lines)})", item_lines))
    blockers = onboarding_flow.completion_blockers(db, hire)
    if blockers:
        groups.append(("Before onboarding can be completed", [b[0].upper() + b[1:] for b in blockers]))
    waiting = _prepared_not_issued(db, hire)
    if waiting:
        groups.append(("Prepared, waiting for you", waiting))
    copilot = _copilot_lines(db, user, hire)
    if copilot:
        groups.append(("The Copilot can prepare", copilot))
    if not groups:
        groups.append(("Status", ["Nothing outstanding: onboarding can be completed."]))
    late = f" · {len(overdue)} overdue" if overdue else ""
    return PersonStatus(True, f"{hire.candidate_name} ({hire.position}) — {when} · {p['percent']}% done{late}",
                        _screen("/zoiko-hr/onboarding/new-hires", _role(user)), groups)


def _prepared_not_issued(db: Session, hire) -> list[str]:
    """The welcome letter prepared (by the Copilot or by hand) but not issued yet: only a person issues it."""
    from app.modules.assistant.adapters.zoiko_hr import agent_onboarding as A
    from app.modules.doc_templates.access import POST_ISSUE
    doc = A._existing_letter(db, hire)
    if doc is None or doc.status in POST_ISSUE:
        return []
    return [f"Welcome letter {doc.document_number}: prepared, not issued yet. Check and issue it in Documents → "
            "Generated Documents."]


def _copilot_lines(db: Session, user, hire) -> list[str]:
    """M6.4: what "Prepare the onboarding for …" would still do (checked now, read only), with how the asker's last
    plan for this person went. Only for people who may use the agent; nothing is shown otherwise."""
    from app.modules.assistant.agent import service as agent
    from app.modules.assistant.adapters.zoiko_hr.agent_onboarding import PREPARE_ONBOARDING as G
    try:
        checks = agent.preview(db, user, G.goal_id, hire)
    except Exception:                                                   # a status answer never fails because of it
        logger.warning("copilot preview failed for new hire %s", hire.id, exc_info=True)
        return []
    if not checks:
        return []
    last = agent.latest(db, user, G.goal_id, hire.id)
    last_steps = {s.step_id: s for s in agent.steps_of(db, last)} if last is not None else {}
    lines = []
    for spec, chk in checks:
        if not chk.needed:
            continue
        line = f"{spec.title}: " + (f"can't be done yet. {chk.unavailable}" if chk.unavailable else chk.detail)
        prev = last_steps.get(spec.step_id)
        if prev is not None and prev.state in _NOT_COMPLETED and last.state not in _OPEN_PLAN:
            line += f" (your last attempt on {_day(prev.finished_at or last.created_at)} did not complete" + \
                    (f": {prev.failure_message})" if prev.failure_message else ")")
        lines.append(line)
    runnable = any(chk.needed and not chk.unavailable for _, chk in checks)
    if last is not None and last.state in _OPEN_PLAN and (last.expires_at is None or last.expires_at > _utcnow()):
        lines.append(f"Your plan from {_day(last.created_at)} is waiting for your confirmation in the chat where you asked.")
    elif runnable:
        lines.append(f"Ask \"Prepare the onboarding for {hire.candidate_name}\" to do these. Nothing runs until you confirm.")
    return lines


def _case_status(db: Session, user, case, today: dt.date) -> PersonStatus:
    from app.modules.hr.offboarding import service as svc
    from app.modules.hr.offboarding.models import OffboardingAssetReturn, OffboardingSettlement, OffboardingTask
    name = _case_name(db, case)
    state = {"submitted": "exit request waiting for a decision", "approved": "exit approved", "exited": "has left"}.get(case.status, case.status)
    lwd = f", last working day {_day(case.last_working_day)}" if case.last_working_day else ""
    tasks = (db.query(OffboardingTask).filter(OffboardingTask.case_id == case.id, OffboardingTask.status == "open")
             .order_by(OffboardingTask.due_date.is_(None), OffboardingTask.due_date).all())
    task_lines, overdue = [], []
    for t in tasks:
        bits = [svc.ROLE_LABELS.get(t.owner_role, t.owner_role)]
        if t.due_date:
            bits.append(("overdue since " if t.due_date < today else "due ") + _day(t.due_date))
        if t.mandatory:
            bits.append("required")
        (overdue if t.due_date and t.due_date < today else task_lines).append(f"{t.title} ({', '.join(bits)})")
    assets = [a.asset_name or "An asset" for a in db.query(OffboardingAssetReturn)
              .filter(OffboardingAssetReturn.case_id == case.id, OffboardingAssetReturn.status == "pending").all()]
    st = db.query(OffboardingSettlement).filter(OffboardingSettlement.case_id == case.id).first()
    groups = []
    if overdue:
        groups.append((f"Overdue ({len(overdue)})", overdue))
    if task_lines:
        groups.append((f"Clearance tasks open ({len(task_lines)})", task_lines))
    if assets:
        groups.append((f"Assets not returned ({len(assets)})", assets))
    if st is not None and st.status not in ("paid", "not_applicable"):
        groups.append(("Final settlement", [f"Status: {st.status.replace('_', ' ')}"]))
    if case.status in ("approved", "exited"):
        blockers = svc.close_blockers(db, case)
        if blockers:
            groups.append(("Before the case can be closed", blockers))
    if not groups:
        groups.append(("Status", ["Nothing outstanding."]))
    late = f" · {len(overdue)} overdue" if overdue else ""
    return PersonStatus(True, f"{name} — {state}{lwd} (case {case.case_number}){late}",
                        _screen("/zoiko-hr/offboarding/cases", _role(user)), groups)
