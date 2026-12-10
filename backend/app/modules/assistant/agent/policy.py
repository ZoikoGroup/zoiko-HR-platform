"""M6 workflow agent: who may use it, and is it switched on. Deny overrides allow; anything unknown denies.

Order: action kill switch (platform, then organization) -> environment release -> organization opt-in -> role.
The same ACTION_KILL_SWITCH that stops every Copilot action (leave booking) stops the agent, including a plan that is
running: the run checks this again before every step.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.modules.assistant.models import ChatOperationalControl, ControlType

HR_ROLES = frozenset({"admin", "hr_admin"})


def role_of(user) -> str:
    r = getattr(user, "role", None)
    return getattr(r, "value", str(r)) if r is not None else ""


def _control_on(db: Session, organization_id: int | None, ct: ControlType) -> bool:
    q = db.query(ChatOperationalControl).filter(ChatOperationalControl.control_type == ct)
    q = q.filter(ChatOperationalControl.organization_id == organization_id) if organization_id is not None \
        else q.filter(ChatOperationalControl.organization_id.is_(None))
    row = q.first()
    return bool(row and row.is_enabled)


def denial(db: Session, organization_id: int, user=None) -> str | None:
    """None when the agent may be used, otherwise the reason code."""
    if _control_on(db, None, ControlType.ACTION_KILL_SWITCH) or \
            _control_on(db, organization_id, ControlType.ACTION_KILL_SWITCH):
        return "AGENT_SWITCHED_OFF"
    if not settings.COPILOT_AGENT_RELEASED:
        return "AGENT_NOT_RELEASED"
    if not _control_on(db, organization_id, ControlType.AGENT_ENABLED):
        return "AGENT_NOT_ENABLED"
    if user is not None:
        if role_of(user) not in HR_ROLES or getattr(user, "organization_id", None) != organization_id:
            return "ROLE_NOT_PERMITTED"
        from app.modules.assistant import guardrails
        if guardrails.is_employee_processing_restricted(db, user.id):
            return "ROLE_NOT_PERMITTED"
    return None
