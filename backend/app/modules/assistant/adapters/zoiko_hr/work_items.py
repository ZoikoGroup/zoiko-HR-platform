"""
adapters/zoiko_hr/work_items.py — "What needs to be done next?" from live Zoiko HR records (M2: AI-002, AI-003).

Each section reuses the module's own logic, so the copilot reports exactly what the screens show:
    onboarding   onboarding_flow.progress()         active new hires, their open checklist items and unapproved documents
    offboarding  offboarding.service.dashboard()     decisions awaiting, overdue clearance tasks, assets, settlements
    approvals    leave requests, document approval steps (hr.service.get_pending_approvals)
    probation    probation reviews scheduled in the next 14 days or overdue

Every section is authorised for the asker with the privacy policy (core/privacy/policy), the same rules the app uses:
HR and organization admins see their organization; a manager sees only their own team's leave requests and probation
reviews (each record checked); an employee sees nothing here but their own items. A section whose module is not in
the organization's plan is skipped. Every query is limited to the asker's organization. No leave reasons or types,
pay or health data are read into an item.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy.orm import Session

from app.core.privacy import policy
from app.core.privacy.policy import Context, Resource
from app.modules.assistant import platform_guide
from app.modules.assistant.adapters.base import WorkItem, WorkSection

MAX_ITEMS = 5
PROBATION_WINDOW_DAYS = 14


def _role(user) -> str:
    return getattr(getattr(user, "role", None), "value", getattr(user, "role", None)) or "employee"


def _allowed(user, action: str, resource: str, owner_id: Optional[int] = None, team_ids=()) -> bool:
    subject = policy.subject_for_user(user, report_ids=tuple(team_ids))
    decision = policy.authorize(subject, action, Resource(resource, user.organization_id, entity_id=owner_id, owner_id=owner_id),
                                context=Context(source="ai"))
    return bool(decision.allow)


def _entitled(db: Session, organization_id: int, feature_key: str) -> bool:
    try:
        from app.modules.assistant.plan_gate import BLOCKING_STATES
        from app.modules.billing.entitlement_service import check_entitlement
        return check_entitlement(db, organization_id, feature_key)["state"] not in BLOCKING_STATES
    except Exception:                                   # noqa: BLE001 — no plan data: the screens decide, not the copilot
        return True


def _screen(href: str, role: str) -> Optional[str]:
    screen = platform_guide.screen_for_route(href, role)
    return " → ".join(screen["path"]) if screen else None


def _name(person) -> str:
    return " ".join(p for p in (getattr(person, "first_name", None), getattr(person, "last_name", None)) if p) or "Someone"


def _day(d) -> str:
    return f"{d.day} {d:%b}" if d else "no date"


def _people(db: Session, ids) -> dict:
    from app.modules.employee.models import Employee
    ids = {i for i in ids if i}
    return {e.id: e for e in db.query(Employee).filter(Employee.id.in_(ids)).all()} if ids else {}


# ── onboarding ───────────────────────────────────────────────────────────────────────────────────────────────────────
def onboarding(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    if not _allowed(user, "list", "onboarding_new_hires") or not _entitled(db, user.organization_id, "hr.lifecycle.onboarding"):
        return None
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire
    hires = (db.query(OnboardingNewHire)
             .filter(OnboardingNewHire.organization_id == user.organization_id, OnboardingNewHire.is_deleted == False,  # noqa: E712
                     OnboardingNewHire.status.in_(onboarding_flow.ACTIVE_STATUSES))
             .order_by(OnboardingNewHire.joining_date.is_(None), OnboardingNewHire.joining_date, OnboardingNewHire.id).all())
    items = []
    for hire in hires:
        p = onboarding_flow.progress(db, hire)
        open_items = p["checklist_total"] - p["checklist_done"]
        unapproved = p["documents_total"] - p["documents_approved"]
        if not open_items and not unapproved and hire.joining_date and hire.joining_date > today:
            continue                                   # ready and not started yet: nothing to do
        late = bool(hire.joining_date and hire.joining_date < today)
        parts = []
        if unapproved:
            waiting = p["documents_waiting"]
            parts.append(f"{unapproved} document{'s' if unapproved != 1 else ''} not approved"
                         + (f" ({waiting} still with the new hire)" if waiting else ""))
        if open_items:
            parts.append(f"{open_items} checklist item{'s' if open_items != 1 else ''} open")
        if not parts:
            parts.append("ready to complete onboarding")
        when = (f"joined {_day(hire.joining_date)}" if late else f"joins {_day(hire.joining_date)}") if hire.joining_date \
            else "no joining date yet"
        items.append(WorkItem(f"**{hire.candidate_name}** ({hire.position}) {when}: {', '.join(parts)} — {p['percent']}% done",
                              due=hire.joining_date.isoformat() if hire.joining_date else None, overdue=late))
    if not items:
        return WorkSection("onboarding", "Onboarding: nothing outstanding", _screen("/zoiko-hr/onboarding/new-hires", _role(user)))
    n = len(items)
    return WorkSection("onboarding", f"Onboarding: {n} new hire{'s' if n != 1 else ''} need{'s' if n == 1 else ''} action",
                       _screen("/zoiko-hr/onboarding/new-hires", _role(user)), items[:MAX_ITEMS], n)


# ── offboarding ──────────────────────────────────────────────────────────────────────────────────────────────────────
def offboarding(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    if not _allowed(user, "list", "offboarding_cases") or not _entitled(db, user.organization_id, "hr.lifecycle.offboarding"):
        return None
    from app.modules.hr.offboarding import service as svc
    from app.modules.hr.offboarding.models import OffboardingCase as C
    k = svc.dashboard(db, user.organization_id)["kpis"]
    items = []
    if k["awaiting_decision"]:
        items.append(WorkItem(f"{k['awaiting_decision']} exit request{'s' if k['awaiting_decision'] != 1 else ''} "
                              f"waiting for a decision"))
    if k["overdue_tasks"]:
        items.append(WorkItem(f"{k['overdue_tasks']} clearance task{'s' if k['overdue_tasks'] != 1 else ''} overdue",
                              overdue=True))
    if k["assets_pending"]:
        items.append(WorkItem(f"{k['assets_pending']} asset{'s' if k['assets_pending'] != 1 else ''} still to recover"))
    if k["settlements_pending"]:
        items.append(WorkItem(f"{k['settlements_pending']} final settlement{'s' if k['settlements_pending'] != 1 else ''} "
                              f"not paid yet"))
    soon = (db.query(C).filter(C.organization_id == user.organization_id, C.status == "approved",
                               C.last_working_day >= today, C.last_working_day <= today + dt.timedelta(days=7))
            .order_by(C.last_working_day).all())
    people = _people(db, [c.employee_id for c in soon])
    for case in soon:
        items.append(WorkItem(f"**{_name(people.get(case.employee_id))}** leaves on {_day(case.last_working_day)} "
                              f"(case {case.case_number})", due=case.last_working_day.isoformat()))
    title = "Offboarding: nothing outstanding" if not items else f"Offboarding: {len(items)} thing{'s' if len(items) != 1 else ''} to handle"
    return WorkSection("offboarding", title, _screen("/zoiko-hr/offboarding", _role(user)), items[:MAX_ITEMS], len(items))


# ── approvals ────────────────────────────────────────────────────────────────────────────────────────────────────────
def approvals(db: Session, user, today: dt.date, team_ids: list[int]) -> Optional[WorkSection]:
    from app.modules.hr.models import LeaveRequest, RequestStatus
    role = _role(user)
    items = []
    if _allowed(user, "list", "leave_requests"):
        leave_q = db.query(LeaveRequest).filter(LeaveRequest.organization_id == user.organization_id,
                                                LeaveRequest.status == RequestStatus.PENDING,
                                                LeaveRequest.employee_id != user.id)
    elif team_ids:
        allowed = [i for i in team_ids if _allowed(user, "read", "leave_requests", owner_id=i, team_ids=team_ids)]
        leave_q = (db.query(LeaveRequest).filter(LeaveRequest.organization_id == user.organization_id,
                                                 LeaveRequest.status == RequestStatus.PENDING,
                                                 LeaveRequest.employee_id.in_(allowed)) if allowed else None)
    else:
        leave_q = None
    if leave_q is not None:
        pending = leave_q.order_by(LeaveRequest.start_date).all()
        if pending:
            people = _people(db, [r.employee_id for r in pending[:3]])
            first = ", ".join(f"{_name(people.get(r.employee_id))} ({_day(r.start_date)}, {r.days} day{'s' if r.days != 1 else ''})"
                              for r in pending[:3])
            more = f" and {len(pending) - 3} more" if len(pending) > 3 else ""
            starts_soon = any(r.start_date <= today + dt.timedelta(days=2) for r in pending)
            items.append(WorkItem(f"{len(pending)} leave request{'s' if len(pending) != 1 else ''} to approve: {first}{more}"
                                  + ((" — starts within 2 days" if len(pending) == 1 else " — one starts within 2 days")
                                     if starts_soon else ""),
                                  due=pending[0].start_date.isoformat(), overdue=pending[0].start_date < today))
            leave_screen = _screen("/zoiko-hr/leave/requests", role)
            if leave_screen:
                items[-1].text += f" ({leave_screen})"
    if _allowed(user, "list", "document_approval_steps"):
        try:
            from app.modules.hr import service as hr_service
            steps = hr_service.get_pending_approvals(db, user)
        except Exception:                               # noqa: BLE001 — one area failing never hides the others
            steps = []
        if steps:
            items.append(WorkItem(f"{len(steps)} document approval{'s' if len(steps) != 1 else ''} waiting"
                                  + (f" ({_screen('/zoiko-hr/documents/approvals', role)})"
                                     if _screen('/zoiko-hr/documents/approvals', role) else "")))
    if not items:
        return None if leave_q is None and not _allowed(user, "list", "document_approval_steps") else \
            WorkSection("approvals", "Approvals: nothing waiting for you")
    n = len(items)
    return WorkSection("approvals", "Approvals waiting for you", None, items, n)


# ── probation ────────────────────────────────────────────────────────────────────────────────────────────────────────
def probation(db: Session, user, today: dt.date, team_ids: list[int]) -> Optional[WorkSection]:
    from app.modules.hr.models import ProbationReview as P
    horizon = today + dt.timedelta(days=PROBATION_WINDOW_DAYS)
    q = db.query(P).filter(P.organization_id == user.organization_id, P.status == "SCHEDULED",
                           P.scheduled_date.isnot(None), P.scheduled_date <= horizon)
    if _allowed(user, "list", "probation_reviews"):
        reviews = q.order_by(P.scheduled_date).all()
    elif team_ids:
        allowed = [i for i in team_ids if _allowed(user, "read", "probation_reviews", owner_id=i, team_ids=team_ids)]
        reviews = q.filter(P.employee_id.in_(allowed)).order_by(P.scheduled_date).all() if allowed else []
    else:
        return None
    if not reviews:
        return None
    people = _people(db, [r.employee_id for r in reviews])
    items = [WorkItem(f"**{_name(people.get(r.employee_id))}**: probation review {r.review_number} "
                      + (f"was due {_day(r.scheduled_date)}" if r.scheduled_date < today else f"due {_day(r.scheduled_date)}"),
                      due=r.scheduled_date.isoformat(), overdue=r.scheduled_date < today) for r in reviews]
    n = len(items)
    return WorkSection("probation", f"Probation reviews: {n} due in the next {PROBATION_WINDOW_DAYS} days or overdue",
                       _screen("/zoiko-hr/performance/probation", _role(user)), items[:MAX_ITEMS], n)


# ── the asker's own items ────────────────────────────────────────────────────────────────────────────────────────────
def mine(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    items = []
    try:
        from app.modules.doc_templates.models import GeneratedDocument as G
        n = (db.query(G).filter(G.organization_id == user.organization_id, G.recipient_employee_id == user.id,
                                G.status == "ISSUED", G.execution_mode != "NONE", G.audience != "HR_INTERNAL").count())
        if n:
            items.append(WorkItem(f"{n} document{'s' if n != 1 else ''} waiting for you to sign or acknowledge"
                                  + (f" ({_screen('/employee/documents/to-action', _role(user))})"
                                     if _screen('/employee/documents/to-action', _role(user)) else "")))
    except Exception:                                   # noqa: BLE001
        pass
    # always present: even with nothing to do, the answer can say what was checked for this person
    return WorkSection("mine", "Your own to-dos", None, items, len(items))


# ── all of it ────────────────────────────────────────────────────────────────────────────────────────────────────────
def collect(db: Session, user, page_route: Optional[str] = None, today: Optional[dt.date] = None) -> list[WorkSection]:
    """Every section that applies to this person, authorised for them; ordered by the page they have open."""
    from app.modules.assistant import scope_service
    today = today or dt.date.today()
    role = _role(user)
    team_ids = [e.id for e in scope_service.get_team_members(db, user)] if role == "manager" else []
    sections = [s for s in (
        onboarding(db, user, today), offboarding(db, user, today), approvals(db, user, today, team_ids),
        probation(db, user, today, team_ids), mine(db, user, today),
    ) if s is not None]
    focus = focus_for(page_route)
    return sorted(sections, key=lambda s: 0 if s.key == focus else 1)


_FOCUS = (("/zoiko-hr/onboarding", "onboarding"), ("/zoiko-hr/offboarding", "offboarding"),
          ("/zoiko-hr/leave/requests", "approvals"), ("/zoiko-hr/documents/approvals", "approvals"),
          ("/zoiko-hr/attendance/approvals", "approvals"), ("/zoiko-hr/performance/probation", "probation"))


def focus_for(page_route: Optional[str]) -> Optional[str]:
    for prefix, key in _FOCUS:
        if page_route and (page_route == prefix or page_route.startswith(prefix + "/")):
            return key
    return None
