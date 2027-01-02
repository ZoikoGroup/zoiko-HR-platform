"""
adapters/zoiko_hr/work_items.py — "What needs to be done next?" from live Zoiko HR records (M2: AI-002, AI-003).

Each section reuses the module's own logic, so the copilot reports exactly what the screens show:
    onboarding   onboarding_flow.progress()         active new hires, their open checklist items and unapproved documents
    offboarding  offboarding.service.dashboard()     decisions awaiting, overdue clearance tasks, assets, settlements
    approvals    leave requests, document approval steps (hr.service.get_pending_approvals)
    probation    probation reviews scheduled in the next 14 days or overdue
    copilot      what the Copilot created and nobody finished: AI drafts, documents the agent prepared, the asker's plans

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
GOAL_WINDOW_DAYS = 3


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


# ── tasks assigned to the asker (IT, a manager, anyone) ──────────────────────────────────────────────────────────────
def assigned(db: Session, user, today: dt.date) -> Optional[WorkSection]:
    """Onboarding checklist items and exit clearance tasks assigned to this person by name — the same rows their own
    task lists show (onboarding_documents.my_tasks and the Offboarding Tasks screen): their own work, no other check."""
    items = []
    try:
        from app.modules.hr import onboarding_documents, onboarding_flow
        from app.modules.hr.models import OnboardingNewHire
        active = {h.id for h in db.query(OnboardingNewHire.id).filter(
            OnboardingNewHire.organization_id == user.organization_id,
            OnboardingNewHire.status.in_(onboarding_flow.ACTIVE_STATUSES))}
        for t in onboarding_documents.my_tasks(db, user):
            if t["completed"] or t["new_hire_id"] not in active:
                continue
            due = t["due_date"]
            when = "" if not due else (f" — overdue since {_day(due)}" if due < today else f" — due {_day(due)}")
            items.append(WorkItem(f"{t['title']} for **{t['new_hire_name']}**'s onboarding{when}",
                                  due=due.isoformat() if due else None, overdue=bool(due and due < today)))
    except Exception:                                   # noqa: BLE001 — one area failing never hides the others
        pass
    try:
        from app.modules.hr.offboarding.models import OffboardingCase as C, OffboardingTask as T
        rows = (db.query(T, C).join(C, C.id == T.case_id)
                .filter(T.organization_id == user.organization_id, T.assignee_id == user.id, T.status == "open",
                        C.employee_id != user.id, C.status.in_(("approved", "exited")))
                .order_by(T.due_date.is_(None), T.due_date).all())
        people = _people(db, [c.employee_id for _, c in rows])
        for t, c in rows:
            when = "" if not t.due_date else (f" — overdue since {_day(t.due_date)}" if t.due_date < today else f" — due {_day(t.due_date)}")
            items.append(WorkItem(f"{t.title} for **{_name(people.get(c.employee_id))}**'s exit (case {c.case_number}){when}",
                                  due=t.due_date.isoformat() if t.due_date else None, overdue=bool(t.due_date and t.due_date < today)))
    except Exception:                                   # noqa: BLE001
        pass
    if not items:
        return None
    n = len(items)
    return WorkSection("assigned", f"Tasks assigned to you: {n}", _screen("/employee/ess/offboarding-tasks", _role(user)),
                       items[:MAX_ITEMS], n)


# ── onboarding setup (HR) ────────────────────────────────────────────────────────────────────────────────────────────
def setup(db: Session, user) -> Optional[WorkSection]:
    """Required onboarding setup steps not finished (onboarding_setup_check.setup_status, the Onboarding dashboard's own
    setup score): company profile details, documents, clause wording, countersignature."""
    if not _allowed(user, "list", "onboarding_new_hires") or not _entitled(db, user.organization_id, "hr.lifecycle.onboarding"):
        return None
    try:
        from app.modules.hr import onboarding_setup_check
        steps = onboarding_setup_check.setup_status(db, user.organization_id)["steps"]
    except Exception:                                   # noqa: BLE001
        return None
    items = [WorkItem(f"{s['title']}: {s['detail']}") for s in steps if s.get("required") and not s.get("done")]
    if not items:
        return None
    n = len(items)
    return WorkSection("setup", f"Onboarding setup: {n} required step{'s' if n != 1 else ''} to finish",
                       _screen("/zoiko-hr/onboarding/settings", _role(user)), items, n)


# ── Copilot work nobody finished (M7 Part C) ─────────────────────────────────────────────────────────────────────────
_DRAFT_OPEN = ("in_review", "approved_for_handoff")
_PLAN_UNFINISHED = ("partial", "failed", "stopped")
_STEP_UNFINISHED = ("failed", "refused", "blocked", "not_run")


def _plan_subject(db: Session, plan) -> str:
    """Who a plan is about, by name (a new hire, or the person on an exit case); never more than the name."""
    try:
        if plan.subject_type == "new_hire":
            from app.modules.hr.models import OnboardingNewHire
            hire = db.query(OnboardingNewHire).filter(OnboardingNewHire.id == plan.subject_id,
                                                      OnboardingNewHire.organization_id == plan.organization_id).first()
            return hire.candidate_name if hire else "a new hire"
        if plan.subject_type == "offboarding_case":
            from app.modules.hr.offboarding.models import OffboardingCase
            case = db.query(OffboardingCase).filter(OffboardingCase.id == plan.subject_id,
                                                    OffboardingCase.organization_id == plan.organization_id).first()
            return _name(_people(db, [case.employee_id]).get(case.employee_id)) if case else "an exit case"
    except Exception:                                   # noqa: BLE001
        pass
    return "someone"


def copilot_work(db: Session, user, now: Optional[dt.datetime] = None) -> Optional[WorkSection]:
    """What the Copilot itself created and nobody finished, read only, with the rights of the screens that hold it:
    AI drafts waiting for review or approved but not handed off (AI Drafts: HR and organization admins, drafting on);
    documents the agent prepared and nobody issued (Generated documents); the asker's own agent plans shown but not
    confirmed, or with steps that did not complete (plans are their requester's own). No draft or document text."""
    if _role(user) not in ("hr_admin", "admin"):
        return None
    now = now or dt.datetime.utcnow()
    org = user.organization_id
    items: list[WorkItem] = []
    screen = None
    checked = False
    try:
        from app.modules.assistant.drafting import policy as drafting_policy, registry as drafting_types
        from app.modules.assistant.models import ChatDraft
        if drafting_policy.denial(db, org, user) is None:
            checked = True
            rows = (db.query(ChatDraft).filter(ChatDraft.organization_id == org, ChatDraft.state.in_(_DRAFT_OPEN))
                    .order_by(ChatDraft.id).all())
            rows = [d for d in rows if not (d.expires_at and d.expires_at < now)
                    and not (d.state == "approved_for_handoff" and d.handoff_reference)]
            people = _people(db, [d.subject_employee_id for d in rows])
            for d in rows:
                spec = drafting_types.TYPES.get(d.type_id)
                what = f"**{spec.title if spec else 'AI draft'}**"
                if d.subject_employee_id:
                    what += f" for **{_name(people.get(d.subject_employee_id))}**"
                if d.state == "in_review":
                    whose = " (yours: another HR person reviews it)" if d.requester_id == user.id else ""
                    items.append(WorkItem(f"AI draft {what} waiting for review{whose}"))
                else:
                    items.append(WorkItem(f"AI draft {what} approved, not handed off to Documents yet"))
            if rows:
                screen = _screen("/zoiko-hr/documents/ai-drafts", _role(user))
    except Exception:                                   # noqa: BLE001 — one area failing never hides the others
        pass
    try:
        if _allowed(user, "list", "generated_documents"):
            checked = True
            from app.modules.doc_templates import state as doc_state
            from app.modules.doc_templates.models import GeneratedDocument as G
            docs = (db.query(G).filter(G.organization_id == org, G.source_ref.like("copilot-agent:%"),
                                       G.status.in_(tuple(doc_state.DRAFT_STATES)))
                    .order_by(G.id).all())
            people = _people(db, [g.subject_id for g in docs if g.subject_type == "employee"])
            for g in docs:
                who = f" for **{_name(people.get(g.subject_id))}**" if g.subject_type == "employee" else ""
                items.append(WorkItem(f"**{g.title}**{who} prepared by the Copilot, not issued yet"))
            if docs and screen is None:
                screen = _screen("/zoiko-hr/documents/generated", _role(user))
    except Exception:                                   # noqa: BLE001
        pass
    try:
        from app.modules.assistant.agent import policy as agent_policy, registry as goals
        from app.modules.assistant.models import ChatAgentPlan, ChatAgentStep
        if agent_policy.denial(db, org, user) is None:
            checked = True
            plans = (db.query(ChatAgentPlan)
                     .filter(ChatAgentPlan.organization_id == org, ChatAgentPlan.requester_id == user.id,
                             ChatAgentPlan.state.in_(("proposed",) + _PLAN_UNFINISHED))
                     .order_by(ChatAgentPlan.id).all())
            for plan in plans:
                spec = goals.goal(plan.goal_id)
                what = f"**{spec.title if spec else 'Copilot plan'}** for **{_plan_subject(db, plan)}**"
                if plan.state == "proposed":
                    if plan.expires_at and plan.expires_at < now:
                        continue
                    items.append(WorkItem(f"Plan {what} shown, not confirmed yet"))
                    continue
                steps = (db.query(ChatAgentStep).filter(ChatAgentStep.plan_id == plan.id, ChatAgentStep.selected.is_(True),
                                                        ChatAgentStep.state.in_(_STEP_UNFINISHED))
                         .order_by(ChatAgentStep.seq).all())
                if not steps:
                    continue
                titles = {s.step_id: s.title for s in (spec.steps if spec else ())}
                names = ", ".join(titles.get(s.step_id, s.step_id.replace("_", " ")) for s in steps)
                n = len(steps)
                items.append(WorkItem(f"Plan {what}: {n} step{'s' if n != 1 else ''} did not complete ({names})"))
    except Exception:                                   # noqa: BLE001
        pass
    if not items and not checked:
        return None
    n = len(items)
    title = f"Copilot work: {n} thing{'s' if n != 1 else ''} not finished" if n else "Copilot work: nothing unfinished"
    return WorkSection("copilot", title, screen, items[:MAX_ITEMS], n)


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
    soon = today + dt.timedelta(days=GOAL_WINDOW_DAYS)
    try:
        from app.modules.hr.models import GoalStatus, PerformanceGoal as Goal
        for g in (db.query(Goal).filter(Goal.organization_id == user.organization_id, Goal.employee_id == user.id,
                                        Goal.status != GoalStatus.COMPLETED, Goal.due_date.isnot(None), Goal.due_date <= soon)
                  .order_by(Goal.due_date).limit(MAX_ITEMS)):
            late = g.due_date < today
            items.append(WorkItem(f"Goal “{g.title}” — " + (f"overdue since {_day(g.due_date)}" if late else f"due {_day(g.due_date)}"),
                                  due=g.due_date.isoformat(), overdue=late))
    except Exception:                                   # noqa: BLE001
        pass
    try:
        from app.modules.hr.models import AppraisalStatus, Appraisal as A, PerformanceCycle as Cy
        for (name,) in (db.query(Cy.name).join(A, A.cycle_id == Cy.id)
                        .filter(A.organization_id == user.organization_id, A.employee_id == user.id, Cy.status == "active",
                                A.status == AppraisalStatus.DRAFT, A.self_submitted_at.is_(None), A.finalised_at.is_(None))):
            items.append(WorkItem(f"Self-assessment to write for the {name} review"
                                  + (f" ({_screen('/employee/performance', _role(user))})"
                                     if _screen('/employee/performance', _role(user)) else "")))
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
        assigned(db, user, today), probation(db, user, today, team_ids), setup(db, user), copilot_work(db, user),
        mine(db, user, today),
    ) if s is not None]
    focus = focus_for(page_route)
    if focus == "onboarding" and page_route and page_route.startswith("/zoiko-hr/onboarding/settings"):
        focus = "setup"
    return sorted(sections, key=lambda s: 0 if s.key == focus else 1)


_FOCUS = (("/zoiko-hr/onboarding", "onboarding"), ("/zoiko-hr/offboarding", "offboarding"),
          ("/zoiko-hr/leave/requests", "approvals"), ("/zoiko-hr/documents/approvals", "approvals"),
          ("/zoiko-hr/attendance/approvals", "approvals"), ("/zoiko-hr/performance/probation", "probation"),
          ("/employee/ess/offboarding-tasks", "assigned"), ("/zoiko-hr/documents/ai-drafts", "copilot"))


def focus_for(page_route: Optional[str]) -> Optional[str]:
    for prefix, key in _FOCUS:
        if page_route and (page_route == prefix or page_route.startswith(prefix + "/")):
            return key
    return None
