"""D9 effective policy (IMP-02): deny overrides allow; anything unknown denies.

Order: platform/organization kill switch -> environment release -> organization opt-in -> role -> person restriction.
Only HR (organization admin, HR admin) may create, review or hand off drafts; employees and managers never reach drafting.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.modules.assistant.models import ChatOperationalControl, ControlType

HR_ROLES = frozenset({"admin", "hr_admin"})

LABEL = "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE"
LABEL_DETAIL = ("Review all facts, terms, applicable law and company policies before approval. "
                "This draft does not constitute legal advice or an employment decision.")


class DraftingUnavailable(PermissionError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def role_of(user) -> str:
    r = getattr(user, "role", None)
    return getattr(r, "value", str(r)) if r is not None else ""


def is_hr(user) -> bool:
    return role_of(user) in HR_ROLES


def _control_on(db: Session, organization_id: int | None, ct: ControlType) -> bool:
    q = db.query(ChatOperationalControl).filter(ChatOperationalControl.control_type == ct)
    q = q.filter(ChatOperationalControl.organization_id == organization_id) if organization_id is not None \
        else q.filter(ChatOperationalControl.organization_id.is_(None))
    row = q.first()
    return bool(row and row.is_enabled)


def denial(db: Session, organization_id: int, user=None) -> str | None:
    """None when drafting may be used, otherwise the reason code (never shown with policy details)."""
    if _control_on(db, None, ControlType.DRAFTING_KILL_SWITCH) or \
            _control_on(db, organization_id, ControlType.DRAFTING_KILL_SWITCH):
        return "DRAFTING_SWITCHED_OFF"
    if not settings.COPILOT_DRAFTING_RELEASED:
        return "DRAFTING_NOT_RELEASED"
    if not _control_on(db, organization_id, ControlType.DRAFTING_ENABLED):       # organization-level opt-in only
        return "DRAFTING_NOT_ENABLED"
    if user is not None:
        if not is_hr(user) or getattr(user, "organization_id", None) != organization_id:
            return "ROLE_NOT_PERMITTED"
    return None


def require(db: Session, organization_id: int, user) -> None:
    code = denial(db, organization_id, user)
    if code:
        raise DraftingUnavailable(code)


def capabilities(db: Session, organization_id: int, user) -> dict:
    from app.modules.assistant.drafting import registry
    code = denial(db, organization_id, user)
    return {
        "enabled": code is None,
        "reason": code,
        "label": LABEL,
        "types": [{"type_id": t.type_id, "title": t.title, "needs_subject": t.needs_subject,
                   "editable_slots": list(t.editable_slots)} for t in registry.category_a()] if code is None else [],
    }
