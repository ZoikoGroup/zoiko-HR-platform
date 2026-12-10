"""
adapters/zoiko_hr/digest.py — the morning summary Mira pushes without being asked (AI-007; brief s.3D "proactive alerts").

Once a day, for each organization that has the assistant, each HR admin, organization admin and manager who has something that
needs them gets ONE in-app notification: how many things, in how many areas, pointing to the chat ("What needs to be done
next?"). It uses the same live, per-person-authorised records as the chat's opening card (adapter.work_items), so nobody is told
about anything they could not open themselves. Counts only: no names, dates or amounts travel in the notification.

Not sent: when there is nothing to do; to someone whose assistant processing is restricted; to someone who turned the digest
off (notification_preferences.assistant_digest = false); when the organization has switched the assistant off (plan gate); more
than once a day (an audit row marks each send).
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
RECIPIENT_ROLES = ("hr_admin", "admin", "manager")


def _opted_out(person) -> bool:
    prefs = getattr(person, "notification_preferences", None)
    return isinstance(prefs, dict) and prefs.get("assistant_digest") is False


def _sent_today(db: Session, organization_id: int, person_id: int, today: dt.date) -> bool:
    from app.modules.assistant.models import ChatAuditEvent as A
    start = dt.datetime.combine(today, dt.time.min)
    return db.query(A.id).filter(A.organization_id == organization_id, A.event_type == "daily_digest_sent",
                                 A.actor_employee_id == person_id, A.created_at >= start).first() is not None


def summary_for(db: Session, person) -> Optional[str]:
    """One line of counts for this person, or None when nothing needs them."""
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    sections = [s for s in ADAPTER.work_items(db, person, None) if s.items]
    total = sum(max(s.total, len(s.items)) for s in sections)
    if not total:
        return None
    late = sum(1 for s in sections if any(i.overdue for i in s.items))
    areas = len(sections)
    line = f"{total} thing{'s' if total != 1 else ''} need{'s' if total == 1 else ''} you across {areas} area{'s' if areas != 1 else ''}"
    return line + (f", {late} area{'s' if late != 1 else ''} overdue" if late else "")


def send_for_organization(db: Session, organization_id: int, today: Optional[dt.date] = None) -> int:
    from app.modules.assistant import audit_service, guardrails
    from app.modules.billing.entitlement_service import check_entitlement
    from app.modules.assistant.plan_gate import BLOCKING_STATES
    from app.modules.employee.models import Employee as E, UserRole
    from app.modules.hr.hr_notifications import notify_employee
    today = today or dt.date.today()
    try:
        if check_entitlement(db, organization_id, "hr.ai.navigation")["state"] in BLOCKING_STATES:
            return 0
    except Exception:                                       # noqa: BLE001 — no plan data: do not push anything
        return 0
    people = (db.query(E).filter(E.organization_id == organization_id, E.is_active.is_(True),
                                 E.role.in_([UserRole(r) for r in RECIPIENT_ROLES])).order_by(E.id).all())
    sent = 0
    for p in people:
        try:
            if _opted_out(p) or _sent_today(db, organization_id, p.id, today) \
                    or guardrails.is_employee_processing_restricted(db, p.id):
                continue
            line = summary_for(db, p)
            if not line:
                continue
            notify_employee(db, organization_id, [p.id], "assistant.daily_digest", link="/zoiko-hr/dashboard", title=line)
            audit_service.record(db, organization_id, "daily_digest_sent", "employee", p.id, p.id)
            db.commit()
            sent += 1
        except Exception:                                   # noqa: BLE001 — one person never stops the rest
            logger.exception("daily digest failed for employee %s", p.id)
            db.rollback()
    return sent


def daily_job() -> None:
    from app.database import SessionLocal
    from app.modules.hr.models import Organization, OrganizationStatus
    db = SessionLocal()
    try:
        total = 0
        for (oid,) in db.query(Organization.id).filter(Organization.status == OrganizationStatus.ACTIVE).all():
            total += send_for_organization(db, oid)
        if total:
            logger.info("[assistant] sent %d morning summaries", total)
    except Exception:
        logger.exception("assistant daily digest job failed")
    finally:
        db.close()
