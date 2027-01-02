"""Daily work notification: once a day, at the organization's chosen local hour, each person who has open work gets one
in-app notification that says how much, and opens the Copilot with the full list ("What needs my attention today?").

It is on unless an admin turns it off (Assistant Knowledge → Scheduled follow-ups), because it only tells people about
their own work: the same sections, with the same permissions, as the answer in the chat. Written from records, no model
call. The text holds counts only, never a name, a leave type or why someone is leaving. Nobody is notified who has
nothing to do, is on approved leave today, can't use the Copilot, or asked for their data not to be processed.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.core.privacy import context as privacy_ctx

logger = logging.getLogger("zoiko.assistant.daily_brief")

GOAL_ID = "daily_work_brief"
LABEL = "Tell each person about their open work for the day"
DEFAULT_HOUR = 9
WINDOW_HOURS = 4            # a server that was down at 09:00 still sends by 13:00, but never in the evening
LINK = "/shared/notifications?copilot=today"
FEATURE = "hr.ai.navigation"

_WORDS = {"onboarding": ("new hire needs action", "new hires need action"),
          "offboarding": ("exit needs action", "exits need action"),
          "approvals": ("type of approval waiting", "types of approvals waiting"),
          "probation": ("probation review due", "probation reviews due"),
          "assigned": ("task assigned to you", "tasks assigned to you"),
          "setup": ("onboarding setup step to finish", "onboarding setup steps to finish"),
          "copilot": ("Copilot item to finish", "Copilot items to finish"),
          "mine": ("personal to-do", "personal to-dos")}


def message(sections) -> Optional[str]:
    """"3 new hires need action (2 overdue), 1 task assigned to you." or None when there is nothing to do."""
    parts = []
    for s in sections:
        if not s.items:
            continue
        n = max(s.total, len(s.items))
        one, many = _WORDS.get(s.key, ("item", "items"))
        late = sum(1 for i in s.items if i.overdue)
        # an approvals item is one line per kind ("2 leave requests"), so its own count would mislead
        text = "approvals waiting for you" if s.key == "approvals" else f"{n} {one if n == 1 else many}"
        parts.append(text + (f" ({late} overdue)" if late and s.key != "approvals" else ""))
    if not parts:
        return None
    text = ", ".join(parts)
    return text[0].upper() + text[1:] + ". Open Mira to see the list."


def setting(db: Session, organization_id: int):
    from app.modules.assistant.models import ChatAgentSchedule
    return db.query(ChatAgentSchedule).filter(ChatAgentSchedule.organization_id == organization_id,
                                              ChatAgentSchedule.goal_id == GOAL_ID).first()


def listing(db: Session, organization_id: int) -> dict:
    r = setting(db, organization_id)
    return {"goal_id": GOAL_ID, "label": LABEL, "is_enabled": r.is_enabled if r else True,
            "run_hour": r.run_hour if r else DEFAULT_HOUR, "weekdays_only": r.weekdays_only if r else True,
            "run_as": None, "last_run_on": r.last_run_on.isoformat() if r and r.last_run_on else None,
            "last_plan_id": None, "last_outcome": r.last_outcome if r else None}


def update(db: Session, actor, *, is_enabled: bool, run_hour: int, weekdays_only: bool) -> dict:
    from app.modules.assistant import audit_service
    row = _row(db, actor.organization_id)
    row.is_enabled, row.run_hour, row.weekdays_only, row.updated_by = bool(is_enabled), int(run_hour), bool(weekdays_only), actor.id
    db.flush()
    audit_service.record(db, actor.organization_id, "agent_schedule_changed", "chat_agent_schedule", row.id, actor.id,
                         {"goal_id": GOAL_ID, "is_enabled": row.is_enabled, "run_hour": row.run_hour,
                          "weekdays_only": row.weekdays_only})
    db.commit()
    return listing(db, actor.organization_id)


def _row(db: Session, organization_id: int):
    from app.modules.assistant.models import ChatAgentSchedule
    row = setting(db, organization_id)
    if row is None:
        row = ChatAgentSchedule(organization_id=organization_id, goal_id=GOAL_ID, is_enabled=True, run_hour=DEFAULT_HOUR,
                                weekdays_only=True)
        db.add(row)
        db.flush()
    return row


def is_due(row, local: dt.datetime) -> bool:
    enabled, hour, weekdays = (row.is_enabled, row.run_hour, row.weekdays_only) if row else (True, DEFAULT_HOUR, True)
    if not enabled or not hour <= local.hour < hour + WINDOW_HOURS or (weekdays and local.weekday() >= 5):
        return False
    return row is None or row.last_run_on != local.date()


def _organization_allows(db: Session, organization_id: int) -> bool:
    """The same gates as the chat: the plan includes it and access isn't stopped for billing."""
    from app.core import org_access
    from app.modules.assistant.adapters.zoiko_hr.platform import DELINQUENCY_RESTRICTED, NOT_ENTITLED, check_entitlement
    if org_access.get_org_access(db, organization_id).evaluation_block_reason:
        return False
    return check_entitlement(db, organization_id, FEATURE)["state"] not in (NOT_ENTITLED, DELINQUENCY_RESTRICTED)


def _people(db: Session, organization_id: int, today: dt.date) -> list:
    from app.modules.employee.models import Employee, EmployeeStatus
    from app.modules.hr.models import LeaveRequest, RequestStatus
    away = {i for (i,) in db.query(LeaveRequest.employee_id).filter(
        LeaveRequest.organization_id == organization_id, LeaveRequest.status == RequestStatus.APPROVED,
        LeaveRequest.start_date <= today, LeaveRequest.end_date >= today)}
    rows = db.query(Employee.id).filter(Employee.organization_id == organization_id, Employee.is_active.is_(True),
                                        Employee.status == EmployeeStatus.ACTIVE).order_by(Employee.id).all()
    return [i for (i,) in rows if i not in away]


def run_for(db: Session, organization_id: int, today: dt.date) -> int:
    """Notify everyone in one organization who has open work. The day is recorded first, so a crash part-way never sends
    the same person a second one. Returns how many were notified."""
    from app.modules.assistant import guardrails
    from app.modules.assistant.adapters.zoiko_hr import work_items
    from app.modules.employee.models import Employee
    from app.modules.super_admin.admin_notifications import notify_users
    row = _row(db, organization_id)
    row.last_run_on, row.last_outcome = today, "Started."
    db.commit()
    sent = failed = 0
    if _organization_allows(db, organization_id):
        for person_id in _people(db, organization_id, today):
            try:
                if guardrails.is_employee_processing_restricted(db, person_id):
                    continue
                person = db.query(Employee).filter(Employee.id == person_id).first()
                text = message(work_items.collect(db, person, None, today))
                if text:
                    notify_users(db, org_id=organization_id, user_ids=[person_id], title="Your work today", message=text,
                                 notification_type="reminder", link=LINK, sender_name="Mira")
                    db.commit()
                    sent += 1
            except Exception:
                db.rollback()
                failed += 1
                logger.exception("daily work notification failed (org %s, employee %s)", organization_id, person_id)
        outcome = f"Told {sent} {'person' if sent == 1 else 'people'} about their open work." if sent else "Nobody had open work."
        if failed:
            outcome += f" {failed} could not be sent."
    else:
        outcome = "Not sent: the Copilot is not available on your organization's plan."
    row = _row(db, organization_id)
    row.last_outcome = outcome
    db.commit()
    return sent


def run_job(session_factory=None, now: Optional[dt.datetime] = None) -> Optional[int]:
    """Every active organization whose hour has come, each in its own tenant context; one failing never stops the rest."""
    from app.modules.assistant.agent.schedules import local_now
    from app.modules.hr.models import Organization, OrganizationStatus
    if session_factory is None:
        from app.database import SessionLocal as session_factory
    db = session_factory()
    try:
        total = 0
        orgs = [i for (i,) in db.query(Organization.id).filter(
            Organization.status.in_((OrganizationStatus.ACTIVE, OrganizationStatus.APPROVED))).order_by(Organization.id)]
        for org in orgs:
            try:
                with privacy_ctx.tenant_context(org, None):
                    local = local_now(db, org, now)
                    if is_due(setting(db, org), local):
                        total += run_for(db, org, local.date())
            except Exception:
                db.rollback()
                logger.exception("daily work notifications failed for organization %s", org)
        return total
    except Exception:
        db.rollback()
        logger.exception("daily work notification job failed")
        return None
    finally:
        db.close()


def register(scheduler) -> None:
    scheduler.add_job(privacy_ctx.scheduled(run_job, reason="scheduled job: visits every organization"),
                      "interval", minutes=15, id="copilot_daily_work_brief", name="Copilot: daily work notifications",
                      replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=600)
