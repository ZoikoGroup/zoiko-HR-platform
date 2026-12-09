"""
adapters/zoiko_hr/insights.py — what the Copilot notices without being asked (brief s.3D: incomplete employee records,
missing acknowledgements, incomplete performance reviews). Each function returns a WorkSection like work_items.py, so the same
"What needs to be done next?" answer, and the attention badge on the chat, show them.

Read-only, from live records, every query limited to the asker's organization and authorised for them with the privacy policy:
  records   HR / organization admins only: active employees missing a department, reporting manager, work country or emergency
            contact (work country decides the jurisdiction of their documents, so it is not cosmetic). Names and which detail
            is missing; no values.
  acks      HR / organization admins: policy acknowledgements and signatures past their due date, by person.
  reviews   an HR / organization admin: appraisal assessments past their cycle's due date (self or manager), by person and
            cycle; a manager: only the assessments they themselves owe. Never a score, rating or comment.
Nothing here decides anything about a person: it points to work, and the screen is where a human acts.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.base import WorkItem, WorkSection
from app.modules.assistant.adapters.zoiko_hr.work_items import MAX_ITEMS, _allowed, _day, _name, _people, _role, _screen

# (column, how it reads in "no …")
RECORD_GAPS = (("department_id", "department"), ("reporting_manager_id", "reporting manager"),
               ("work_country", "work country"), ("emergency_contacts", "emergency contact"))
_NO_MANAGER_NEEDED = ("admin",)           # the organization's top admin has no reporting manager


def incomplete_records(db: Session, user, today: dt.date, limit: Optional[int] = MAX_ITEMS) -> Optional[tuple[list, int]]:
    """[(employee, [missing details])] and the total, or None when the asker may not list employees."""
    if not _allowed(user, "list", "employees"):
        return None
    from app.modules.employee.models import Employee as E, EmployeeStatus
    rows = db.query(E).filter(E.organization_id == user.organization_id, E.is_active.is_(True),
                              E.status == EmployeeStatus.ACTIVE).order_by(E.id).all()
    found = []
    for e in rows:
        role = getattr(getattr(e, "role", None), "value", getattr(e, "role", None))
        gaps = [label for col, label in RECORD_GAPS
                if not getattr(e, col, None) and not (col == "reporting_manager_id" and role in _NO_MANAGER_NEEDED)]
        if gaps:
            found.append((e, gaps))
    return (found if limit is None else found[:limit]), len(found)


def records(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    got = incomplete_records(db, user, today)
    if got is None or got[1] == 0:
        return None
    shown, total = got
    items = [WorkItem(f"**{_name(e)}**: no {', no '.join(gaps)}") for e, gaps in shown]
    return WorkSection("records", f"Employee records: {total} incomplete", _screen("/zoiko-hr/employee-management/employees", _role(user)),
                       items, total)


def overdue_acknowledgements(db: Session, user, today: dt.date, limit: Optional[int] = MAX_ITEMS) -> Optional[tuple[list, int]]:
    """[(recipient employee id, document title, due date)] and the total, or None when not allowed."""
    if not _allowed(user, "list", "policy_distributions"):
        return None
    from app.modules.doc_templates.models import GeneratedDocument as G
    now = dt.datetime.combine(today, dt.time.min)
    q = (db.query(G).filter(G.organization_id == user.organization_id, G.distribution_id.isnot(None), G.status == "ISSUED",
                            G.due_by.isnot(None), G.due_by < now).order_by(G.due_by))
    rows = q.all()
    out = [(d.recipient_employee_id, d.title or d.document_number, d.due_by.date()) for d in rows]
    return (out if limit is None else out[:limit]), len(out)


def acknowledgements(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    got = overdue_acknowledgements(db, user, today)
    if got is None or got[1] == 0:
        return None
    shown, total = got
    people = _people(db, [r[0] for r in shown])
    items = [WorkItem(f"**{_name(people.get(i))}** has not acknowledged \"{title}\" (was due {_day(due)})", due=due.isoformat(), overdue=True)
             for i, title, due in shown]
    return WorkSection("acks", f"Acknowledgements: {total} overdue", None, items, total)


def overdue_assessments(db: Session, user, today: dt.date, limit: Optional[int] = MAX_ITEMS) -> Optional[tuple[list, int]]:
    """[(appraisal, cycle, which assessment)] and the total. HR/admin: everyone's; a manager: only what they owe."""
    from app.modules.hr.models import Appraisal as A, PerformanceCycle as C
    hr = _allowed(user, "list", "performance_appraisals")
    if not hr and _role(user) != "manager":
        return None
    rows = (db.query(A, C).join(C, C.id == A.cycle_id)
            .filter(A.organization_id == user.organization_id, C.organization_id == user.organization_id, C.status == "active").all())
    out = []
    for a, c in rows:
        if c.self_review_due and c.self_review_due < today and a.self_submitted_at is None and hr:
            out.append((a, c, "self-assessment", c.self_review_due))
        if c.manager_review_due and c.manager_review_due < today and a.manager_submitted_at is None \
                and (hr or a.reviewer_id == user.id):
            out.append((a, c, "manager assessment", c.manager_review_due))
    out.sort(key=lambda r: r[3])
    return (out if limit is None else out[:limit]), len(out)


def reviews(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    got = overdue_assessments(db, user, today)
    if got is None or got[1] == 0:
        return None
    shown, total = got
    people = _people(db, [a.employee_id for a, *_ in shown])
    items = [WorkItem(f"**{_name(people.get(a.employee_id))}**: {what} for {c.name} was due {_day(due)}", due=due.isoformat(), overdue=True)
             for a, c, what, due in shown]
    return WorkSection("reviews", f"Performance reviews: {total} assessment{'s' if total != 1 else ''} overdue",
                       _screen("/zoiko-hr/performance/reviews", _role(user)), items, total)


def second_approvals(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    """Changes another person asked Mira to make that need a second person's approval, which this person may give."""
    from app.modules.assistant import action_service
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    from app.modules.assistant.models import ChatWorkflowField
    pending = action_service.pending_second_approvals(db, user.organization_id, user)
    if not pending:
        return None
    people = _people(db, [w.employee_id for w in pending])
    items = []
    for w in pending[:MAX_ITEMS]:
        fields = {f.field_name: f.field_value for f in db.query(ChatWorkflowField).filter(ChatWorkflowField.workflow_id == w.id).all()}
        plan = (ADAPTER.actions[w.workflow_type].describe(db, w, fields) or {}).get("plan") or []
        items.append(WorkItem(f"**{_name(people.get(w.employee_id))}** asked: {plan[0] if plan else 'a change'} — needs your approval"))
    return WorkSection("second_approvals", f"Changes waiting for your approval: {len(pending)}", None, items, len(pending))
