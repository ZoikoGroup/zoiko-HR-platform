"""
adapters/zoiko_hr/person_status.py — "What's left for Jane?" (M2, AI-003): one person's onboarding or exit, item by item.

New hire: each document not approved (and who it waits on), each open checklist item (with its owner and due date), and
what still blocks completing onboarding (onboarding_flow.completion_blockers). Leaver: each open clearance task, assets
not returned, the settlement, and what blocks closing the case (offboarding.service.close_blockers). The same functions
the New Hires and Exit Cases screens use.

HR and organization admins only (the privacy policy's list rights on onboarding_new_hires / offboarding_cases, the same
people who can open those screens); the asker's organization only. No pay amounts, reasons or health details.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _day, _entitled, _name, _role, _screen

_DOC_STATE = {"requested": "waiting for {first} to upload it", "rejected": "rejected — waiting for {first} to upload it again",
              "submitted": "submitted — waiting for HR to review", "pending": "not sent yet", "draft": "not sent yet"}
_OWNER = {"hr": "HR", "manager": "manager", "it": "IT", "employee": "new hire", "finance": "Finance", "admin": "Admin"}


@dataclass
class PersonStatus:
    found: bool
    heading: str = ""
    screen: Optional[str] = None
    groups: list[tuple[str, list[str]]] = field(default_factory=list)    # (group title, lines)
    message: str = ""                                                      # when not found / not allowed / ambiguous


def _first(full: str) -> str:
    return (full or "").split(" ")[0] or "the new hire"


def _match(column, name: str):
    return func.lower(column).like(f"%{name.lower()}%")


def lookup(db: Session, user, name: str, today: Optional[dt.date] = None) -> PersonStatus:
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
    found = len(hires) + len(cases)
    if found == 0:
        return PersonStatus(False, message=f"I couldn't find anyone called \"{name}\" with an onboarding or exit in progress "
                                           "in your organization. Check the spelling, or open New Hires or Exit Cases.")
    if found > 1:
        names = [f"{h.candidate_name} (new hire)" for h in hires] + [f"{_case_name(db, c)} (leaving)" for c in cases]
        return PersonStatus(False, message=f"More than one person matches \"{name}\": " + "; ".join(names[:6])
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
    doc_lines = [f"{d.title}: " + _DOC_STATE.get(d.status, d.status.replace("_", " ")).format(first=first)
                 for d in docs if is_blocking(d) and d.status != "approved"]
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
        item_lines.append(it.title + (f" ({', '.join(b for b in bits if b)})" if bits else ""))
    groups = []
    if doc_lines:
        groups.append((f"Documents not approved ({len(doc_lines)})", doc_lines))
    if item_lines:
        groups.append((f"Checklist items open ({len(item_lines)})", item_lines))
    blockers = onboarding_flow.completion_blockers(db, hire)
    if blockers:
        groups.append(("Before onboarding can be completed", [b[0].upper() + b[1:] for b in blockers]))
    if not groups:
        groups.append(("Status", ["Nothing outstanding: onboarding can be completed."]))
    return PersonStatus(True, f"{hire.candidate_name} ({hire.position}) — {when} · {p['percent']}% done",
                        _screen("/zoiko-hr/onboarding/new-hires", _role(user)), groups)


def _case_status(db: Session, user, case, today: dt.date) -> PersonStatus:
    from app.modules.hr.offboarding import service as svc
    from app.modules.hr.offboarding.models import OffboardingAssetReturn, OffboardingSettlement, OffboardingTask
    name = _case_name(db, case)
    state = {"submitted": "exit request waiting for a decision", "approved": "exit approved", "exited": "has left"}.get(case.status, case.status)
    lwd = f", last working day {_day(case.last_working_day)}" if case.last_working_day else ""
    tasks = (db.query(OffboardingTask).filter(OffboardingTask.case_id == case.id, OffboardingTask.status == "open")
             .order_by(OffboardingTask.due_date.is_(None), OffboardingTask.due_date).all())
    task_lines = []
    for t in tasks:
        bits = [svc.ROLE_LABELS.get(t.owner_role, t.owner_role)]
        if t.due_date:
            bits.append(("overdue since " if t.due_date < today else "due ") + _day(t.due_date))
        if t.mandatory:
            bits.append("required")
        task_lines.append(f"{t.title} ({', '.join(bits)})")
    assets = [a.asset_name or "An asset" for a in db.query(OffboardingAssetReturn)
              .filter(OffboardingAssetReturn.case_id == case.id, OffboardingAssetReturn.status == "pending").all()]
    st = db.query(OffboardingSettlement).filter(OffboardingSettlement.case_id == case.id).first()
    groups = []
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
    return PersonStatus(True, f"{name} — {state}{lwd} (case {case.case_number})",
                        _screen("/zoiko-hr/offboarding/cases", _role(user)), groups)
