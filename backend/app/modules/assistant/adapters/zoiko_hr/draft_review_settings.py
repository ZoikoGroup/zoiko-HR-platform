"""Zoiko HR side of the D9 Legal review settings (assistant/drafting/legal_review.py): where the organization's choice is
stored (organization_configs through hr.work_settings) and who may read or change it. The assistant core reaches the
product only through this adapter."""
from __future__ import annotations


def get(db, organization_id: int, key: str):
    from app.modules.hr import work_settings
    return work_settings.get(db, organization_id, key)


def save(db, actor, values: dict) -> None:
    """Writes copilot.<key> settings (organization admins only; work_settings enforces it)."""
    from app.modules.hr import work_settings
    work_settings.save(db, actor, values, "copilot")


def require_hr(user) -> None:
    from app.modules.doc_templates import access
    access.require_hr(user)


def require_org_admin(user) -> None:
    from app.modules.doc_templates import access
    access.require_org_admin(user)
