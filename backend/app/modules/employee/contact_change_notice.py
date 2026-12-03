"""BUG-33: when an employee adds, edits or removes an emergency contact in their own profile, the organization's admins and
HR admins get an in-app notification naming the employee and what changed.

Privacy (ZHR-PRIV-001): the notification names the contact and WHICH fields changed (e.g. "phone, address"), never the
new phone number or address; the admin opens the employee's profile for those. It never breaks the save.
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko.notifications.profile")

FIELD_LABELS = {"name": "name", "relationship": "relationship", "primaryPhone": "phone", "alternatePhone": "alternate phone",
                "address": "address", "email": "email", "isPrimary": "primary contact"}
ADMIN_ROLES = ("admin", "hr_admin")


def _key(c: dict) -> str:
    return str(c.get("id")) if c.get("id") not in (None, "") else f"n:{(c.get('name') or '').strip().lower()}"


def _name(c: dict) -> str:
    return (c.get("name") or "a contact").strip()[:100]


def describe(before: Optional[list], after: Optional[list]) -> list[str]:
    """Plain sentences, one per change: "added John Sno", "removed Mary Lee", "updated John Sno (phone, address)"."""
    before = [c for c in (before or []) if isinstance(c, dict)]
    after = [c for c in (after or []) if isinstance(c, dict)]
    old = {_key(c): c for c in before}
    new = {_key(c): c for c in after}
    # a contact renamed in place keeps its position: pair what is left over by position so it reads as an edit
    gone = [k for k in old if k not in new]
    came = [k for k in new if k not in old]
    pairs = {}
    if not any(c.get("id") for c in before + after):
        for g, c in zip(sorted(gone, key=lambda k: before.index(old[k])), sorted(came, key=lambda k: after.index(new[k]))):
            if before.index(old[g]) == after.index(new[c]):
                pairs[g] = c
    out = []
    for k, c in new.items():
        if k in old:
            changed = [FIELD_LABELS.get(f, f) for f in FIELD_LABELS
                       if (old[k].get(f) or None) != (c.get(f) or None)]
            if changed:
                out.append(f"updated {_name(c)} ({', '.join(changed)})")
        elif k not in pairs.values():
            out.append(f"added {_name(c)}")
    for g, c in pairs.items():
        changed = [FIELD_LABELS.get(f, f) for f in FIELD_LABELS if (old[g].get(f) or None) != (new[c].get(f) or None)]
        out.append(f"updated {_name(new[c])} ({', '.join(changed)})")
    for k in gone:
        if k not in pairs:
            out.append(f"removed {_name(old[k])}")
    return out


def notify_admins(db: Session, employee, before: Optional[list], after: Optional[list]) -> int:
    """Tell the organization's active admins and HR admins (not the employee themselves). Returns how many were told."""
    changes = describe(before, after)
    if not changes or not getattr(employee, "organization_id", None):
        return 0
    try:
        from app.modules.employee.models import Employee, UserRole
        from app.modules.super_admin.admin_notifications import notify_users
        roles = [r for r in UserRole if getattr(r, "value", r) in ADMIN_ROLES]
        ids = [i for (i,) in db.query(Employee.id).filter(Employee.organization_id == employee.organization_id,
                                                          Employee.is_active.is_(True), Employee.role.in_(roles),
                                                          Employee.id != employee.id)]
        if not ids:
            return 0
        who = f"{employee.first_name or ''} {employee.last_name or ''}".strip() or "An employee"
        summary = "; ".join(changes)
        message = f"{who} {summary} in their emergency contacts."[:500]
        with db.begin_nested():
            notify_users(db, org_id=employee.organization_id, user_ids=ids, title="Emergency contact updated",
                         message=message, notification_type="employee",
                         link=f"/zoiko-hr/employee-management/employees/{employee.id}")
        db.commit()
        return len(ids)
    except Exception:
        logger.exception("emergency contact notice failed (org %s, employee %s)", getattr(employee, "organization_id", None),
                         getattr(employee, "id", None))
        try:
            db.rollback()
        except Exception:
            pass
        return 0
