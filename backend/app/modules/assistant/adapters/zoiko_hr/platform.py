"""
adapters/zoiko_hr/platform.py — the small Zoiko HR facts the assistant needs, behind the adapter (core/adapter split):

    entitlements   which plan features an organization has (billing), and the upgrade message
    knowledge      who a policy document is for (audience rules) and the legacy knowledge titles it replaces
    people         a manager's direct reports, the organization's name, who is alerted about Talk-to-HR tickets

The signed-in person's account (app.modules.employee: Employee, UserRole) is platform identity — every Zoiko product
has one — and the assistant may use it directly; HR's own structure built on it (reporting lines, admins to alert)
comes from here.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.modules.billing.entitlement_service import DELINQUENCY_RESTRICTED, NOT_ENTITLED, check_entitlement  # noqa: F401
from app.modules.employee.models import Employee, UserRole


# ── entitlements ─────────────────────────────────────────────────────────────────────────────────────────────────────
def upgrade_message(feature_key: str, state: str, required_plan) -> tuple[str, str]:
    """(the upgrade URL, the user-facing message) for a feature the plan leaves out."""
    from app.modules.billing.plan_baseline import UPGRADE_URL, not_entitled_message
    return UPGRADE_URL, not_entitled_message(feature_key, state, required_plan)


# ── knowledge rules ──────────────────────────────────────────────────────────────────────────────────────────────────
def legacy_kb_titles() -> dict:
    from app.modules.hr.policy_documents import LEGACY_KB_TITLES
    return LEGACY_KB_TITLES


def audience_includes(employee, audience) -> bool:
    from app.modules.hr.policy_documents import audience_includes as _audience_includes
    return _audience_includes(employee, audience)


# ── people ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def team_members(db: Session, manager) -> list:
    """Direct reports only (the reporting line), in the manager's organization."""
    return (
        db.query(Employee)
        .filter(Employee.reporting_manager_id == manager.id, Employee.organization_id == manager.organization_id)
        .order_by(Employee.first_name)
        .all()
    )


def reporting_chain(db: Session, manager) -> list:
    """Everyone who reports to `manager`, directly or through other managers: the same team the platform's own
    screens give a manager (leave, time, lifecycle and compensation use doc_templates.access.report_ids). Active
    employees only. Empty for anyone who is not a manager."""
    from app.modules.doc_templates import access
    ids = access.report_ids(db, manager)
    if not ids:
        return []
    from app.modules.employee.models import EmployeeStatus
    return (db.query(Employee)
            .filter(Employee.organization_id == manager.organization_id, Employee.id.in_(list(ids)),
                    Employee.status == EmployeeStatus.ACTIVE)
            .order_by(Employee.first_name).all())


def organization_name(db: Session, organization_id: int):
    from app.modules.hr.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return org


def ticket_admins(db: Session, organization_id: int) -> list:
    """Who is told about a new Talk-to-HR ticket: the organization's admins and HR admins."""
    return (
        db.query(Employee)
        .filter(Employee.organization_id == organization_id, Employee.role.in_([UserRole.ADMIN, UserRole.HR_ADMIN]))
        .all()
    )
