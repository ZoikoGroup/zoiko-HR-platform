"""M7.1: the "coordinate the offboarding for <leaver>" goal for the workflow agent (assistant/agent).

Only for an exit HR has already approved (or one past its last working day). Approving an exit already creates the
clearance tasks, lists the assets, sends the exit interview and issues the acknowledgement (offboarding.service._approve),
and a nightly job reminds owners of overdue tasks (offboarding.jobs). The agent therefore does only what is left:

  refresh_assets             assets assigned since the exit was approved, added to the return list (sync_assets)
  chase_overdue              remind the owners of overdue clearance tasks now: outward; at most once a day per task
                             (the same notification the nightly job sends)
  send_exit_interview        when it was not sent (setting off, or an exit type it is not sent for): outward
  send_document_link         after the last day, e-mail the leaver a fresh link to issued exit documents whose link is
                             missing or expired (offboarding.documents.send_link): outward
  prepare_experience_letter  an AI-assisted DRAFT (D9 drafting service, all of its checks), reviewed and approved in
                             AI Drafts by someone else; never issued by the agent

It never starts, approves, rejects or cancels an exit, stops access, touches the settlement, issues a letter or closes
the case, and never reads the reason for leaving or exit-interview answers. What needs a person is listed in the plan's
notes (unowned tasks, access, settlement, what blocks closing).
"""
from __future__ import annotations

import datetime as dt

from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.agent.registry import INTERNAL, OUTWARD, GoalSpec, PlanBlocked, StepCheck, StepSpec

ACTIVE = ("approved", "exited")                  # an exit HR approved, before or after the last day
NO_LETTERS = ("death_in_service",)               # no interview, letters or links for this exit type
CHASE_EVERY = dt.timedelta(days=1)               # decision 4: at most one Copilot reminder a day per task
_DEAD_DRAFT = ("failed", "canceled", "expired", "rejected")


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _today() -> dt.date:
    from app.modules.hr.offboarding import service as svc
    return svc.today()


def _refusal(exc) -> str:
    from app.modules.assistant.adapters.zoiko_hr.agent_onboarding import _refusal as text
    return text(exc)


def _product_call(fn, *args, **kwargs):
    """Run an offboarding service call; a refusal (4xx) becomes ActionRefused with the product's own message."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        if getattr(e, "status_code", 500) < 500:
            raise ActionRefused(_refusal(e)) from e
        raise


# ── subject ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _employee(db, case):
    from app.modules.employee.models import Employee
    return db.get(Employee, case.employee_id)


def _name(db, case) -> str:
    from app.modules.hr.offboarding import service as svc
    return svc.name_of(_employee(db, case))


def _resolve(db, actor, case_id: int):
    from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _entitled
    from app.modules.hr.offboarding.models import OffboardingCase
    if not _entitled(db, actor.organization_id, "hr.lifecycle.offboarding"):
        raise PlanBlocked("FEATURE_NOT_IN_PLAN", "Offboarding is not part of your organization's plan.", status=403)
    if not _allowed(actor, "list", "offboarding_cases"):
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    case = (db.query(OffboardingCase)
            .filter(OffboardingCase.id == case_id, OffboardingCase.organization_id == actor.organization_id).first())
    if case is None:
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    if case.status not in ACTIVE:
        raise PlanBlocked("EXIT_NOT_APPROVED", _not_active_text(_name(db, case), case.status))
    return case


def _not_active_text(name: str, status: str) -> str:
    if status == "submitted":
        return (f"{name}'s exit is waiting for a decision. Approve or reject it in Offboarding → Exit Cases first; "
                "the Copilot does not decide exits.")
    return f"{name}'s exit is {status}, so there is nothing left to coordinate."


def _label(case) -> str:
    from sqlalchemy.orm import object_session
    db = object_session(case)
    who = _name(db, case) if db is not None else "the leaver"
    return f"{who} (exit {case.case_number})"


def _snapshot(db, actor, case) -> dict:
    """What the plan depends on: if any of this changes before confirmation, the plan is rebuilt."""
    return {"status": case.status, "exit_type": case.exit_type, "last_working_day": case.last_working_day,
            "employee_id": case.employee_id, "access_revoked_at": case.access_revoked_at}


def find(db, organization_id: int, name: str):
    """The one leaver of this organization the name points to: (case id, None) or (None, what to say)."""
    from sqlalchemy import func

    from app.modules.employee.models import Employee as E
    from app.modules.hr.offboarding.models import OPEN_STATUSES, OffboardingCase as C
    n = (name or "").strip().lower()
    full = func.lower(func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, ""))
    q = (db.query(C, E).join(E, E.id == C.employee_id)
         .filter(C.organization_id == organization_id, E.organization_id == organization_id, C.status.in_(OPEN_STATUSES)))
    hits = q.filter(full == n).all() or q.filter(full.like(n + "%")).all()
    if not hits:
        return None, (f"I couldn't find anyone called \"{name}\" with an exit in progress. "
                      "Check the name in Offboarding → Exit Cases.")
    if len(hits) > 1:
        listed = "; ".join(f"{e.first_name} {e.last_name or ''}".strip() + f" ({c.case_number})" for c, e in hits[:6])
        return None, f"More than one person with an exit in progress matches \"{name}\": {listed}. Ask again with the full name."
    case, emp = hits[0]
    if case.status not in ACTIVE:
        return None, _not_active_text(" ".join(p for p in (emp.first_name, emp.last_name) if p), case.status)
    return case.id, None


# ── steps ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _unlisted_assets(db, case) -> list:
    from app.modules.hr.models import Asset, AssetStatus
    from app.modules.hr.offboarding.models import OffboardingAssetReturn as R
    have = {a for (a,) in db.query(R.asset_id).filter(R.case_id == case.id)}
    rows = db.query(Asset).filter(Asset.organization_id == case.organization_id, Asset.employee_id == case.employee_id,
                                  Asset.status == AssetStatus.ASSIGNED).all()
    return [a for a in rows if not getattr(a, "is_deleted", False) and a.id not in have]


def _check_assets(db, actor, case) -> StepCheck:
    missing = _unlisted_assets(db, case)
    if not missing:
        return StepCheck(False, "Every asset assigned to the leaver is on the return list")
    return StepCheck(True, f"Add {len(missing)} asset(s) assigned since the exit was approved to the return list")


def _run_assets(db, actor, case, key) -> dict:
    from app.modules.hr.offboarding import service as svc
    added = _product_call(svc.sync_assets, db, case)
    db.commit()
    return {"assets_added": added}


def _overdue(db, case) -> tuple[list, list, list]:
    """(to chase, reminded in the last day, with no owner): open clearance tasks past their due date."""
    from app.modules.hr.offboarding.models import OffboardingTask as T
    rows = (db.query(T).filter(T.case_id == case.id, T.organization_id == case.organization_id, T.status == "open",
                               T.due_date.isnot(None), T.due_date < _today()).order_by(T.due_date, T.id).all())
    now = _now()
    unowned = [t for t in rows if not t.assignee_id]
    recent = [t for t in rows if t.assignee_id and t.reminded_at and now - t.reminded_at < CHASE_EVERY]
    chase = [t for t in rows if t.assignee_id and t not in recent]
    return chase, recent, unowned


def _check_chase(db, actor, case) -> StepCheck:
    chase, recent, unowned = _overdue(db, case)
    if chase:
        people = len({t.assignee_id for t in chase})
        return StepCheck(True, f"Remind {people} person(s) about {len(chase)} overdue clearance task(s)")
    if unowned:
        return StepCheck(True, "Remind the owners of overdue clearance tasks",
                         unavailable=f"{len(unowned)} overdue task(s) have no owner. Assign them in Offboarding → Exit Cases.")
    if recent:
        return StepCheck(False, "The owners of the overdue tasks were reminded in the last 24 hours")
    return StepCheck(False, "No clearance task is overdue")


def _run_chase(db, actor, case, key) -> dict:
    from app.modules.hr.offboarding import service as svc
    chase, _, _ = _overdue(db, case)
    now = _now()
    for t in chase:
        link = "/employee/ess/exit/tasks" if t.assignee_id == case.employee_id else "/employee/ess/offboarding-tasks"
        svc._notify(db, case.organization_id, t.assignee_id, "offboarding.task_overdue", link, title=t.title)
        t.reminded_at = now
    if chase:
        svc.log(db, case, actor.id, "reminders_sent", f"Reminder sent for {len(chase)} overdue task(s) (Copilot)", hr_only=True)
    db.commit()
    return {"reminded_task_ids": [t.id for t in chase]}


def _interview(db, case):
    from app.modules.hr.offboarding.models import OffboardingInterview
    return db.query(OffboardingInterview).filter(OffboardingInterview.case_id == case.id).first()


_INTERVIEW_DONE = {"sent": "The exit interview was already sent", "draft": "The leaver has started the exit interview",
                   "submitted": "The exit interview is already answered", "declined": "The leaver declined the exit interview"}


def _check_interview(db, actor, case) -> StepCheck:
    if case.exit_type in NO_LETTERS:
        return StepCheck(False, "There is no exit interview for this exit")
    iv = _interview(db, case)
    if iv is not None and iv.status in _INTERVIEW_DONE:
        when = f" on {iv.sent_at:%d %b %Y}" if iv.status == "sent" and iv.sent_at else ""
        return StepCheck(False, _INTERVIEW_DONE[iv.status] + when)
    return StepCheck(True, f"Send the exit interview to {_name(db, case)} (they are notified)")


def _run_interview(db, actor, case, key) -> dict:
    from app.modules.hr.offboarding import service as svc
    iv = _product_call(svc.send_interview, db, case, actor)
    return {"interview_id": iv.id}


def _docs_without_link(db, case) -> list:
    from app.modules.hr.offboarding.models import OffboardingDocument as D
    now = _now()
    docs = db.query(D).filter(D.case_id == case.id, D.revoked_at.is_(None)).all()
    return [d for d in docs if not d.access_expires_at or d.access_expires_at <= now]


def _check_link(db, actor, case) -> StepCheck:
    title = "E-mail the leaver a link to their exit documents"
    if case.exit_type in NO_LETTERS:
        return StepCheck(False, "Document links are not sent for this exit")
    if case.status != "exited":
        return StepCheck(False, "Until the last working day the leaver sees their documents in their own exit page")
    docs = _docs_without_link(db, case)
    if not docs:
        return StepCheck(False, "Every issued exit document already has a working link (or none is issued yet)")
    emp = _employee(db, case)
    if not (emp.personal_email or emp.email):
        return StepCheck(True, title, unavailable="The leaver has no e-mail address on their record.")
    names = ", ".join(d.title for d in docs[:4])
    return StepCheck(True, f"E-mail {_name(db, case)} a new download link for: {names}")


def _run_link(db, actor, case, key) -> dict:
    from app.modules.hr.offboarding import documents
    docs = _docs_without_link(db, case)
    sent = _product_call(documents.send_link, db, case, only=docs) if docs else 0
    return {"links_sent": sent}                                      # never the link itself


def _live_experience_letter(db, case) -> str | None:
    from app.modules.assistant.models import ChatDraft
    from app.modules.hr.offboarding.models import OffboardingDocument as D
    if db.query(D).filter(D.case_id == case.id, D.kind == "experience_letter", D.revoked_at.is_(None)).first():
        return "An experience letter is already issued for this exit"
    if (db.query(ChatDraft).filter(ChatDraft.organization_id == case.organization_id, ChatDraft.type_id == "experience_letter",
                                   ChatDraft.subject_employee_id == case.employee_id, ChatDraft.state.notin_(_DEAD_DRAFT))
            .first()):
        return "An experience letter draft is already in Documents → AI Drafts"
    return None


def _check_letter(db, actor, case) -> StepCheck:
    title = "Prepare an experience letter draft"
    if case.exit_type in NO_LETTERS:
        return StepCheck(False, "No experience letter for this exit")
    have = _live_experience_letter(db, case)
    if have:
        return StepCheck(False, have)
    from app.modules.assistant import draft_intents
    from app.modules.assistant.drafting import policy as drafting_policy, registry as drafting_registry, service as drafting
    code = drafting_policy.denial(db, actor.organization_id, actor)
    if code:
        return StepCheck(True, title, unavailable=draft_intents.refusal_text("POLICY_DENIED"))
    try:
        drafting._resolve_facts(db, actor.organization_id, drafting_registry.TYPES["experience_letter"], case.employee_id)
    except drafting.DraftError as e:
        return StepCheck(True, title, unavailable=draft_intents.refusal_text(e.code, e.fields))
    return StepCheck(True, "Prepare an experience letter draft in AI Drafts (someone else reviews and approves it; "
                           "it is not issued)")


def _run_letter(db, actor, case, key) -> dict:
    from app.modules.assistant import draft_intents
    from app.modules.assistant.drafting import service as drafting
    try:
        d = drafting.create(db, actor, type_id="experience_letter", subject_employee_id=case.employee_id,
                            purpose=f"Experience letter for exit {case.case_number}", idempotency_key=key[:100])
    except drafting.DraftError as e:
        db.rollback()
        if e.code == "DRAFT_EXISTS" and e.draft is not None:   # one is already open for this person: that one is the result
            return {"draft_id": e.draft.id}
        raise ActionRefused(draft_intents.refusal_text(e.code, e.fields)) from e
    if d.state == "failed":
        raise ActionRefused(f"The draft could not be prepared: {draft_intents.FAILURES.get(d.failure_code, d.failure_code)}.")
    return {"draft_id": d.id}


# ── what needs a person (listed in the plan, never done by the agent) ────────────────────────────────────────────────

_SETTLEMENT = {"draft": "being prepared", "approved": "approved, not paid yet", "paid": "paid",
               "not_applicable": "not applicable"}


def _notes(db, actor, case) -> list[str]:
    from app.modules.hr.offboarding import service as svc
    from app.modules.hr.offboarding.models import OffboardingSettlement, OffboardingTask as T
    out = []
    unowned = (db.query(T).filter(T.case_id == case.id, T.status == "open", T.assignee_id.is_(None)).count())
    if unowned:
        out.append(f"{unowned} open clearance task(s) have no owner: assign them in the exit case.")
    if not case.access_revoked_at:
        out.append(f"System access is still active (last working day {svc._fmt(case.last_working_day)}). "
                   "Stop it in the exit case when it is time.")
    st = db.query(OffboardingSettlement).filter(OffboardingSettlement.case_id == case.id).first()
    if st is None or st.status not in ("paid", "not_applicable"):
        out.append("Final settlement: " + (_SETTLEMENT.get(st.status, st.status) if st else "not started") + ".")
    if case.status == "exited":
        out += [f"Before closing: {b}" for b in svc.close_blockers(db, case)]
    return out


def screen(case) -> str:
    return f"/zoiko-hr/offboarding/cases/{case.id}"


COORDINATE_OFFBOARDING = GoalSpec(
    goal_id="coordinate_offboarding", version="1", title="Coordinate the offboarding", subject_type="offboarding_case",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(
        StepSpec("refresh_assets", "Update the asset return list", INTERNAL, _check_assets, _run_assets),
        StepSpec("chase_overdue", "Remind owners of overdue clearance tasks", OUTWARD, _check_chase, _run_chase),
        StepSpec("send_exit_interview", "Send the exit interview", OUTWARD, _check_interview, _run_interview),
        StepSpec("send_document_link", "E-mail the leaver their document link", OUTWARD, _check_link, _run_link),
        StepSpec("prepare_experience_letter", "Prepare an experience letter draft", INTERNAL, _check_letter, _run_letter),
    ),
    notes=_notes,
)

GOALS = {COORDINATE_OFFBOARDING.goal_id: COORDINATE_OFFBOARDING}
