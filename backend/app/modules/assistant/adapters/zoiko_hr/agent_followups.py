"""Workflow agent goals for the whole organization (doc 01 §5: "send authorised notifications and reminders", "identify
workflow delays", "escalate exceptions to responsible personnel", "coordinate approval requests").

  send_reminders     remind the owners of overdue onboarding tasks and clearance tasks, and the reviewers of overdue
                     probation reviews
  escalate_delays    tell the owner's manager about work overdue by ESCALATE_AFTER_DAYS or more
  chase_approvals    remind the approvers of leave requests and document reviews that are still waiting

Every step notifies people, so every step is outward: the HR person confirms the plan and then each step. The steps use
the product's own notifications (in-app, through notify_users / notify_employee), never decide, approve, complete or
reassign anything, and never say why someone is leaving or anything about a leave beyond its dates. A person is reminded
about the same item at most once a day (escalations at most once a week), counting the nightly jobs where the product
records them (clearance tasks) and earlier Copilot runs otherwise. What only a person can sort out (work with no owner, an
owner with no manager) is listed in the plan's notes.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from app.modules.assistant.agent.registry import OUTWARD, GoalSpec, PlanBlocked, StepCheck, StepSpec

REMIND_EVERY = dt.timedelta(days=1)
ESCALATE_EVERY = dt.timedelta(days=7)
ESCALATE_AFTER_DAYS = 3                          # overdue by this many days or more: the owner's manager is told
LEAVE_WAITING = dt.timedelta(days=2)             # a leave request waiting this long (or starting within 2 days) is chased
DOCUMENT_WAITING = dt.timedelta(days=1)
SHOW = 3                                         # names shown in a note before "and N more"
MAX_PER_RUN = 500                                # items handled in one run (the rest on the next): the engine keeps 500 ids


@dataclass(frozen=True)
class Organization:
    """The subject of an organization-wide goal: the requester's own organization."""
    id: int
    name: str


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _today() -> dt.date:
    return dt.date.today()


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _more(names: list[str]) -> str:
    shown = ", ".join(names[:SHOW])
    return shown + (f" and {len(names) - SHOW} more" if len(names) > SHOW else "")


# ── subject ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _resolve(db, actor, organization_id: int) -> Organization:
    from app.modules.hr.models import Organization as Org
    if organization_id != actor.organization_id:
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    org = db.get(Org, organization_id)
    if org is None:
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    return Organization(org.id, getattr(org, "organization_name", None) or getattr(org, "name", None) or "your organization")


def _label(org: Organization) -> str:
    return org.name


def _snapshot(db, actor, org: Organization) -> dict:
    """A plan is for one day: tomorrow it is rebuilt. Each step checks its items again just before it runs."""
    return {"organization_id": org.id, "day": _today().isoformat()}


def find(db, organization_id: int, name: str = ""):
    return organization_id, None


# ── shared ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _recent(db, org_id: int, step_ids: tuple[str, ...], key: str, within: dt.timedelta) -> set:
    """Items an earlier Copilot run of these steps already handled within `within` (from the steps' own results)."""
    from app.modules.assistant.models import ChatAgentStep
    rows = (db.query(ChatAgentStep.result)
            .filter(ChatAgentStep.organization_id == org_id, ChatAgentStep.step_id.in_(step_ids),
                    ChatAgentStep.state == "done", ChatAgentStep.finished_at >= _now() - within).all())
    out: set = set()
    for (result,) in rows:
        out.update((result or {}).get(key) or [])
    return out


def _people(db, ids) -> dict:
    from app.modules.assistant.adapters.zoiko_hr.work_items import _people as people
    return people(db, ids)


def _name(person) -> str:
    from app.modules.assistant.adapters.zoiko_hr.work_items import _name as name
    return name(person)


def _can(actor, action: str, resource: str) -> bool:
    from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed
    return _allowed(actor, action, resource)


def _entitled(db, org_id: int, feature: str) -> bool:
    from app.modules.assistant.adapters.zoiko_hr.work_items import _entitled as entitled
    return entitled(db, org_id, feature)


def _notify_event(db, org_id: int, ids, event: str, link: str, *, title=None, date=None) -> None:
    from app.modules.hr.hr_notifications import notify_employee
    notify_employee(db, org_id, sorted(set(ids)), event, link=link, title=title, date=date, commit=False)


def _notify_text(db, org_id: int, ids, title: str, message: str, link: str, kind: str) -> None:
    from app.modules.super_admin.admin_notifications import notify_users
    ids = sorted({i for i in ids if i})
    if ids:
        with db.begin_nested():
            notify_users(db, org_id=org_id, user_ids=ids, title=title, message=message, notification_type=kind, link=link)


def _active_ids(db, org_id: int, ids) -> set:
    from app.modules.employee.models import Employee
    ids = {i for i in ids if i}
    if not ids:
        return set()
    return {i for (i,) in db.query(Employee.id).filter(Employee.id.in_(ids), Employee.organization_id == org_id,
                                                       Employee.is_active.isnot(False))}


# ── what is overdue ──────────────────────────────────────────────────────────────────────────────────────────────────

KINDS = ("onboarding_task", "clearance_task", "probation_review")


@dataclass
class Item:
    kind: str                                    # onboarding_task | clearance_task | probation_review
    id: int
    title: str                                   # what it is, for the owner (no reason for leaving, no review content)
    owner_id: int | None
    due: dt.date
    subject_id: int | None = None                # the person the work is about: never told by these steps
    record: object = None


def _onboarding_tasks(db, org_id: int, today: dt.date) -> list[Item]:
    if not _entitled(db, org_id, "hr.lifecycle.onboarding"):
        return []
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingChecklist as L, OnboardingChecklistItem as I, OnboardingNewHire as H
    rows = (db.query(I, H).join(L, L.id == I.checklist_id).join(H, H.id == L.onboarding_new_hire_id)
            .filter(I.organization_id == org_id, H.organization_id == org_id, I.completed.is_(False), I.is_deleted.is_(False),
                    L.is_deleted.is_(False), H.is_deleted.is_(False), H.status.in_(onboarding_flow.ACTIVE_STATUSES),
                    I.due_date.isnot(None), I.due_date < today)
            .order_by(I.due_date, I.id).all())
    return [Item("onboarding_task", i.id, f"{i.title} for {h.candidate_name}'s onboarding", i.assignee_employee_id, i.due_date,
                 h.employee_id, i) for i, h in rows]


def _clearance_tasks(db, org_id: int, today: dt.date) -> list[Item]:
    if not _entitled(db, org_id, "hr.lifecycle.offboarding"):
        return []
    from app.modules.hr.offboarding.models import OffboardingCase as C, OffboardingTask as T
    rows = (db.query(T, C).join(C, C.id == T.case_id)
            .filter(T.organization_id == org_id, C.organization_id == org_id, T.status == "open",
                    C.status.in_(("approved", "exited")), T.due_date.isnot(None), T.due_date < today)
            .order_by(T.due_date, T.id).all())
    return [Item("clearance_task", t.id, f"{t.title} (exit {c.case_number})", t.assignee_id, t.due_date, c.employee_id, (t, c))
            for t, c in rows]


def _probation_reviews(db, org_id: int, today: dt.date) -> list[Item]:
    from app.modules.employee.models import Employee
    from app.modules.hr.models import ProbationReview as P
    rows = (db.query(P, Employee).join(Employee, Employee.id == P.employee_id)
            .filter(P.organization_id == org_id, P.status == "SCHEDULED", P.scheduled_date.isnot(None),
                    P.scheduled_date < today).order_by(P.scheduled_date, P.id).all())
    return [Item("probation_review", p.id, f"The probation review {p.review_number} for {_name(e)}",
                 p.reviewer_id or e.reporting_manager_id, p.scheduled_date, e.id, p) for p, e in rows]


# ── send_reminders ───────────────────────────────────────────────────────────────────────────────────────────────────

def _to_remind(db, org_id: int, items: list[Item], step_id: str) -> tuple[list[Item], list[Item], list[Item]]:
    """(to remind, reminded in the last day, with no one to remind). A person under probation review is never reminded
    about their own review; a leaver is reminded about their own clearance tasks, as the nightly job does."""
    done = _recent(db, org_id, (step_id,), "reminded_ids", REMIND_EVERY)
    now = _now()
    active = _active_ids(db, org_id, [i.owner_id for i in items])
    unowned, recent, chase = [], [], []
    for i in items:
        if not i.owner_id or i.owner_id not in active or i.owner_id == i.subject_id and i.kind == "probation_review":
            unowned.append(i)
        elif i.id in done or (i.kind == "clearance_task" and i.record[0].reminded_at and now - i.record[0].reminded_at < REMIND_EVERY):
            recent.append(i)
        else:
            chase.append(i)
    return chase[:MAX_PER_RUN], recent, unowned


def _remind_check(what: str, finder, step_id: str, allowed):
    def check(db, actor, org) -> StepCheck:
        if not allowed(db, actor):
            return StepCheck(False, f"You can't see {what} in Zoiko HR")
        chase, recent, unowned = _to_remind(db, org.id, finder(db, org.id, _today()), step_id)
        if chase:
            people = len({i.owner_id for i in chase})
            return StepCheck(True, f"Remind {_plural(people, 'person', 'people')} about {_plural(len(chase), 'overdue ' + what[:-1])}")
        if recent:
            return StepCheck(False, f"The owners of the overdue {what} were reminded in the last 24 hours")
        if unowned:
            return StepCheck(False, f"{_plural(len(unowned), 'overdue ' + what[:-1])} {'has' if len(unowned) == 1 else 'have'} "
                                    "no one to remind: see the notes")
        return StepCheck(False, f"No {what[:-1]} is overdue")
    return check


def _hr_onboarding(db, actor) -> bool:
    return _can(actor, "list", "onboarding_new_hires")


def _hr_offboarding(db, actor) -> bool:
    return _can(actor, "list", "offboarding_cases")


def _hr_probation(db, actor) -> bool:
    return _can(actor, "list", "probation_reviews")


def _run_onboarding_reminders(db, actor, org, key) -> dict:
    from app.modules.hr.service import log_onboarding_activity
    chase, _, _ = _to_remind(db, org.id, _onboarding_tasks(db, org.id, _today()), "remind_onboarding_tasks")
    for i in chase:
        _notify_event(db, org.id, [i.owner_id], "onboarding.task_overdue", "/zoiko-hr/onboarding/checklists", title=i.title)
    db.commit()
    by_hire: dict[int, int] = {}
    for i in chase:
        by_hire[i.record.checklist_id] = by_hire.get(i.record.checklist_id, 0) + 1
    from app.modules.hr.models import OnboardingChecklist
    for checklist_id, n in by_hire.items():
        cl = db.get(OnboardingChecklist, checklist_id)
        if cl is not None and cl.onboarding_new_hire_id:
            log_onboarding_activity(db, cl.onboarding_new_hire_id, "Reminders sent",
                                    f"The Copilot reminded the owners of {_plural(n, 'overdue task')}.", org.id)
    return {"reminded_ids": [i.id for i in chase]}


def _run_clearance_reminders(db, actor, org, key) -> dict:
    from app.modules.hr.offboarding import service as svc
    chase, _, _ = _to_remind(db, org.id, _clearance_tasks(db, org.id, _today()), "remind_clearance_tasks")
    now, per_case = _now(), {}
    for i in chase:
        task, case = i.record
        link = "/employee/ess/exit/tasks" if task.assignee_id == case.employee_id else "/employee/ess/offboarding-tasks"
        svc._notify(db, org.id, task.assignee_id, "offboarding.task_overdue", link, title=task.title)
        task.reminded_at = now
        per_case.setdefault(case.id, [case, 0])[1] += 1
    for case, n in per_case.values():
        svc.log(db, case, actor.id, "reminders_sent", f"Reminder sent for {n} overdue task(s) (Copilot)", hr_only=True)
    db.commit()
    return {"reminded_ids": [i.id for i in chase]}


def _run_probation_reminders(db, actor, org, key) -> dict:
    chase, _, _ = _to_remind(db, org.id, _probation_reviews(db, org.id, _today()), "remind_probation_reviewers")
    for i in chase:
        _notify_event(db, org.id, [i.owner_id], "probation.review_overdue", "/zoiko-hr/performance/probation",
                      title=i.title, date=i.due)
    db.commit()
    return {"reminded_ids": [i.id for i in chase]}


def _reminder_notes(db, actor, org) -> list[str]:
    out = []
    today = _today()
    for what, finder, step_id, allowed, where in (
            ("onboarding tasks", _onboarding_tasks, "remind_onboarding_tasks", _hr_onboarding, "Onboarding → Checklists"),
            ("clearance tasks", _clearance_tasks, "remind_clearance_tasks", _hr_offboarding, "Offboarding → Clearance Board"),
            ("probation reviews", _probation_reviews, "remind_probation_reviewers", _hr_probation, "Performance → Probation & PIPs")):
        if not allowed(db, actor):
            continue
        _, _, unowned = _to_remind(db, org.id, finder(db, org.id, today), step_id)
        if unowned:
            out.append(f"{_plural(len(unowned), 'overdue ' + what[:-1])} with no one to remind (no owner, or the owner "
                       f"can't sign in): {_more([i.title for i in unowned])}. Assign them in {where}.")
    return out


SEND_REMINDERS = GoalSpec(
    goal_id="send_reminders", version="1", title="Send reminders for overdue work", subject_type="organization",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(
        StepSpec("remind_onboarding_tasks", "Remind owners of overdue onboarding tasks", OUTWARD,
                 _remind_check("onboarding tasks", _onboarding_tasks, "remind_onboarding_tasks", _hr_onboarding),
                 _run_onboarding_reminders),
        StepSpec("remind_clearance_tasks", "Remind owners of overdue clearance tasks", OUTWARD,
                 _remind_check("clearance tasks", _clearance_tasks, "remind_clearance_tasks", _hr_offboarding),
                 _run_clearance_reminders),
        StepSpec("remind_probation_reviewers", "Remind reviewers of overdue probation reviews", OUTWARD,
                 _remind_check("probation reviews", _probation_reviews, "remind_probation_reviewers", _hr_probation),
                 _run_probation_reminders),
    ),
    notes=_reminder_notes,
)


# ── escalate_delays ──────────────────────────────────────────────────────────────────────────────────────────────────

def _delayed(db, actor, org_id: int) -> list[Item]:
    cutoff = _today() - dt.timedelta(days=ESCALATE_AFTER_DAYS - 1)      # due before this: overdue by ESCALATE_AFTER_DAYS+
    items: list[Item] = []
    if _hr_onboarding(db, actor):
        items += _onboarding_tasks(db, org_id, cutoff)
    if _hr_offboarding(db, actor):
        items += _clearance_tasks(db, org_id, cutoff)
    if _hr_probation(db, actor):
        items += _probation_reviews(db, org_id, cutoff)
    return items


def _escalation(db, actor, org_id: int) -> tuple[dict[int, list[Item]], list[Item], list[Item]]:
    """({manager id: items}, escalated in the last week, cannot be escalated: no owner, or the owner has no manager)."""
    from app.modules.employee.models import Employee
    items = _delayed(db, actor, org_id)
    done = {kind: _recent(db, org_id, ("escalate_overdue",), f"escalated_{kind}_ids", ESCALATE_EVERY) for kind in KINDS}
    owners = {e.id: e for e in db.query(Employee).filter(Employee.organization_id == org_id,
                                                         Employee.id.in_({i.owner_id for i in items if i.owner_id}))} if items else {}
    active = _active_ids(db, org_id, [o.reporting_manager_id for o in owners.values()])
    to: dict[int, list[Item]] = {}
    recent, stuck = [], []
    for i in items:
        if i.id in done[i.kind]:
            recent.append(i)
            continue
        owner = owners.get(i.owner_id)
        manager = owner.reporting_manager_id if owner is not None else None
        if not manager or manager not in active or manager in (i.owner_id, i.subject_id):
            stuck.append(i)
        elif sum(len(v) for v in to.values()) < MAX_PER_RUN:
            to.setdefault(manager, []).append(i)
    return to, recent, stuck


def _check_escalate(db, actor, org) -> StepCheck:
    to, recent, stuck = _escalation(db, actor, org.id)
    n = sum(len(v) for v in to.values())
    if n:
        return StepCheck(True, f"Tell {_plural(len(to), 'manager')} about {_plural(n, 'item')} overdue by "
                               f"{ESCALATE_AFTER_DAYS} days or more in their team")
    if stuck:
        return StepCheck(False, "Nothing can be sent to a manager: see the notes for the work only you can follow up")
    if recent:
        return StepCheck(False, "Every item overdue by 3 days or more was escalated in the last 7 days")
    return StepCheck(False, f"Nothing is overdue by {ESCALATE_AFTER_DAYS} days or more")


def _run_escalate(db, actor, org, key) -> dict:
    from app.modules.employee.models import Employee
    to, _, _ = _escalation(db, actor, org.id)
    today = _today()
    owners = _people(db, [i.owner_id for items in to.values() for i in items])
    sent: dict[str, list[int]] = {f"escalated_{kind}_ids": [] for kind in KINDS}
    for manager, items in to.items():
        lines = [f"“{i.title}” ({_name(owners.get(i.owner_id))}, {(today - i.due).days} days overdue)" for i in items[:SHOW]]
        more = f" and {len(items) - SHOW} more" if len(items) > SHOW else ""
        _notify_text(db, org.id, [manager], "Overdue work in your team",
                     f"{_plural(len(items), 'item')} in your team {'is' if len(items) == 1 else 'are'} overdue: "
                     + "; ".join(lines) + more + ". Please follow up.", "/employee/ess", "hr")
        for i in items:
            sent[f"escalated_{i.kind}_ids"].append(i.id)
    db.commit()
    return {**sent, "managers": sorted(to)}


def _escalation_notes(db, actor, org) -> list[str]:
    _, _, stuck = _escalation(db, actor, org.id)
    if not stuck:
        return []
    return [f"{_plural(len(stuck), 'item')} overdue by {ESCALATE_AFTER_DAYS} days or more {'has' if len(stuck) == 1 else 'have'} "
            f"no manager to tell (no owner, or the owner has no active manager): {_more([i.title for i in stuck])}. "
            "Follow these up yourself."]


ESCALATE_DELAYS = GoalSpec(
    goal_id="escalate_delays", version="1", title="Escalate overdue work", subject_type="organization",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(StepSpec("escalate_overdue", "Tell managers about overdue work in their team", OUTWARD, _check_escalate, _run_escalate),),
    notes=_escalation_notes,
)


# ── chase_approvals ──────────────────────────────────────────────────────────────────────────────────────────────────

def _waiting_leave(db, actor, org_id: int) -> list:
    from app.modules.hr.models import LeaveRequest as L, RequestStatus
    if not _can(actor, "list", "leave_requests"):
        return []
    now, soon = _now(), _today() + dt.timedelta(days=2)
    rows = (db.query(L).filter(L.organization_id == org_id, L.status == RequestStatus.PENDING).order_by(L.start_date, L.id).all())
    return [r for r in rows if r.start_date <= soon or (r.created_at and now - r.created_at >= LEAVE_WAITING)]


def _leave_plan(db, actor, org_id: int) -> tuple[dict[int, list], list, list]:
    """({approver id: requests}, chased in the last day, requests only the requester can approve)."""
    from app.modules.hr import leave_notifications as LN
    rows = _waiting_leave(db, actor, org_id)
    done = _recent(db, org_id, ("remind_leave_approvers",), "reminded_ids", REMIND_EVERY)
    setting = LN._setting(db, org_id) if rows else None
    to: dict[int, list] = {}
    recent, only_you, seen = [], [], set()
    for r in rows:
        if r.id in done:
            recent.append(r)
            continue
        if len(seen) >= MAX_PER_RUN:
            break
        seen.add(r.id)
        ids = [i for i in LN.approver_ids(db, r, setting) if i != actor.id]
        if not ids:
            only_you.append(r)
        for i in ids:
            to.setdefault(i, []).append(r)
    return to, recent, only_you


def _check_leave(db, actor, org) -> StepCheck:
    if not _can(actor, "list", "leave_requests"):
        return StepCheck(False, "You can't see leave requests in Zoiko HR")
    to, recent, only_you = _leave_plan(db, actor, org.id)
    n = len({r.id for rs in to.values() for r in rs})
    if n:
        return StepCheck(True, f"Remind {_plural(len(to), 'approver')} about {_plural(n, 'leave request')} still waiting")
    if only_you:
        return StepCheck(False, f"{_plural(len(only_you), 'waiting leave request')} can only be approved by you: "
                                "open Leave → Leave Requests")
    if recent:
        return StepCheck(False, "The approvers of the waiting leave requests were reminded in the last 24 hours")
    return StepCheck(False, "No leave request has been waiting 2 days or starts within 2 days")


def _run_leave(db, actor, org, key) -> dict:
    to, _, _ = _leave_plan(db, actor, org.id)
    today = _today()
    for approver, rows in to.items():
        soon = sum(1 for r in rows if r.start_date <= today + dt.timedelta(days=2))
        _notify_text(db, org.id, [approver], "Leave requests waiting for you",
                     f"{_plural(len(rows), 'leave request')} {'is' if len(rows) == 1 else 'are'} waiting for your approval"
                     + (f" ({soon} start{'s' if soon == 1 else ''} within 2 days or already started)" if soon else "") + ".",
                     "/zoiko-hr/leave/requests", "leave")
    db.commit()
    return {"reminded_ids": sorted({r.id for rs in to.values() for r in rs}), "approvers": sorted(to)}


def _waiting_documents(db, actor, org_id: int) -> list:
    from app.modules.hr.models import ApprovalStepStatus, DocumentApprovalStep as S, HrDocument as D, HrDocumentStatus
    if not _can(actor, "list", "document_approval_steps"):
        return []
    cutoff = _now() - DOCUMENT_WAITING
    rows = (db.query(S, D).join(D, D.id == S.document_id)
            .filter(D.organization_id == org_id, D.is_deleted.is_(False), S.status == ApprovalStepStatus.PENDING,
                    D.status.notin_((HrDocumentStatus.APPROVED, HrDocumentStatus.REJECTED)), S.created_at <= cutoff)
            .order_by(S.created_at).all())
    seen, out = set(), []
    for step, doc in rows:
        if doc.id not in seen:
            seen.add(doc.id)
            out.append(doc)
    return out[:MAX_PER_RUN]


def _document_plan(db, actor, org_id: int) -> tuple[dict[int, list], list, list]:
    from app.modules.super_admin.admin_notifications import org_admin_user_ids
    docs = _waiting_documents(db, actor, org_id)
    done = _recent(db, org_id, ("remind_document_approvers",), "reminded_ids", REMIND_EVERY)
    admins = [i for i in org_admin_user_ids(db, org_id) if i != actor.id] if docs else []
    to: dict[int, list] = {}
    recent, only_you = [], []
    for d in docs:
        if d.id in done:
            recent.append(d)
            continue
        ids = [i for i in admins if i not in (d.employee_id, d.uploaded_by)]
        if not ids:
            only_you.append(d)
        for i in ids:
            to.setdefault(i, []).append(d)
    return to, recent, only_you


def _check_documents(db, actor, org) -> StepCheck:
    if not _can(actor, "list", "document_approval_steps"):
        return StepCheck(False, "You can't see document approvals in Zoiko HR")
    to, recent, only_you = _document_plan(db, actor, org.id)
    n = len({d.id for ds in to.values() for d in ds})
    if n:
        return StepCheck(True, f"Remind {_plural(len(to), 'reviewer')} about {_plural(n, 'document')} waiting for review "
                               "for a day or more")
    if only_you:
        return StepCheck(False, f"{_plural(len(only_you), 'waiting document')} can only be reviewed by you: "
                                "open Documents → Approval Workflow")
    if recent:
        return StepCheck(False, "The reviewers of the waiting documents were reminded in the last 24 hours")
    return StepCheck(False, "No document has been waiting for review for a day or more")


def _run_documents(db, actor, org, key) -> dict:
    to, _, _ = _document_plan(db, actor, org.id)
    for reviewer, docs in to.items():
        _notify_text(db, org.id, [reviewer], "Documents waiting for review",
                     f"{_plural(len(docs), 'document')} {'is' if len(docs) == 1 else 'are'} waiting for review in Approval "
                     "Workflow.", "/zoiko-hr/documents/approvals", "document")
    db.commit()
    return {"reminded_ids": sorted({d.id for ds in to.values() for d in ds}), "reviewers": sorted(to)}


def _approval_notes(db, actor, org) -> list[str]:
    out = []
    if _can(actor, "list", "offboarding_cases") and _entitled(db, org.id, "hr.lifecycle.offboarding"):
        from app.modules.hr.offboarding.models import OffboardingCase as C
        n = db.query(C).filter(C.organization_id == org.id, C.status == "submitted").count()
        if n:
            out.append(f"{_plural(n, 'exit request')} {'is' if n == 1 else 'are'} waiting for a decision in Offboarding → "
                       "Exit Cases. The Copilot does not chase or decide exits.")
    return out


CHASE_APPROVALS = GoalSpec(
    goal_id="chase_approvals", version="1", title="Chase pending approvals", subject_type="organization",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(
        StepSpec("remind_leave_approvers", "Remind approvers of waiting leave requests", OUTWARD, _check_leave, _run_leave),
        StepSpec("remind_document_approvers", "Remind reviewers of waiting documents", OUTWARD, _check_documents, _run_documents),
    ),
    notes=_approval_notes,
)


GOALS = {g.goal_id: g for g in (SEND_REMINDERS, ESCALATE_DELAYS, CHASE_APPROVALS)}
ORGANIZATION_GOALS = frozenset(GOALS)
