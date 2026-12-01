"""
Who sees and changes which performance records (goals, KPIs, feedback, appraisals, dashboard, analytics):

* HR admin / organization admin: everyone in the organisation;
* a manager: themselves and their reporting chain (direct reports and one level below);
* anyone else: only themselves.

Changing someone's goals, KPIs or appraisals is for HR or that person's manager chain, never the person themselves — an
employee updates the progress of their own goals through My Performance and writes their own self-assessment.
"""
from typing import Optional

from fastapi import HTTPException


def is_hr(user) -> bool:
    from app.modules.doc_templates import access
    return access.is_hr(user)


def chain_ids(db, user) -> frozenset:
    from app.modules.doc_templates import access
    return access.chain_report_ids(db, user)


def visible_ids(db, user) -> Optional[list[int]]:
    """None = no limit (HR); otherwise the employee ids this person may see."""
    if is_hr(user):
        return None
    return sorted({user.id, *chain_ids(db, user)})


def _in_org(db, user, employee_id: Optional[int]) -> bool:
    """An id from another organisation is never ours to see or change, even for HR."""
    if employee_id is None:
        return False
    from app.modules.employee.models import Employee
    return db.query(Employee.id).filter(Employee.id == employee_id,
                                        Employee.organization_id == user.organization_id).first() is not None


def can_see(db, user, employee_id: Optional[int]) -> bool:
    if not _in_org(db, user, employee_id):
        return False
    ids = visible_ids(db, user)
    return ids is None or employee_id in ids


def can_manage(db, user, employee_id: Optional[int]) -> bool:
    """HR, or the person's manager chain — never the person themselves, never another organisation."""
    if not _in_org(db, user, employee_id) or employee_id == user.id and not is_hr(user):
        return False
    return is_hr(user) or employee_id in chain_ids(db, user)


def require_see(db, user, employee_id) -> None:
    if not can_see(db, user, employee_id):
        raise HTTPException(404, "Not found")


def require_manage(db, user, employee_id) -> None:
    if not can_manage(db, user, employee_id):
        raise HTTPException(403, "Only HR or this person's manager can do this.")


def list_scope(db, user, employee_id: Optional[int]) -> tuple[Optional[int], Optional[list[int]]]:
    """(employee_id, employee_ids) for a list query: a filter to someone outside the caller's view is a 404."""
    if employee_id is not None:
        require_see(db, user, employee_id)
        return employee_id, None
    return None, visible_ids(db, user)
