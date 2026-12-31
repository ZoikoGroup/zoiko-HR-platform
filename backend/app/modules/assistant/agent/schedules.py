"""Scheduled follow-ups: the workflow agent sends reminders (and, if chosen, escalates delays or chases approvals) by
itself once a day, at the hour the organization picked, in the organization's own time zone.

Turning a schedule on is the confirmation. Each run builds the same plan the chat builds, confirms every step that is
needed (outward steps included) and runs it, as the admin who turned the schedule on and only while that person may
still use the agent: agent switched off, actions switched off, the person no longer an HR admin or org admin, or no
longer active, and the run is skipped and says why. The goals' own limits still hold (a reminder at most once a day per
item, an escalation at most once a week). Every run is an ordinary plan, audited and listed like any other.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.core.privacy import context as privacy_ctx

logger = logging.getLogger("zoiko.assistant.agent.schedules")

INTERVAL_MINUTES = 15
# the follow-up tasks a schedule may run, in the order the settings show them
SCHEDULABLE = ("send_reminders", "escalate_delays", "chase_approvals")
LABELS = {"send_reminders": "Send reminders for overdue work",
          "escalate_delays": "Escalate work 3 or more days overdue to the owner's manager",
          "chase_approvals": "Remind approvers about pending leave and document approvals"}
NOT_RUN = {"AGENT_SWITCHED_OFF": "Not run: Copilot actions are switched off.",
           "AGENT_NOT_RELEASED": "Not run: the workflow agent is not available on this server.",
           "AGENT_NOT_ENABLED": "Not run: \u201cAllow the Copilot to run confirmed workflow steps\u201d is off.",
           "ROLE_NOT_PERMITTED": "Not run: the admin who turned this on can no longer use the workflow agent. "
                                 "Turn it off and on again to run it as yourself.",
           "RUN_AS_MISSING": "Not run: the admin who turned this on is no longer active. "
                             "Turn it off and on again to run it as yourself."}


class ScheduleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _zone(name: str | None) -> dt.tzinfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return dt.timezone.utc


def local_now(db: Session, organization_id: int, now: Optional[dt.datetime] = None) -> dt.datetime:
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.astimezone(_zone(ADAPTER.organization_timezone(db, organization_id)))


def _rows(db: Session, organization_id: int) -> dict:
    from app.modules.assistant.models import ChatAgentSchedule
    return {r.goal_id: r for r in db.query(ChatAgentSchedule).filter(ChatAgentSchedule.organization_id == organization_id)}


def _person(db: Session, employee_id: int | None):
    from app.modules.employee.models import Employee
    return db.query(Employee).filter(Employee.id == employee_id).first() if employee_id else None


def _name(person) -> str | None:
    if person is None:
        return None
    return " ".join(p for p in (getattr(person, "first_name", None), getattr(person, "last_name", None)) if p) or None


def listing(db: Session, organization_id: int) -> dict:
    """The organization's schedules for the settings screen (every schedulable task, off when never set)."""
    rows = _rows(db, organization_id)
    tz = local_now(db, organization_id).tzname()
    out = []
    for goal_id in SCHEDULABLE:
        r = rows.get(goal_id)
        out.append({"goal_id": goal_id, "label": LABELS[goal_id],
                    "is_enabled": bool(r and r.is_enabled), "run_hour": r.run_hour if r else 9,
                    "weekdays_only": r.weekdays_only if r else True,
                    "run_as": _name(_person(db, r.run_as_id)) if r else None,
                    "last_run_on": r.last_run_on.isoformat() if r and r.last_run_on else None,
                    "last_plan_id": r.last_plan_id if r else None,
                    "last_outcome": r.last_outcome if r else None})
    from app.modules.assistant.adapters.zoiko_hr import daily_brief
    return {"timezone": tz, "schedules": [daily_brief.listing(db, organization_id)] + out}


def update(db: Session, actor, goal_id: str, *, is_enabled: bool, run_hour: int, weekdays_only: bool) -> dict:
    """Turn a schedule on or off, or change its time. Turning it on (or changing it while on) makes the person doing it the
    one it runs as, so they must be able to use the agent now."""
    from app.modules.assistant import audit_service
    from app.modules.assistant.agent import policy
    from app.modules.assistant.models import ChatAgentSchedule
    from app.modules.assistant.adapters.zoiko_hr import daily_brief
    if goal_id not in (*SCHEDULABLE, daily_brief.GOAL_ID):
        raise ScheduleError(404, "GOAL_NOT_SCHEDULABLE", "That task can't be scheduled.")
    if not 0 <= int(run_hour) <= 23:
        raise ScheduleError(422, "VALIDATION_FAILED", "Choose an hour from 0 to 23.")
    if goal_id == daily_brief.GOAL_ID:          # each person's own open work: no plan is run, so no agent permission needed
        return daily_brief.update(db, actor, is_enabled=is_enabled, run_hour=run_hour, weekdays_only=weekdays_only)
    org = actor.organization_id
    if is_enabled:
        code = policy.denial(db, org, actor)
        if code:
            raise ScheduleError(409, code, NOT_RUN.get(code, NOT_RUN["ROLE_NOT_PERMITTED"]).replace("Not run: ", ""))
    row = _rows(db, org).get(goal_id)
    if row is None:
        row = ChatAgentSchedule(organization_id=org, goal_id=goal_id)
        db.add(row)
    row.is_enabled, row.run_hour, row.weekdays_only = bool(is_enabled), int(run_hour), bool(weekdays_only)
    row.updated_by = actor.id
    if is_enabled:
        row.run_as_id = actor.id
        local = local_now(db, org)
        if local.hour >= row.run_hour and row.last_run_on != local.date():
            # turned on (or moved) after today's hour: the first run is the next one, not straight away
            row.last_run_on, row.last_outcome = local.date(), "Turned on; the first run is at the next scheduled time."
    db.flush()
    audit_service.record(db, org, "agent_schedule_changed", "chat_agent_schedule", row.id, actor.id,
                         {"goal_id": goal_id, "is_enabled": row.is_enabled, "run_hour": row.run_hour,
                          "weekdays_only": row.weekdays_only})
    db.commit()
    return next(s for s in listing(db, org)["schedules"] if s["goal_id"] == goal_id)


def is_due(row, local: dt.datetime) -> bool:
    if not row.is_enabled or local.hour < row.run_hour:
        return False
    if row.weekdays_only and local.weekday() >= 5:
        return False
    return row.last_run_on != local.date()


def _outcome(db: Session, plan) -> str:
    from app.modules.assistant.agent import service
    if plan.state == service.COMPLETED and plan.stop_code == "NOTHING_TO_DO":
        return "Nothing needed doing."
    if plan.state == service.BLOCKED:
        return "Nothing could run; open the plan to see why."
    done = [s for s in service.steps_of(db, plan) if s.state == service.S_DONE]
    items = sum(len(v) for s in done for k, v in (s.result or {}).items() if k.endswith("_ids") and isinstance(v, list))
    if plan.state == service.STOPPED:
        return f"Stopped part-way ({items} item(s) followed up)."
    if plan.state in (service.PARTIAL, service.FAILED):
        return f"Some steps did not complete ({items} item(s) followed up); open the plan to see which."
    return f"Followed up {items} item(s)." if items else "Done; nothing was due today."


# an admin on leave still has their reminders sent; one who left, or is suspended or locked out, does not
_ACTING_STATUSES = frozenset({"active", "on_leave", "password_reset_required"})


def _can_act(person) -> bool:
    if person is None or getattr(person, "is_active", True) is False:
        return False
    status = getattr(person, "status", None)
    return str(getattr(status, "value", status) or "active").lower() in _ACTING_STATUSES


def run_one(db: Session, row, local_date: dt.date) -> str:
    """Build, confirm and run today's plan for one schedule. Records the outcome on the schedule and returns it."""
    from app.modules.assistant.agent import policy, service
    actor = _person(db, row.run_as_id)
    code = "RUN_AS_MISSING" if not _can_act(actor) else policy.denial(db, row.organization_id, actor)
    plan = None
    if code is None:
        plan = service.create(db, actor, goal_id=row.goal_id, subject_id=row.organization_id,
                              idempotency_key=f"schedule-{row.goal_id}-{local_date.isoformat()}")
        if plan.state == service.PROPOSED:
            needed = [s for s in service.steps_of(db, plan) if s.state == service.S_PROPOSED]
            from app.modules.assistant.agent import registry
            plan = service.confirm(db, actor, plan.id, fingerprint=plan.fingerprint, steps=[s.step_id for s in needed],
                                   outward_confirmed=[s.step_id for s in needed if s.kind == registry.OUTWARD])
            service._audit(db, plan, "agent_plan_scheduled", actor.id, schedule_id=row.id)
            db.commit()
            plan = service.run(db, actor, plan.id)
        outcome = _outcome(db, plan)
    else:
        outcome = NOT_RUN.get(code, NOT_RUN["ROLE_NOT_PERMITTED"])
    row.last_run_on, row.last_outcome = local_date, outcome[:300]
    row.last_plan_id = plan.id if plan is not None else row.last_plan_id
    db.commit()
    return outcome


def run_due_job(session_factory=None, now: Optional[dt.datetime] = None) -> Optional[int]:
    """Every schedule that is due, organization by organization, each in its own tenant context; one failing does not
    stop the others. Returns how many ran (None if the job itself failed)."""
    from app.modules.assistant.models import ChatAgentSchedule
    if session_factory is None:
        from app.database import SessionLocal as session_factory
    db = session_factory()
    try:
        ran = 0
        rows = db.query(ChatAgentSchedule).filter(ChatAgentSchedule.is_enabled.is_(True),
                                                   ChatAgentSchedule.goal_id.in_(SCHEDULABLE)).all()
        for org in sorted({r.organization_id for r in rows}):
            try:
                with privacy_ctx.tenant_context(org, None):
                    local = local_now(db, org, now)
                    for row in [r for r in rows if r.organization_id == org]:
                        if is_due(row, local):
                            logger.info("[agent schedules] org %s %s: %s", org, row.goal_id, run_one(db, row, local.date()))
                            ran += 1
            except Exception:
                db.rollback()
                logger.exception("scheduled follow-ups failed for organization %s", org)
        return ran
    except Exception:
        db.rollback()
        logger.exception("scheduled follow-ups job failed")
        return None
    finally:
        db.close()


def register(scheduler) -> None:
    scheduler.add_job(privacy_ctx.scheduled(run_due_job, reason="scheduled job: visits every organization"),
                      "interval", minutes=INTERVAL_MINUTES, id="copilot_agent_schedules",
                      name="Copilot: scheduled reminders, escalations and approval chasing", replace_existing=True,
                      coalesce=True, max_instances=1, misfire_grace_time=600)
