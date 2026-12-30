"""
modules/super_admin/router.py
-----------------------------
Super Admin endpoints for the standalone HR platform.

Super Admin is a platform-wide role (Employee with role=SUPER_ADMIN and no
organization). The first Super Admin is bootstrapped via a setup-key protected
endpoint (or scripts/seed_super_admin.py) and then logs in through the normal
/auth/login flow.
"""

import logging
import secrets
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import Text, and_, case, cast, func, or_, text
from sqlalchemy.orm import Session

from app.modules.integrations.events import emit_event
from app.config import settings
from app.database import get_db
from app.core.dependencies import get_current_super_admin
from app.core.exceptions import (
    BadRequestException, NotFoundException, UnauthorizedException, ZoikoException,
)
from app.core.security import hash_password
from app.modules.super_admin import notification_service, organization_service

from app.modules.super_admin.models import (
    AuditAction, AuditLog, LoginActivity, Notification, PlatformSetting, ApprovalHistory, EmailDeliveryLog,
)
from app.modules.super_admin.schemas import (
    DashboardStats, OrganizationDetail, OrganizationStatusUpdate, OrganizationSummary,
    PlatformSettingItem, PlatformSettingUpdate, SuperAdminBootstrapRequest,
    AuditLogItem, LoginActivityItem, NotificationItem, NotificationCreate,
    EmailDeliveryLogItem, EmailDeliveryLogResponse,
)

logger = logging.getLogger("zoiko.super_admin")

router = APIRouter(prefix="/super-admin", tags=["Super Admin"])

_SETTER = "current_user"  # unused placeholder to keep helpers uniform

_PLATFORM_SETTING_DEFAULTS = [
    ("site_name", "Zoiko HR Platform", "Platform display name", "branding"),
    ("logo_url", "", "Logo URL for the platform", "branding"),
    ("primary_color", "#FF7A00", "Primary brand color", "branding"),
    ("smtp_host", settings.SMTP_HOST, "SMTP server host", "email"),
    ("smtp_port", settings.SMTP_PORT, "SMTP server port", "email"),
    ("smtp_username", settings.SMTP_USERNAME, "SMTP authentication username", "email"),
    ("smtp_from_email", settings.SMTP_FROM_EMAIL, "Default from email address", "email"),
    ("password_min_length", "8", "Minimum password length requirement", "security"),
    ("max_file_size_mb", "10", "Maximum file upload size in MB", "file_upload"),
    (
        "entitlement_staged_org_ids",
        settings.ENFORCE_ENTITLEMENTS_ORG_IDS,
        "Comma-separated organization IDs for staged entitlement enforcement "
        "rollout (empty = enforce for every organization). Edited live via "
        "PUT /super-admin/platform-settings/entitlement_staged_org_ids — no "
        "redeploy needed. See the runbook comment in entitlement_middleware.py.",
        "entitlements",
    ),
]


def _seed_platform_settings(db: Session) -> int:
    """Insert any default platform settings missing from the table (per-key,
    not all-or-nothing) — so a setting added after a platform was already
    bootstrapped still gets its default row on the next startup."""
    existing_keys = {row.key for row in db.query(PlatformSetting.key).all()}
    created = 0
    for key, value, desc, cat in _PLATFORM_SETTING_DEFAULTS:
        if key in existing_keys:
            continue
        db.add(PlatformSetting(key=key, value=value, description=desc, category=cat))
        created += 1
    if created:
        db.commit()
    return created


# ═══════════════════════════════════════════════════════════════════════════════
# BOOTSTRAP (setup-key protected)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/bootstrap", summary="Create the platform Super Admin (setup-key protected)")
def bootstrap_super_admin(data: SuperAdminBootstrapRequest, db: Session = Depends(get_db)):
    if not settings.SUPER_ADMIN_SETUP_KEY:
        raise UnauthorizedException(
            "Super Admin bootstrap is disabled. Set SUPER_ADMIN_SETUP_KEY in the environment."
        )
    if not secrets.compare_digest(data.setup_key, settings.SUPER_ADMIN_SETUP_KEY):
        raise UnauthorizedException("Invalid setup key.")

    from datetime import date
    from app.modules.employee.models import Employee, EmploymentType, EmployeeStatus, UserRole, Gender
    from app.core.code_generation import generate_employee_code

    from app.modules.employee import identity
    existing = identity.account_in_organization(db, data.email, None)       # platform accounts only (organization_id IS NULL)
    if existing:
        return {"message": "Super Admin already exists for this email.", "created": False}

    from app.core.privacy import accounts
    if accounts.is_generic_account(data.email):                      # ZHR-PRIV-001 B01: a platform account is one named person
        raise HTTPException(status_code=400, detail=accounts.GENERIC_MESSAGE)

    employee_code = generate_employee_code(db, None)

    super_admin = Employee(
        email=data.email,
        hashed_password=hash_password(data.password),
        role=UserRole.SUPER_ADMIN,
        is_active=True,
        first_name=data.first_name,
        last_name=data.last_name,
        phone="",
        employee_code=employee_code,
        employee_id=None,
        job_title="Super Administrator",
        employment_type=EmploymentType.FULL_TIME,
        status=EmployeeStatus.ACTIVE,
        date_of_joining=date.today(),
        organization_id=None,
    )
    db.add(super_admin)
    db.commit()
    db.refresh(super_admin)

    created = _seed_platform_settings(db)

    db.add(AuditLog(
        action=AuditAction.CREATE,
        entity_type="SuperAdmin",
        entity_id=super_admin.id,
        performed_by=super_admin.id,
        performed_by_email=super_admin.email,
        details={"action": "bootstrap", "platform_settings_seeded": created},
    ))
    db.commit()

    logger.info("Super Admin bootstrapped: %s", super_admin.email)
    return {"message": "Super Admin created successfully.", "created": True}


# ═══════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/dashboard/stats", response_model=DashboardStats, summary="Platform dashboard stats")
def dashboard_stats(db: Session = Depends(get_db), _=Depends(get_current_super_admin)):
    from app.modules.hr.models import Organization, OrganizationStatus
    from app.modules.employee.models import Employee, UserRole, EmployeeStatus

    orgs = db.query(Organization).all()
    employees = organization_service.visible_employees(db).all()

    def _count_org(status) -> int:
        return sum(1 for o in orgs if o.status and o.status.value == status.value)

    def _count_emp_role(role) -> int:
        return sum(1 for e in employees if e.role and e.role.value == role.value)

    total_employees = len(employees)
    active_employees = sum(
        1 for e in employees if e.status and e.status.value == EmployeeStatus.ACTIVE.value
    )

    recent = sorted(orgs, key=lambda o: o.created_at or __import__("datetime").datetime.min, reverse=True)[:5]

    from app.core.privacy.minimise import suppress

    def _summary(o):
        org_emps = [e for e in employees if e.organization_id == o.id]
        return OrganizationSummary(
            id=o.id,
            name=o.name,
            organization_code=o.organization_code,
            status=o.status.value if o.status else None,
            is_active=bool(o.is_active),
            total_employees=len(org_emps),
            active_employees=suppress(sum(1 for e in org_emps if e.status and e.status.value == EmployeeStatus.ACTIVE.value)),
            created_at=o.created_at,
        )

    return DashboardStats(
        total_organizations=len(orgs),
        active_organizations=_count_org(OrganizationStatus.ACTIVE),
        suspended_organizations=_count_org(OrganizationStatus.SUSPENDED),
        total_employees=total_employees,
        # groups smaller than PRIVACY_MIN_COHORT are never shown as numbers (A08); no complement is exposed either
        active_employees=suppress(active_employees),
        total_admins=suppress(_count_emp_role(UserRole.ADMIN)),
        total_hr_admins=suppress(_count_emp_role(UserRole.HR_ADMIN)),
        recent_organizations=[_summary(o) for o in recent],
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ORGANIZATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def _org_ids_by_plan(db: Session, plan: str):
    """Resolve a plan filter value to the set of organization ids that match.

    Accepted values: ``core|advanced|enterprise`` (billing subscription plan
    code), ``evaluation`` (active OrganizationEvaluation row) and
    ``not_assigned`` (no subscription and no active evaluation). Unknown plan
    values return ``None``, meaning "no organizations match".
    """
    from app.modules.hr.models import Organization
    from app.modules.billing.models import BillingSubscription, OrganizationEvaluation, PlanCode

    norm = plan.strip().lower().replace(" ", "_")

    if norm in ("evaluation", "trial"):
        return {
            org_id
            for (org_id,) in db.query(OrganizationEvaluation.organization_id)
            .filter(OrganizationEvaluation.status == "active")
            .all()
        }

    if norm in ("not_assigned", "none", "no_plan"):
        subscribed = {org_id for (org_id,) in db.query(BillingSubscription.organization_id).all()}
        evaluating = {
            org_id
            for (org_id,) in db.query(OrganizationEvaluation.organization_id)
            .filter(OrganizationEvaluation.status == "active")
            .all()
        }
        return {o_id for (o_id,) in db.query(Organization.id).all()} - subscribed - evaluating

    code = next((c for c in PlanCode if c.value == norm), None)
    if code is None:
        return None
    return {
        org_id
        for (org_id,) in db.query(BillingSubscription.organization_id)
        .filter(BillingSubscription.plan_code == code)
        .all()
    }


class OrganizationCreate(BaseModel):
    organization: str = Field(..., min_length=1, max_length=200)
    admin_name: str = Field(..., min_length=1, max_length=200)
    admin_email: str = Field(..., min_length=3, max_length=254)
    plan_code: str = Field("core", pattern="^(core|advanced)$")
    billing_cycle: str = Field("monthly", pattern="^(monthly|annual)$")
    industry: Optional[str] = Field(None, max_length=100)
    country: Optional[str] = Field(None, max_length=100)
    timezone: Optional[str] = Field(None, max_length=64)
    phone: Optional[str] = Field(None, max_length=50)


@router.post("/organizations", status_code=201, summary="Create an organization with its first admin")
def create_organization(
    body: OrganizationCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    """Same creation path as self-registration (organization, Management department,
    first Org Admin, evaluation, quotation e-mail) but started by a Super Admin.
    The admin gets a one-time temporary password they must change at first sign-in;
    it is returned here once and never stored in clear."""
    from pydantic import TypeAdapter, EmailStr, ValidationError
    from app.modules.employee import service as employee_service
    from app.modules.employee.models import Employee
    from app.modules.employee.schema import RegisterRequest

    # The same field rules as self-registration (organization name, person name, industry, country, phone), answered
    # per field so the form can mark each one; plus a real IANA time zone.
    from app.core import field_rules
    errors: dict = {}
    cleaned: dict = {}
    for field, rule, required in (("organization", "org_name", True), ("admin_name", "person_full_name", True),
                                  ("industry", "industry", False), ("country", "country", False),
                                  ("phone", "phone", False)):
        value = getattr(body, field)
        if value is None or not str(value).strip():
            if required:
                errors[field] = "This field is required."
            continue
        try:
            cleaned[field] = field_rules.clean(rule, value, body.country if rule == "phone" else None)
        except field_rules.FieldRuleError as exc:
            errors[field] = str(exc)
    if body.timezone and body.timezone.strip():
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(body.timezone.strip())
            cleaned["timezone"] = body.timezone.strip()
        except (ZoneInfoNotFoundError, ValueError):
            errors["timezone"] = "Choose a time zone from the list, for example Asia/Kolkata."
    field_rules.raise_if_errors(errors)
    for field, value in cleaned.items():
        setattr(body, field, value)

    try:
        email = str(TypeAdapter(EmailStr).validate_python(body.admin_email.strip()))
    except ValidationError:
        raise BadRequestException("Enter a valid email address for the organization admin.")
    from app.core.email_quality import check_real_email
    try:
        email = check_real_email(email, label="Admin email") or email
    except ValueError as exc:
        raise BadRequestException(str(exc))
    name = body.organization.strip()
    if not name:
        raise BadRequestException("Organization name is required.")
    from app.modules.hr.models import Organization
    if db.query(Organization).filter(func.lower(Organization.organization_name) == name.lower()).first():
        raise BadRequestException(f"An organization named '{name}' already exists.")
    # The organization is new, so the admin's address cannot clash inside it: an address used in ANOTHER organization is fine
    # (it becomes a separate account here). register_enterprise refuses only a platform account's address, before anything
    # is written.
    from app.modules.employee import identity
    email = identity.normalize_email(email)

    temp_password = employee_service._generate_temp_password()
    result = employee_service.register_enterprise(db, RegisterRequest(
        name=body.admin_name.strip(), email=email, password=temp_password, organization=name,
        plan_code=body.plan_code, billing_cycle=body.billing_cycle, industry=body.industry,
        country=body.country, timezone=body.timezone, phone=body.phone,
    ))
    admin = identity.account_in_organization(db, email, result["organization_id"])   # THIS organization's admin, not a namesake
    if admin is not None:
        admin.must_change_password = True
    db.add(AuditLog(
        action=AuditAction.CREATE, entity_type="Organization", entity_id=result["organization_id"],
        performed_by=current_user.id, performed_by_email=current_user.email,
        details={"event": "organization.created_by_super_admin", "organization": name, "admin_email": email,
                 "plan_code": body.plan_code},
    ))
    db.commit()
    return {
        "message": f"Organization '{name}' was created. Share the temporary password with {email} securely; "
                   "they must change it at first sign-in.",
        "organization_id": result["organization_id"],
        "organization_name": result["organization_name"],
        "admin_email": email,
        "temporary_password": temp_password,
        "evaluation_ends_at": result["evaluation_ends_at"],
    }


@router.get("/organizations", summary="List all organizations")
def list_organizations(
    status: Optional[str] = None,
    search: Optional[str] = None,
    plan: Optional[str] = None,
    created_from: Optional[str] = None,
    created_to: Optional[str] = None,
    deleted: str = Query("active", description="active (default) | deleted | all"),
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    from datetime import datetime, timedelta
    from app.core.privacy.minimise import count_view, suppress
    import sqlalchemy as sa
    from app.modules.hr.models import Organization, OrganizationStatus
    from app.modules.employee.models import Employee, EmployeeStatus, UserRole
    from app.modules.billing.models import BillingSubscription, OrganizationEvaluation
    from app.modules.billing.models import PlanCode as BillingPlanCode

    if deleted not in ("active", "deleted", "all"):
        raise HTTPException(status_code=400, detail="deleted must be one of: active, deleted, all.")
    q = db.query(Organization)
    if deleted == "deleted":
        q = q.execution_options(include_deleted=True).filter(Organization.deleted_at.isnot(None))
    elif deleted == "all":
        q = q.execution_options(include_deleted=True)
    if status:
        q = q.filter(Organization.status.ilike(status))
    if search:
        term = f"%{search}%"
        # Organization.name is a Python @property (organization_name or
        # display_name — the old `name` column was never created), so it has
        # no SQL expression to filter on; querying it directly crashes with
        # "'property' object has no attribute 'ilike'". Filter on the real
        # underlying columns instead.
        q = q.filter(
            Organization.organization_name.ilike(term)
            | Organization.display_name.ilike(term)
            | Organization.organization_code.ilike(term)
        )
    if created_from:
        try:
            q = q.filter(Organization.created_at >= datetime.fromisoformat(created_from))
        except ValueError:
            pass
    if created_to:
        try:
            end = datetime.fromisoformat(created_to)
            q = q.filter(
                Organization.created_at
                <= end.replace(hour=23, minute=59, second=59, microsecond=999999)
            )
        except ValueError:
            pass
    if plan:
        plan_org_ids = _org_ids_by_plan(db, plan)
        if plan_org_ids is None:
            q = q.filter(sa.sql.false())
        elif plan_org_ids:
            q = q.filter(Organization.id.in_(plan_org_ids))
        else:
            q = q.filter(sa.sql.false())
    total = q.count()
    orgs = q.order_by(Organization.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    # Headcounts and the admin per org, without loading every employee of every listed org as a full row (a 200-org
    # page used to pull ~5,000 employee objects just to count them). One grouped count + one narrow admin lookup.
    page_org_ids = [o.id for o in orgs]
    counts_by_org = {}
    admin_by_org = {}
    if page_org_ids:
        for oid, total_n, active_n in db.query(
            Employee.organization_id,
            sa.func.count(Employee.id),
            sa.func.coalesce(sa.func.sum(sa.case((Employee.status == EmployeeStatus.ACTIVE, 1), else_=0)), 0),
        ).filter(Employee.organization_id.in_(page_org_ids)).group_by(Employee.organization_id):
            counts_by_org[oid] = (int(total_n), int(active_n))
        # The platform sees WHICH kind of person administers a tenant, not who they are: a pseudonymous reference and a
        # masked address (docs/privacy/platform_contact_decision.md).
        from app.core.privacy.minimise import mask_email, pseudonym
        for oid, admin_id, email in (
            db.query(Employee.organization_id, Employee.id, Employee.email)
            .filter(Employee.organization_id.in_(page_org_ids), Employee.role == UserRole.ADMIN)
            .order_by(Employee.id)
        ):
            admin_by_org.setdefault(oid, (pseudonym(admin_id, "Org Admin"), mask_email(email)))

    plan_display = {
        BillingPlanCode.CORE: "Core",
        BillingPlanCode.ADVANCED: "Advanced",
        BillingPlanCode.ENTERPRISE: "Enterprise",
    }

    org_ids = [o.id for o in orgs]
    subs = {}
    evals = {}
    if org_ids:
        for sub in db.query(BillingSubscription).filter(BillingSubscription.organization_id.in_(org_ids)).all():
            subs[sub.organization_id] = sub
        for ev in db.query(OrganizationEvaluation).filter(
            OrganizationEvaluation.organization_id.in_(org_ids),
            OrganizationEvaluation.status == "active",
        ).all():
            evals[ev.organization_id] = ev

    approver_ids = {o.approved_by for o in orgs if o.approved_by}
    approvers = {}
    if approver_ids:
        for emp in db.query(Employee).filter(Employee.id.in_(approver_ids)).all():
            approvers[emp.id] = emp

    result = []
    for o in orgs:
        n_total, n_active = counts_by_org.get(o.id, (0, 0))
        admin = admin_by_org.get(o.id)          # (full name, email) of the org's first admin, or None
        sub = subs.get(o.id)
        ev = evals.get(o.id)
        sub_plan = None
        eval_end = None

        if sub and sub.plan_code:
            sub_plan = plan_display.get(sub.plan_code, sub.plan_code.value if hasattr(sub.plan_code, 'value') else str(sub.plan_code))
        elif sub and sub.status and sub.status.value == "EVALUATION":
            sub_plan = "Evaluation"

        if ev:
            eval_end = ev.evaluation_ends_at
        elif not sub_plan or sub_plan == "Evaluation":
            from datetime import datetime, timedelta
            default_eval_days = 14
            base = o.created_at or datetime.utcnow()
            eval_end = base + timedelta(days=default_eval_days)
            if not sub_plan:
                sub_plan = "Evaluation"

        approver = approvers.get(o.approved_by)

        result.append(OrganizationSummary(
            id=o.id,
            name=o.name,
            code=o.code,
            organization_code=o.organization_code,
            status=o.status.value if o.status else None,
            is_active=bool(o.is_active),
            total_employees=n_total,
            user_count=n_total,
            active_employees=suppress(n_active),
            active_employees_label=count_view(n_active)["label"],
            subscription_plan=sub_plan,
            evaluation_ends_at=eval_end,
            admin_name=admin[0] if admin else None,
            admin_email=admin[1] if admin else None,
            approved_by_name=approver.full_name if approver else None,
            approved_at=o.approved_at,
            suspended_at=o.suspended_at,
            reactivated_at=o.reactivated_at,
            rejection_reason=o.rejection_reason,
            created_at=o.created_at,
            deleted_at=o.deleted_at,
            delete_reason=o.delete_reason,
        ))
    return {"organizations": result, "total": total}


@router.get("/organizations/{org_id}", response_model=OrganizationDetail, summary="Organization detail")
def get_organization(org_id: int, db: Session = Depends(get_db), _=Depends(get_current_super_admin)):
    from app.modules.hr.models import Organization
    from app.modules.employee.models import Employee, UserRole, EmployeeStatus
    from app.modules.billing.models import BillingSubscription, OrganizationEvaluation
    from app.modules.billing.models import PlanCode as BillingPlanCode
    from app.core.privacy.minimise import count_view, mask_email, pseudonym, suppress

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise NotFoundException("Organization", org_id)

    employees = db.query(Employee).filter(Employee.organization_id == org_id).all()
    admin = next((e for e in employees if e.role and e.role.value == UserRole.ADMIN.value), None)
    hr_admins = sum(1 for e in employees if e.role and e.role.value == UserRole.HR_ADMIN.value)
    managers = sum(1 for e in employees if e.role and e.role.value == UserRole.MANAGER.value)

    plan_display = {
        BillingPlanCode.CORE: "Core",
        BillingPlanCode.ADVANCED: "Advanced",
        BillingPlanCode.ENTERPRISE: "Enterprise",
    }

    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == org_id).first()
    sub_plan = None
    if sub and sub.plan_code:
        sub_plan = plan_display.get(sub.plan_code, sub.plan_code.value if hasattr(sub.plan_code, 'value') else str(sub.plan_code))
    elif sub and sub.status and sub.status.value == "EVALUATION":
        sub_plan = "Evaluation"

    evaluation = db.query(OrganizationEvaluation).filter(
        OrganizationEvaluation.organization_id == org_id,
        OrganizationEvaluation.status == "active",
    ).first()

    approver = None
    if org.approved_by:
        approver = db.query(Employee).filter(Employee.id == org.approved_by).first()

    return OrganizationDetail(
        id=org.id,
        name=org.name,
        code=org.code,
        organization_code=org.organization_code,
        status=org.status.value if org.status else None,
        is_active=bool(org.is_active),
        total_employees=len(employees),
        user_count=len(employees),
        active_employees=suppress(sum(1 for e in employees if e.status and e.status.value == EmployeeStatus.ACTIVE.value)),
        active_employees_label=count_view(sum(1 for e in employees if e.status and e.status.value == EmployeeStatus.ACTIVE.value))["label"],
        subscription_plan=sub_plan,
        admin_name=pseudonym(admin.id, "Org Admin") if admin else None,
        admin_email=mask_email(admin.email) if admin else None,
        approved_by_name=approver.full_name if approver else None,
        approved_at=org.approved_at,
        suspended_at=org.suspended_at,
        reactivated_at=org.reactivated_at,
        rejection_reason=org.rejection_reason,
        created_at=org.created_at,
        domain=org.domain,
        address=org.address,
        country=org.country,
        state=org.state,
        city=org.city,
        timezone=org.timezone,
        industry=org.industry,
        org_type=org.org_type,
        phone=org.phone,
        tax_number=None,                                   # the tenant's tax id is not control-plane data
        registered_email=mask_email(org.registered_email),
        hr_admins=suppress(hr_admins),
        managers=suppress(managers),
        hr_admins_label=count_view(hr_admins)["label"],
        managers_label=count_view(managers)["label"],
        evaluation_ends_at=evaluation.evaluation_ends_at if evaluation else None,
    )


# ── Two-step confirmation tokens (Prompt 5) ────────────────────────────────
# Destructive / irrevocable organization actions require a one-time,
# time-bounded, actor-bound confirmation token that is minted first and
# presented back on the mutating call.

_CONFIRMATION_HEADER_ID = "X-Confirmation-Id"
_CONFIRMATION_HEADER_TOKEN = "X-Confirmation-Token"


def _consume_confirmation(db: Session, current_user, org_id: int, purpose, confirmation_id, confirmation_token):
    """Consume a one-time confirmation token, enforcing purpose, actor-binding
    and expiry. Raises BadRequestException on any violation."""
    from app.modules.billing.delinquency_service import confirm_token
    from app.modules.billing.models import ConfirmationTokenPurpose

    try:
        confirm_token(
            db,
            token_id=confirmation_id,
            raw_token=confirmation_token,
            purpose=ConfirmationTokenPurpose(purpose),
            actor_id=current_user.id,
            actor_email=current_user.email,
        )
    except ValueError as e:
        raise BadRequestException(_CONFIRMATION_MESSAGES.get(str(e), "This confirmation is not valid. Start the action again."))


# What the person sees when a confirmation cannot be used (the codes come from delinquency_service.confirm_token).
_CONFIRMATION_MESSAGES = {
    "confirmation_token_not_found": "This confirmation was not found. Start the action again.",
    "confirmation_token_purpose_mismatch": "This confirmation was issued for a different action. Start the action again.",
    "confirmation_token_already_used": "This confirmation has already been used. Start the action again to confirm it once more.",
    "confirmation_token_expired": "This confirmation has expired. Start the action again.",
    "confirmation_token_actor_mismatch": "This confirmation belongs to another administrator. Start the action yourself.",
    "confirmation_token_invalid": "This confirmation is not valid. Start the action again.",
}


@router.post("/organizations/{org_id}/confirmation-tokens", summary="Mint a confirmation token for a destructive org action")
def mint_confirmation_token_endpoint(
    org_id: int,
    purpose: str = "update_organization_status",
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    from app.modules.billing.delinquency_service import mint_confirmation_token
    from app.modules.billing.models import ConfirmationTokenPurpose

    if org_id < 0:
        raise BadRequestException("Invalid organization id.")
    try:
        purpose_enum = ConfirmationTokenPurpose(purpose)
    except ValueError:
        raise BadRequestException(f"Invalid confirmation purpose '{purpose}'.")

    token, raw = mint_confirmation_token(
        db,
        organization_id=org_id,
        purpose=purpose_enum,
        # stored by id only for a member of that organization (tenant key on actor_id, organization_id); otherwise by email
        actor_id=current_user.id if current_user.organization_id == org_id else None,
        actor_email=current_user.email,
        token_ttl_hours=24,
        token_metadata={"purpose": purpose},
    )
    return {
        "confirmation_id": token.id,
        "token": raw,
        "purpose": purpose,
        "organization_id": org_id,
        "expires_at": token.expires_at.isoformat(),
    }


def _notify_lifecycle_email(db, org, previous_status, new_status, reason):
    """Send organization lifecycle emails (approval / rejection / suspension /
    reactivation). Non-blocking: recipient = highest-privilege active admin,
    else the org's registered email."""
    try:
        from app.modules.employee.models import Employee, UserRole
        from app.modules.hr.models import OrganizationStatus
        from app.services.email_service import (
            send_approved,
            send_rejected,
            send_suspended,
            send_reactivated,
        )

        contact = (
            db.query(Employee)
            .filter(
                Employee.organization_id == org.id,
                Employee.is_active == True,  # noqa: E712
                Employee.role.in_([UserRole.SUPER_ADMIN, UserRole.ADMIN]),
            )
            .order_by(
                case((Employee.role == UserRole.SUPER_ADMIN, 0), else_=1),
                Employee.id.asc(),
            )
            .first()
        )
        email = (contact.email if contact else None) or getattr(org, "registered_email", None)
        if not email:
            return
        first_name = contact.first_name if contact else ""
        org_name = org.name

        from types import SimpleNamespace
        if new_status == OrganizationStatus.REJECTED:
            send_rejected(email, org_name, reason=reason or "", recipient_first_name=first_name, db=db, organization_id=org.id)
        elif new_status == OrganizationStatus.SUSPENDED:
            send_suspended(email, org_name, recipient_first_name=first_name, db=db, organization_id=org.id)
        elif new_status == OrganizationStatus.APPROVED:
            send_approved(email, org_name, recipient_first_name=first_name, db=db, organization_id=org.id)
        elif (
            new_status == OrganizationStatus.ACTIVE
            and previous_status
            and previous_status.lower() in ("suspended", "on_hold")
        ):
            from app.modules.employee.service import _local_event_time
            when, zone = _local_event_time(db, contact or SimpleNamespace(timezone=None, organization_id=org.id))
            send_reactivated(
                email, org_name, recipient_first_name=first_name,
                event_time_local=when,
                timezone=zone,
                db=db, organization_id=org.id,
            )
    except Exception:  # never fail the API call over an email
        logger.exception("[super_admin] lifecycle email notification failed")


@router.post("/organizations/{org_id}/status", summary="Update organization status")
def update_organization_status(
    org_id: int,
    data: OrganizationStatusUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    from app.modules.hr.models import Organization, OrganizationStatus

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise NotFoundException("Organization", org_id)

    status_map = {
        "active": OrganizationStatus.ACTIVE,
        "suspended": OrganizationStatus.SUSPENDED,
        "deactivated": OrganizationStatus.DEACTIVATED,
        "on_hold": OrganizationStatus.ON_HOLD,
        "approved": OrganizationStatus.APPROVED,
        "rejected": OrganizationStatus.REJECTED,
    }
    new_status = status_map.get(data.status.strip().lower())
    if new_status is None:
        raise BadRequestException(
            f"Invalid status '{data.status}'. Allowed: {', '.join(status_map)}"
        )

    # Two-step confirmation for destructive transitions (Prompt 5).
    _destructive = (
        OrganizationStatus.SUSPENDED,
        OrganizationStatus.DEACTIVATED,
        OrganizationStatus.REJECTED,
        OrganizationStatus.ON_HOLD,
    )
    if new_status in _destructive:
        if not data.confirmation_id or not data.confirmation_token:
            raise BadRequestException(
                "Destructive status change requires a confirmation token. "
                "POST /super-admin/organizations/{org_id}/confirmation-tokens "
                "with purpose='update_organization_status' first, then pass "
                "confirmation_id + confirmation_token."
            )
        _consume_confirmation(
            db, current_user, org.id, "update_organization_status",
            data.confirmation_id, data.confirmation_token,
        )

    previous = org.status.value if org.status else None
    org.status = new_status
    org.is_active = new_status in (OrganizationStatus.ACTIVE, OrganizationStatus.APPROVED)

    from datetime import datetime as _dt
    now = _dt.utcnow()

    if new_status == OrganizationStatus.APPROVED:
        org.approved_by = current_user.id
        org.approved_at = now
    elif new_status == OrganizationStatus.REJECTED:
        org.rejection_reason = data.reason
    elif new_status == OrganizationStatus.SUSPENDED:
        org.suspended_at = now
    elif new_status == OrganizationStatus.ACTIVE and previous and previous.lower() in ("suspended", "on_hold"):
        org.reactivated_at = now
    elif new_status == OrganizationStatus.ON_HOLD:
        org.on_hold_at = now
    db.commit()

    db.add(ApprovalHistory(
        organization_id=org.id,
        action="status_change",
        previous_status=previous,
        new_status=new_status.value,
        performed_by=current_user.id,
        reason=data.reason,
    ))
    db.add(AuditLog(
        action=AuditAction.CONFIG_CHANGE,
        entity_type="Organization",
        entity_id=org.id,
        performed_by=current_user.id,
        performed_by_email=current_user.email,
        details={"previous_status": previous, "new_status": new_status.value, "reason": data.reason},
    ))
    db.commit()

    _notify_lifecycle_email(db, org, previous, new_status, data.reason)

    return {"message": f"Organization {org.name} status set to {new_status.value}."}


class OrganizationDeleteRequest(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=200, description="The organization's exact name")
    reason: Optional[str] = Field(default=None, max_length=1000)


@router.get("/organizations/{org_id}/deletion-impact", summary="What deleting this organization would do")
def organization_deletion_impact(org_id: int, db: Session = Depends(get_db), _=Depends(get_current_super_admin)):
    return organization_service.deletion_impact(db, org_id)


@router.delete("/organizations/{org_id}", summary="Delete an organization (soft delete, restorable)")
def delete_organization(
    org_id: int,
    body: OrganizationDeleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    """The single deletion path for organizations. Soft delete: users lose
    access and are signed out, the organization leaves every list, and all
    related records are retained. See organization_service for the details."""
    org = organization_service.delete_organization(db, org_id, current_user, body.confirm_name, body.reason)
    return {
        "message": f"Organization '{org.name}' was deleted. It can be restored for "
                   f"{organization_service.RESTORE_WINDOW_DAYS} days.",
        "deleted_at": org.deleted_at.isoformat() + "Z",
    }


@router.post("/organizations/{org_id}/restore", summary="Restore a deleted organization")
def restore_organization(org_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_super_admin)):
    org = organization_service.restore_organization(db, org_id, current_user)
    return {"message": f"Organization '{org.name}' was restored. Its users can sign in again."}


# Permanent deletion of an organization is intentionally not implemented (ZHR-35
# follow-up: it needs a retention policy and a decision on billing/legal records).
# The old recursive FK-walk teardown was removed with the hard-delete endpoint; it
# is in git history (before commit "organization deletion is one soft delete").


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT LOGS (org-scoped)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/organizations/{org_id}/audit-logs", summary="Audit logs for a specific organization")
def get_organization_audit_logs(
    org_id: int,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    from app.modules.hr.models import Organization
    if not db.query(Organization).filter(Organization.id == org_id).first():
        raise NotFoundException("Organization", org_id)

    q = db.query(AuditLog).filter(
        AuditLog.entity_type == "Organization",
        AuditLog.entity_id == org_id,
    )
    total = q.count()
    rows = q.order_by(AuditLog.created_at.desc()).limit(min(limit, 200)).all()
    return {"logs": [_platform_audit_item(r) for r in rows], "total": total}


# ═══════════════════════════════════════════════════════════════════════════════
# USERS (platform-wide)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/users", summary="List all platform users across organizations")
def list_users(
    search: Optional[str] = None,
    role: Optional[str] = None,
    status: Optional[str] = None,
    organization_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    from app.modules.employee.models import Employee, EmployeeStatus, UserRole

    # The platform manages TENANT ADMIN ACCOUNTS (create, reset, suspend), not tenant people. This list is therefore limited to
    # organization admins, shown as a pseudonymous reference with a masked address, and it cannot be searched by a person's
    # name, e-mail, phone or code (ZHR-PRIV-001 E01, D03; docs/privacy/platform_contact_decision.md).
    q = organization_service.visible_employees(db).filter(Employee.role == UserRole.ADMIN)

    if search:
        from app.modules.hr.models import Organization
        term = f"%{search}%"
        q = q.filter(Employee.organization_id.in_(db.query(Organization.id).filter(Organization.organization_name.ilike(term))))
    if status:
        try:
            status_enum = EmployeeStatus(status)
            q = q.filter(Employee.status == status_enum)
        except ValueError:
            pass
    if organization_id:
        q = q.filter(Employee.organization_id == organization_id)

    total = q.count()
    rows = (
        q.order_by(Employee.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    org_ids = {e.organization_id for e in rows if e.organization_id}
    org_names = {}
    if org_ids:
        from app.modules.hr.models import Organization
        for org in db.query(Organization).filter(Organization.id.in_(org_ids)).all():
            org_names[org.id] = org.name

    users = []
    for e in rows:
        from app.core.privacy.minimise import mask_email, pseudonym
        ref = pseudonym(e.id, "Org Admin")
        users.append({
            "id": e.id,
            "email": mask_email(e.email),
            "role": e.role.value if e.role else None,
            "is_active": bool(e.is_active),
            "first_name": ref,
            "last_name": "",
            "full_name": ref,
            "phone": None,
            "employee_code": None,
            "status": e.status.value if e.status else None,
            "job_title": None,
            "organization_id": e.organization_id,
            "organization_name": org_names.get(e.organization_id),
            "created_at": str(e.created_at) if e.created_at else None,
        })

    return {"users": users, "total": total}


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT / ACTIVITY / NOTIFICATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def _platform_audit_item(r) -> dict:
    """An audit row as the platform may see it. Platform-plane rows (no action_type) keep their actor and IP but their details are
    scrubbed of personal values. Tenant activity rows are reduced to role + pseudonym, action, organization and time: no
    name, e-mail, id, IP, target label or before/after values."""
    from app.core.privacy.minimise import failure_code, pseudonym, role_label, sanitize_details
    item = AuditLogItem.model_validate(r).model_dump()
    item["action"] = _enum_value(r.action)
    if r.action_type is None:
        item["details"] = sanitize_details(item.get("details"))
        return item
    ref = pseudonym(r.performed_by, role_label(r.actor_role))
    item.update({
        "performed_by": None, "performed_by_email": ref, "entity_id": None, "ip_address": None,
        "details": {"organization_id": r.organization_id, "action_type": r.action_type, "status": r.status or "success",
                    **({"failure_code": failure_code(r.error_message)} if (r.status == "failed" and r.error_message) else {})},
        "minimised": True,
    })
    return item


def _enum_value(action) -> str:
    return action.value if hasattr(action, "value") else str(action)


@router.get("/audit-logs/filters", summary="Filter options for the audit log (single source of truth)")
def audit_log_filter_options(
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    """Every action the platform can log, plus the entity types actually present,
    so the dropdowns can never drift from what is really recorded."""
    entity_types = [
        row[0] for row in db.query(AuditLog.entity_type).distinct().order_by(AuditLog.entity_type).all()
        if row[0]
    ]
    return {"actions": [a.value for a in AuditAction], "entity_types": entity_types}


@router.get("/audit-logs", summary="Audit logs (filterable, paginated)")
def list_audit_logs(
    limit: int = 50,  # legacy page-size alias (dashboard uses it)
    page: int = Query(1, ge=1),
    page_size: Optional[int] = Query(None, ge=1, le=200),
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    actor: Optional[str] = Query(None, description="Performer email (contains)"),
    search: Optional[str] = Query(None, description="Free text over actor, entity type and details"),
    ip: Optional[str] = Query(None, description="Client IP (contains)"),
    created_from: Optional[datetime] = Query(None, description="Inclusive lower bound (ISO 8601)"),
    created_before: Optional[datetime] = Query(None, description="EXCLUSIVE upper bound (ISO 8601)"),
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    """All supplied filters are ANDed. ``created_before`` is exclusive so a caller
    selecting an end *day* passes the start of the following day; both bounds are
    converted to the naive-UTC storage convention."""
    from app.core.utc_datetimes import to_naive_utc

    size = min(page_size or limit, 200)
    q = db.query(AuditLog)
    if action:
        try:
            q = q.filter(AuditLog.action == AuditAction(action.strip().lower()))
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid action: {action}")
    if entity_type:
        q = q.filter(func.lower(AuditLog.entity_type) == entity_type.strip().lower())
    # Person-level filters (entity id, actor e-mail, IP, free text over details) only ever match PLATFORM rows (no action_type).
    # A tenant's activity rows cannot be probed by an id, an e-mail or a word (E01, T02).
    platform_row = AuditLog.action_type.is_(None)
    if entity_id is not None:
        q = q.filter(AuditLog.entity_id == entity_id, platform_row)
    if actor and actor.strip():
        q = q.filter(AuditLog.performed_by_email.ilike(f"%{actor.strip()}%"), platform_row)
    if ip and ip.strip():
        q = q.filter(AuditLog.ip_address.ilike(f"%{ip.strip()}%"), platform_row)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(
            AuditLog.entity_type.ilike(term),
            and_(platform_row, or_(
                AuditLog.performed_by_email.ilike(term),
                AuditLog.ip_address.ilike(term),
                cast(AuditLog.details, Text).ilike(term),
            )),
        ))
    lower, upper = to_naive_utc(created_from), to_naive_utc(created_before)
    if lower is not None:
        q = q.filter(AuditLog.created_at >= lower)
    if upper is not None:
        q = q.filter(AuditLog.created_at < upper)

    total = q.count()
    rows = (
        q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    logs = [_platform_audit_item(r) for r in rows]
    return {"logs": logs, "total": total, "page": page, "page_size": size}


@router.get("/login-activity", summary="Recent login activity")
def list_login_activity(
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    from app.core.privacy.minimise import mask_email
    from app.modules.employee.models import Employee, UserRole
    q = db.query(LoginActivity)
    total = q.count()
    rows = q.order_by(LoginActivity.created_at.desc()).limit(min(limit, 200)).all()
    platform_ids = {uid for (uid,) in db.query(Employee.id).filter(Employee.role == UserRole.SUPER_ADMIN).all()}
    out = []
    for r in rows:
        item = {c.name: getattr(r, c.name) for c in LoginActivity.__table__.c}
        if r.user_id not in platform_ids:                 # a tenant person's sign-in: where and when, not who
            item["email"] = mask_email(r.email)
            item["user_agent"] = None
            item["failure_reason"] = None if not r.failure_reason else "FAILED"
        out.append(item)
    return {"activities": out, "total": total}


def _admin_notification_item(n, described: dict) -> dict:
    info = described.get(n.id, {})
    return {
        "id": n.id,
        "title": n.title,
        "message": n.message,
        "notification_type": n.notification_type,
        "priority": n.priority,
        "is_read": bool(n.is_read),
        "created_at": n.created_at,
        "sent_at": notification_service.sent_time(n),
        "sender_name": notification_service.sender_name(n),
        "target_type": n.target_type,
        "audience": n.audience,
        "target_summary": info.get("summary"),
        "content_available": notification_service.content_available(n),
    }


@router.get("/notifications", summary="Platform notifications")
def list_notifications(
    limit: int = 50,  # legacy page-size alias
    page: int = Query(1, ge=1),
    page_size: Optional[int] = Query(None, ge=1, le=200),
    is_read: Optional[bool] = Query(None, description="Legacy Super Admin inbox flag"),
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    size = min(page_size or limit, 200)
    q = db.query(Notification)
    if is_read is not None:
        q = q.filter(Notification.is_read.is_(is_read))
    total = q.count()
    rows = (
        q.order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    described = notification_service.describe_targets(db, rows)
    return {
        "notifications": [_admin_notification_item(n, described) for n in rows],
        "total": total,
        "page": page,
        "page_size": size,
    }


@router.get("/notifications/{notification_id}", summary="Full details of one notification")
def get_notification_details(
    notification_id: int,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    n = db.query(Notification).filter(Notification.id == notification_id).first()
    if not n:
        raise NotFoundException("Notification", notification_id)
    described = notification_service.describe_targets(db, [n])
    item = _admin_notification_item(n, described)
    item.update({
        "body_html": notification_service.safe_body_html(n),
        "channels": n.channels or ["in_app"],
        "status": n.status,
        "targets": described[n.id]["targets"],
        "created_by": n.created_by,
        "stats": notification_service.recipient_stats(db, n),
    })
    return item


@router.post("/notifications", response_model=NotificationItem, summary="Create a platform notification")
def create_notification(
    data: NotificationCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    payload = data.model_dump()
    # Super Admin BUG-11: title and message must be real text (title 3-120, message 5-5000 visible characters).
    from app.core.identity_formats import meaningful_text_problem
    problem = meaningful_text_problem((payload.get("title") or "").strip(), "Title", 3, 120)
    if problem:
        raise HTTPException(status_code=400, detail={"message": problem, "field": "title"})
    body = payload.get("body_html") if (payload.get("body_html") or "").strip() else payload.get("message")
    problem = meaningful_text_problem(body, "Message", 5, 5000)
    if problem:
        raise HTTPException(status_code=400, detail={"message": problem, "field": "message"})
    payload["title"] = payload["title"].strip()
    # The platform addresses organizations, tenant-admin roles, plans or everyone: never an individual person. Who exactly receives
    # it is worked out on the server and the platform never gets the list (ZHR-PRIV-001 D03, E01). Internal notifications the
    # system itself sends to a person (a reply to their ticket) go through the service directly, not through this endpoint.
    if payload.get("target_user_ids") or payload.get("target_user_id"):
        raise HTTPException(status_code=400, detail="Notifications cannot be addressed to individual people. Choose organizations, a role, a plan or everyone.")
    plans = [p for p in (payload.get("target_plans") or []) if p and str(p).strip()]
    if plans:
        org_ids = set(payload.get("target_org_ids") or [])
        for plan in plans:
            matched = _org_ids_by_plan(db, str(plan))
            if matched is None:
                raise HTTPException(status_code=400, detail=f"Unknown plan: {plan}.")
            org_ids |= set(matched)
        if not org_ids:
            raise HTTPException(status_code=400, detail="No organization is on the selected plan(s).")
        payload["target_org_ids"] = sorted(org_ids)
    return notification_service.create_notification(db, payload, current_user)


@router.put("/notifications/{notification_id}/read", summary="Mark a notification as read")
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    row = db.query(Notification).filter(Notification.id == notification_id).first()
    if not row:
        raise NotFoundException("Notification", notification_id)
    row.is_read = True
    db.commit()
    db.refresh(row)
    return row


@router.delete("/notifications/{notification_id}", summary="Delete a notification")
def delete_notification(
    notification_id: int,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    row = db.query(Notification).filter(Notification.id == notification_id).first()
    if not row:
        raise NotFoundException("Notification", notification_id)
    db.delete(row)
    db.commit()
    return {"message": "Notification deleted."}


# ═══════════════════════════════════════════════════════════════════════════════
# PLATFORM SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/platform-settings", response_model=list[PlatformSettingItem], summary="List platform settings")
def list_platform_settings(db: Session = Depends(get_db), _=Depends(get_current_super_admin)):
    return db.query(PlatformSetting).order_by(PlatformSetting.category, PlatformSetting.key).all()


@router.put("/platform-settings/{key}", response_model=PlatformSettingItem, summary="Update a platform setting")
def update_platform_setting(
    key: str,
    data: PlatformSettingUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if not row:
        raise NotFoundException("PlatformSetting", key)
    row.value = data.value
    db.commit()
    db.refresh(row)
    # The entitlement middleware caches the staging list (Part C); make an ops
    # edit take effect on the very next request instead of after the 30s TTL.
    if key == "entitlement_staged_org_ids":
        from app.core.cache import invalidate_cache
        invalidate_cache("entitlement_staged_org_ids")
    db.add(AuditLog(
        action=AuditAction.CONFIG_CHANGE,
        entity_type="PlatformSetting",
        entity_id=row.id,
        performed_by=current_user.id,
        performed_by_email=current_user.email,
        details={"key": key},
    ))
    db.commit()
    return row


@router.get("/email-logs", response_model=EmailDeliveryLogResponse, summary="List email delivery logs")
def list_email_logs(
    status: Optional[str] = None,
    recipient_email: Optional[str] = None,
    organization_id: Optional[int] = None,
    page: int = 1,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(get_current_super_admin),
):
    query = db.query(EmailDeliveryLog)
    if status:
        query = query.filter(EmailDeliveryLog.status == status)
    # no search by recipient address: the platform cannot check whether a person is a tenant's user (E01)
    if organization_id:
        query = query.filter(EmailDeliveryLog.organization_id == organization_id)

    total = query.count()
    offset = (page - 1) * limit
    logs = query.order_by(EmailDeliveryLog.sent_at.desc()).offset(offset).limit(limit).all()

    from app.core.privacy.minimise import failure_code, mask_email
    items = []
    for l in logs:
        item = EmailDeliveryLogItem.model_validate(l)
        item.recipient_email = mask_email(l.recipient_email) or "••••"
        item.subject = None                                # subjects can name people
        item.context_data = None                           # template variables hold names, links and tokens
        item.error_message = failure_code(l.error_message)
        items.append(item)
    return EmailDeliveryLogResponse(
        list=items,
        total=total,
        page=page,
        limit=limit,
    )


# ── Public health probe (no auth) ─────────────────────────────────────────────
@router.get("/health", include_in_schema=False, summary="Readiness probe")
def health(strict: bool = False, db: Session = Depends(get_db)):
    """Readiness: the database must answer (else 503). Redis is reported too: "ok", "down", or "off" (not configured).
    The app keeps working without Redis (caches fall back), so by default a Redis outage reports {"status": "degraded"}
    with 200 — the deploy probe must not roll back a release over a cache blip. Monitoring calls ?strict=1, which turns
    a configured-but-down Redis into a 503 so it pages someone. No secrets or hostnames are returned."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc_info:
        logger.error("Health check DB connectivity failed: %s", exc_info)
        raise ZoikoException(503, "SERVICE_UNAVAILABLE", "Database unreachable") from exc_info

    from app.config import settings as _settings
    if not _settings.REDIS_URL:
        redis_state = "off"
    else:
        from app.core.redis_client import ping as _redis_ping
        redis_state = "ok" if _redis_ping() else "down"
    if redis_state == "down":
        logger.error("Health check: Redis is configured but does not answer PING")
        if strict:
            raise ZoikoException(503, "SERVICE_UNAVAILABLE", "Cache (Redis) unreachable")
    return {
        "status": "degraded" if redis_state == "down" else "ok",
        "checks": {"database": "ok", "redis": redis_state},
    }


@router.get("/cache-stats", summary="Redis response cache stats", tags=["Super Admin"])
def cache_stats(current_user=Depends(get_current_super_admin)):
    """Return basic cache health and connection info for monitoring."""
    from app.core.response_cache import cache_stats
    from app.core.redis_client import ping as redis_ping
    return {
        "redis_ping": redis_ping(),
        "stats": cache_stats(),
    }

def _mask_client_id(value: str) -> str:
    return value if len(value) <= 8 else f"{value[:4]}…{value[-4:]}"


def compute_identity_providers(env: Optional[dict] = None, db=None, paths: Optional[set] = None) -> list[dict]:
    """Provider status derived from real config. Never includes secrets.

    Whether a provider *can actually sign anyone in* is not a flag anyone
    maintains — it is read off the route table of the running app. The day a
    Google callback route exists, the provider reports Active with no
    code change; until then it can only ever report "Configured, disabled".

    Active                    credentials present AND a login route is served
    Connected                 built-in auth with a served route and real sign-ins
    Configured, disabled      credentials present but no working login route
    Not configured            credentials missing
    """
    import os

    from app.modules.integrations.hub_apps import (
        email_app, provider_login_flows, registered_auth_paths,
    )

    if env is None:
        # credentials may live in the .env file (read by the settings) rather than in the process environment
        from app.config import settings as _settings
        env = {
            **os.environ,
            "GOOGLE_CLIENT_ID": os.environ.get("GOOGLE_CLIENT_ID") or _settings.GOOGLE_CLIENT_ID,
            "GOOGLE_CLIENT_SECRET": os.environ.get("GOOGLE_CLIENT_SECRET") or _settings.GOOGLE_CLIENT_SECRET,
        }
    specs = [
        ("google", "Google Workspace OIDC", "Single Sign-On", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"),
    ]
    paths = registered_auth_paths() if paths is None else paths
    providers = []
    for key, name, kind, id_var, secret_var in specs:
        client_id = (env.get(id_var) or "").strip()
        configured = bool(client_id and (env.get(secret_var) or "").strip())
        flows = provider_login_flows(paths, key)
        if not configured:
            status = "Not configured"
        elif flows:
            status = "Active"
        else:
            status = "Configured, disabled"
        providers.append({
            "key": key,
            "name": name,
            "type": kind,
            "status": status,
            "client_id": _mask_client_id(client_id) if configured else None,
            "required_env": [id_var, secret_var],
            "login_routes": flows,
        })
    builtin = email_app(db=db, paths=paths)
    providers.append({
        "key": "email",
        "name": "Email & Password",
        "type": "Built-in",
        "status": builtin["status"],
        "client_id": None,
        "required_env": [],
        "login_routes": builtin["details"]["login_routes"],
        "metrics": builtin["metrics"],
        "last_activity_at": builtin["last_activity_at"],
    })
    return providers


@router.get("/identity-providers", response_model=dict, summary="Identity provider status")
def identity_providers(db: Session = Depends(get_db), current_user=Depends(get_current_super_admin)):
    """Identity provider status computed server-side. Never returns secrets."""
    return {"providers": compute_identity_providers(db=db)}


@router.get("/active-sessions", response_model=dict, summary="Active auth sessions")
def active_sessions(current_user=Depends(get_current_super_admin)):
    """Return active authentication sessions across the platform.
    
    If session tracking is not enabled (no persisted session table),
    returns a status indicating this rather than dummy data.
    """
    # Check if session tracking is enabled
    # Currently, there is no active_sessions or refresh_tokens table
    # that records sessions on login with IP, user agent, last_active, etc.
    # Until a sessions table is added, report that tracking is not enabled.
    return {
        "session_tracking": "not_enabled",
        "message": "Session tracking is not enabled. No persisted session table found. "
                   "Login activity is logged via LoginActivity, but current sessions "
                   "are not tracked. To enable, add a refresh_tokens/sessions table "
                   "with migration that records sessions on login and supports revocation.",
        "sessions": [],
    }
