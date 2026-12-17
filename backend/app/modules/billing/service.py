"""
modules/billing/service.py
----------------------------
Business logic for the billing foundation + lifecycle phase: subscription lookup,
billable-workforce classification/snapshotting, entitlement snapshot,
plan catalog management, evaluations, conversions, subscription changes,
discounts, and billing audit logging.

The workforce classification rules below implement Section 4 (A1-A10) of
ZHR-COM-BILL-001 as a *read-derived* first pass: they classify each Employee
against today's HR employment status rather than an event-sourced lifecycle
ledger (Section 22), which is a later phase. `CATALOG_VERSION_DRAFT` marks
every artifact produced here as pending the real approved catalog (Section 3).
"""

import logging
from app.core.field_rules import raise_if_errors
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko.billing.service")

from app.modules.integrations.events import emit_event
from app.core.exceptions import (
    BadRequestException,
    NotFoundException,
)
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType
from app.modules.billing.models import (
    BillingAuditAction,
    BillingAuditLog,
    BillingConversion,
    BillingCycle,
    BillingDiscount,
    BillingInvoice,
    BillingPlan,
    BillingSubscription,
    BillingWorkerState,
    BillableWorkforceSnapshot,
    BillingClassification,
    DataClassification,
    EvaluationStatus,
    OrganizationEvaluation,
    PlanCode,
    SubscriptionStatus,
    WorkerCommercialCategory,
    WorkerCommercialState,
)

CATALOG_VERSION_DRAFT = "ZHR-COM-BILL-001-v1-draft"
INCLUSION_RULE_VERSION_DRAFT = "v1-draft"

# Back-billing tolerance: 15 minutes (Section 17)
BACK_BILLING_TOLERANCE = timedelta(minutes=15)

# Section 4/A4: employment has ended -> stop future billable quantity.
_TERMINAL_STATUSES = {
    EmployeeStatus.TERMINATED,
    EmployeeStatus.RESIGNED,
    EmployeeStatus.DEACTIVATED,
    EmployeeStatus.ARCHIVED,
}

# Section 4/A3: leave and access-level restrictions (suspended/locked) do not
# end the employment relationship, so they stay billable by default.
_ACTIVE_BILLABLE_STATUSES = {
    EmployeeStatus.ACTIVE,
    EmployeeStatus.ON_LEAVE,
    EmployeeStatus.SUSPENDED,
    EmployeeStatus.LOCKED,
    EmployeeStatus.PASSWORD_RESET_REQUIRED,
}

# Section 4/A6: only approved worker categories are billable by default;
# anything else (contractor/intern/unclassified) defaults to review rather
# than being auto-charged.
_STANDARD_EMPLOYMENT_TYPES = {
    EmploymentType.FULL_TIME,
    EmploymentType.PART_TIME,
    EmploymentType.PROBATION,
}


def role_value(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


# ── Workforce classification ──────────────────────────────────────────────────

def classify_employee(employee: Employee) -> tuple[WorkerCommercialState, WorkerCommercialCategory]:
    """Derive (commercial_state, worker_commercial_category) from today's HR
    employment fields. Conservative by design: anything ambiguous resolves to
    PENDING_REVIEW / EXCLUDED_NON_BILLABLE rather than being auto-billed."""
    if employee.employment_type == EmploymentType.CONTRACT:
        category = WorkerCommercialCategory.CONTRACTOR
    elif employee.employment_type == EmploymentType.INTERN:
        category = WorkerCommercialCategory.INTERN
    elif employee.employment_type in _STANDARD_EMPLOYMENT_TYPES:
        category = WorkerCommercialCategory.EMPLOYEE
    else:
        category = WorkerCommercialCategory.OTHER_NON_EMPLOYEE

    if employee.status in _TERMINAL_STATUSES:
        state = WorkerCommercialState.FORMER_NON_BILLABLE
    elif employee.status in _ACTIVE_BILLABLE_STATUSES:
        state = (
            WorkerCommercialState.ACTIVE_BILLABLE
            if category == WorkerCommercialCategory.EMPLOYEE
            else WorkerCommercialState.EXCLUDED_NON_BILLABLE
        )
    else:
        state = WorkerCommercialState.PENDING_REVIEW

    return state, category


# ── Subscription helpers ──────────────────────────────────────────────────────

def get_or_create_subscription(db: Session, organization_id: int) -> BillingSubscription:
    subscription = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    if subscription:
        return subscription

    from app.modules.hr.models import Organization

    if not db.query(Organization).filter(Organization.id == organization_id).first():
        raise NotFoundException("Organization", organization_id)

    subscription = BillingSubscription(
        organization_id=organization_id,
        billing_classification=BillingClassification.INTERNAL,
        status=SubscriptionStatus.EVALUATION,
    )
    db.add(subscription)
    db.commit()
    db.refresh(subscription)
    return subscription


def clear_delinquency_restriction(db: Session, organization_id: int) -> bool:
    """Return True when a recovered delinquency may be lifted (no other
    suspension/restriction reason exists), so PAYMENT_RECOVERED can restore
    the subscription to ACTIVE automatically (Section 22).

    This is the single place that decides whether restoration is safe. If a
    future suspension/restriction source (platform suspend, enterprise hold,
    legal block) is introduced, it must be added here so recovery respects it.
    """
    from app.modules.hr.models import Organization, OrganizationStatus

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        return False
    if org.status in (OrganizationStatus.SUSPENDED, OrganizationStatus.DEACTIVATED, OrganizationStatus.ON_HOLD):
        return False
    return True


def to_overview_response(db: Session, subscription: BillingSubscription, trimmed: bool) -> dict:
    """Full response for Organization Owner / Organization Admin / Billing Admin.
    Trimmed response (HR Admin only) exposes plan + workforce usage only, per
    Section 19's 'no financial detail by default' rule. evaluation_ends_at is
    never trimmed — the trial countdown isn't financial detail."""
    plan_name = None
    if subscription.plan_id:
        plan = db.query(BillingPlan).filter(BillingPlan.id == subscription.plan_id).first()
        if plan:
            plan_name = plan.name

    active_evaluation = get_active_evaluation(db, subscription.organization_id)
    evaluation_ends_at = active_evaluation.evaluation_ends_at if active_evaluation else None

    if trimmed:
        return {
            "organization_id": subscription.organization_id,
            "billing_classification": None,
            "status": None,
            "billing_channel": None,
            "plan_id": None,
            "plan_code": role_value(subscription.plan_code) if subscription.plan_code else None,
            "plan_name": plan_name,
            "price_catalog_version": None,
            "billing_metric": role_value(subscription.billing_metric) if subscription.billing_metric else None,
            "quantity": subscription.quantity,
            "committed_quantity": None,
            "service_start_at": None,
            "evaluation_ends_at": evaluation_ends_at,
        }
    return {
        "organization_id": subscription.organization_id,
        "billing_classification": role_value(subscription.billing_classification),
        "status": role_value(subscription.status),
        "billing_channel": role_value(subscription.billing_channel) if subscription.billing_channel else None,
        "plan_id": subscription.plan_id,
        "plan_code": role_value(subscription.plan_code) if subscription.plan_code else None,
        "plan_name": plan_name,
        "price_catalog_version": subscription.price_catalog_version,
        "billing_metric": role_value(subscription.billing_metric) if subscription.billing_metric else None,
        "quantity": subscription.quantity,
        "committed_quantity": subscription.committed_quantity,
        "service_start_at": subscription.service_start_at,
        "evaluation_ends_at": evaluation_ends_at,
        # BUG-47: the Billing & Plan page shows this as "Renews on" (or "Access until" once a cancellation is scheduled);
        # it was never sent, so every paid plan said "Not scheduled".
        "renewal_anchor_date": subscription.renewal_anchor_date,
        "billing_cycle": role_value(subscription.billing_cycle) if subscription.billing_cycle else None,
    }


# ── Workforce snapshot ────────────────────────────────────────────────────────

def recompute_billable_workforce_snapshot(db: Session, organization_id: int) -> BillableWorkforceSnapshot:
    from app.modules.hr.models import Organization

    if not db.query(Organization).filter(Organization.id == organization_id).first():
        raise NotFoundException("Organization", organization_id)

    employees = db.query(Employee).filter(Employee.organization_id == organization_id).all()

    billable_count = 0
    for employee in employees:
        state, category = classify_employee(employee)
        if state == WorkerCommercialState.ACTIVE_BILLABLE:
            billable_count += 1

        worker_state = (
            db.query(BillingWorkerState)
            .filter(BillingWorkerState.employee_id == employee.id)
            .first()
        )
        if worker_state is None:
            worker_state = BillingWorkerState(
                employee_id=employee.id,
                organization_id=organization_id,
                billing_inclusion_rule_version=INCLUSION_RULE_VERSION_DRAFT,
            )
            db.add(worker_state)

        worker_state.commercial_state = state
        worker_state.worker_commercial_category = category
        worker_state.updated_at = datetime.utcnow()

    snapshot = BillableWorkforceSnapshot(
        organization_id=organization_id,
        quantity=billable_count,
        catalog_version=CATALOG_VERSION_DRAFT,
        reconciliation_status="derived_from_hr_state",
    )
    db.add(snapshot)

    subscription = get_or_create_subscription(db, organization_id)
    subscription.quantity = billable_count

    db.commit()
    db.refresh(snapshot)
    return snapshot


def get_latest_workforce_snapshot(db: Session, organization_id: int) -> BillableWorkforceSnapshot:
    snapshot = (
        db.query(BillableWorkforceSnapshot)
        .filter(BillableWorkforceSnapshot.organization_id == organization_id)
        .order_by(BillableWorkforceSnapshot.snapshot_at.desc())
        .first()
    )
    if snapshot is None:
        snapshot = recompute_billable_workforce_snapshot(db, organization_id)
    return snapshot


def get_worker_states(db: Session, organization_id: int) -> list[BillingWorkerState]:
    return (
        db.query(BillingWorkerState)
        .filter(BillingWorkerState.organization_id == organization_id)
        .all()
    )


# ── Plan catalog ──────────────────────────────────────────────────────────────

def get_plans(db: Session, active_only: bool = False) -> list[BillingPlan]:
    q = db.query(BillingPlan).order_by(BillingPlan.code, BillingPlan.catalog_version.desc())
    if active_only:
        q = q.filter(BillingPlan.is_active == True)
    return q.all()


def get_plan_by_id(db: Session, plan_id: int) -> BillingPlan:
    plan = db.query(BillingPlan).filter(BillingPlan.id == plan_id).first()
    if not plan:
        raise NotFoundException("BillingPlan", plan_id)
    return plan


def is_plan_catalog_version_referenced(db: Session, catalog_version: str) -> bool:
    """Check if any billing_conversion references this catalog version."""
    return db.query(BillingConversion).filter(
        BillingConversion.catalog_version == catalog_version
    ).first() is not None


def get_plan_by_code_and_version(db: Session, code, catalog_version: str) -> Optional[BillingPlan]:
    """Find an existing plan by (code, catalog_version).

    billing_plans has no unique constraint on this pair, so a duplicate create
    used to slip through and leave the catalog ambiguous (two ENTERPRISE rows in
    one version). create_plan uses this to answer with a 409 naming the existing
    draft instead of silently adding another one.
    """
    return (
        db.query(BillingPlan)
        .filter(
            BillingPlan.code == code,
            BillingPlan.catalog_version == catalog_version,
        )
        .order_by(BillingPlan.id)
        .first()
    )


def suggest_next_catalog_version(db: Session, base_version: str) -> str:
    """Next unused version string after `base_version`.

    Bumps a trailing `-vN` when present (ZHR-COM-BILL-001-v1 -> ...-v2) so the
    answer stays inside the project's naming convention, and falls back to an
    incrementing suffix otherwise. Used to turn a dead-end "already exists"
    into an actionable next step.
    """
    import re

    existing = {
        v for (v,) in db.query(BillingPlan.catalog_version).distinct().all() if v
    }
    clean = (base_version or "").strip()
    match = re.match(r"^(.*?)(\d+)$", clean)

    if match:
        prefix, digits = match.group(1), match.group(2)
        n = int(digits)
        while True:
            n += 1
            candidate = f"{prefix}{n}"
            if candidate not in existing:
                return candidate

    n = 2
    while f"{clean}-v{n}" in existing:
        n += 1
    return f"{clean}-v{n}"


def plan_to_dict(plan: BillingPlan) -> dict:
    return {
        "id": plan.id,
        "code": role_value(plan.code),
        "name": plan.name,
        "catalog_version": plan.catalog_version,
        "billing_metric": role_value(plan.billing_metric),
        "is_active": plan.is_active,
        "is_contract_priced": plan.is_contract_priced,
        "is_self_serve_enabled": plan.is_self_serve_enabled,
        "is_published": plan.published_at is not None,
        "monthly_price": float(plan.monthly_price) if plan.monthly_price is not None else None,
        "annual_price": float(plan.annual_price) if plan.annual_price is not None else None,
        "currency": plan.currency,
        "description": plan.description,
        "tax_category": role_value(plan.tax_category) if plan.tax_category else None,
        "stripe_product_id": plan.stripe_product_id,
        "stripe_monthly_price_id": plan.stripe_monthly_price_id,
        "stripe_annual_price_id": plan.stripe_annual_price_id,
        "published_at": plan.published_at.isoformat() if plan.published_at else None,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
    }


# ── Evaluations ───────────────────────────────────────────────────────────────

def start_evaluation(
    db: Session,
    organization_id: int,
    evaluation_ends_at: datetime,
    approved_package_scope: Optional[str] = None,
    data_classification: DataClassification = DataClassification.SYNTHETIC,
    conversion_owner: Optional[str] = None,
) -> OrganizationEvaluation:
    from app.modules.hr.models import Organization

    if not db.query(Organization).filter(Organization.id == organization_id).first():
        raise NotFoundException("Organization", organization_id)

    # Check for existing active evaluation
    existing = get_active_evaluation(db, organization_id)
    if existing:
        raise BadRequestException("Organization already has an active evaluation.")

    evaluation = OrganizationEvaluation(
        organization_id=organization_id,
        evaluation_ends_at=evaluation_ends_at,
        approved_package_scope=approved_package_scope,
        data_classification=data_classification,
        conversion_owner=conversion_owner,
        status=EvaluationStatus.ACTIVE,
    )
    db.add(evaluation)

    # Update subscription classification
    subscription = get_or_create_subscription(db, organization_id)
    subscription.billing_classification = BillingClassification.EVALUATION
    subscription.status = SubscriptionStatus.EVALUATION

    db.commit()
    db.refresh(evaluation)

    # ZHR-COM-009 — notify the conversion owner (or billing recipients) that
    # the evaluation workspace is live. Courtesy email only: never break the
    # registration/onboarding call over a send failure.
    try:
        from app.services.email_service import resolve_billing_recipients, send_evaluation_started_email
        recipients = [conversion_owner] if conversion_owner else resolve_billing_recipients(db, organization_id)
        org_name = _org_display_name(db, organization_id)
        end_display = evaluation.evaluation_ends_at.strftime("%B %d, %Y") if evaluation.evaluation_ends_at else ""
        for email in recipients:
            if email:
                send_evaluation_started_email(email, org_name, end_display, db=db, organization_id=organization_id)
    except Exception as e:
        logger.error("[evaluation] Failed to send evaluation-start email for org %d: %s", organization_id, e)

    return evaluation


def get_active_evaluation(db: Session, organization_id: int) -> Optional[OrganizationEvaluation]:
    return (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.organization_id == organization_id,
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
        )
        .first()
    )


def get_evaluation(db: Session, evaluation_id: int) -> OrganizationEvaluation:
    evaluation = db.query(OrganizationEvaluation).filter(
        OrganizationEvaluation.id == evaluation_id
    ).first()
    if not evaluation:
        raise NotFoundException("OrganizationEvaluation", evaluation_id)
    return evaluation


def list_platform_evaluations(
    db: Session,
    status: str | None = None,
    expiring_within_days: int | None = None,
    organization_id: int | None = None,
    page: int = 1,
    limit: int = 50,
) -> tuple[list[dict], int]:
    """Platform-wide evaluations list across all organizations, with filters
    and pagination — mirrors list_platform_invoices()'s exact shape."""
    from app.modules.hr.models import Organization

    q = db.query(OrganizationEvaluation)

    if status:
        try:
            q = q.filter(OrganizationEvaluation.status == EvaluationStatus[status.upper()])
        except KeyError:
            q = q.filter(OrganizationEvaluation.status == status)
    if organization_id:
        q = q.filter(OrganizationEvaluation.organization_id == organization_id)
    if expiring_within_days is not None:
        q = q.filter(
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            OrganizationEvaluation.evaluation_ends_at <= datetime.utcnow() + timedelta(days=expiring_within_days),
        )

    total = q.count()

    offset = max(0, (page - 1) * limit)
    order_col = (
        OrganizationEvaluation.evaluation_ends_at.asc()
        if expiring_within_days is not None
        else OrganizationEvaluation.created_at.desc()
    )
    evaluations = q.order_by(order_col).offset(offset).limit(limit).all()

    org_map = {}
    try:
        from app.modules.super_admin.organization_service import org_names_by_id
        org_map = org_names_by_id(db, {ev.organization_id for ev in evaluations}, include_deleted=True)  # this page's orgs, deleted ones named
    except Exception:
        pass

    items = []
    for ev in evaluations:
        items.append({
            "id": ev.id,
            "organization_id": ev.organization_id,
            "organization_name": org_map.get(ev.organization_id) or f"Org #{ev.organization_id}",
            "evaluation_ends_at": ev.evaluation_ends_at,
            "approved_package_scope": ev.approved_package_scope,
            "data_classification": role_value(ev.data_classification),
            "conversion_owner": ev.conversion_owner,
            "status": role_value(ev.status),
            "created_at": ev.created_at,
            "updated_at": ev.updated_at,
        })

    return items, total


def get_org_evaluations(db: Session, organization_id: int) -> list[OrganizationEvaluation]:
    return (
        db.query(OrganizationEvaluation)
        .filter(OrganizationEvaluation.organization_id == organization_id)
        .order_by(OrganizationEvaluation.created_at.desc())
        .all()
    )


def end_evaluation(db: Session, evaluation_id: int) -> OrganizationEvaluation:
    evaluation = get_evaluation(db, evaluation_id)
    if evaluation.status != EvaluationStatus.ACTIVE:
        raise BadRequestException("Evaluation is not active.")

    evaluation.status = EvaluationStatus.EVALUATION_ENDED

    # A trial that ends without a conversion is no longer a live entitlements
    # source: flip the subscription out of EVALUATION so the entitlement
    # resolver and the auth gate revoke access immediately (mirrors
    # expire_overdue_evaluations). A real ACTIVE/commercial subscription is
    # never overwritten.
    subscription = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == evaluation.organization_id)
        .first()
    )
    if subscription and subscription.status == SubscriptionStatus.EVALUATION:
        subscription.status = SubscriptionStatus.EVALUATION_EXPIRED

    db.commit()
    db.refresh(evaluation)
    return evaluation


def extend_evaluation(db: Session, evaluation_id: int, new_end: datetime) -> tuple[OrganizationEvaluation, dict]:
    """Super Admin BUG-07: give an evaluation more time. An active one gets a later end date; an ended one
    is reopened until the new date (unless the organization has since become a paying account or has
    another evaluation running). Returns the evaluation and the before-state for the audit trail."""
    evaluation = get_evaluation(db, evaluation_id)
    if evaluation.status == EvaluationStatus.CONVERTED:
        raise BadRequestException("This evaluation was converted to a paid plan, so it can't be extended. "
                                  "Use Plan Changes to upgrade the plan.")
    if new_end.tzinfo is not None:
        new_end = new_end.astimezone(timezone.utc).replace(tzinfo=None)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if new_end <= now:
        raise_if_errors({"evaluation_ends_at": "Choose a new end date in the future."})
    current_end = evaluation.evaluation_ends_at
    if current_end is not None and current_end.tzinfo is not None:
        current_end = current_end.astimezone(timezone.utc).replace(tzinfo=None)
    if evaluation.status == EvaluationStatus.ACTIVE and current_end and new_end <= current_end:
        raise_if_errors({"evaluation_ends_at": "Choose a date after the current end date to extend the evaluation."})
    if new_end > now + timedelta(days=366):
        raise_if_errors({"evaluation_ends_at": "An evaluation can be extended by up to a year at a time."})

    before = {"status": role_value(evaluation.status),
              "evaluation_ends_at": evaluation.evaluation_ends_at.isoformat() if evaluation.evaluation_ends_at else None}
    subscription = get_or_create_subscription(db, evaluation.organization_id)
    if evaluation.status == EvaluationStatus.EVALUATION_ENDED:
        if (subscription.billing_classification == BillingClassification.COMMERCIAL
                and subscription.status == SubscriptionStatus.ACTIVE):
            raise BadRequestException("This organization is already a paying account, so the evaluation can't be reopened.")
        other = get_active_evaluation(db, evaluation.organization_id)
        if other and other.id != evaluation.id:
            raise BadRequestException("This organization already has another evaluation running.")
        evaluation.status = EvaluationStatus.ACTIVE
        subscription.billing_classification = BillingClassification.EVALUATION
        subscription.status = SubscriptionStatus.EVALUATION
    evaluation.evaluation_ends_at = new_end
    db.commit()
    db.refresh(evaluation)
    return evaluation, before


def expire_overdue_evaluations(db: Session) -> list[OrganizationEvaluation]:
    """Daily walk (ZHR-COM-ENT-001 §9): any ACTIVE evaluation past its
    evaluation_ends_at ends automatically — no charge, no Stripe/provider call.
    If the linked subscription never converted (still EVALUATION), it moves to
    EVALUATION_EXPIRED so the frontend can render the distinction."""
    overdue = (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            OrganizationEvaluation.evaluation_ends_at < datetime.utcnow(),
        )
        .all()
    )

    expired = []
    for evaluation in overdue:
        # ACTIVE -> EVALUATION_ENDED as a conditional UPDATE: two workers walking
        # the same overdue evaluation must not both end it and both email the
        # owner. Whoever loses the update skips the row entirely.
        ended = (
            db.query(OrganizationEvaluation)
            .filter(
                OrganizationEvaluation.id == evaluation.id,
                OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            )
            .update(
                {OrganizationEvaluation.status: EvaluationStatus.EVALUATION_ENDED},
                synchronize_session=False,
            )
        )
        db.commit()
        if not ended:
            logger.info("[evaluation] Evaluation %s already expired elsewhere; skipping", evaluation.id)
            continue
        db.refresh(evaluation)

        subscription = get_or_create_subscription(db, evaluation.organization_id)
        if subscription.status == SubscriptionStatus.EVALUATION:
            subscription.status = SubscriptionStatus.EVALUATION_EXPIRED
            db.commit()

        # Bulk .update() above bypasses the ORM flush listeners, so invalidate
        # the cached org-access decision explicitly for this org.
        from app.core import org_access
        org_access.invalidate_org_access(evaluation.organization_id)

        log_billing_audit(
            db,
            actor=None,
            organization_id=evaluation.organization_id,
            action=BillingAuditAction.EVALUATION_ENDED,
            entity_type="OrganizationEvaluation",
            entity_id=evaluation.id,
            before={"status": "active"},
            after={"status": "evaluation_ended"},
            reason="auto_expired",
            source="scheduler",
        )
        _send_evaluation_milestone_email(db, evaluation, "expired")
        expired.append(evaluation)

    return expired


def _org_display_name(db: Session, organization_id: int) -> str:
    from app.modules.hr.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return (org.name if org else None) or f"Organization #{organization_id}"


def _claim_milestone(db: Session, evaluation_id: int, column: str, now) -> bool:
    """Compare-and-set claim on a milestone marker.

    Scheduled walks can run in more than one worker (and be triggered by hand
    while the scheduler is running). Reading "was this sent?" and then writing it
    is a race: both workers see NULL and both send. A single conditional UPDATE
    makes exactly one of them win, so a milestone is emailed once. Returns True
    for the winner only.
    """
    won = (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.id == evaluation_id,
            getattr(OrganizationEvaluation, column).is_(None),
        )
        .update({getattr(OrganizationEvaluation, column): now}, synchronize_session=False)
    )
    db.commit()
    return won == 1


def _send_evaluation_milestone_email(db: Session, evaluation: OrganizationEvaluation, milestone: str) -> None:
    """milestone: '7d' | 'halfway' | '2d' | 'expired'. No-op (logged, not
    raised) if the evaluation has no conversion_owner or if sending fails —
    a milestone email is a courtesy notification, never allowed to break the
    scheduler job (expiry/reminder walks) that calls it."""
    if not evaluation.conversion_owner:
        return
    from app.services import email_service

    org_name = _org_display_name(db, evaluation.organization_id)
    ends_at_display = evaluation.evaluation_ends_at.strftime("%B %d, %Y") if evaluation.evaluation_ends_at else ""
    sender = {
        "7d": email_service.send_evaluation_7_days_remaining,
        "halfway": email_service.send_evaluation_halfway_email,
        "2d": email_service.send_evaluation_2_days_remaining,
        "expired": email_service.send_evaluation_expired,
    }[milestone]
    try:
        sender(
            evaluation.conversion_owner, org_name, ends_at_display,
            db=db, organization_id=evaluation.organization_id,
        )
        logger.info(
            "[evaluation] Sent %s milestone email for evaluation %s to %s",
            milestone, evaluation.id, evaluation.conversion_owner,
        )
    except Exception as e:
        logger.error(
            "[evaluation] Failed to send %s milestone email for evaluation %s: %s",
            milestone, evaluation.id, e,
        )


def send_evaluation_reminders(db: Session) -> dict:
    """Daily walk (ZHR-COM-ENT-001 §8.1): send the 7-day and 2-day reminder
    emails exactly once per evaluation. Never touches evaluation/subscription
    status — expiry is expire_overdue_evaluations()'s job. Reminder windows
    are wide (±12h) so a job restart or clock skew doesn't skip a send."""
    now = datetime.utcnow()
    sent_7d = 0
    sent_2d = 0

    due_7d = (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            OrganizationEvaluation.reminder_7d_sent_at.is_(None),
            OrganizationEvaluation.evaluation_ends_at >= now + timedelta(days=6, hours=12),
            OrganizationEvaluation.evaluation_ends_at <= now + timedelta(days=7, hours=12),
        )
        .all()
    )
    for evaluation in due_7d:
        if not _claim_milestone(db, evaluation.id, "reminder_7d_sent_at", now):
            continue
        _send_evaluation_milestone_email(db, evaluation, "7d")
        sent_7d += 1

    due_2d = (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            OrganizationEvaluation.reminder_2d_sent_at.is_(None),
            OrganizationEvaluation.evaluation_ends_at >= now + timedelta(days=1, hours=12),
            OrganizationEvaluation.evaluation_ends_at <= now + timedelta(days=2, hours=12),
        )
        .all()
    )
    for evaluation in due_2d:
        if not _claim_milestone(db, evaluation.id, "reminder_2d_sent_at", now):
            continue
        _send_evaluation_milestone_email(db, evaluation, "2d")
        sent_2d += 1

    # Halfway (ZHR-COM-010) — the midpoint between evaluation creation and
    # its deadline. Center-windowed (±12h) like the fixed-day reminders so a
    # job restart or clock skew cannot skip or double-send it.
    sent_halfway = 0
    halfway_candidates = (
        db.query(OrganizationEvaluation)
        .filter(
            OrganizationEvaluation.status == EvaluationStatus.ACTIVE,
            OrganizationEvaluation.reminder_halfway_sent_at.is_(None),
        )
        .all()
    )
    for evaluation in halfway_candidates:
        if not evaluation.created_at or not evaluation.evaluation_ends_at:
            continue
        midpoint = evaluation.created_at + (evaluation.evaluation_ends_at - evaluation.created_at) / 2
        if (
            now - timedelta(hours=12) <= midpoint <= now + timedelta(hours=12)
        ):
            if not _claim_milestone(db, evaluation.id, "reminder_halfway_sent_at", now):
                continue
            _send_evaluation_milestone_email(db, evaluation, "halfway")
            sent_halfway += 1

    return {"sent_7d": sent_7d, "sent_halfway": sent_halfway, "sent_2d": sent_2d}


# ── Conversion ────────────────────────────────────────────────────────────────

def convert_evaluation(
    db: Session,
    evaluation_id: int,
    plan_id: int,
    billing_cycle: BillingCycle,
    quantity_basis: str,
    commercial_effective_at: datetime,
    approver: str,
    order_form_reference: Optional[str] = None,
    implementation_sow_reference: Optional[str] = None,
    signed_agreement_reference: Optional[str] = None,
    actor=None,
) -> BillingConversion:
    evaluation = get_evaluation(db, evaluation_id)
    if evaluation.status == EvaluationStatus.CONVERTED:
        raise BadRequestException(
            "This account has already been converted to a commercial account."
        )
    # Super Admin BUG-07: an evaluation that has ended (the customer decided after the trial) can still be
    # converted to a paid plan; only an already-converted one cannot.
    if evaluation.status not in (EvaluationStatus.ACTIVE, EvaluationStatus.EVALUATION_ENDED):
        raise BadRequestException(
            f"Evaluation is {role_value(evaluation.status).replace('_', ' ')}, so it cannot be converted."
        )

    plan = get_plan_by_id(db, plan_id)
    from app.modules.billing import seat_policy
    seat_policy.check_plan_fits(db, evaluation.organization_id, plan.code)

    # Back-billing rejection (Section 17): reject if commercial_effective_at
    # is earlier than now minus tolerance, unless signed agreement provided.
    # The API hands us a tz-aware UTC instant (browser `toISOString()`); the
    # platform stores naive UTC, so normalise before comparing or persisting.
    if commercial_effective_at.tzinfo is not None:
        commercial_effective_at = (
            commercial_effective_at.astimezone(timezone.utc).replace(tzinfo=None)
        )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if commercial_effective_at < (now - BACK_BILLING_TOLERANCE):
        if not signed_agreement_reference:
            raise BadRequestException(
                "commercial_effective_at is before the allowed window. "
                "Provide a signed_agreement_reference to allow back-dating."
            )

    # Enterprise-only requirements: order_form_reference required when
    # is_contract_priced or committed_quantity is set.
    if plan.is_contract_priced:
        if not order_form_reference:
            raise BadRequestException(
                "order_form_reference is required for contract-priced plans."
            )

    subscription = get_or_create_subscription(db, evaluation.organization_id)

    if (
        subscription.billing_classification == BillingClassification.COMMERCIAL
        and subscription.status == SubscriptionStatus.ACTIVE
    ):
        raise BadRequestException(
            "This account is already a commercial account."
        )

    if subscription.committed_quantity and not order_form_reference:
        raise BadRequestException(
            "order_form_reference is required when committed_quantity is set."
        )

    before_state = {
        "evaluation_status": role_value(evaluation.status),
        "billing_classification": role_value(subscription.billing_classification),
        "subscription_status": role_value(subscription.status),
        "plan_code": role_value(subscription.plan_code) if subscription.plan_code else None,
    }

    # Write immutable billing_conversion record
    conversion = BillingConversion(
        organization_id=evaluation.organization_id,
        evaluation_id=evaluation.id,
        catalog_version=plan.catalog_version,
        quantity_basis=quantity_basis,
        commercial_effective_at=commercial_effective_at,
        approver=approver,
        order_form_reference=order_form_reference,
        implementation_sow_reference=implementation_sow_reference,
        signed_agreement_reference=signed_agreement_reference,
    )
    db.add(conversion)
    db.flush()

    # Update evaluation status
    evaluation.status = EvaluationStatus.CONVERTED

    # Update subscription to commercial
    subscription.plan_id = plan.id
    subscription.plan_code = plan.code
    subscription.billing_cycle = billing_cycle
    subscription.billing_metric = plan.billing_metric
    subscription.price_catalog_version = plan.catalog_version
    subscription.billing_classification = BillingClassification.COMMERCIAL
    subscription.status = SubscriptionStatus.ACTIVE
    subscription.commercial_effective_at = commercial_effective_at
    if subscription.service_start_at is None:
        subscription.service_start_at = commercial_effective_at
    subscription.renewal_anchor_date = commercial_effective_at

    # Audit row rides in the same transaction as the conversion: no commit has
    # happened since the first write above, so it is all-or-nothing.
    if actor is not None:
        log_billing_audit(
            db,
            actor=actor,
            organization_id=evaluation.organization_id,
            action=BillingAuditAction.EVALUATION_CONVERTED,
            entity_type="BillingConversion",
            entity_id=conversion.id,
            before=before_state,
            after={
                "evaluation_status": "converted",
                "billing_classification": "commercial",
                "subscription_status": "active",
                "plan_code": role_value(plan.code),
                "billing_cycle": role_value(billing_cycle),
                "catalog_version": conversion.catalog_version,
                "quantity_basis": conversion.quantity_basis,
                "commercial_effective_at": commercial_effective_at.isoformat(),
                "approver": conversion.approver,
            },
            commit=False,
        )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(conversion)
    _invalidate_entitlement_cache(evaluation.organization_id)
    emit_event(db, "subscription.converted", {"conversion_id": conversion.id, "plan_code": role_value(plan.code),
                                              "billing_cycle": role_value(billing_cycle)}, evaluation.organization_id)
    return conversion


def get_conversions(db: Session, organization_id: int) -> list[BillingConversion]:
    return (
        db.query(BillingConversion)
        .filter(BillingConversion.organization_id == organization_id)
        .order_by(BillingConversion.created_at.desc())
        .all()
    )


# ── Subscription management ───────────────────────────────────────────────────

def _invalidate_entitlement_cache(organization_id: int) -> None:
    """Drop cached per-key entitlement decisions for an org after any
    subscription mutation that changes plan/status (Phase 8)."""
    try:
        from app.modules.billing.entitlement_service import invalidate_entitlement_cache

        invalidate_entitlement_cache(organization_id)
    except Exception as e:
        logger.warning("[billing] Entitlement cache invalidation failed: %s", e)


def evaluation_access_block_reason(db: Session, organization_id: int, now: Optional[datetime] = None) -> Optional[str]:
    """Return a user-facing denial message when an APPROVED/ACTIVE org must no
    longer sign in (evaluation ended or expired with no paying subscription),
    or None when access is still granted. Used by the login and per-request
    auth gates (ZHR-COM-ENT-001 §9).

    This is a pure read: it never ends an evaluation here. Overdue ACTIVE
    evaluations used to be ended in place on this read path (a DB write on the
    auth hot path); that write now lives in the scheduler's evaluation-expiry
    job (scheduler.py, interval + daily), so a request never mutates the DB
    just to decide whether to let someone through. An ACTIVE evaluation whose
    evaluation_ends_at has passed still produces the same block message below —
    the user is denied regardless — and the scheduler flips the subscription to
    EVALUATION_EXPIRED within minutes afterwards."""
    if now is None:
        now = datetime.utcnow()

    active_eval = get_active_evaluation(db, organization_id)
    if active_eval:
        if active_eval.evaluation_ends_at >= now:
            return None

    subscription = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    if subscription and subscription.status not in {
        SubscriptionStatus.EVALUATION,
        SubscriptionStatus.EVALUATION_EXPIRED,
        SubscriptionStatus.CANCELED,
        SubscriptionStatus.TERMINATED,
        SubscriptionStatus.SUSPENDED,
    }:
        return None

    # Say why access stopped: a paying customer whose subscription ended was told their "evaluation" ended.
    status = subscription.status if subscription else None
    if status == SubscriptionStatus.CANCELED:
        return ("Your organization's Zoiko HR subscription has ended. Your data is kept: an administrator can "
                "sign in and choose a plan under Billing & Plan to restore access.")
    if status == SubscriptionStatus.TERMINATED:
        return ("Your organization's Zoiko HR subscription was ended because invoices were left unpaid. Your data "
                "is kept: an administrator can sign in and settle it under Billing & Plan to restore access.")
    if status == SubscriptionStatus.SUSPENDED:
        return "Access to your organization is suspended. Contact Zoiko HR support to restore it."
    return ("Your organization's evaluation period has ended. An administrator can sign in and choose a plan "
            "under Billing & Plan to continue.")


# Who may still sign in when access has stopped for a billing reason, to pay
# and restore it. Everything else stays closed to them (see BILLING_RECOVERY_PATHS).
BILLING_RECOVERY_ROLES = frozenset({"admin"})

# Requests such a user may still make: signing in/out, their own account, and
# the self-serve billing pages (plans, subscription, checkout, invoices).
BILLING_RECOVERY_PATHS = (
    "/auth/",
    "/billing/me",
    "/billing/plans",
    "/billing/currencies",
    "/billing/checkout-session",
    "/billing/invoices",
    "/employees/me",
    "/hr/me",
)


def billing_recovery_possible(db: Session, organization_id: int) -> bool:
    """True when access stopped because of billing (evaluation over, subscription
    ended or terminated for non-payment), which the organization can fix itself
    by paying. A suspension is a platform decision and is not self-serve."""
    subscription = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    return not (subscription is not None and subscription.status == SubscriptionStatus.SUSPENDED)


def is_billing_recovery_path(path: str) -> bool:
    path = path or ""
    for allowed in BILLING_RECOVERY_PATHS:
        base = allowed.rstrip("/")
        if path == base or path.startswith(base + "/"):
            return True
    return False


def upgrade_subscription(
    db: Session,
    organization_id: int,
    plan_id: int,
    billing_cycle: BillingCycle,
    effective_at: Optional[datetime] = None,
) -> BillingSubscription:
    subscription = get_or_create_subscription(db, organization_id)
    plan = get_plan_by_id(db, plan_id)
    from app.modules.billing import seat_policy
    seat_policy.check_plan_fits(db, organization_id, plan.code)

    before_plan_id = subscription.plan_id
    before_plan_code = role_value(subscription.plan_code) if subscription.plan_code else None

    subscription.plan_id = plan.id
    subscription.plan_code = plan.code
    subscription.billing_cycle = billing_cycle
    subscription.billing_metric = plan.billing_metric
    subscription.price_catalog_version = plan.catalog_version
    if effective_at:
        subscription.commercial_effective_at = effective_at

    # TODO: stub — proration calculation is a separate ticket (payment provider integration)
    db.commit()
    db.refresh(subscription)
    _invalidate_entitlement_cache(organization_id)
    return subscription


def downgrade_subscription_dry_run(
    db: Session,
    organization_id: int,
    plan_id: int,
) -> dict:
    """Eligibility check for downgrade. Returns blockers list."""
    # TODO: stub — real conflict detection (SSO/retention/integration) is a separate ticket
    blockers = []
    return {"eligible": len(blockers) == 0, "blockers": blockers}


def schedule_downgrade(
    db: Session,
    organization_id: int,
    plan_id: int,
    billing_cycle: BillingCycle,
    effective_at: Optional[datetime] = None,
) -> BillingSubscription:
    subscription = get_or_create_subscription(db, organization_id)
    plan = get_plan_by_id(db, plan_id)
    from app.modules.billing import seat_policy
    seat_policy.check_plan_fits(db, organization_id, plan.code)

    # Downgrade only takes effect at renewal_anchor_date, never immediate
    target_date = effective_at or subscription.renewal_anchor_date
    if not target_date:
        target_date = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)

    subscription.plan_id = plan.id
    subscription.plan_code = plan.code
    subscription.billing_cycle = billing_cycle
    subscription.billing_metric = plan.billing_metric
    subscription.price_catalog_version = plan.catalog_version
    subscription.renewal_anchor_date = target_date

    # TODO: stub — eligibility conflict detection (SSO/retention/integration)
    db.commit()
    db.refresh(subscription)
    _invalidate_entitlement_cache(organization_id)
    return subscription


def cancel_subscription(
    db: Session,
    organization_id: int,
    reason: Optional[str] = None,
    effective_at: Optional[datetime] = None,
) -> BillingSubscription:
    subscription = get_or_create_subscription(db, organization_id)
    subscription.status = SubscriptionStatus.CANCEL_AT_PERIOD_END

    # Data retention: do NOT delete data (Section 13/20)
    # TODO: stub — cancellation date handling for data retention
    db.commit()
    db.refresh(subscription)
    _invalidate_entitlement_cache(organization_id)
    return subscription


# ── Discounts ─────────────────────────────────────────────────────────────────

def create_discount(
    db: Session,
    organization_id: int,
    campaign_or_contract_id: str,
    approver: str,
    package_eligibility: Optional[str] = None,
    currency: Optional[str] = "USD",
    effective_start: datetime = None,
    effective_end: Optional[datetime] = None,
    is_stackable: bool = False,
    discount_type: Optional[str] = None,
    percent_off: Optional[float] = None,
    amount_off_cents: Optional[int] = None,
) -> BillingDiscount:
    if not effective_start:
        effective_start = datetime.now(timezone.utc).replace(tzinfo=None)

    # Stackability check: if not stackable, reject if overlapping non-stackable exists
    if not is_stackable:
        overlapping = (
            db.query(BillingDiscount)
            .filter(
                BillingDiscount.organization_id == organization_id,
                BillingDiscount.is_stackable == False,
                BillingDiscount.effective_start <= (effective_end or datetime.max.replace(tzinfo=None)),
                (BillingDiscount.effective_end == None) | (BillingDiscount.effective_end >= effective_start),
            )
            .first()
        )
        if overlapping:
            raise BadRequestException(
                "Cannot add non-stackable discount: overlapping non-stackable discount already exists"
            )

    discount = BillingDiscount(
        organization_id=organization_id,
        campaign_or_contract_id=campaign_or_contract_id,
        approver=approver,
        package_eligibility=package_eligibility,
        currency=currency,
        effective_start=effective_start,
        effective_end=effective_end,
        is_stackable=is_stackable,
        discount_type=discount_type,
        percent_off=percent_off if discount_type == "percent" else None,
        amount_off_cents=amount_off_cents if discount_type == "amount" else None,
    )
    db.add(discount)
    db.commit()
    db.refresh(discount)
    return discount


def discount_approvers(db: Session, organization_id: Optional[int] = None) -> list[dict]:
    """Super Admin BUG-06: who may approve a discount: active platform Super Admins, plus the Billing
    Admins of the discount's organization. The approver is stored as that person's email."""
    from app.modules.employee.models import UserRole
    q = db.query(Employee).filter(Employee.is_active == True)  # noqa: E712
    # Discounts reduce what Zoiko HR is paid, so only platform Super Admins approve them: never the
    # organization's own billing admin.
    rows = q.filter(Employee.role == UserRole.SUPER_ADMIN).order_by(Employee.first_name, Employee.last_name).all()
    out = []
    for e in rows:
        if getattr(e, "status", None) in (EmployeeStatus.ARCHIVED,) or not e.email:
            continue
        role = getattr(e.role, "value", e.role)
        out.append({"email": e.email.strip().lower(), "name": e.full_name or e.email,
                    "role": "Super Admin" if role == "super_admin" else "Billing Admin"})
    return out


def check_discount_approver(db: Session, approver: str, organization_id: Optional[int]) -> str:
    approver = (approver or "").strip().lower()
    if not approver:
        raise_if_errors({"approver": "Choose who approved this discount."})
    if approver not in {a["email"] for a in discount_approvers(db, organization_id)}:
        raise_if_errors({"approver": "Choose an approver from the list: an active Super Admin or a Billing Admin of this organization."})
    return approver


def _discount_overlap(db: Session, organization_id: int, start, end, exclude_id: Optional[int] = None):
    q = db.query(BillingDiscount).filter(
        BillingDiscount.organization_id == organization_id,
        BillingDiscount.is_stackable == False,  # noqa: E712
        BillingDiscount.effective_start <= (end or datetime.max.replace(tzinfo=None)),
        (BillingDiscount.effective_end == None) | (BillingDiscount.effective_end >= start),  # noqa: E711
    )
    if exclude_id:
        q = q.filter(BillingDiscount.id != exclude_id)
    return q.first()


def discount_is_expired(d: BillingDiscount) -> bool:
    end = d.effective_end
    if end is None:
        return False
    if end.tzinfo is not None:
        end = end.astimezone(timezone.utc).replace(tzinfo=None)
    return end < datetime.now(timezone.utc).replace(tzinfo=None)


def update_discount(db: Session, discount: BillingDiscount, changes: dict) -> BillingDiscount:
    """Super Admin BUG-06: correct an existing discount. Expired ones stay as they were (read-only)."""
    if discount_is_expired(discount):
        raise BadRequestException("This discount has expired, so it is kept as it was and can't be edited.")
    value_keys = {"discount_type", "percent_off", "amount_off_cents", "currency", "effective_start", "effective_end",
                  "campaign_or_contract_id"}
    if any(k in value_keys and getattr(discount, k) != v for k, v in changes.items()):
        # A Stripe coupon's value and length can't change: the next sync makes a new one.
        discount.stripe_coupon_id = None
    for k, v in changes.items():
        setattr(discount, k, v)
    if discount.discount_type == "percent":
        discount.amount_off_cents = None
    elif discount.discount_type == "amount":
        discount.percent_off = None
    discount.updated_at = datetime.utcnow()
    if discount.effective_end and discount.effective_start and discount.effective_end < discount.effective_start:
        raise_if_errors({"effective_end": "The end date cannot be before the start date."})
    if not discount.is_stackable and _discount_overlap(db, discount.organization_id, discount.effective_start,
                                                        discount.effective_end, exclude_id=discount.id):
        raise BadRequestException("Another non-stackable discount for this organization overlaps these dates. "
                                  "Change the dates or mark this one stackable.")
    db.commit()
    db.refresh(discount)
    return discount


def get_discounts(db: Session, organization_id: Optional[int] = None) -> list[BillingDiscount]:
    q = db.query(BillingDiscount).order_by(BillingDiscount.created_at.desc())
    if organization_id:
        q = q.filter(BillingDiscount.organization_id == organization_id)
    return q.all()


# ── Billing audit logging ─────────────────────────────────────────────────────

def log_billing_audit(
    db: Session,
    actor,
    organization_id: int,
    action: BillingAuditAction,
    entity_type: str,
    entity_id: Optional[int],
    before: Optional[dict],
    after: Optional[dict],
    reason: Optional[str] = None,
    source: Optional[str] = None,
    stripe_event_id: Optional[str] = None,
    commit: bool = True,
) -> BillingAuditLog:
    """``commit=False`` stages the row in the caller's open transaction so the
    audit entry and the change it describes succeed or fail together."""
    log = BillingAuditLog(
        organization_id=organization_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        # Only a member of this organization is stored by id: a platform account (Super Admin, no organization) would break
        # the tenant key on (actor_id, organization_id) still present on older databases; its email below records who acted.
        actor_id=(None if isinstance(actor, str) or getattr(actor, "organization_id", None) != organization_id
                  else getattr(actor, "id", None)),
        # Callers that only have an identity string (webhooks, services handed an
        # email) must still be attributed — getattr(str, "email") is None.
        actor_email=actor if isinstance(actor, str) else getattr(actor, "email", None),
        before=before,
        after=after,
        reason=reason,
        source=source,
        stripe_event_id=stripe_event_id,
    )
    db.add(log)
    if commit:
        db.commit()
        db.refresh(log)
    else:
        db.flush()
    return log


def get_audit_logs(db: Session, organization_id: int) -> list[BillingAuditLog]:
    return (
        db.query(BillingAuditLog)
        .filter(BillingAuditLog.organization_id == organization_id)
        .order_by(BillingAuditLog.created_at.desc())
        .all()
    )


# ── Backfill: plan_code string → plan_id FK ──────────────────────────────────

def backfill_plan_ids(db: Session) -> int:
    """Map existing billing_subscriptions.plan_code string to plan_id FK.
    Returns count of updated rows."""
    subscriptions = db.query(BillingSubscription).filter(
        BillingSubscription.plan_id == None,
        BillingSubscription.plan_code != None,
    ).all()

    count = 0
    for sub in subscriptions:
        plan = (
            db.query(BillingPlan)
            .filter(BillingPlan.code == sub.plan_code)
            .order_by(BillingPlan.catalog_version.desc())
            .first()
        )
        if plan:
            sub.plan_id = plan.id
            count += 1

    if count:
        db.commit()
    return count


def list_platform_invoices(
    db: Session,
    status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    organization_id: int | None = None,
    currency: str | None = None,
    min_amount_cents: int | None = None,
    max_amount_cents: int | None = None,
    page: int = 1,
    limit: int = 50,
    search: str | None = None,
    summary: dict | None = None,
) -> tuple[list[dict], int]:
    """Platform-wide invoice list across all organizations with filters and pagination.

    ``search`` matches the provider invoice number or the organization's name, across every page. Pass a ``summary``
    dict to have it filled with totals over every matching invoice, not just this page: billed / paid cents per
    currency (amounts in different currencies are never added together) and how many are open."""
    from app.modules.hr.models import Organization

    q = db.query(BillingInvoice)
    if search and search.strip():
        term = f"%{search.strip()}%"
        org_ids = [oid for (oid,) in db.query(Organization.id).filter(or_(Organization.organization_name.ilike(term), Organization.display_name.ilike(term))).execution_options(include_deleted=True).all()]
        conds = [BillingInvoice.stripe_invoice_id.ilike(term)]
        if org_ids:
            conds.append(BillingInvoice.organization_id.in_(org_ids))
        if search.strip().isdigit():
            conds.append(BillingInvoice.organization_id == int(search.strip()))
        q = q.filter(or_(*conds))

    if status:
        q = q.filter(BillingInvoice.status == status)
    if date_from:
        q = q.filter(BillingInvoice.created_at >= date_from)
    if date_to:
        q = q.filter(BillingInvoice.created_at <= date_to)
    if organization_id:
        q = q.filter(BillingInvoice.organization_id == organization_id)
    if currency:
        q = q.filter(BillingInvoice.currency == currency.upper())
    if min_amount_cents is not None:
        q = q.filter(BillingInvoice.amount_due_cents >= min_amount_cents)
    if max_amount_cents is not None:
        q = q.filter(BillingInvoice.amount_due_cents <= max_amount_cents)

    total = q.count()

    if summary is not None:
        filtered = q.with_entities(BillingInvoice.id).subquery()
        rows = (
            db.query(
                BillingInvoice.currency,
                func.coalesce(func.sum(BillingInvoice.amount_due_cents), 0),
                func.coalesce(func.sum(BillingInvoice.amount_paid_cents), 0),
            )
            .filter(BillingInvoice.id.in_(db.query(filtered.c.id)))
            .group_by(BillingInvoice.currency)
            .all()
        )
        summary["by_currency"] = [
            {"currency": (cur or "USD").upper(), "billed_cents": int(billed or 0), "paid_cents": int(paid or 0)}
            for cur, billed, paid in sorted(rows, key=lambda r: (r[0] or ""))
        ]
        summary["open_count"] = q.filter(BillingInvoice.status == "open").count()

    offset = max(0, (page - 1) * limit)
    invoices = q.order_by(BillingInvoice.created_at.desc()).offset(offset).limit(limit).all()

    org_map = {}
    try:
        from app.modules.super_admin.organization_service import org_names_by_id
        org_map = org_names_by_id(db, {inv.organization_id for inv in invoices}, include_deleted=True)   # this page's orgs, deleted ones named
    except Exception:
        pass

    items = []
    for inv in invoices:
        item = {
            "id": inv.id,
            "organization_id": inv.organization_id,
            "organization_name": org_map.get(inv.organization_id) or f"Org #{inv.organization_id}",
            "stripe_invoice_id": inv.stripe_invoice_id,
            "amount_due_cents": inv.amount_due_cents,
            "amount_paid_cents": inv.amount_paid_cents,
            "currency": inv.currency,
            "status": inv.status,
            "hosted_invoice_url": inv.hosted_invoice_url,
            "invoice_pdf_url": inv.invoice_pdf_url,
            "period_start": inv.period_start,
            "period_end": inv.period_end,
            "created_at": inv.created_at,
        }
        items.append(item)

    return items, total

