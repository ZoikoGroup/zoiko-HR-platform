"""
core/dependencies.py
--------------------
Reusable FastAPI dependencies for the standalone HR platform.

Role model (lowest number = highest privilege):
  super_admin    0  platform-wide (all orgs); also the billing "Organization Owner"
  admin          1  org admin — full control within own org
  billing_admin  1  org-scoped billing authority only (ZHR-COM-BILL-001 Section 19)
  hr_admin       2  HR admin within own org
  manager        3  manager within own org
  employee       4  self-service (ESS) only
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends, Query, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.security import decode_access_token
from app.core.exceptions import ForbiddenException, UnauthorizedException, ZoikoException

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


# ── Role Hierarchy ───────────────────────────────────────────────────────────
# billing_admin sits alongside admin: per ZHR-COM-BILL-001 Section 19, it
# carries near-Owner billing authority but no HR-operational authority.
ROLE_HIERARCHY = {
    "super_admin": 0,
    "admin": 1,
    "billing_admin": 1,
    "hr_admin": 2,
    "manager": 3,
    "employee": 4,
}

# ── Role Creation Rules ─────────────────────────────────────────────────────
ROLE_CREATION_RULES = {
    "super_admin": ["admin", "billing_admin"],
    "admin": ["admin", "billing_admin", "hr_admin", "manager", "employee"],
    "billing_admin": [],
    "hr_admin": ["manager", "employee"],
    "manager": [],
    "employee": [],
}

# ── What each role can do within the HR platform ────────────────────────────
# Billing permissions (manage_billing/view_billing/...) implement the
# ZHR-COM-BILL-001 Section 19 RBAC matrix: super_admin is mapped to the
# spec's "Organization Owner" row (full authority), billing_admin to its
# "Billing Admin" row (same, minus unilateral refunds/unrestricted discounts).
#
# Separation of duties (Section 19): HR Admin, IT/Integration Admin and
# Security/Privacy Admin permission sets are separate. super_admin does NOT
# auto-inherit HR operational, integration-admin or security-admin writes.
ROLE_PERMISSIONS = {
    # ── Organization Owner (super_admin) — ZHR-COM-BILL-001 Section 19 ──
    # Full billing authority; refund/credit is request-only (requires approval).
    # Does NOT inherit HR Admin, IT Admin or Security Admin writes.
    "super_admin": [
        "all",
        # Platform-level
        "manage_platforms", "manage_organizations", "view_reports", "manage_users",
        # Billing (Section 19 — Organization Owner row)
        "manage_billing", "view_billing", "manage_payment_methods",
        "manage_plan", "view_plan_usage",
        "request_refund",           # request-only, not unilateral
        "manage_discounts", "manage_addons",
        "cancel_subscription",
        "view_invoices",
        # Workforce & entitlements
        "manage_workforce", "view_delinquency",
        "manage_modules",
        # Access & role management
        "manage_access",
    ],
    "admin": [
        "manage_organization", "manage_users", "view_payroll",
        "manage_hr", "manage_departments", "manage_employees",
        "manage_attendance", "manage_leave", "manage_assets",
        "manage_learning", "manage_performance", "manage_recruitment",
        "manage_ess", "manage_travel", "manage_compliance",
    ],
    "billing_admin": [
        "manage_billing", "view_billing", "manage_payment_methods",
        "manage_plan", "view_plan_usage",
        "request_refund", "manage_discounts", "manage_addons",
        "cancel_subscription",
        "view_invoices",
    ],
    "hr_admin": [
        "manage_hr", "manage_departments", "manage_employees",
        "manage_attendance", "manage_leave", "manage_assets",
        "manage_learning", "manage_performance", "manage_recruitment",
        "manage_ess", "manage_travel", "manage_compliance",
    ],
    "manager": ["view_subordinates", "approve_attendance", "approve_leave", "manage_performance"],
    "employee": ["view_profile", "request_leave", "clock_in_out", "view_assets", "ess"],
}


def can_create_role(creator_role, target_role) -> bool:
    """Check if a user with creator_role may create a user with target_role."""
    allowed = ROLE_CREATION_RULES.get(creator_role, [])
    return target_role in allowed


def get_role_level(role) -> int:
    """Get the hierarchy level for a role value. Lower = higher privilege."""
    return ROLE_HIERARCHY.get(role, 999)


def get_allowed_creation_roles(creator_role) -> list:
    """Return the list of target roles the creator_role is allowed to create."""
    return ROLE_CREATION_RULES.get(creator_role, [])


__all__ = [
    "get_db", "get_current_user", "get_current_admin",
    "get_current_org_admin", "get_current_super_admin",
    "get_organization_id", "get_scoped_organization_id", "get_super_admin_organization_id",
    "require_organization_access",
    "get_current_billing_owner", "get_current_billing_admin", "get_current_billing_viewer",
]


def _role_value(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


# ── Get Current Logged-In User ──────────────────────────────────────────────
# Routes a user may call while a temporary password is still pending.
_PASSWORD_CHANGE_ALLOWED_PATHS = ("/auth/change-password", "/auth/me", "/auth/logout", "/auth/refresh")


def get_current_user(
    request: Request = None,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Decode the JWT and return the current Employee. Raises 401 if invalid."""
    payload = decode_access_token(token)
    if payload is None:
        raise UnauthorizedException("Invalid or expired token. Please log in again.")

    if payload.get("typ") == "refresh":
        raise UnauthorizedException("Invalid or expired token. Please log in again.")      # a refresh token is not an access token
    email: str = payload.get("sub")
    if email is None:
        raise UnauthorizedException("Token is missing user information.")

    from app.modules.employee.models import Employee
    from sqlalchemy.orm import joinedload

    # Collapsed org/user lookup (Part B): one query loads the employee and its
    # organization (deleted orgs included), filtered by the token's org_id so a
    # token minted for another org finds nobody (rule 4). Blood-scoped SSO/org
    # moves surface as a 401 either way; when the email exists in another org
    # we reuse the old, more specific "session outdated" message instead of the
    # generic "not found", at the cost of one extra query on auth failures only.
    jwt_org_id = payload.get("organization_id")
    sid = payload.get("sid")
    session_state = None
    if sid:
        # The token's session rides on the same query (outer join on its primary key), so checking that it is still
        # live (app/core/privacy/sessions.py) costs no extra round trip on the hot path.
        from sqlalchemy import and_
        from app.modules.employee.models import AuthSession
        q = (db.query(Employee, AuthSession.id, AuthSession.revoked_at, AuthSession.expires_at)
             .outerjoin(AuthSession, and_(AuthSession.id == sid, AuthSession.employee_id == Employee.id)))
    else:
        q = db.query(Employee)
    q = q.options(joinedload(Employee.organization))
    if jwt_org_id is None:
        q = q.filter(Employee.email == email, Employee.organization_id.is_(None))
    else:
        q = q.filter(Employee.email == email, Employee.organization_id == jwt_org_id)
    row = q.execution_options(include_deleted=True).first()
    if sid and row is not None:
        user, session_state = row[0], row[1:]
    else:
        user = row

    if user is None:
        alt = db.query(Employee).filter(Employee.email == email).first()
        if alt is not None:
            raise UnauthorizedException("Your session is outdated. Please log in again.")
        raise UnauthorizedException("User account not found. Please log in again.")

    # Deleting an organization ends its users' sessions immediately (checked first
    # so the user is told why, not just "log in again").
    if user.organization_id:
        from app.core import org_access
        oa = org_access.get_org_access(db, user.organization_id, org=user.organization)
        # The org row was just loaded with the employee (deleted orgs included), so read deletion from it directly:
        # always current, even on another worker whose cached decision predates the delete.
        fresh_deleted = user.organization is not None and user.organization.deleted_at is not None
        if oa.deleted or fresh_deleted:
            from app.modules.super_admin import organization_service
            raise UnauthorizedException(organization_service.DELETED_ORG_MESSAGE)

    # Trust boundary (ZHR-PRIV-001 A01/D02): a platform (super admin) identity never reaches a tenant data-plane route, whatever
    # the token claims. The middleware refuses this earlier from the token's role; this is the same rule from the account's
    # real role, so a token that carries no role (a refresh token) cannot slip past. Same answer as an unknown URL.
    if request is not None and _role_value(user.role) == "super_admin":
        from app.core.privacy.routes import classify_route
        if classify_route(request.url.path) == "DATA_PLANE":
            from fastapi import HTTPException
            from app.core.privacy import policy
            policy.record_platform_route_denial(user.id, request.url.path)
            raise HTTPException(status_code=404, detail="Not Found")

    from app.core.security import token_predates_password_change
    if token_predates_password_change(payload, user):
        raise UnauthorizedException("Your password was changed. Please log in again.")

    # The session this token belongs to must still be live: logout, a reused refresh token or an ended session stops the
    # access token now, not when it expires (app/core/privacy/sessions.py). Loaded with the user above.
    if sid:
        found_id, revoked_at, expires_at = session_state
        if found_id is None or revoked_at is not None or expires_at is None or expires_at <= datetime.utcnow():
            raise UnauthorizedException("Your session has ended. Please sign in again.")

    if not getattr(user, "is_active", True):
        raise UnauthorizedException("Your account has been deactivated.")             # a leaver's token stops working now, not at expiry

    if getattr(user, "must_change_password", False) and request is not None and not payload.get("sls"):
        if request.url.path.rstrip("/") not in _PASSWORD_CHANGE_ALLOWED_PATHS:
            raise ZoikoException(
                403, "PASSWORD_CHANGE_REQUIRED",
                "You must change your temporary password before continuing.",
            )

    # Evaluation gate (Part B): the org access decision is cached, so this is 0
    # queries on the hot path; the write that used to happen here (auto-ending an
    # overdue evaluation on every request) moved to the scheduler. An ended or
    # expired evaluation still revokes access immediately via the block reason.
    if user.organization_id:
        from app.core import org_access
        oa = org_access.get_org_access(db, user.organization_id, org=user.organization)
        if oa.evaluation_block_reason:
            if org_access.billing_block_applies(oa, user.role):
                raise UnauthorizedException(oa.evaluation_block_reason)
            # An admin of an organization whose access stopped for a billing reason: Billing & Plan only.
            from app.modules.billing.service import is_billing_recovery_path
            if request is not None and not is_billing_recovery_path(request.url.path):
                raise ZoikoException(402, "BILLING_REQUIRED", oa.evaluation_block_reason)

    return user


# ── Require Admin-Level Role (super_admin / admin / hr_admin) ───────────────
def get_current_admin(current_user=Depends(get_current_user)):
    """Require an admin-tier role for HR management actions."""
    allowed_roles = ["super_admin", "admin", "hr_admin"]
    role_val = _role_value(current_user.role)
    if role_val not in allowed_roles:
        raise ForbiddenException(
            f"This action requires admin privileges. Your role: {role_val}"
        )
    return current_user


# ── Require Organization Admin (org-scoped configuration) ───────────────────
def get_current_org_admin(current_user=Depends(get_current_user)):
    """Only 'admin' and 'super_admin' — used for org configuration endpoints."""
    role_val = _role_value(current_user.role)
    allowed_roles = ["super_admin", "admin"]
    if role_val not in allowed_roles:
        raise ForbiddenException(
            f"This action requires organization admin privileges. Your role: {role_val}"
        )
    return current_user


# ── Require Super Admin (platform-wide) ─────────────────────────────────────
def get_current_super_admin(current_user=Depends(get_current_user)):
    """Only super_admin — used for the platform admin dashboard."""
    role_val = _role_value(current_user.role)
    if role_val != "super_admin":
        raise ForbiddenException(
            f"This action requires Super Admin privileges. Your role: {role_val}"
        )
    return current_user


# ── Organization Isolation Helpers ──────────────────────────────────────────
def get_organization_id(current_user=Depends(get_current_user)) -> int:
    """Return the current user's organization_id. Super Admin must scope explicitly."""
    role_val = _role_value(current_user.role)
    if role_val == "super_admin":
        raise ForbiddenException(
            "Super Admin must use get_super_admin_organization_id() to explicitly select an organization."
        )
    if current_user.organization_id is None:
        raise ForbiddenException("User is not associated with any organization.")
    return current_user.organization_id


def get_scoped_organization_id(
    organization_id: Optional[int] = Query(None, description="Super Admin only: the organization to act on"),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> int:
    """Organization an admin-tools request applies to.

    Organization users are always scoped to their own organization (a different
    `organization_id` is rejected). A Super Admin has no organization of their
    own, so they must name an existing, non-deleted one."""
    from app.core.exceptions import BadRequestException, NotFoundException

    role_val = _role_value(current_user.role)
    if role_val == "super_admin":
        if organization_id is None:
            raise BadRequestException("Select an organization first.")
        from app.modules.hr.models import Organization

        if db.query(Organization.id).filter(Organization.id == organization_id).first() is None:
            raise NotFoundException("Organization", organization_id)
        return organization_id
    if current_user.organization_id is None:
        raise ForbiddenException("User is not associated with any organization.")
    if organization_id is not None and organization_id != current_user.organization_id:
        raise ForbiddenException("You can only act on your own organization.")
    return current_user.organization_id


def get_super_admin_organization_id(
    organization_id: int = None,
    current_user=Depends(get_current_user),
) -> int:
    """Super Admin must provide organization_id explicitly; others are rejected."""
    role_val = _role_value(current_user.role)
    if role_val != "super_admin":
        raise ForbiddenException("Only Super Admin can use this dependency.")
    if organization_id is None:
        raise ForbiddenException(
            "Super Admin must provide organization_id query parameter to access organization data."
        )
    return organization_id


# ── Billing RBAC (ZHR-COM-BILL-001 Section 19) ──────────────────────────────
# super_admin is mapped to the standard's "Organization Owner" row; it keeps
# its existing cross-org access, so a billing route also needs an explicit
# organization_id/require_organization_access check for every OTHER role.
def get_current_billing_owner(current_user=Depends(get_current_user)):
    """Only the Organization Owner (super_admin) — plan changes, cancellation,
    payment methods, discounts/add-ons, and classification conversions."""
    role_val = _role_value(current_user.role)
    if role_val != "super_admin":
        raise ForbiddenException(
            f"This action requires Organization Owner privileges. Your role: {role_val}"
        )
    return current_user


def get_current_billing_admin(current_user=Depends(get_current_user)):
    """Organization Owner or Billing Admin — day-to-day billing operations."""
    role_val = _role_value(current_user.role)
    allowed_roles = ["super_admin", "billing_admin"]
    if role_val not in allowed_roles:
        raise ForbiddenException(
            f"This action requires billing admin privileges. Your role: {role_val}"
        )
    return current_user


def get_current_billing_actor(current_user=Depends(get_current_user)):
    """Organization decision-makers: Owner (super_admin), Organization Admin (admin),
    and Billing Admin (billing_admin). Can execute billing self-service actions."""
    role_val = _role_value(current_user.role)
    allowed_roles = ["super_admin", "billing_admin", "admin"]
    if role_val not in allowed_roles:
        raise ForbiddenException(
            f"This action requires an organization billing authority. Your role: {role_val}"
        )
    return current_user


def get_current_billing_viewer(current_user=Depends(get_current_user)):
    """Adds HR Admin / Organization Admin as view-only (package + workforce
    usage only, no financial detail — Section 19's separation-of-duties rule)."""
    role_val = _role_value(current_user.role)
    allowed_roles = ["super_admin", "billing_admin", "admin", "hr_admin"]
    if role_val not in allowed_roles:
        raise ForbiddenException(
            f"This action requires billing view privileges. Your role: {role_val}"
        )
    return current_user


def require_organization_access(
    target_organization_id: int,
    current_user=Depends(get_current_user),
) -> bool:
    """Verify the current user may access the target organization."""
    role_val = _role_value(current_user.role)
    if role_val == "super_admin":
        return True
    if current_user.organization_id != target_organization_id:
        import logging
        logging.getLogger("zoiko").warning(
            f"CROSS-ORG ACCESS BLOCKED: user={current_user.email} "
            f"role={role_val} user_org={current_user.organization_id} "
            f"target_org={target_organization_id}"
        )
        raise ForbiddenException(
            f"Access denied: You can only access data from your own organization (ID: {current_user.organization_id})."
        )
    return True
