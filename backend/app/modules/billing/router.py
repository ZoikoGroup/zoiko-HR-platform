"""
modules/billing/router.py
---------------------------
Billing & Subscription endpoints — ZHR-COM-BILL-001 foundation + lifecycle phase.

Scope: organization billing classification, plan catalog, evaluations,
conversions, subscription management, discounts, workforce snapshot,
and the billing audit trail.

RBAC: permission table at top maps roles to allowed actions.
Existing billing deps from core/dependencies.py are reused — no second
permission system.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database import get_db
from app.core.dependencies import (
    get_current_billing_actor,
    get_current_billing_admin,
    get_current_billing_owner,
    get_current_billing_viewer,
    get_current_user,
    require_organization_access,
    get_current_super_admin,
)
from app.core.exceptions import ForbiddenException, AlreadyExistsException, BadRequestException, NotFoundException, ZoikoException
from app.core.rate_limiter import limiter
from app.modules.billing import service
from app.modules.billing import catalog_service
from app.modules.billing import plan_change_service
from app.modules.billing import refund_service
from app.modules.billing import exception_service
from app.modules.billing import quotation_service
from app.modules.billing.models import (
    BillingAuditAction, BillingAuditLog, BillingChannel, BillingInvoice, BillingPlan, BillingWebhookEvent,
    BillingPlanChange, BillingRefundRequest, DelinquencyCase,
    ProviderRef, RefundRequestStatus, RefundRequestType, SubscriptionStatus,
    CommercialExceptionStatus, EntitlementMode,
)
from app.modules.billing.entitlement_service import compute_entitlement_snapshot
from app.modules.billing.idempotency import execute_idempotent, require_idempotency_key
from app.modules.billing.stripe_client import (
    create_checkout_session,
    ensure_customer,
    modify_subscription_price,
    retrieve_checkout_session,
    customer_usable,
    stripe_enabled,
    verify_webhook_signature,
)
from app.modules.billing.webhook_service import (
    process_webhook_event,
    replay_webhook_event,
    send_plan_upgrade_emails,
)
from app.modules.billing.reconciliation_service import (
    reconcile_org,
    list_reconciliation_cases,
    resolve_reconciliation_case,
)
from app.modules.billing.schemas import (
    BillingAuditLogItem,
    BillingInvoiceResponse,
    BillingOverviewResponse,
    CancelRequest,
    CatalogCloneRequest,
    CatalogCloneResponse,
    CatalogPublishRequest,
    CatalogPublishResponse,
    CatalogResponse,
    CheckoutSessionRequest,
    CheckoutSessionResponse,
    CheckoutConfirmRequest,
    CheckoutConfirmResponse,
    PlanRepriceRequest,
    ClassificationUpdateRequest,
    ConversionListResponse,
    ConversionRequest,
    ConversionResponse,
    DiscountCreateRequest,
    DiscountUpdateRequest,
    EvaluationExtendRequest,
    DiscountListResponse,
    DiscountResponse,
    DowngradeDryRunResponse,
    DowngradeRequest,
    EvaluationListResponse,
    EvaluationResponse,
    EvaluationStartRequest,
    PlatformEvaluationItem,
    PlatformEvaluationListResponse,
    InvoiceListResponse,
    PlatformInvoiceItem,
    PlatformInvoiceListResponse,
    PlatformDelinquencyItem,
    PlatformDelinquencyListResponse,
    PlanChangeCancelRequest,
    PlanChangeListResponse,
    QuotationDecisionRequest,
    QuotationInvoiceResponse,
    PlanChangePreviewRequest,
    PlanChangePreviewResponse,
    PlanChangeResponse,
    PlanChangeScheduleRequest,
    PlanCreateRequest,
    PlanListResponse,
    PlanResponse,
    PlanUpdateRequest,
    ProviderRefResponse,
    ReconcileRequest,
    ReconciliationCaseResponse,
    PlatformReconciliationCaseItem,
    PlatformReconciliationCaseListResponse,
    ResolveReconciliationCaseRequest,
    RefundApproveRequest,
    RefundListResponse,
    RefundRequest,
    RefundResponse,
    RefundSummaryResponse,
    SubscriptionResponse,
    UpgradeRequest,
    WebhookEventListResponse,
    WebhookReplayResponse,
    WorkforceSnapshotResponse,
    DelinquencyStatusResponse,
    
    
    
    
    
    MeSubscriptionResponse,
    MeEntitlementsResponse,
    MeCancelRequest,
    MeReactivateRequest,
    MeReactivateResponse,
    MeDowngradeImpactRequest,
    MeDowngradeImpactResponse,
    CommercialExceptionRequest,
    CommercialExceptionResponse,
    CommercialExceptionListResponse,
    CommercialExceptionDecisionRequest,
)

logger = logging.getLogger("zoiko.billing")

billing_router = APIRouter(prefix="/billing", tags=["Billing"])

# Pre-auth routes (registration / public pricing). Deliberately a separate
# router so it is obvious at a glance which billing endpoints need no session.
public_billing_router = APIRouter(prefix="/billing", tags=["Billing / Public"])


# ── RBAC Permission Table (Section 19) ────────────────────────────────────────
# Maps role → set of allowed actions. Auditable at a glance.
# super_admin = Organization Owner (full authority).
# billing_admin = near-Owner billing authority (same minus unilateral refunds).
# admin/hr_admin = view package + workforce usage only (no financial detail).
# manager/employee = no billing access.

_BILLING_PERMISSIONS = {
    "super_admin": {
        "view_plans", "manage_plans",
        "view_evaluations", "manage_evaluations", "convert_evaluations",
        "view_subscriptions", "manage_subscriptions",
        "view_discounts", "manage_discounts",
        "view_billing_overview", "view_audit_logs",
        "manage_classifications", "manage_workforce",
    },
    "billing_admin": {
        "view_plans",
        "view_evaluations", "manage_evaluations", "convert_evaluations",
        "view_subscriptions", "manage_subscriptions",
        # No discounts: they reduce what Zoiko HR is paid, so only Super Admins see or set them.
        "view_billing_overview", "view_audit_logs",
        "manage_workforce",
    },
    "admin": {
        "view_plans",
        "view_subscriptions",
    },
    "hr_admin": {
        "view_plans",
        "view_subscriptions",
    },
}


def discount_service_describe(discount) -> str:
    from app.modules.billing.discount_service import describe_value
    return describe_value(discount)


def _check_billing_permission(role: str, action: str) -> None:
    """Raise 403 if role lacks the specified billing action."""
    allowed = _BILLING_PERMISSIONS.get(role, set())
    if action not in allowed:
        raise ForbiddenException(
            f"Role '{role}' lacks billing permission '{action}'."
        )


def _get_billing_role(current_user) -> str:
    return service.role_value(current_user.role)


def _check_org_scope(current_user, org_id: int) -> None:
    """The Organization Owner (super_admin) may access any org; every other
    billing role must belong to the org it's asking about."""
    if _get_billing_role(current_user) != "super_admin":
        require_organization_access(target_organization_id=org_id, current_user=current_user)


# ── Existing foundation endpoints ─────────────────────────────────────────────

@billing_router.get(
    "/organizations/{org_id}/overview",
    response_model=BillingOverviewResponse,
    summary="Billing/subscription overview (trimmed for HR Admin / Organization Admin)",
)
def get_overview(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    subscription = service.get_or_create_subscription(db, org_id)
    trimmed = _get_billing_role(current_user) in ("admin", "hr_admin")
    return service.to_overview_response(db, subscription, trimmed=trimmed)


@billing_router.get(
    "/organizations/{org_id}/workforce",
    response_model=WorkforceSnapshotResponse,
    summary="Latest billable workforce snapshot",
)
def get_workforce(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    snapshot = service.get_latest_workforce_snapshot(db, org_id)
    worker_states = service.get_worker_states(db, org_id)
    return {
        "organization_id": snapshot.organization_id,
        "quantity": snapshot.quantity,
        "catalog_version": snapshot.catalog_version,
        "reconciliation_status": snapshot.reconciliation_status,
        "snapshot_at": snapshot.snapshot_at,
        "worker_states": worker_states,
    }


@billing_router.post(
    "/organizations/{org_id}/workforce/recompute",
    response_model=WorkforceSnapshotResponse,
    summary="Recompute the billable workforce snapshot from current HR state",
)
def recompute_workforce(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    _check_org_scope(current_user, org_id)
    snapshot = service.recompute_billable_workforce_snapshot(db, org_id)
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.WORKFORCE_RECOMPUTED,
        entity_type="BillableWorkforceSnapshot",
        entity_id=snapshot.id,
        before=None,
        after={"quantity": snapshot.quantity},
        reason="Manual recompute",
    )
    worker_states = service.get_worker_states(db, org_id)
    return {
        "organization_id": snapshot.organization_id,
        "quantity": snapshot.quantity,
        "catalog_version": snapshot.catalog_version,
        "reconciliation_status": snapshot.reconciliation_status,
        "snapshot_at": snapshot.snapshot_at,
        "worker_states": worker_states,
    }


@billing_router.put(
    "/organizations/{org_id}/classification",
    response_model=BillingOverviewResponse,
    summary="Change an organization's billing classification (Owner only)",
)
def update_classification(
    org_id: int,
    data: ClassificationUpdateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    subscription = service.get_or_create_subscription(db, org_id)
    before_classification = service.role_value(subscription.billing_classification)
    subscription.billing_classification = data.billing_classification
    db.commit()
    db.refresh(subscription)

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.CLASSIFICATION_CHANGED,
        entity_type="BillingSubscription",
        entity_id=subscription.id,
        before={"billing_classification": before_classification},
        after={"billing_classification": service.role_value(subscription.billing_classification)},
        reason=data.reason,
    )
    return service.to_overview_response(db, subscription, trimmed=False)


@billing_router.get(
    "/organizations/{org_id}/audit-logs",
    response_model=list[BillingAuditLogItem],
    summary="Billing audit trail for an organization",
)
def get_audit_logs(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    _check_org_scope(current_user, org_id)
    return service.get_audit_logs(db, org_id)


# ── Plan catalog endpoints ────────────────────────────────────────────────────

@billing_router.get(
    "/plans",
    response_model=PlanListResponse,
    summary="List plan catalog (Super Admin: all; Org Admin: latest published only)",
)
def list_plans(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    role = _get_billing_role(current_user)
    if role == "super_admin":
        plans = service.get_plans(db, active_only=False)
    else:
        # Customers must never see draft/unpublished versions: an unpublished plan
        # looks buyable on the Billing page but checkout refuses it ("not available
        # for purchase"). Serve the latest published catalog instead.
        plans = catalog_service.get_customer_visible_plans(db)
    return PlanListResponse(
        list=[service.plan_to_dict(p) for p in plans],
        total=len(plans),
    )


@billing_router.get("/currencies", summary="Billing currencies: the ones plans can use, and every ISO currency that can be added")
def list_billing_currencies(db: Session = Depends(get_db), current_user=Depends(get_current_billing_admin)):
    from app.modules.billing import currencies as billing_currencies
    return billing_currencies.payload(db)


@billing_router.put("/currencies", summary="Choose the billing currencies (Super Admin only)")
def save_billing_currencies(body: dict, db: Session = Depends(get_db), current_user=Depends(get_current_billing_owner)):
    from app.modules.billing import currencies as billing_currencies
    from app.modules.billing.models import BillingPlan
    in_use = [c for (c,) in db.query(BillingPlan.currency).distinct().all() if c]
    return billing_currencies.save(db, (body or {}).get("codes") or [], in_use=in_use)


@billing_router.post(
    "/plans",
    response_model=PlanResponse,
    summary="Create/version a plan (Super Admin only)",
)
def create_plan(
    data: PlanCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    from app.modules.billing import currencies as billing_currencies
    data.currency = billing_currencies.check(db, data.currency or "USD")
    if not data.is_contract_priced and (data.monthly_price is None or data.annual_price is None):
        raise BadRequestException(
            "Monthly Price and Annual Price are required for self-serve plans. "
            "Enter both, or enable Contract Priced to skip numeric pricing."
        )

    # (code, catalog_version) is the catalog's identity but has no unique
    # constraint, so reject the duplicate explicitly — a 409 naming the existing
    # draft beats silently adding an ambiguous second row to the same version.
    existing = service.get_plan_by_code_and_version(db, data.code, data.catalog_version)
    if existing is not None:
        used = service.get_plans(db)
        used_in_version = sorted(
            {service.role_value(p.code) for p in used if p.catalog_version == data.catalog_version}
        )
        nxt = service.suggest_next_catalog_version(db, data.catalog_version)
        raise ZoikoException(
            status_code=409,
            error_code="ALREADY_EXISTS",
            message=(
                f"A {service.role_value(data.code)} plan already exists in catalog version "
                f"'{data.catalog_version}' (plan #{existing.id}). A catalog version holds one "
                f"plan per code, and '{data.catalog_version}' already uses: "
                f"{', '.join(used_in_version)}. Edit that draft to change its pricing, or use a "
                f"new catalog version such as '{nxt}'."
            ),
        )

    plan = BillingPlan(
        code=data.code,
        name=data.name,
        catalog_version=data.catalog_version,
        billing_metric=data.billing_metric,
        is_active=data.is_active,
        is_contract_priced=data.is_contract_priced,
        monthly_price=data.monthly_price,
        annual_price=data.annual_price,
        currency=data.currency,
        description=data.description,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=None,
        action=BillingAuditAction.PLAN_CREATED,
        entity_type="BillingPlan",
        entity_id=plan.id,
        before=None,
        after=service.plan_to_dict(plan),
    )
    return service.plan_to_dict(plan)


@billing_router.put(
    "/plans/{plan_id}",
    response_model=PlanResponse,
    summary="Update a plan (blocked if catalog_version referenced by conversions)",
)
def update_plan(
    plan_id: int,
    data: PlanUpdateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    plan = service.get_plan_by_id(db, plan_id)
    if data.currency is not None:
        from app.modules.billing import currencies as billing_currencies
        data.currency = billing_currencies.check(db, data.currency, keep=plan.currency)

    # Section 17 immutability: a PUBLISHED plan is append-only — refuse any
    # mutation instead of silently succeeding.
    catalog_service.ensure_plan_mutable(plan)

    # Immutability guard: if this plan's catalog_version is referenced by any
    # billing_conversion, reject edits (Section 17).
    if data.catalog_version is not None and data.catalog_version != plan.catalog_version:
        if service.is_plan_catalog_version_referenced(db, plan.catalog_version):
            raise AlreadyExistsException(
                "BillingPlan catalog_version",
                f"'{plan.catalog_version}' — referenced by existing billing conversions. "
                f"Create a new catalog version instead."
            )

    before = service.plan_to_dict(plan)

    # Validate against the EFFECTIVE state after this update (unset fields keep
    # current values). A non-contract-priced plan must carry both prices —
    # otherwise the draft would sit broken until an irreversible publish.
    updated = data.model_dump(exclude_unset=True)
    eff_contract = updated.get("is_contract_priced", plan.is_contract_priced)
    eff_monthly = updated.get("monthly_price", plan.monthly_price)
    eff_annual = updated.get("annual_price", plan.annual_price)
    if not eff_contract and (eff_monthly is None or eff_annual is None):
        raise BadRequestException(
            "Monthly Price and Annual Price are required for self-serve plans. "
            "Enter both, or enable Contract Priced to skip numeric pricing."
        )

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(plan, field, value)
    db.commit()
    db.refresh(plan)

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=None,
        action=BillingAuditAction.PLAN_UPDATED,
        entity_type="BillingPlan",
        entity_id=plan.id,
        before=before,
        after=service.plan_to_dict(plan),
    )
    return service.plan_to_dict(plan)


# ── Catalog publication endpoints (Section 17) ───────────────────────────────

@public_billing_router.get(
    "/public/catalog",
    response_model=CatalogResponse,
    summary="Public plan rates for the registration/pricing pages (no auth)",
)
def get_public_catalog(
    catalog_version: str = Query(None, alias="catalog_version"),
    db: Session = Depends(get_db),
):
    """Pre-auth view of the same customer-visible catalog.

    Registration and the public pricing page run BEFORE a user has an account,
    so they cannot use the authenticated /billing/catalog route. Exposes exactly
    the same published+active plan set and nothing more — no Stripe ids, no
    draft or inactive rows, no internal fields.

    Short-TTL cache: rates change on catalog publish, not per-request.
    """
    plans = catalog_service.get_customer_visible_plans(db, version=catalog_version)
    return CatalogResponse(
        version=catalog_service.get_latest_published_catalog_version(db),
        # include_provider_ids=False: Stripe ids must never reach a
        # pre-auth caller.
        list=[catalog_service.catalog_plan_to_dict(p, include_provider_ids=False)
              for p in plans],
        total=len(plans),
    )


@billing_router.get(
    "/catalog",
    response_model=CatalogResponse,
    summary="Customer-visible catalog (published plans only)",
)
def get_catalog(
    catalog_version: str = Query(None, alias="catalog_version"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    """Only PUBLISHED, active plans — Section 17 core rule: a draft/unpublished
    price record is NEVER exposed to customers."""
    plans = catalog_service.get_customer_visible_plans(db, version=catalog_version)
    return CatalogResponse(
        version=catalog_service.get_latest_published_catalog_version(db),
        list=[catalog_service.catalog_plan_to_dict(p) for p in plans],
        total=len(plans),
    )


@billing_router.post(
    "/catalog/publish",
    response_model=CatalogPublishResponse,
    summary="Publish a catalog version (Super Admin only, irreversible)",
)
def publish_catalog(
    data: CatalogPublishRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    """Publishing is IRREVERSIBLE and append-only (Section 17). The caller must
    echo the exact version string; any mismatch is rejected. A version with a
    non-contract-priced plan missing a price is rejected — never publish a
    broken catalog."""
    version = (data.catalog_version or "").strip()
    # The JSON body IS the echo/confirmation — a non-empty exact string is required.
    if not version:
        raise BadRequestException("catalog_version is required to confirm publication.")
    plans = catalog_service.publish_billing_plans(
        db, version=version, actor_email=getattr(current_user, "email", "unknown")
    )
    published = [catalog_service.catalog_plan_to_dict(p) for p in plans]
    return CatalogPublishResponse(published=published, total=len(published), version=version)


@billing_router.post(
    "/catalog/versions",
    response_model=CatalogCloneResponse,
    summary="Create the next catalog version as a full draft copy (Super Admin only)",
    status_code=201,
)
def create_catalog_version_draft(
    data: CatalogCloneRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    """Seed version N+1 from an existing version so it can be re-priced and
    re-published later.

    The customer catalog serves only the latest published version, so a version
    must contain every plan or the ones it omits disappear from sale. Cloning
    guarantees completeness. Clones are drafts (published_at NULL) and carry no
    Stripe price ids."""
    # Super Admin BUG-02: one open draft at a time. Every click used to copy the whole catalog again, which is how the list filled
    # with identical draft versions; the open draft is the place to re-price and add plans until it is published.
    from app.modules.billing.models import BillingPlan
    from sqlalchemy import func as _f
    drafts = [v for (v, published) in db.query(BillingPlan.catalog_version, _f.max(BillingPlan.published_at))
              .group_by(BillingPlan.catalog_version).all() if published is None]
    if drafts:
        raise BadRequestException(
            f"Draft version {sorted(drafts)[-1]} is already open. Re-price or add plans there and publish it before starting another draft.")
    from_version, plans = catalog_service.clone_plan_version(
        db,
        from_version=data.from_version,
        actor=getattr(current_user, "email", "unknown"),
    )
    new_version = plans[0].catalog_version if plans else from_version
    return CatalogCloneResponse(
        from_version=from_version,
        catalog_version=new_version,
        plans=[catalog_service.catalog_plan_to_dict(p) for p in plans],
        total=len(plans),
    )


@billing_router.post(
    "/plans/reprice",
    summary="Change a plan's rates and make them live (Super Admin only)",
)
def reprice_plan_endpoint(
    data: PlanRepriceRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    """Set a plan's monthly/annual rate and publish it to the customer catalog.

    A published plan is append-only, so the new rate is applied to the next
    catalog version (reusing an existing unpublished draft when present) and
    that version is published — which is what makes the registration page and
    the customer catalog show the new rate. Stripe is reconciled in the same
    call.

    Existing subscribers are NOT re-priced: they keep the catalog version they
    converted onto.
    """
    result = catalog_service.reprice_plan(
        db,
        code=data.code,
        monthly_price=data.monthly_price,
        annual_price=data.annual_price,
        publish=data.publish,
        catalog_version=data.catalog_version,
        actor=getattr(current_user, "email", "unknown"),
    )
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=None,
        action=BillingAuditAction.PLAN_UPDATED,
        entity_type="BillingPlan",
        entity_id=result["plan"]["id"],
        before=result["before"],
        after=result["after"],
    )
    return result


@billing_router.get(
    "/plans/stripe-drift",
    summary="Catalog-vs-Stripe price agreement per plan (Super Admin only)",
)
def stripe_drift_report(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    """Surfaces any plan whose Stripe Price disagrees with the catalog rate.

    The checkout path refuses to charge a drifted price, so anything reported
    here as "mismatch" would block purchase until re-synced.
    """
    from app.modules.billing.stripe_sync_service import stripe_price_drift
    plans = service.get_plans(db)
    rows = []
    for p in plans:
        if not p.is_active:
            continue
        drift = stripe_price_drift(p)
        if any(d.get("status") in {"mismatch", "missing", "archived", "unreadable"}
               for d in drift.values()):
            rows.append({
                "id": p.id,
                "code": service.role_value(p.code),
                "catalog_version": p.catalog_version,
                "monthly_price": float(p.monthly_price) if p.monthly_price is not None else None,
                "annual_price": float(p.annual_price) if p.annual_price is not None else None,
                "drift": drift,
            })
    return {"drifted": rows, "total": len(rows)}


@billing_router.post(
    "/plans/sync-stripe",
    summary="Re-sync a plan's Stripe product/prices to match the catalog",
)
def sync_plan_stripe(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    """Force a Stripe reconcile for one plan (idempotent)."""
    from app.modules.billing.stripe_sync_service import sync_plan_to_stripe
    plan = service.get_plan_by_id(db, plan_id)
    result = sync_plan_to_stripe(db, plan)
    return {"plan_id": plan_id, "result": result}


@billing_router.post(
    "/evaluations",
    response_model=EvaluationResponse,
    summary="Start an evaluation for an organization",
)
def start_evaluation(
    data: EvaluationStartRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    evaluation = service.start_evaluation(
        db,
        organization_id=data.organization_id,
        evaluation_ends_at=data.evaluation_ends_at,
        approved_package_scope=data.approved_package_scope,
        data_classification=data.data_classification,
        conversion_owner=data.conversion_owner,
    )

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=data.organization_id,
        action=BillingAuditAction.EVALUATION_STARTED,
        entity_type="OrganizationEvaluation",
        entity_id=evaluation.id,
        before=None,
        after={
            "evaluation_ends_at": evaluation.evaluation_ends_at.isoformat(),
            "data_classification": service.role_value(evaluation.data_classification),
            "approved_package_scope": evaluation.approved_package_scope,
        },
    )
    return evaluation


@billing_router.get(
    "/evaluations",
    response_model=PlatformEvaluationListResponse,
    summary="Platform-wide cross-organization evaluations list (Super Admin / Billing Viewer)",
)
def list_platform_evaluations(
    status: Optional[str] = None,
    expiring_within_days: Optional[int] = None,
    organization_id: Optional[int] = None,
    page: int = 1,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    if _get_billing_role(current_user) != "super_admin":
        user_org = getattr(current_user, "organization_id", None)
        if organization_id and organization_id != user_org:
            raise ForbiddenException("Cross-organization billing queries are restricted to Super Admins.")
        organization_id = user_org

    items, total = service.list_platform_evaluations(
        db,
        status=status,
        expiring_within_days=expiring_within_days,
        organization_id=organization_id,
        page=page,
        limit=limit,
    )
    return PlatformEvaluationListResponse(
        list=[PlatformEvaluationItem.model_validate(item) for item in items],
        total=total,
        page=page,
        limit=limit,
    )


@billing_router.get(
    "/evaluations/{org_id}",
    response_model=EvaluationListResponse,
    summary="List evaluations for an organization",
)
def list_evaluations(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    evaluations = service.get_org_evaluations(db, org_id)
    return EvaluationListResponse(list=evaluations, total=len(evaluations))


@billing_router.post(
    "/evaluations/{evaluation_id}/end",
    response_model=EvaluationResponse,
    summary="End an active evaluation (read-only mode)",
)
def end_evaluation(
    evaluation_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    evaluation = service.end_evaluation(db, evaluation_id)

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=evaluation.organization_id,
        action=BillingAuditAction.EVALUATION_ENDED,
        entity_type="OrganizationEvaluation",
        entity_id=evaluation.id,
        before={"status": "active"},
        after={"status": "evaluation_ended"},
    )
    return evaluation


@billing_router.post(
    "/evaluations/{evaluation_id}/extend",
    response_model=EvaluationResponse,
    summary="Extend an evaluation, or reopen an ended one until a new date (Super Admin BUG-07)",
)
def extend_evaluation(
    evaluation_id: int,
    data: EvaluationExtendRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    evaluation, before = service.extend_evaluation(db, evaluation_id, data.evaluation_ends_at)
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=evaluation.organization_id,
        action=BillingAuditAction.EVALUATION_EXTENDED,
        entity_type="OrganizationEvaluation",
        entity_id=evaluation.id,
        before=before,
        after={"status": "active", "evaluation_ends_at": evaluation.evaluation_ends_at.isoformat()},
    )
    return evaluation


# ── Conversion endpoint ───────────────────────────────────────────────────────

@billing_router.post(
    "/evaluations/{evaluation_id}/convert",
    response_model=ConversionResponse,
    summary="Convert evaluation → commercial subscription",
)
def convert_evaluation(
    evaluation_id: int,
    data: ConversionRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    conversion = service.convert_evaluation(
        db,
        evaluation_id=evaluation_id,
        plan_id=data.plan_id,
        billing_cycle=data.billing_cycle,
        quantity_basis=data.quantity_basis,
        commercial_effective_at=data.commercial_effective_at,
        approver=data.approver,
        order_form_reference=data.order_form_reference,
        implementation_sow_reference=data.implementation_sow_reference,
        signed_agreement_reference=data.signed_agreement_reference,
        actor=current_user,  # audit entry is written in the conversion's transaction
    )
    return conversion


@billing_router.get(
    "/evaluations/{org_id}/conversions",
    response_model=ConversionListResponse,
    summary="List conversion history for an organization (read-only audit trail)",
)
def list_conversions(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    conversions = service.get_conversions(db, org_id)
    return ConversionListResponse(list=conversions, total=len(conversions))


# ── Subscription endpoints ────────────────────────────────────────────────────

@billing_router.get(
    "/subscriptions/{org_id}",
    response_model=SubscriptionResponse,
    summary="Current subscription for an organization",
)
def get_subscription(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    subscription = service.get_or_create_subscription(db, org_id)
    return subscription


@billing_router.post(
    "/subscriptions/{org_id}/upgrade",
    response_model=SubscriptionResponse,
    summary="Immediate subscription upgrade (proration stub)",
)
def upgrade_subscription(
    org_id: int,
    data: UpgradeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    _refuse_if_billed_by_stripe(db, org_id)
    subscription = service.upgrade_subscription(
        db,
        organization_id=org_id,
        plan_id=data.plan_id,
        billing_cycle=data.billing_cycle,
        effective_at=data.effective_at,
    )

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.SUBSCRIPTION_UPGRADED,
        entity_type="BillingSubscription",
        entity_id=subscription.id,
        before=None,
        after={
            "plan_id": subscription.plan_id,
            "plan_code": service.role_value(subscription.plan_code) if subscription.plan_code else None,
            "billing_cycle": service.role_value(subscription.billing_cycle) if subscription.billing_cycle else None,
        },
    )
    return subscription


@billing_router.post(
    "/subscriptions/{org_id}/downgrade-dry-run",
    response_model=DowngradeDryRunResponse,
    summary="Dry-run eligibility check for downgrade",
)
def downgrade_dry_run(
    org_id: int,
    data: DowngradeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    return plan_change_service.preview_plan_change(db, org_id, data.plan_id)


@billing_router.post(
    "/subscriptions/{org_id}/downgrade",
    response_model=PlanChangeResponse,
    summary="Schedule downgrade (effective at renewal_anchor_date)",
)
def downgrade_subscription(
    org_id: int,
    data: DowngradeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    _refuse_if_billed_by_stripe(db, org_id)
    change = plan_change_service.schedule_plan_change(
        db,
        organization_id=org_id,
        plan_id=data.plan_id,
        billing_cycle=data.billing_cycle,
        effective_at=data.effective_at,
        requested_by=current_user,
    )
    _audit_scheduled_change(db, current_user, org_id, change, BillingAuditAction.SUBSCRIPTION_DOWNGRADED)
    return change


def _audit_scheduled_change(db: Session, actor, org_id: int, change, action) -> None:
    """Audit a plan change that schedule_plan_change has already committed. A failure here is logged and rolled back,
    not raised: answering 500 for a change that is saved told the admin it failed, and a retry scheduled it twice."""
    try:
        service.log_billing_audit(
            db,
            actor=actor,
            organization_id=org_id,
            action=action,
            entity_type="BillingPlanChange",
            entity_id=change.id,
            before=None,
            after={
                "change_type": change.change_type.value if change.change_type else None,
                "to_plan_id": change.to_plan_id,
                "effective_at": change.effective_at.isoformat() if change.effective_at else None,
                "status": change.status.value if change.status else None,
            },
        )
    except Exception:
        db.rollback()
        logger.exception("[plan_change] audit row for scheduled change %s could not be written", change.id)


@billing_router.post(
    "/subscriptions/{org_id}/cancel",
    response_model=SubscriptionResponse,
    summary="Schedule cancellation (no immediate data purge)",
)
def cancel_subscription(
    org_id: int,
    data: CancelRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    # Stripe has to stop renewing too; otherwise the customer keeps being charged after a "cancel".
    _tell_stripe_cancel(db, org_id, service.get_or_create_subscription(db, org_id), cancel=True)
    subscription = service.cancel_subscription(
        db,
        organization_id=org_id,
        reason=data.reason,
        effective_at=data.effective_at,
    )

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.SUBSCRIPTION_CANCELED,
        entity_type="BillingSubscription",
        entity_id=subscription.id,
        before={"status": "active"},
        after={"status": "cancel_at_period_end"},
        reason=data.reason,
    )
    return subscription


# ── Discount endpoints ────────────────────────────────────────────────────────

@billing_router.get(
    "/discounts",
    response_model=DiscountListResponse,
    summary="List discounts (Super Admin: all; scoped by org_id param)",
)
def list_discounts(
    organization_id: int = Query(None, alias="organization_id"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    role = _get_billing_role(current_user)
    _check_billing_permission(role, "view_discounts")
    org_id = organization_id
    if role != "super_admin" and org_id is None:
        org_id = getattr(current_user, "organization_id", None)
    discounts = service.get_discounts(db, organization_id=org_id)
    return DiscountListResponse(list=discounts, total=len(discounts))


@billing_router.get(
    "/discounts/approvers",
    summary="People who may approve a discount for an organization (Super Admin BUG-06)",
)
def list_discount_approvers(
    org_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    role = _get_billing_role(current_user)
    _check_billing_permission(role, "view_discounts")
    if org_id:
        _check_org_scope(current_user, org_id)
    return {"list": service.discount_approvers(db, org_id)}


@billing_router.put(
    "/discounts/{discount_id}",
    response_model=DiscountResponse,
    summary="Correct an existing discount (expired ones stay read-only)",
)
def update_discount(
    discount_id: int,
    data: DiscountUpdateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    from app.modules.billing.models import BillingDiscount
    from app.modules.billing import currencies as billing_currencies
    role = _get_billing_role(current_user)
    _check_billing_permission(role, "manage_discounts")
    discount = db.query(BillingDiscount).filter(BillingDiscount.id == discount_id).first()
    if not discount:
        raise NotFoundException("Discount not found")
    _check_org_scope(current_user, discount.organization_id)
    changes = data.model_dump(exclude_unset=True)
    if "approver" in changes:
        changes["approver"] = service.check_discount_approver(db, changes["approver"], discount.organization_id)
    if "currency" in changes:
        changes["currency"] = billing_currencies.check(db, changes["currency"] or "USD", keep=discount.currency)
    for k in ("campaign_or_contract_id", "effective_start", "is_stackable", "discount_type"):
        if k in changes and changes[k] is None:
            changes.pop(k)
    if "amount_off" in changes:
        amount = changes.pop("amount_off")
        changes["amount_off_cents"] = int(round(amount * 100)) if amount is not None else None
    before = {k: (getattr(discount, k).isoformat() if hasattr(getattr(discount, k), "isoformat") else getattr(discount, k))
              for k in changes}
    discount = service.update_discount(db, discount, changes)
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=discount.organization_id,
        action=BillingAuditAction.DISCOUNT_UPDATED,
        entity_type="BillingDiscount",
        entity_id=discount.id,
        before=before,
        after={k: (getattr(discount, k).isoformat() if hasattr(getattr(discount, k), "isoformat") else str(getattr(discount, k)))
               for k in changes},
    )
    from app.modules.billing import discount_service
    discount_service.sync_org_discounts(db, discount.organization_id)
    db.refresh(discount)
    return discount


@billing_router.delete(
    "/discounts/{discount_id}",
    summary="Remove a discount and take it off the organization's subscription (Super Admin only)",
)
def delete_discount(
    discount_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    from app.modules.billing.models import BillingDiscount
    from app.modules.billing import discount_service
    role = _get_billing_role(current_user)
    _check_billing_permission(role, "manage_discounts")
    discount = db.query(BillingDiscount).filter(BillingDiscount.id == discount_id).first()
    if not discount:
        raise NotFoundException("Discount", discount_id)
    org_id = discount.organization_id
    before = {"campaign_or_contract_id": discount.campaign_or_contract_id,
              "value": discount_service.describe_value(discount)}
    db.delete(discount)
    db.commit()
    service.log_billing_audit(
        db, actor=current_user, organization_id=org_id, action=BillingAuditAction.DISCOUNT_REMOVED,
        entity_type="BillingDiscount", entity_id=discount_id, before=before, after=None,
    )
    discount_service.sync_org_discounts(db, org_id)
    return {"status": "removed", "id": discount_id}


@billing_router.post(
    "/discounts",
    response_model=DiscountResponse,
    summary="Create a discount (Super Admin / Billing Admin only)",
)
def create_discount(
    data: DiscountCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    role = _get_billing_role(current_user)
    _check_billing_permission(role, "manage_discounts")
    _check_org_scope(current_user, data.organization_id)
    from app.modules.hr.models import Organization
    if not db.query(Organization.id).filter(Organization.id == data.organization_id).first():
        raise NotFoundException("Organization", data.organization_id)
    from app.modules.billing import currencies as billing_currencies
    data.currency = billing_currencies.check(db, data.currency or "USD")
    data.approver = service.check_discount_approver(db, data.approver, data.organization_id)

    discount = service.create_discount(
        db,
        organization_id=data.organization_id,
        campaign_or_contract_id=data.campaign_or_contract_id,
        approver=data.approver,
        package_eligibility=data.package_eligibility,
        currency=data.currency,
        effective_start=data.effective_start,
        effective_end=data.effective_end,
        is_stackable=data.is_stackable,
        discount_type=data.discount_type,
        percent_off=data.percent_off,
        amount_off_cents=int(round(data.amount_off * 100)) if data.amount_off is not None else None,
    )

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=data.organization_id,
        action=BillingAuditAction.DISCOUNT_CREATED,
        entity_type="BillingDiscount",
        entity_id=discount.id,
        before=None,
        after={
            "campaign_or_contract_id": discount.campaign_or_contract_id,
            "approver": discount.approver,
            "is_stackable": discount.is_stackable,
            "value": discount_service_describe(discount),
        },
    )
    from app.modules.billing import discount_service
    discount_service.sync_org_discounts(db, discount.organization_id)
    db.refresh(discount)
    return discount


# ── Entitlement snapshot endpoint ────────────────────────────────────────────

@billing_router.get(
    "/entitlements/{org_id}",
    summary="Compiled entitlement snapshot for an organization",
    description=(
        "Returns the resolved entitlement state for every feature key, "
        "backed by the organization's plan and contract overrides. Pass an "
        "optional feature_key query param to get a single Section 15 decision "
        "(state/mode/reason_code/required_plan/limit_ref) instead of the full "
        "snapshot — client-safe modes/reasons only (§16)."
    ),
)
def get_entitlement_snapshot(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
    feature_key: str | None = None,
):
    _check_org_scope(current_user, org_id)
    if feature_key is not None:
        from app.modules.billing.entitlement_service import check_entitlement
        from app.modules.billing.feature_keys import FEATURE_KEYS

        if feature_key not in FEATURE_KEYS:
            raise BadRequestException(
                f"'{feature_key}' is not a registered feature key."
            )
        return check_entitlement(db, org_id, feature_key)
    return compute_entitlement_snapshot(db, org_id)


# ── Stripe Checkout (Prompt 3) ─────────────────────────────────────────────

# States that still own a LIVE Stripe subscription. Opening a fresh Checkout
# Session for any of these creates a second subscription and double-bills the
# customer — an org that is already subscribed must be repriced in place.
_LIVE_STRIPE_STATUSES = {
    SubscriptionStatus.ACTIVE,
    SubscriptionStatus.CANCEL_AT_PERIOD_END,
    SubscriptionStatus.PAST_DUE,
    SubscriptionStatus.SUSPENDED,
    SubscriptionStatus.RESTRICTED,
}

# Live, but not safely changeable in place: an unpaid period has to clear
# before a prorated charge can be layered on top of it.
_BLOCKED_STRIPE_STATUSES = {
    SubscriptionStatus.PAST_DUE,
    SubscriptionStatus.SUSPENDED,
    SubscriptionStatus.RESTRICTED,
}


def _check_return_url(url: str, label: str) -> None:
    """Stripe sends the customer to success_url / cancel_url after paying.
    Only addresses on the app's own sites (FRONTEND_URL and the CORS origins)
    are accepted, so a crafted request cannot send a paying customer from
    Stripe to someone else's site."""
    from urllib.parse import urlsplit

    from app.config import settings

    allowed = {
        o.strip().rstrip("/").lower()
        for o in [settings.FRONTEND_URL, *(settings.CORS_ORIGINS or "").split(",")]
        if o and o.strip() and o.strip() != "*"
    }
    parts = urlsplit((url or "").strip())
    origin = f"{parts.scheme}://{parts.netloc}".lower()
    if parts.scheme not in ("http", "https") or not parts.netloc or origin not in allowed:
        raise BadRequestException(f"The {label} address must be a page of this app.")


def _with_session_id(success_url: str) -> str:
    """Append Stripe's {CHECKOUT_SESSION_ID} placeholder so the browser can
    hand the session id back to /billing/checkout-session/confirm on return.

    The redirect is the ONLY channel that is guaranteed to reach us — Stripe's
    webhooks cannot be delivered to localhost or to a host with no ingress —
    so the session id must travel with the redirect rather than rely on the
    webhook arriving first."""
    if "{CHECKOUT_SESSION_ID}" in success_url:
        return success_url
    separator = "&" if "?" in success_url else "?"
    return f"{success_url}{separator}session_id={{CHECKOUT_SESSION_ID}}"


def _apply_local_plan_change(
    db: Session,
    subscription,
    plan,
    billing_cycle,
    stripe_sub: dict,
    *,
    actor,
    organization_id: int,
    stripe_event_id: str,
    source: str = "stripe_checkout",
) -> str:
    """Record a confirmed Stripe plan change locally.

    Returns the previous plan label so the caller can send the confirmation."""
    from app.modules.billing import service as billing_service

    previous_plan = ""
    if subscription.plan_id:
        previous = db.query(BillingPlan).filter(BillingPlan.id == subscription.plan_id).first()
        if previous is not None:
            previous_plan = previous.name or str(
                previous.code.value if hasattr(previous.code, "value") else previous.code
            )
    elif subscription.plan_code is not None:
        previous_plan = str(
            subscription.plan_code.value
            if hasattr(subscription.plan_code, "value")
            else subscription.plan_code
        )

    subscription.plan_id = plan.id
    subscription.plan_code = plan.code
    if subscription.billing_metric is None:
        subscription.billing_metric = plan.billing_metric
    if billing_cycle is not None:
        subscription.billing_cycle = billing_cycle

    items = (stripe_sub or {}).get("items") or []
    if items and items[0].get("quantity") is not None:
        subscription.quantity = items[0]["quantity"]

    status = (stripe_sub or {}).get("status")
    if status in ("active", "trialing"):
        subscription.status = SubscriptionStatus.ACTIVE
    elif status in _STRIPE_STATUS_TO_LOCAL:
        subscription.status = _STRIPE_STATUS_TO_LOCAL[status]

    subscription.billing_channel = BillingChannel.WEB_STRIPE
    subscription.updated_at = datetime.utcnow()

    billing_service._invalidate_entitlement_cache(organization_id)

    return previous_plan


# Local mirror of the Stripe status map used when a direct price change
# returns the subscription rather than going through a webhook.
_STRIPE_STATUS_TO_LOCAL = {
    "active": SubscriptionStatus.ACTIVE,
    "trialing": SubscriptionStatus.ACTIVE,
    "past_due": SubscriptionStatus.PAST_DUE,
    "canceled": SubscriptionStatus.CANCELED,
    "unpaid": SubscriptionStatus.RESTRICTED,
    "paused": SubscriptionStatus.SUSPENDED,
}


@billing_router.post(
    "/checkout-session",
    response_model=CheckoutSessionResponse,
    summary="Start a Stripe plan purchase or upgrade",
    description=(
        "Opens Stripe Checkout for an org that is not yet subscribed. An org "
        "that already has a live Stripe subscription is REPRICED IN PLACE "
        "instead (no redirect, `updated: true`), so a plan upgrade never "
        "creates a second subscription or double-bills the customer."
    ),
)
def create_checkout(
    data: CheckoutSessionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_actor),
    idempotency_key: str = Depends(require_idempotency_key),
):
    if not stripe_enabled():
        raise BadRequestException(
            "Stripe is not configured. Set HR_STRIPE_SECRET_KEY to enable checkout."
        )

    _check_org_scope(current_user, data.organization_id)
    _check_return_url(data.success_url, "return")
    _check_return_url(data.cancel_url, "cancel")
    plan = service.get_plan_by_id(db, data.plan_id)
    if not plan.is_active or not plan.is_published:
        raise BadRequestException(
            f"Plan '{plan.name or plan.code}' is not available for purchase."
        )
    # Only the live catalog is for sale. A repriced plan leaves its older
    # version published (existing subscribers keep it), and buying that old
    # plan id would charge the old rate.
    live_version = catalog_service.get_latest_published_catalog_version(db)
    if live_version and plan.catalog_version != live_version:
        raise BadRequestException(
            f"The {plan.name or plan.code} plan has new prices. Please reload the page and choose it again."
        )
    # Refuse before taking money: a plan with fewer seats than the organization uses would strand people.
    from app.modules.billing import seat_policy
    seat_policy.check_plan_fits(db, data.organization_id, plan.code)

    # Reconcile Stripe with the catalog rate BEFORE taking money. Without this,
    # editing a rate on the page would leave the old Stripe Price live and
    # checkout would silently charge the previous amount.
    from app.modules.billing.stripe_sync_service import (
        has_drift,
        sync_plan_to_stripe,
    )
    try:
        if has_drift(plan):
            sync_plan_to_stripe(db, plan)
            db.refresh(plan)
    except Exception as sync_err:
        raise BadRequestException(
            f"Could not reconcile Stripe pricing for this plan: {sync_err}"
        )

    price_id = (
        plan.stripe_annual_price_id if data.billing_cycle.value == "annual"
        else plan.stripe_monthly_price_id
    )
    if not price_id:
        raise BadRequestException(
            f"No Stripe price for the {data.billing_cycle.value} billing cycle "
            f"(plan {plan.name or plan.code} is not self-serve priced)."
        )

    plan_code = plan.code.value if hasattr(plan.code, "value") else str(plan.code)

    def _do_checkout():
        from app.modules.hr.models import Organization
        from app.modules.billing.webhook_service import _upsert_provider_ref

        subscription = service.get_or_create_subscription(db, data.organization_id)
        provider_ref = db.query(ProviderRef).filter(
            ProviderRef.organization_id == data.organization_id
        ).first()
        stripe_subscription_id = provider_ref.stripe_subscription_id if provider_ref else None

        # ── Already subscribed → reprice the existing subscription in place ──
        if stripe_subscription_id and subscription.status in _LIVE_STRIPE_STATUSES:
            if subscription.status in _BLOCKED_STRIPE_STATUSES:
                raise BadRequestException(
                    f"Your subscription is "
                    f"{subscription.status.value.replace('_', ' ')}. Settle the "
                    "outstanding invoice before changing plans."
                )

            # A lower tier is a downgrade: it takes effect at renewal, after the blocker
            # check (SSO, integrations, retention...), never as an immediate repricing.
            if subscription.plan_code is not None and plan_change_service._is_downgrade(
                service.role_value(subscription.plan_code), plan_code
            ):
                raise BadRequestException(
                    "This plan is a lower tier than your current one. Use \"Check downgrade impact\" to "
                    "review what would change and schedule the downgrade for your next renewal."
                )

            try:
                changed = modify_subscription_price(
                    subscription_id=stripe_subscription_id,
                    new_price_id=price_id,
                    quantity=subscription.quantity or 1,
                    idempotency_key=f"plan-change:{idempotency_key}",
                )
            except RuntimeError as e:
                raise BadRequestException(str(e))

            if changed.get("unchanged"):
                return {
                    "checkout_session_id": None,
                    "checkout_url": None,
                    "organization_id": data.organization_id,
                    "plan_id": data.plan_id,
                    "updated": False,
                    "unchanged": True,
                    "status": (changed.get("status") or "active"),
                    "message": "You are already on this plan — it renews automatically.",
                }, 200

            if changed.get("status") not in ("active", "trialing"):
                raise BadRequestException(
                    "Stripe accepted the plan change but the payment did not "
                    f"complete (status: {changed.get('status')}). Nothing was changed."
                )

            previous_plan = _apply_local_plan_change(
                db,
                subscription,
                plan,
                data.billing_cycle,
                changed,
                actor=current_user,
                organization_id=data.organization_id,
                stripe_event_id=f"plan_change:{idempotency_key}",
                source="stripe_price_change",
            )
            service.log_billing_audit(
                db,
                actor=current_user,
                organization_id=data.organization_id,
                action=BillingAuditAction.CHECKOUT_SESSION_CREATED,
                entity_type="BillingSubscription",
                entity_id=subscription.id,
                before={"plan_id": None, "stripe_subscription_id": stripe_subscription_id},
                after={
                    "plan_id": data.plan_id,
                    "billing_cycle": data.billing_cycle.value,
                    "stripe_subscription_id": stripe_subscription_id,
                    "flow": "in_place_price_change",
                },
            )
            db.commit()

            send_plan_upgrade_emails(
                db,
                data.organization_id,
                previous_plan=previous_plan or "Previous plan",
                new_plan=plan.name or plan_code,
                billing_cycle=data.billing_cycle,
                plan=plan,
                # per request: a retry of this request is deduped, a later change back to the same plan is not
                dedupe_key=f"price-change:{stripe_subscription_id}:{plan_code}:{idempotency_key}",
                source="in_place_price_change",
            )
            db.commit()

            return {
                "checkout_session_id": None,
                "checkout_url": None,
                "organization_id": data.organization_id,
                "plan_id": data.plan_id,
                "updated": True,
                "unchanged": False,
                "status": (changed.get("status") or "active"),
                "message": "Plan updated. A confirmation email is on its way.",
            }, 200

        # ── Not subscribed yet → open Stripe Checkout for a NEW subscription ──
        org = db.query(Organization).filter(Organization.id == data.organization_id).first()
        customer_id = provider_ref.stripe_customer_id if provider_ref else None
        if customer_id and not customer_usable(customer_id):
            # Saved under the other Stripe mode (test -> live) or deleted in
            # Stripe: start a fresh customer instead of failing the purchase.
            logger.warning("[checkout] org %d: Stripe customer %s not found, creating a new one",
                           data.organization_id, customer_id)
            customer_id = None
        if not customer_id:
            # Create the customer BEFORE Checkout so the ProviderRef exists when
            # invoice.created/invoice.paid land. Stripe does not order its
            # events, and without the ref those early invoices were dropped as
            # "no matching org" — silently losing the receipt email.
            try:
                customer_id = ensure_customer(
                    org_id=data.organization_id,
                    # the company email, else whoever is paying: Stripe asks for an email when the customer has none
                    email=getattr(org, "registered_email", None) or getattr(current_user, "email", None),
                    name=getattr(org, "name", None),
                    metadata={"plan_code": plan_code, "billing_cycle": data.billing_cycle.value},
                )
            except RuntimeError as e:
                raise BadRequestException(str(e))
            _upsert_provider_ref(db, data.organization_id, stripe_customer_id=customer_id)
            db.commit()

        from app.modules.billing import discount_service
        coupon_id = discount_service.checkout_coupon(
            db, data.organization_id, plan_code, (plan.currency or "USD"))
        result = create_checkout_session(
            price_id=price_id,
            org_id=data.organization_id,
            customer_id=customer_id,
            coupon_id=coupon_id,
            success_url=_with_session_id(data.success_url),
            cancel_url=data.cancel_url,
            metadata={
                "plan_code": plan_code,
                "plan_id": str(data.plan_id),
                "billing_cycle": data.billing_cycle.value,
            },
            # Mirrored onto the subscription AND its invoices, which is what
            # lets an invoice event resolve its org with no ProviderRef yet.
            subscription_metadata={
                "plan_code": plan_code,
                "plan_id": str(data.plan_id),
                "billing_cycle": data.billing_cycle.value,
            },
            client_reference_id=str(data.organization_id),
            idempotency_key=idempotency_key,
        )

        service.log_billing_audit(
            db,
            actor=current_user,
            organization_id=data.organization_id,
            action=BillingAuditAction.CHECKOUT_SESSION_CREATED,
            entity_type="BillingSubscription",
            entity_id=None,
            before=None,
            after={
                "checkout_session_id": result["checkout_session_id"],
                "plan_id": data.plan_id,
                "flow": "stripe_checkout_session",
            },
        )

        return {
            "checkout_session_id": result["checkout_session_id"],
            "checkout_url": result["checkout_url"],
            "organization_id": data.organization_id,
            "plan_id": data.plan_id,
            "updated": False,
            "unchanged": False,
            "status": result.get("status"),
            "message": None,
        }, 200

    result, status_code, _ = execute_idempotent(
        db, idempotency_key, data.organization_id, "checkout-session",
        data.model_dump(), _do_checkout,
    )
    return result


# ── Checkout confirmation (browser return path) ─────────────────────────────

@billing_router.post(
    "/checkout-session/confirm",
    response_model=CheckoutConfirmResponse,
    summary="Confirm a completed Stripe Checkout Session after the browser returns",
    description=(
        "Reads the session straight from Stripe and applies the completion "
        "logic (plan, status, ProviderRef, confirmation email) if the payment "
        "settled. Stripe cannot deliver webhooks to localhost, so this is the "
        "channel that guarantees the app reflects a payment that actually "
        "happened. Idempotent: a replayed session is a no-op."
    ),
)
def confirm_checkout(
    data: CheckoutConfirmRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_actor),
):
    if not stripe_enabled():
        raise BadRequestException(
            "Stripe is not configured. Set HR_STRIPE_SECRET_KEY to confirm payments."
        )
    _check_org_scope(current_user, data.organization_id)

    try:
        session = retrieve_checkout_session(data.checkout_session_id)
    except RuntimeError as e:
        raise BadRequestException(str(e))

    session_org = int((session.get("metadata") or {}).get("organization_id") or 0)
    if session_org and session_org != data.organization_id:
        raise ForbiddenException(
            "This checkout session belongs to a different organization."
        )

    payment_status = session.get("payment_status")
    session_status = session.get("status")
    if session_status != "complete" or payment_status not in ("paid", "no_payment_required"):
        pending = session_status == "open"
        return CheckoutConfirmResponse(
            status="pending" if pending else "failed",
            organization_id=data.organization_id,
            message=(
                "Payment is still being processed. We'll keep checking."
                if pending
                else "This checkout session has not been paid."
            ),
        )

    # Run the same completion logic the webhook would run. The synthetic event
    # id is per-session, so browser return and webhook both execute but the
    # state transition and the confirmation email stay single-shot.
    session_id = session.get("id") or data.checkout_session_id
    result = process_webhook_event(db, {
        "id": f"checkout_session_confirmed:{session_id}",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": session_id,
                "status": session_status,
                "payment_status": payment_status,
                "subscription": session.get("subscription_id"),
                "customer": session.get("customer_id"),
                "customer_email": session.get("customer_email"),
                "amount_total": session.get("amount_total"),
                "currency": session.get("currency"),
                "metadata": session.get("metadata") or {},
            }
        },
    })
    if isinstance(result, dict) and result.get("status") == "error":
        raise BadRequestException(
            "The payment settled but the plan update could not be applied: "
            f"{result.get('message', 'unknown error')}"
        )
    if isinstance(result, dict) and result.get("status") == "duplicate_cancelled":
        # The organization already pays through another subscription: the extra one was cancelled and refunded, so
        # saying "your plan has been updated" would be untrue.
        return CheckoutConfirmResponse(
            status="failed",
            organization_id=data.organization_id,
            message=(
                "Your organization already has an active subscription, so this extra payment was cancelled and "
                "refunded. To change plans, use the plan buttons on this page."
            ),
        )

    subscription = service.get_or_create_subscription(db, data.organization_id)
    db.refresh(subscription)

    plan_code = None
    if subscription.plan_code is not None:
        plan_code = str(
            subscription.plan_code.value
            if hasattr(subscription.plan_code, "value")
            else subscription.plan_code
        )

    return CheckoutConfirmResponse(
        status="confirmed",
        organization_id=data.organization_id,
        plan_id=subscription.plan_id,
        plan_code=plan_code,
        subscription_status=(
            subscription.status.value if subscription.status is not None else None
        ),
        message="Payment confirmed. Your plan has been updated.",
    )


# ── Provider Refs ───────────────────────────────────────────────────────────

@billing_router.get(
    "/provider-refs/{org_id}",
    response_model=ProviderRefResponse,
    summary="Stripe provider references for an organization",
)
def get_provider_refs(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    ref = db.query(ProviderRef).filter(ProviderRef.organization_id == org_id).first()
    if not ref:
        return ProviderRefResponse(organization_id=org_id)
    return ref


# ── Invoices ────────────────────────────────────────────────────────────────

@billing_router.get(
    "/invoices",
    response_model=PlatformInvoiceListResponse,
    summary="Platform-wide cross-organization invoices list (Super Admin / Billing Viewer)",
)
def list_platform_invoices(
    status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    organization_id: Optional[int] = None,
    currency: Optional[str] = None,
    min_amount_cents: Optional[int] = None,
    max_amount_cents: Optional[int] = None,
    page: int = 1,
    limit: int = 50,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    if _get_billing_role(current_user) != "super_admin":
        user_org = getattr(current_user, "organization_id", None)
        if organization_id and organization_id != user_org:
            raise ForbiddenException("Cross-organization billing queries are restricted to Super Admins.")
        organization_id = user_org

    page = max(1, page)
    limit = max(1, min(limit, 200))
    summary: dict = {}
    items, total = service.list_platform_invoices(
        db,
        status=status,
        date_from=date_from,
        date_to=date_to,
        organization_id=organization_id,
        currency=currency,
        min_amount_cents=min_amount_cents,
        max_amount_cents=max_amount_cents,
        page=page,
        limit=limit,
        search=search,
        summary=summary,
    )
    return PlatformInvoiceListResponse(
        list=[PlatformInvoiceItem.model_validate(item) for item in items],
        total=total,
        page=page,
        limit=limit,
        summary=summary,
    )


@billing_router.get(
    "/invoices/{org_id}",
    response_model=InvoiceListResponse,
    summary="List Stripe invoices mirrored for an organization",
)
def list_invoices(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    invoices = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id == org_id)
        .order_by(BillingInvoice.created_at.desc())
        .all()
    )
    return InvoiceListResponse(
        list=[BillingInvoiceResponse.model_validate(inv) for inv in invoices],
        total=len(invoices),
    )



# ── Webhook events log ─────────────────────────────────────────────────────

@billing_router.get(
    "/webhook-events",
    response_model=list[WebhookEventListResponse],
    summary="Recent Stripe webhook events (for review)",
)
def list_webhook_events(
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    events = (
        db.query(BillingWebhookEvent)
        .order_by(BillingWebhookEvent.created_at.desc())
        .limit(min(max(limit, 1), 500))
        .all()
    )
    # Super Admin BUG-15: name the organization and the amount each event is about.
    from app.modules.billing.webhook_service import _find_org_by_stripe_ids, _metadata_org_id
    from app.modules.hr.models import Organization
    rows, org_ids = [], set()
    for ev in events:
        obj = ((ev.payload or {}).get("data") or {}).get("object") or {}
        org_id = _metadata_org_id(obj) if isinstance(obj, dict) else None
        if not org_id and isinstance(obj, dict):
            try:
                cust = obj.get("customer") if isinstance(obj.get("customer"), str) else None
                sub = obj.get("subscription") if isinstance(obj.get("subscription"), str) else None
                found = _find_org_by_stripe_ids(db, customer_id=cust, subscription_id=sub) if (cust or sub) else None
                org_id = getattr(found, "id", found) if found else None
            except Exception:  # noqa: BLE001 - a lookup problem must not hide the list
                org_id = None
        amount = None
        if isinstance(obj, dict):
            for key in ("amount_total", "amount_paid", "amount_due", "amount"):
                if isinstance(obj.get(key), int):
                    amount = obj[key]
                    break
        row = WebhookEventListResponse.model_validate(ev).model_dump()
        currency = obj.get("currency") if isinstance(obj, dict) else None
        row.update(organization_id=org_id if isinstance(org_id, int) else None, amount_cents=amount,
                   currency=currency.upper() if isinstance(currency, str) and currency else None)
        if row["organization_id"]:
            org_ids.add(row["organization_id"])
        rows.append(row)
    # `Organization.name` is a Python property (no such column): read the real name columns.
    try:
        names = {
            oid: (org_name or display or None)
            for oid, org_name, display in db.query(Organization.id, Organization.organization_name, Organization.display_name)
            .filter(Organization.id.in_(org_ids)).all()
        } if org_ids else {}
    except Exception:  # noqa: BLE001 - names are a convenience: the list still loads without them
        db.rollback()
        names = {}
    for row in rows:
        row["organization_name"] = names.get(row["organization_id"])
    return rows


@billing_router.post(
    "/webhook-events/{event_id}/replay",
    response_model=WebhookReplayResponse,
    summary="Manually replay processing for a recorded webhook event",
)
def replay_webhook(
    event_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    """Privileged endpoint: only super_admin can manually trigger webhook replay."""
    try:
        actor = getattr(current_user, "email", "super_admin")
        res = replay_webhook_event(db, stripe_event_id=event_id, actor=actor)
        return res
    except ValueError:
        raise NotFoundException("Webhook event", event_id)
    except Exception as e:
        raise BadRequestException(str(e))


# ═══════════════════════════════════════════════════════════════════════════
# Stripe Webhook — PUBLIC, no auth (Stripe sends unsigned-in-header)
# ═══════════════════════════════════════════════════════════════════════════

# Separate router — mounted directly in main.py, not via billing_router
webhook_router = APIRouter(prefix="/billing/webhooks", tags=["Billing / Webhooks"])


@webhook_router.post("/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    """Stripe webhook receiver. Signature-verified against HR_STRIPE_WEBHOOK_SECRET.
    Rejects anything that doesn't verify with 400 and a log entry.
    No auth header required — Stripe calls this endpoint directly.
    """
    payload_body = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    if not verify_webhook_signature(payload_body, sig_header):
        logger.warning(
            "[webhook] Invalid signature from %s — rejecting",
            request.client.host if request.client else "unknown",
        )
        return JSONResponse(status_code=400, content={"status": "error", "message": "invalid signature"})

    try:
        event = json.loads(payload_body)
    except json.JSONDecodeError:
        logger.error("[webhook] Malformed JSON payload")
        return JSONResponse(status_code=400, content={"status": "error", "message": "malformed JSON"})

    # The raw body has to be awaited here (the signature covers the exact bytes), so this stays async; the processing
    # itself is sync DB and Stripe API work, run in a worker thread so it never blocks the event loop.
    result = await run_in_threadpool(process_webhook_event, db, event)
    # A real status code matters here: Stripe only retries an event when it gets a non-2xx answer. (This used to
    # return a (body, code) tuple, which FastAPI serialises as a list with HTTP 200, so a handler that failed
    # after the customer had paid was never retried.)
    status_code = 200 if result.get("status") != "error" else 500
    return JSONResponse(status_code=status_code, content=result)


# ═══════════════════════════════════════════════════════════════════════════
# Registration Quotation — PUBLIC, token-based (no auth; the emailed link IS
# the credential, matching /auth/accept-invite and /auth/reset-password)
# ═══════════════════════════════════════════════════════════════════════════

# Separate router — mounted directly in main.py, not via billing_router
quotation_router = APIRouter(prefix="/billing/quotations", tags=["Billing / Quotations"])


def _invalid_quotation_page() -> HTMLResponse:
    return HTMLResponse(
        status_code=400,
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;"
            "padding:32px;text-align:center;\">"
            "<h1 style=\"color:#7C3AED;\">Zoiko HR</h1>"
            "<p style=\"color:#374151;line-height:1.6;\">This quotation link is no longer valid — it may have "
            "expired or already been decided.</p>"
            "</div></body></html>"
        ),
    )


def _quotation_decision_page(quotation, raw_token: str) -> HTMLResponse:
    amount_display = f"{quotation.currency} {quotation.amount_cents / 100:,.2f}"
    plan_label = quotation.plan_code.value.title() if hasattr(quotation.plan_code, "value") else str(quotation.plan_code).title()
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;\">"
            f"<h1 style=\"color:#7C3AED;\">Quotation {quotation.quote_number}</h1>"
            f"<p style=\"color:#374151;font-size:14px;line-height:1.6;\">Plan: <b>{plan_label}</b> "
            f"({quotation.billing_cycle.value if hasattr(quotation.billing_cycle, 'value') else quotation.billing_cycle})"
            f"<br>Amount: <b>{amount_display}</b></p>"
            "<p id=\"error\" style=\"color:#DC2626;font-size:13px;display:none;\"></p>"
            "<div style=\"display:flex;gap:12px;margin-top:16px;\">"
            "<button onclick=\"decide('accept')\" "
            "style=\"flex:1;background:#059669;color:#ffffff;padding:12px;border:none;border-radius:24px;"
            "font-size:15px;font-weight:bold;cursor:pointer;\">Accept Quote</button>"
            "<button onclick=\"decide('reject')\" "
            "style=\"flex:1;background:#DC2626;color:#ffffff;padding:12px;border:none;border-radius:24px;"
            "font-size:15px;font-weight:bold;cursor:pointer;\">Reject Quote</button>"
            "</div>"
            "<script>"
            f"var TOKEN={json.dumps(raw_token)};"
            "var busy=false;"
            "function decide(choice){"
            "if(busy)return;busy=true;"
            "var btns=document.querySelectorAll('button');"
            "for(var i=0;i<btns.length;i++){btns[i].disabled=true;}"
            "fetch('/billing/quotations/decide',{method:'POST',headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({token:TOKEN,decision:choice})})"
            ".then(function(r){return r.json().then(function(j){return {ok:r.ok,json:j};});})"
            ".then(function(res){"
            "if(res.ok){document.body.innerHTML="
            "'<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;text-align:center;\">"
            "<h1 style=\"color:#059669;\">Thank you</h1><p style=\"color:#374151;\">Your decision has been recorded. "
            "Check your email for confirmation.</p></div>';}"
            "else{busy=false;for(var i=0;i<btns.length;i++){btns[i].disabled=false;}"
            "document.getElementById('error').textContent=res.json.detail||'Something went wrong.';"
            "document.getElementById('error').style.display='block';}"
            "})"
            ".catch(function(){busy=false;for(var i=0;i<btns.length;i++){btns[i].disabled=false;}"
            "document.getElementById('error').textContent='Network error. Please try again.';"
            "document.getElementById('error').style.display='block';});}"
            "</script>"
            "</div></body></html>"
        ),
    )


@quotation_router.get(
    "/decide",
    response_class=HTMLResponse,
    summary="Render the Accept/Reject decision page for a registration quotation",
    include_in_schema=False,
)
def quotation_decision_form(token: str = Query(...), db: Session = Depends(get_db)):
    quotation = quotation_service.get_quotation_by_token(db, token)
    if quotation is None:
        return _invalid_quotation_page()
    return _quotation_decision_page(quotation, token)


@quotation_router.get(
    "/by-token",
    summary="Quotation details for the emailed decision link (public, token is the credential)",
)
@limiter.limit("30/minute")
def quotation_details_by_token(request: Request, token: str = Query(..., min_length=10, max_length=200),
                               db: Session = Depends(get_db)):
    from fastapi import HTTPException

    from app.modules.hr.models import Organization

    quotation = quotation_service.get_quotation_by_token(db, token)
    if quotation is None:
        # One answer for unknown / expired / already decided, so the endpoint cannot be used to probe tokens.
        raise HTTPException(
            status_code=404,
            detail="This quotation link is no longer valid. It may have expired or already been decided.",
        )
    organization = db.query(Organization).filter(Organization.id == quotation.organization_id).first()
    cycle = quotation.billing_cycle.value if hasattr(quotation.billing_cycle, "value") else str(quotation.billing_cycle)
    plan = quotation.plan_code.value if hasattr(quotation.plan_code, "value") else str(quotation.plan_code)
    return {
        "quote_number": quotation.quote_number,
        "organization_name": (organization.organization_name or organization.name) if organization else None,
        "plan": plan.title(),
        "billing_cycle": cycle,
        "currency": quotation.currency,
        "amount": f"{quotation.amount_cents / 100:.2f}",
        "amount_display": f"{quotation.currency} {quotation.amount_cents / 100:,.2f}",
        "valid_until": quotation.valid_until.isoformat() + "Z" if quotation.valid_until else None,
        "recipient_name": quotation.recipient_name,
    }


@quotation_router.post(
    "/decide",
    summary="Accept or reject a registration quotation from its emailed link",
)
@limiter.limit("10/minute")
def quotation_decision_submit(request: Request, data: QuotationDecisionRequest, db: Session = Depends(get_db)):
    quotation = quotation_service.decide_quotation(db, data.token, data.decision)
    return {
        "status": "ok",
        "quote_number": quotation.quote_number,
        "decision": data.decision,
    }


# ═══════════════════════════════════════════════════════════════════════════
# Internal Reconciliation (privileged, audited, not customer-exposed)
# ═══════════════════════════════════════════════════════════════════════════

@billing_router.get(
    "/reconciliation/cases",
    response_model=PlatformReconciliationCaseListResponse,
    summary="List platform reconciliation cases (open or resolved)",
)
def get_reconciliation_cases(
    status: Optional[str] = Query(None, description="Filter by case status (open/resolved)"),
    organization_id: Optional[int] = Query(None, description="Filter by organization ID"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    cases, total = list_reconciliation_cases(
        db, status=status, organization_id=organization_id, page=page, limit=limit
    )
    return PlatformReconciliationCaseListResponse(
        list=[PlatformReconciliationCaseItem.model_validate(c) for c in cases],
        total=total,
        page=page,
        limit=limit,
    )


@billing_router.post(
    "/reconciliation/cases/{case_id}/resolve",
    response_model=PlatformReconciliationCaseItem,
    summary="Resolve an open reconciliation case",
)
def resolve_case(
    case_id: int,
    data: ResolveReconciliationCaseRequest = ResolveReconciliationCaseRequest(),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    try:
        actor = getattr(current_user, "email", "super_admin")
        case = resolve_reconciliation_case(db, case_id=case_id, resolved_by=actor, notes=data.notes)
        # Fetch organization name for response
        from app.modules.hr.models import Organization
        org = db.query(Organization).filter(Organization.id == case.organization_id).first()
        org_name = getattr(org, "name", f"Org #{case.organization_id}") if org else f"Org #{case.organization_id}"
        
        item = PlatformReconciliationCaseItem(
            id=case.id,
            organization_id=case.organization_id,
            organization_name=org_name,
            reason=case.reason.value if hasattr(case.reason, "value") else str(case.reason),
            status=case.status.value if hasattr(case.status, "value") else str(case.status),
            local_snapshot=case.local_snapshot,
            stripe_snapshot=case.stripe_snapshot,
            notes=case.notes,
            opened_by=case.opened_by,
            resolved_by=case.resolved_by,
            resolved_at=case.resolved_at,
            created_at=case.created_at,
        )
        return item
    except ValueError as e:
        raise NotFoundException(str(e))
    except Exception as e:
        raise BadRequestException(str(e))


@billing_router.post(
    "/internal/reconcile",
    response_model=ReconciliationCaseResponse,
    summary="Internal: reconcile local subscription state with Stripe (privileged)",
    description=(
        "Re-fetches subscription state from Stripe for a given organization, "
        "diffs it against the local BillingSubscription row. On mismatch: "
        "opens a reconciliation case (Section 21/22), does NOT auto-overwrite."
    ),
)
def reconcile_subscription(
    data: ReconcileRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    """Privileged endpoint: only super_admin can run reconciliation.
    Writes a reconciliation case on mismatch, never auto-fixes."""
    if not stripe_enabled():
        raise BadRequestException("Stripe is not configured. Set HR_STRIPE_SECRET_KEY to enable reconciliation.")

    result = reconcile_org(
        db,
        organization_id=data.organization_id,
        actor=getattr(current_user, "email", "unknown"),
    )
    from app.modules.hr.models import Organization
    org = db.query(Organization).filter(Organization.id == data.organization_id).first()
    org_name = getattr(org, "name", None) or f"Organization #{data.organization_id}"
    checked_at = datetime.now(timezone.utc).replace(tzinfo=None)
    comparison = result.get("comparison") or []
    diffs = result.get("diffs") or []
    labels = {"status": "subscription status", "quantity": "billed seats"}
    pretty = []
    for d in diffs:
        head = d.split(":", 1)[0]
        if head in labels:
            pretty.append(f"{labels[head][0].upper()}{labels[head][1:]} differs ({d.split(':', 1)[1].strip()})")
        elif head == "missing_stripe_subscription_ref":
            pretty.append("This organization has no Stripe subscription linked, so there is nothing in Stripe to compare.")
        elif head.startswith("stripe_fetch_error"):
            pretty.append("Stripe could not be reached: " + d.split(":", 1)[-1].strip())
        else:
            pretty.append(d)
    checked = ", ".join(r["label"].lower() for r in comparison if r.get("match") is not None) or "subscription status"

    if result["matched"]:
        return ReconciliationCaseResponse(
            organization_id=data.organization_id,
            organization_name=org_name,
            reason=None,
            status="matched",
            matched=True,
            summary=f"Reconciliation completed for {org_name}: {checked} match Stripe. No discrepancies found, no case opened.",
            comparison=comparison,
            differences=[],
            notes=None,
            opened_by=getattr(current_user, "email", "unknown"),
            checked_at=checked_at,
        )

    if result.get("case_id") is None:
        return ReconciliationCaseResponse(
            organization_id=data.organization_id,
            organization_name=org_name,
            status="not_checked",
            matched=False,
            summary=f"Reconciliation could not be completed for {org_name}. " + (pretty[0] if pretty else ""),
            comparison=comparison,
            differences=pretty,
            opened_by=getattr(current_user, "email", "unknown"),
            checked_at=checked_at,
        )

    # Fetch the case that was opened
    from app.modules.billing.models import BillingReconciliationCase, ReconciliationCaseStatus
    case = (
        db.query(BillingReconciliationCase)
        .filter(BillingReconciliationCase.organization_id == data.organization_id)
        .order_by(BillingReconciliationCase.created_at.desc())
        .first()
    )
    if not case:
        return ReconciliationCaseResponse(
            organization_id=data.organization_id,
            organization_name=org_name,
            reason="status_mismatch",
            status="open",
            matched=False,
            summary=f"Reconciliation found {len(pretty)} difference(s) for {org_name}.",
            comparison=comparison,
            differences=pretty,
            notes=f"Diffs: {'; '.join(diffs)}",
            opened_by=getattr(current_user, "email", "unknown"),
            checked_at=checked_at,
        )

    # Log audit
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=data.organization_id,
        action=BillingAuditAction.RECONCILIATION_CASE_OPENED,
        entity_type="BillingReconciliationCase",
        entity_id=case.id,
        before=None,
        after={"case_id": case.id, "reason": case.reason.value if hasattr(case.reason, "value") else str(case.reason)},
        source="reconciliation",
    )

    out = ReconciliationCaseResponse.model_validate(case).model_dump()
    out.update(
        organization_name=org_name, matched=False, comparison=comparison, differences=pretty, checked_at=checked_at,
        summary=(f"Reconciliation found {len(pretty)} difference{'s' if len(pretty) != 1 else ''} between Stripe and "
                 f"the billing record for {org_name}. Case #{case.id} was opened for review; nothing was changed automatically."),
    )
    return out


# ── Plan Change endpoints (Prompt 4) ──────────────────────────────────────

@billing_router.post(
    "/plan-changes/preview",
    response_model=PlanChangePreviewResponse,
    summary="Preview plan change with blockers and entitlement delta",
)
def preview_plan_change(
    org_id: int,
    data: PlanChangePreviewRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    return plan_change_service.preview_plan_change(db, org_id, data.plan_id)


@billing_router.post(
    "/plan-changes/schedule",
    response_model=PlanChangeResponse,
    summary="Schedule a plan change (upgrade/downgrade)",
)
def schedule_plan_change(
    org_id: int,
    data: PlanChangeScheduleRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    change = plan_change_service.schedule_plan_change(
        db,
        organization_id=org_id,
        plan_id=data.plan_id,
        billing_cycle=data.billing_cycle,
        effective_at=data.effective_at,
        requested_by=current_user,
    )
    _audit_scheduled_change(db, current_user, org_id, change, BillingAuditAction.PLAN_CHANGE_SCHEDULED)
    return change


@billing_router.post(
    "/plan-changes/{change_id}/cancel",
    response_model=PlanChangeResponse,
    summary="Cancel a scheduled plan change",
)
def cancel_plan_change(
    change_id: int,
    data: PlanChangeCancelRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    change = plan_change_service.cancel_plan_change(
        db,
        change_id=change_id,
        cancel_reason=data.cancel_reason,
        canceled_by=current_user,
    )
    return change


@billing_router.get(
    "/plan-changes",
    response_model=PlanChangeListResponse,
    summary="Platform-wide list of plan changes (Super Admin / Billing Viewer)",
)
def list_platform_plan_changes(
    organization_id: Optional[int] = Query(None, description="Filter by organization ID"),
    page: Optional[int] = Query(None, ge=1, description="Page number (omit for the full list)"),
    limit: Optional[int] = Query(None, ge=1, le=200, description="Rows per page"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    if _get_billing_role(current_user) != "super_admin" and organization_id is None:
        organization_id = getattr(current_user, "organization_id", None)
    result = plan_change_service.get_all_plan_changes(db, organization_id=organization_id, page=page, limit=limit)
    changes, page_total = (result if isinstance(result, tuple) else (result, None))
    
    from app.modules.hr.models import Organization
    from app.modules.billing.models import BillingPlan
    # Names for just the orgs in this result (soft-deleted orgs stay unnamed, as before), and plan codes by column.
    from app.modules.super_admin.organization_service import org_names_by_id
    org_map = org_names_by_id(db, {c.organization_id for c in changes}, include_deleted=True)   # history keeps deleted orgs' names
    plan_map = {pid: code.value if hasattr(code, "value") else str(code) for pid, code in db.query(BillingPlan.id, BillingPlan.code)}
    
    response_items = []
    for c in changes:
        data = PlanChangeResponse.model_validate(c).model_dump()
        data["organization_name"] = org_map.get(c.organization_id)
        if c.from_plan_id and not data.get("from_plan_code"):
            data["from_plan_code"] = plan_map.get(c.from_plan_id)
        if c.to_plan_id and not data.get("to_plan_code"):
            data["to_plan_code"] = plan_map.get(c.to_plan_id)
        response_items.append(PlanChangeResponse(**data))
        
    return PlanChangeListResponse(list=response_items, total=len(response_items) if page_total is None else page_total)


@billing_router.get(
    "/plan-changes/{org_id}",
    response_model=PlanChangeListResponse,
    summary="Get pending plan changes for an organization",
)
def list_plan_changes(
    org_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    changes = plan_change_service.get_pending_changes(db, org_id)
    
    from app.modules.hr.models import Organization
    from app.modules.billing.models import BillingPlan
    # Names for just the orgs in this result (soft-deleted orgs stay unnamed, as before), and plan codes by column.
    from app.modules.super_admin.organization_service import org_names_by_id
    org_map = org_names_by_id(db, {c.organization_id for c in changes}, include_deleted=True)   # history keeps deleted orgs' names
    plan_map = {pid: code.value if hasattr(code, "value") else str(code) for pid, code in db.query(BillingPlan.id, BillingPlan.code)}
    
    response_items = []
    for c in changes:
        data = PlanChangeResponse.model_validate(c).model_dump()
        data["organization_name"] = org_map.get(c.organization_id)
        if c.from_plan_id and not data.get("from_plan_code"):
            data["from_plan_code"] = plan_map.get(c.from_plan_id)
        if c.to_plan_id and not data.get("to_plan_code"):
            data["to_plan_code"] = plan_map.get(c.to_plan_id)
        response_items.append(PlanChangeResponse(**data))
        
    return PlanChangeListResponse(list=response_items, total=len(response_items))


# ── Refund / Credit endpoints (Section 12 I3) ─────────────────────────────

def _utc_naive(value: Optional[datetime]) -> Optional[datetime]:
    """Query bounds arrive as tz-aware instants; the DB stores naive UTC."""
    from app.core.utc_datetimes import to_naive_utc
    return to_naive_utc(value)


def _refund_scope_org(current_user, organization_id: Optional[int]) -> Optional[int]:
    if _get_billing_role(current_user) != "super_admin" and organization_id is None:
        return getattr(current_user, "organization_id", None)
    return organization_id


@billing_router.get(
    "/refunds",
    response_model=RefundListResponse,
    summary="Platform-wide list of refund/credit requests (Super Admin / Billing Viewer)",
)
def list_platform_refund_requests(
    organization_id: Optional[int] = Query(None, description="Filter by organization ID"),
    status: Optional[RefundRequestStatus] = Query(None, description="Filter by status"),
    request_type: Optional[RefundRequestType] = Query(None, description="refund or credit"),
    created_from: Optional[datetime] = Query(None, description="Inclusive lower bound (ISO 8601)"),
    created_before: Optional[datetime] = Query(None, description="EXCLUSIVE upper bound (ISO 8601)"),
    min_amount_cents: Optional[int] = Query(None, ge=0),
    max_amount_cents: Optional[int] = Query(None, ge=0),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    rows, total = refund_service.list_refund_requests_page(
        db,
        organization_id=_refund_scope_org(current_user, organization_id),
        status=status,
        request_type=request_type,
        created_from=_utc_naive(created_from),
        created_before=_utc_naive(created_before),
        min_amount_cents=min_amount_cents,
        max_amount_cents=max_amount_cents,
        page=page,
        page_size=page_size,
    )
    items = []
    for r, org_name in rows:
        data = RefundResponse.model_validate(r).model_dump()
        data["organization_name"] = org_name
        items.append(RefundResponse(**data))
    return RefundListResponse(
        list=items, total=total, page=page, page_size=page_size,
        provider_warning=refund_service.provider_warning(),
    )


@billing_router.get(
    "/refunds/summary",
    response_model=RefundSummaryResponse,
    summary="Refund/credit stat-card aggregates",
)
def refund_summary(
    organization_id: Optional[int] = Query(None, description="Filter by organization ID"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    data = refund_service.get_refund_summary(
        db, organization_id=_refund_scope_org(current_user, organization_id)
    )
    return RefundSummaryResponse(**data, provider_warning=refund_service.provider_warning())


def _with_org_name(db, request):
    """RefundResponse carries the organization's name; the row itself only has the id."""
    from app.modules.hr.models import Organization
    org = db.query(Organization).filter(Organization.id == request.organization_id).first()
    request.organization_name = (org.organization_name or org.display_name) if org else None
    return request


@billing_router.post(
    "/refunds/request",
    response_model=RefundResponse,
    summary="Request a refund or credit",
)
def request_refund(
    org_id: int,
    data: RefundRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    request = refund_service.request_refund(
        db,
        organization_id=org_id,
        amount_cents=data.amount_cents,
        reason=data.reason,
        request_type=data.request_type,
        stripe_subscription_id=data.stripe_subscription_id,
        stripe_invoice_id=data.stripe_invoice_id,
        requested_by=current_user,  # user object so the audit row records actor id + email
    )
    _with_org_name(db, request)
    return request


@billing_router.post(
    "/refunds/{request_id}/approve",
    response_model=RefundResponse,
    summary="Approve and execute a refund/credit request",
)
def approve_refund(
    request_id: int,
    data: RefundApproveRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    request = refund_service.approve_refund(
        db,
        request_id=request_id,
        approved_by=current_user,
    )
    _with_org_name(db, request)
    return request


@billing_router.post(
    "/refunds/{request_id}/reject",
    response_model=RefundResponse,
    summary="Reject a refund/credit request",
)
def reject_refund(
    request_id: int,
    data: RefundApproveRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_admin),
):
    request = refund_service.reject_refund(
        db,
        request_id=request_id,
        rejected_by=current_user,
        rejection_reason=data.rejection_reason or "",
    )
    _with_org_name(db, request)
    return request


@billing_router.get(
    "/refunds/{org_id}",
    response_model=RefundListResponse,
    summary="Get refund requests for an organization",
)
def list_refund_requests(
    org_id: int,
    status: Optional[RefundRequestStatus] = Query(None, description="Filter by status"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    requests = refund_service.get_refund_requests(db, org_id, status=status)
    return RefundListResponse(list=requests, total=len(requests))


# ── Delinquency status (Section 10) & Billing Operations support access ────

@billing_router.get(
    "/delinquency",
    response_model=PlatformDelinquencyListResponse,
    summary="Platform-wide list of organizations with open delinquency cases (Super Admin)",
)
def list_platform_delinquency(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    if _get_billing_role(current_user) != "super_admin":
        raise ForbiddenException("Platform-wide delinquency views are restricted to Super Admins.")
    from app.modules.billing import delinquency_service
    cases = delinquency_service.list_platform_delinquency_cases(db)
    return PlatformDelinquencyListResponse(
        list=[PlatformDelinquencyItem.model_validate(c) for c in cases],
        total=len(cases),
    )


@billing_router.get(
    "/organizations/{org_id}/delinquency",
    response_model=DelinquencyStatusResponse,
    summary="Get delinquency status for an organization",
)
def get_delinquency_status(
    org_id: int,
    db: Session = Depends(get_db),

    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    from app.modules.billing import delinquency_service

    case = delinquency_service.get_open_case(db, org_id)
    if case is None:
        closed = (
            db.query(DelinquencyCase)
            .filter(DelinquencyCase.organization_id == org_id)
            .order_by(DelinquencyCase.created_at.desc())
            .first()
        )
        return DelinquencyStatusResponse(
            organization_id=org_id,
            has_open_case=False,
            status=closed.status.name if closed else None,
            recovered_at=closed.recovered_at if closed else None,
            retention_hold_until=closed.retention_hold_until if closed else None,
        )
    from app.modules.billing.delinquency_service import resolve_stage

    stage, days = resolve_stage(case.failed_at)
    return DelinquencyStatusResponse(
        organization_id=org_id,
        has_open_case=True,
        stage=stage.name,
        status=case.status.name,
        failed_at=case.failed_at,
        recovered_at=case.recovered_at,
        retention_hold_until=case.retention_hold_until,
        days_elapsed=days,
    )


# ══════════════════════════════════════════════════════════════════════════
# Customer Self-Serve Billing — /billing/me/* (Prompt 6)
# ═══════════════════════════════════════════════════════════════════════════
# Every /me route is scoped strictly to the caller's OWN organization. The org
# id is derived from the authenticated JWT (current_user.organization_id); a
# super_admin belongs to their own Org Owner tenant, so cross-org lookups are
# simply not possible here (use the /organizations/{org_id} endpoints for that).
# RBAC: same Section 19 trimming the org-admin Overview page already uses —
# HR Admin / Organization Admin see plan + workforce usage only, no financials.

def _me_org_id(current_user) -> int:
    """Resolve and enforce the caller's own organization. Super Admin must have
    an organization (the Org Owner tenant); otherwise they cannot self-serve."""
    org_id = getattr(current_user, "organization_id", None)
    if org_id is None:
        raise ForbiddenException(
            "Self-serve billing requires an organization. Platform-level accounts "
            "must use the /billing/organizations/{org_id}/ endpoints."
        )
    return org_id


def _me_billing_actor(current_user) -> None:
    """Self-serve write actions (cancel/reactivate/downgrade-impact) are reserved
    for org decision-makers: Owner (super_admin), Organization Admin (admin) and
    Billing Admin. HR Admin / manager / employee are view-only (Section 19)."""
    role = _get_billing_role(current_user)
    if role not in ("super_admin", "admin", "billing_admin"):
        raise ForbiddenException(
            f"Self-serve billing changes require an org billing authority. Your role: {role}"
        )


@billing_router.get(
    "/me/subscription",
    response_model=MeSubscriptionResponse,
    summary="My organization's subscription (self-serve, trimmed for non-owners)",
)
def get_me_subscription(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    # HR Admin BUG-4: Billing & Plan belongs to the Organization Admin (and Super Admin); HR Admins no longer open it.
    if _get_billing_role(current_user) == "hr_admin":
        raise ForbiddenException("Billing & Plan is managed by your organization admin.")
    org_id = _me_org_id(current_user)
    subscription = service.get_or_create_subscription(db, org_id)
    # Section 19: Organization Admin ("admin") is an org decision-maker and
    # gets the full (untrimmed) response — only HR Admin is trimmed to
    # plan + workforce usage. (Distinct from get_overview()'s super-admin-
    # facing /organizations/{org_id}/overview, which intentionally trims
    # both admin and hr_admin for that call site.)
    trimmed = _get_billing_role(current_user) in ("hr_admin",)
    _backfill_renewal_date(db, subscription)
    return service.to_overview_response(db, subscription, trimmed=trimmed)


def _refuse_if_billed_by_stripe(db: Session, org_id: int) -> None:
    """These older endpoints change only the local record. For an organization billed through Stripe that would
    leave Stripe charging the old price (and the downgrade here applied at once), so they are for manually
    invoiced organizations only."""
    if stripe_enabled() and _stripe_subscription_id(db, org_id):
        raise BadRequestException(
            "This organization is billed through Stripe. Change its plan from Plan Changes, which schedules the "
            "change and updates Stripe, or let the customer change it from their billing page."
        )


def _stripe_subscription_id(db: Session, org_id: int) -> Optional[str]:
    from app.modules.billing.models import ProviderRef
    ref = db.query(ProviderRef).filter(ProviderRef.organization_id == org_id).first()
    return getattr(ref, "stripe_subscription_id", None) if ref else None


def _epoch_or_datetime(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _backfill_renewal_date(db: Session, subscription) -> None:
    """BUG-47: a paid subscription whose renewal date was never synced (a missed webhook) showed "Not scheduled". Read the
    end of the current paid period from Stripe once and keep it. Best effort: the page still loads if Stripe is down."""
    from app.modules.billing.models import SubscriptionStatus
    if subscription.renewal_anchor_date is not None or not stripe_enabled():
        return
    if subscription.status not in (SubscriptionStatus.ACTIVE, SubscriptionStatus.CANCEL_AT_PERIOD_END, SubscriptionStatus.PAST_DUE):
        return
    stripe_id = _stripe_subscription_id(db, subscription.organization_id)
    if not stripe_id:
        return
    try:
        from app.modules.billing import stripe_client
        end = _epoch_or_datetime(stripe_client.retrieve_subscription(stripe_id).get("current_period_end"))
    except Exception as e:  # noqa: BLE001 — never fail the page over a missing date
        logger.warning("[billing] renewal date backfill failed for org %s: %s", subscription.organization_id, e)
        return
    if end is not None:
        subscription.renewal_anchor_date = end
        db.commit()
        db.refresh(subscription)


def _tell_stripe_cancel(db: Session, org_id: int, subscription, cancel: bool) -> None:
    """BUG-47: cancelling or resuming here must change the Stripe subscription too, otherwise Stripe keeps charging after a
    "cancel" (or ends the subscription after a "resume"). Also records when the paid period ends."""
    if not stripe_enabled():
        return
    stripe_id = _stripe_subscription_id(db, org_id)
    if not stripe_id:
        return
    from app.modules.billing import stripe_client
    try:
        result = stripe_client.set_cancel_at_period_end(stripe_id, cancel)
    except RuntimeError as e:
        raise BadRequestException(f"{e}. Nothing was changed; please try again.")
    end = _epoch_or_datetime(result.get("current_period_end"))
    if end is not None:
        subscription.renewal_anchor_date = end


@billing_router.get(
    "/me/entitlements",
    response_model=MeEntitlementsResponse,
    summary="My organization's compiled entitlement snapshot (self-serve)",
)
def get_me_entitlements(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Every member of the organization may read which features its plan includes: the menus, upgrade notices and the
    assistant launcher depend on it for employees and managers too (a 403 here hid nothing and filled their consoles).
    The contract overrides are commercial terms and stay with the billing roles."""
    org_id = _me_org_id(current_user)
    snapshot = compute_entitlement_snapshot(db, org_id)
    billing_viewer = service.role_value(current_user.role) in ("super_admin", "billing_admin", "admin", "hr_admin")
    return MeEntitlementsResponse(
        organization_id=org_id,
        catalog_version=snapshot["catalog_version"],
        states=snapshot["feature_states"],
        contract_overrides=snapshot["contract_overrides"] if billing_viewer else {},
    )


@billing_router.post(
    "/me/cancel",
    response_model=MeSubscriptionResponse,
    summary="Schedule cancellation of my organization's subscription (self-serve)",
)
def cancel_me_subscription(
    data: MeCancelRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    from app.modules.billing.models import SubscriptionStatus
    current = service.get_or_create_subscription(db, org_id)
    if current.status != SubscriptionStatus.ACTIVE:
        raise BadRequestException("Only an active subscription can be cancelled.")
    _tell_stripe_cancel(db, org_id, current, cancel=True)
    subscription = service.cancel_subscription(
        db,
        organization_id=org_id,
        reason=data.reason,
        effective_at=data.effective_at,
    )
    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.SUBSCRIPTION_CANCELED,
        entity_type="BillingSubscription",
        entity_id=subscription.id,
        before={"status": "active"},
        after={"status": "cancel_at_period_end"},
        reason=data.reason,
        source="self-service",
    )
    _email_cancellation(db, org_id, subscription, resumed=False, reason=data.reason or "")
    return service.to_overview_response(db, subscription, trimmed=False)


def _email_cancellation(db, org_id: int, subscription, *, resumed: bool, reason: str = "") -> None:
    """Confirm a scheduled cancellation (or its withdrawal) to the billing contacts. Never raises."""
    try:
        from app.modules.billing.webhook_service import _email_plan_label, _send_to_billing_recipients
        from app.services.email_service import send_subscription_cancellation_email

        when = subscription.renewal_anchor_date
        ends_on = when.strftime("%d %b %Y") if when else "the end of your billing period"
        plan_name = _email_plan_label(db, org_id, subscription)

        def _one(email, org):
            send_subscription_cancellation_email(
                email=email, customer_name=org.name, plan_name=plan_name, ends_on=ends_on,
                resumed=resumed, reason=(reason or "").strip(), organization_id=org_id, db=db,
            )

        _send_to_billing_recipients(db, org_id, _one)
    except Exception as e:
        logger.error("[billing] Cancellation email for org %d failed: %s", org_id, e)


@billing_router.post(
    "/me/reactivate",
    response_model=MeReactivateResponse,
    summary="Reactivate my organization's subscription (self-serve)",
)
def reactivate_me_subscription(
    data: MeReactivateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Reactivate a subscription that was in cancel_at_period_end. Requires a
    valid Stripe payment method when Stripe is enabled — the self-service portal
    must not resurrect billing without a chargeable card (Section 13 H2)."""
    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    subscription = service.get_or_create_subscription(db, org_id)
    from app.modules.billing.models import SubscriptionStatus

    if subscription.status != SubscriptionStatus.CANCEL_AT_PERIOD_END:
        raise BadRequestException(
            "Only a subscription with a scheduled cancellation can be resumed."
        )

    billing_empty_card = False
    if stripe_enabled():
        from app.modules.billing import stripe_client
        from app.modules.billing.models import ProviderRef

        provider_ref = (
            db.query(ProviderRef)
            .filter(ProviderRef.organization_id == org_id)
            .first()
        )
        customer_id = provider_ref.stripe_customer_id if provider_ref else None
        valid = stripe_client.payment_method_valid(
            customer_id=customer_id,
            subscription_id=provider_ref.stripe_subscription_id if provider_ref else None,
        )
        if not valid:
            billing_empty_card = True
            raise BadRequestException(
                "There is no payment card on file to keep the subscription going. "
                "Please contact support to add a card, then try again."
            )

    _tell_stripe_cancel(db, org_id, subscription, cancel=False)
    subscription.status = SubscriptionStatus.ACTIVE
    db.commit()
    db.refresh(subscription)
    from app.modules.billing.entitlement_service import invalidate_entitlement_cache

    invalidate_entitlement_cache(org_id)

    service.log_billing_audit(
        db,
        actor=current_user,
        organization_id=org_id,
        action=BillingAuditAction.SUBSCRIPTION_REACTIVATED,
        entity_type="BillingSubscription",
        entity_id=subscription.id,
        before={"status": "cancel_at_period_end"},
        after={"status": "active"},
        reason=data.reason,
        source="self-service",
    )
    _email_cancellation(db, org_id, subscription, resumed=True)
    return MeReactivateResponse(
        organization_id=org_id,
        status=service.role_value(subscription.status),
        plan_code=service.role_value(subscription.plan_code) if subscription.plan_code else None,
        billing_empty_card=billing_empty_card,
    )


def _change_payload(change) -> dict:
    return {
        "id": change.id,
        "from_plan_code": service.role_value(change.from_plan.code) if getattr(change, "from_plan", None) else None,
        "to_plan_code": service.role_value(change.to_plan.code) if getattr(change, "to_plan", None) else None,
        "effective_at": change.effective_at.isoformat() if change.effective_at else None,
        "status": service.role_value(change.status),
        "blockers": change.blockers_snapshot or [],
        "features_lost": (change.entitlement_delta or {}).get("lost", []),
    }


@billing_router.post(
    "/me/downgrade",
    summary="Schedule a downgrade to a lower plan for the end of the current billing period (self-serve)",
)
def me_schedule_downgrade(
    data: MeDowngradeImpactRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.billing.downgrade_blockers import detect_all_blockers, blockers_to_dict, has_blocking_blockers

    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    subscription = service.get_or_create_subscription(db, org_id)
    if subscription.status not in _LIVE_STRIPE_STATUSES or subscription.plan_code is None:
        raise BadRequestException("Only an active paid subscription can be downgraded.")
    if not plan_change_service._is_downgrade(service.role_value(subscription.plan_code), data.target_plan_code):
        raise BadRequestException("That plan is not a lower tier than your current plan.")
    _backfill_renewal_date(db, subscription)          # BUG-48: a date the webhook never stored is read from Stripe
    if subscription.renewal_anchor_date is None:
        raise BadRequestException("Your renewal date is not available yet, so the downgrade cannot be scheduled. Please contact support.")
    blockers = detect_all_blockers(db, org_id, data.target_plan_code)
    if has_blocking_blockers(blockers):
        reasons = "; ".join(b["message"] for b in blockers_to_dict(blockers) if b["severity"] == "blocking")
        raise BadRequestException(f"This downgrade is blocked: {reasons}")
    for old in plan_change_service.get_pending_changes(db, org_id):
        plan_change_service.cancel_plan_change(db, old.id, cancel_reason="replaced by a new downgrade request", canceled_by=current_user.email)
    target = plan_change_service._get_plan_by_code(db, data.target_plan_code)
    change = plan_change_service.schedule_plan_change(
        db,
        organization_id=org_id,
        plan_id=target.id,
        billing_cycle=subscription.billing_cycle,
        effective_at=subscription.renewal_anchor_date,
        requested_by=current_user.email,
    )
    return _change_payload(change)


@billing_router.get("/me/pending-plan-change", summary="The downgrade scheduled for the end of this period, if any")
def me_pending_plan_change(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    pending = plan_change_service.get_pending_changes(db, org_id)
    return {"pending": _change_payload(pending[0]) if pending else None}


@billing_router.post("/me/pending-plan-change/cancel", summary="Cancel the scheduled downgrade and keep the current plan")
def me_cancel_pending_plan_change(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    pending = plan_change_service.get_pending_changes(db, org_id)
    if not pending:
        raise BadRequestException("There is no scheduled plan change to cancel.")
    for change in pending:
        plan_change_service.cancel_plan_change(db, change.id, cancel_reason="canceled by the customer", canceled_by=current_user.email)
    return {"pending": None}


@billing_router.post(
    "/me/downgrade-impact",
    response_model=MeDowngradeImpactResponse,
    summary="Check what a downgrade to a target plan would break (self-serve)",
)
def me_downgrade_impact(
    data: MeDowngradeImpactRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.billing.downgrade_blockers import (
        detect_all_blockers,
        blockers_to_dict,
        has_blocking_blockers,
    )

    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    subscription = service.get_or_create_subscription(db, org_id)
    current_plan = (
        service.role_value(subscription.plan_code)
        if subscription.plan_code
        else None
    )
    _backfill_renewal_date(db, subscription)
    blockers = detect_all_blockers(db, org_id, data.target_plan_code)
    return MeDowngradeImpactResponse(
        organization_id=org_id,
        eligible=not has_blocking_blockers(blockers),
        blockers=blockers_to_dict(blockers),
        current_plan_code=current_plan,
        target_plan_code=data.target_plan_code,
        effective_at=subscription.renewal_anchor_date,
        features_lost=_features_lost(db, org_id, data.target_plan_code),
    )


def _features_lost(db: Session, org_id: int, target_plan_code: str) -> list[str]:
    """BUG-48: names of the features the organization has now and would not have on the target plan (best effort)."""
    from app.modules.billing.plan_baseline import feature_label
    try:
        target = plan_change_service._get_plan_by_code(db, target_plan_code)
        lost = plan_change_service.preview_plan_change(db, org_id, target.id)["entitlement_delta"]["lost"]
    except Exception as e:  # noqa: BLE001 — the list is informative; the blockers decide eligibility
        logger.warning("[billing] features-lost preview failed for org %s: %s", org_id, e)
        return []
    names: list[str] = []
    for key in lost:
        label = feature_label(key)
        if label and label not in names:
            names.append(label)
    return names


@billing_router.get(
    "/me/quotation-invoice/{invoice_number}",
    response_model=QuotationInvoiceResponse,
    summary="Invoice summary for the pay-invoice page (self-serve, org-scoped)",
)
def me_quotation_invoice(
    invoice_number: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Backs the "Pay Now" link in the accepted-quotation invoice email.
    Scoped to the caller's own organization — an org admin from a different
    org cannot look up someone else's invoice number."""
    from app.modules.billing.models import BillingQuotation
    from app.modules.hr.models import Organization

    _me_billing_actor(current_user)
    org_id = _me_org_id(current_user)
    quotation = (
        db.query(BillingQuotation)
        .filter(
            BillingQuotation.invoice_number == invoice_number,
            BillingQuotation.organization_id == org_id,
        )
        .first()
    )
    if quotation is None:
        raise NotFoundException("Invoice", invoice_number)

    plan = (
        db.query(BillingPlan)
        .filter(BillingPlan.code == quotation.plan_code)
        .first()
    )
    if plan is None:
        raise NotFoundException("BillingPlan", quotation.plan_code)

    organization = db.query(Organization).filter(Organization.id == org_id).first()

    return QuotationInvoiceResponse(
        quote_number=quotation.quote_number,
        invoice_number=quotation.invoice_number,
        plan_id=plan.id,
        plan_code=service.role_value(quotation.plan_code),
        plan_name=plan.name or service.role_value(quotation.plan_code),
        billing_cycle=service.role_value(quotation.billing_cycle),
        currency=quotation.currency,
        amount_display=f"{quotation.currency} {quotation.amount_cents / 100:,.2f}",
        status=service.role_value(quotation.status),
        organization_id=org_id,
        organization_name=organization.name if organization else "",
    )


# ═══════════════════════════════════════════════════════════════════════════
# Commercial Exception Entitlements — ZHR-COM-ENT-001 §19.1
# ═══════════════════════════════════════════════════════════════════════════
# Two-step workflow: tenant billing authority requests → Platform Billing Ops
# (super_admin) approves/rejects. Approval is cross-actor by construction
# (approver must not equal requester) and every lifecycle event is audited.

def _exception_actor_email(current_user) -> str:
    return getattr(current_user, "email", None) or f"user-{getattr(current_user, 'id', 'unknown')}"


@billing_router.post(
    "/exceptions/request",
    response_model=CommercialExceptionResponse,
    summary="Request a time-bound entitlement exception (org billing authority)",
)
def request_exception_endpoint(
    org_id: int,
    data: CommercialExceptionRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_owner),
):
    _check_org_scope(current_user, org_id)
    try:
        mode = EntitlementMode(data.mode)
    except ValueError:
        raise BadRequestException(
            f"'{data.mode}' is not a valid entitlement mode. "
            "Grantable modes: enabled, read_only."
        )
    exception = exception_service.request_exception(
        db,
        organization_id=org_id,
        feature_key=data.feature_key,
        mode=mode,
        reason=data.reason,
        requested_by=_exception_actor_email(current_user),
        starts_at=data.starts_at,
        expires_at=data.expires_at,
    )
    return exception


@billing_router.post(
    "/exceptions/{exception_id}/approve",
    response_model=CommercialExceptionResponse,
    summary="Approve a pending exception (Platform Billing Ops only)",
)
def approve_exception_endpoint(
    exception_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    exception = exception_service.approve_exception(
        db,
        exception_id=exception_id,
        approved_by=_exception_actor_email(current_user),
    )
    return exception


@billing_router.post(
    "/exceptions/{exception_id}/reject",
    response_model=CommercialExceptionResponse,
    summary="Reject a pending exception (Platform Billing Ops only)",
)
def reject_exception_endpoint(
    exception_id: int,
    data: CommercialExceptionDecisionRequest = CommercialExceptionDecisionRequest(),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    exception = exception_service.reject_exception(
        db,
        exception_id=exception_id,
        rejected_by=_exception_actor_email(current_user),
        rejection_reason=data.decision_reason or "",
    )
    return exception


@billing_router.post(
    "/exceptions/{exception_id}/revoke",
    response_model=CommercialExceptionResponse,
    summary="Revoke a live exception immediately (Platform Billing Ops only)",
)
def revoke_exception_endpoint(
    exception_id: int,
    data: CommercialExceptionDecisionRequest = CommercialExceptionDecisionRequest(),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    exception = exception_service.revoke_exception(
        db,
        exception_id=exception_id,
        revoked_by=_exception_actor_email(current_user),
        revocation_reason=data.decision_reason or "",
    )
    return exception


@billing_router.get(
    "/exceptions/{org_id}",
    response_model=CommercialExceptionListResponse,
    summary="List entitlement exceptions for an organization",
)
def list_exceptions_endpoint(
    org_id: int,
    status: Optional[CommercialExceptionStatus] = Query(None, description="Filter by status"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_billing_viewer),
):
    _check_org_scope(current_user, org_id)
    exceptions = exception_service.list_exceptions(db, organization_id=org_id, status=status)
    return CommercialExceptionListResponse(
        list=[CommercialExceptionResponse.model_validate(e) for e in exceptions],
        total=len(exceptions),
    )
