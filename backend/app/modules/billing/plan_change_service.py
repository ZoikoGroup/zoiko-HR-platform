"""
modules/billing/plan_change_service.py
--------------------------------------
Plan change engine for Prompt 4: preview, schedule, cancel, and execute
plan changes (upgrades and downgrades) with blocker detection.

Per Section 13/J3: downgrade enforces at renewal by default, proration
only relevant for mid-cycle changes. Blockers checked at schedule time
and re-checked at execution time.

Refactor replaces the two stubs in service.py:
  - downgrade_subscription_dry_run → preview_plan_change
  - schedule_downgrade → schedule_plan_change
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.billing.models import (
    BillingAuditAction,
    BillingAuditLog,
    BillingCycle,
    BillingPlan,
    BillingPlanChange,
    BillingSubscription,
    DowngradeImpactItem,
    DowngradeImpactSeverity,
    PlanChangeStatus,
    PlanChangeType,
    PlanCode,
    SubscriptionStatus,
)
from app.modules.billing.downgrade_blockers import (
    detect_all_blockers,
    has_blocking_blockers,
    blockers_to_dict,
)
from app.modules.billing.entitlement_service import (
    check_entitlement,
    ENTITLED_AVAILABLE,
)

logger = logging.getLogger("zoiko.billing.plan_change")


def _get_plan_by_id(db: Session, plan_id: int) -> BillingPlan:
    plan = db.query(BillingPlan).filter(BillingPlan.id == plan_id).first()
    if not plan:
        raise NotFoundException(f"BillingPlan not found: id={plan_id}")
    return plan


def _get_plan_by_code(db: Session, plan_code: str) -> BillingPlan:
    plan = db.query(BillingPlan).filter(BillingPlan.code == plan_code).first()
    if not plan:
        raise NotFoundException(f"BillingPlan not found: code={plan_code}")
    return plan


def _get_subscription(db: Session, organization_id: int) -> BillingSubscription:
    sub = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    if not sub:
        raise NotFoundException(f"Subscription for organization {organization_id}")
    return sub


_PLAN_LEVELS = {
    PlanCode.CORE: 1,
    PlanCode.ADVANCED: 2,
    PlanCode.ENTERPRISE: 3,
}


def _is_downgrade(current_plan_code, target_plan_code) -> bool:
    """True when target plan level < current plan level."""
    try:
        current = PlanCode(current_plan_code)
        target = PlanCode(target_plan_code)
        current_level = _PLAN_LEVELS.get(current, 0)
        target_level = _PLAN_LEVELS.get(target, 0)
        return target_level < current_level
    except (ValueError, KeyError):
        return False


# ── Preview ────────────────────────────────────────────────────────────────

def preview_plan_change(
    db: Session,
    organization_id: int,
    plan_id: int,
) -> dict:
    """Dry-run eligibility check for plan change. Returns blockers list,
    proration preview (if mid-cycle), and entitlement delta (features
    gained/lost). No side effects."""
    subscription = _get_subscription(db, organization_id)
    target_plan = _get_plan_by_id(db, plan_id)

    if subscription.plan_id == plan_id:
        raise BadRequestException("Target plan is the same as current plan")

    is_downgrade_change = _is_downgrade(
        subscription.plan_code.value if subscription.plan_code else "FREE",
        target_plan.code.value,
    )

    blockers = detect_all_blockers(db, organization_id, target_plan.code.value)
    proration = None

    if is_downgrade_change and subscription.renewal_anchor_date:
        effective_at = subscription.renewal_anchor_date
    else:
        effective_at = datetime.now(timezone.utc).replace(tzinfo=None)

    from app.modules.billing.entitlement_service import compute_entitlement_snapshot
    from app.modules.billing.feature_keys import FEATURE_KEYS

    current_states = {}
    target_states = {}
    for fk in FEATURE_KEYS:
        current = check_entitlement(db, organization_id, fk)
        current_states[fk] = current["state"]

    from app.modules.billing.models import PlanEntitlementMapping, PlanCode as PC
    target_plan_code = target_plan.code
    target_mappings = (
        db.query(PlanEntitlementMapping)
        .filter(
            PlanEntitlementMapping.plan_code == target_plan_code,
        )
        .all()
    )
    target_map_by_key = {m.feature_key: m.state for m in target_mappings}
    from app.modules.billing.plan_baseline import baseline_included

    for fk in FEATURE_KEYS:
        mapped = target_map_by_key.get(fk)
        if mapped is None:
            included = baseline_included(target_plan.code, fk)
            mapped = "ENTITLED_NOT_CONFIGURED" if included is None else ("ENTITLED_AVAILABLE" if included else "NOT_ENTITLED")
        target_states[fk] = mapped

    gained = [
        fk for fk in FEATURE_KEYS
        if target_states.get(fk) == "ENTITLED_AVAILABLE"
        and current_states.get(fk) != "ENTITLED_AVAILABLE"
    ]
    lost = [
        fk for fk in FEATURE_KEYS
        if current_states.get(fk) == "ENTITLED_AVAILABLE"
        and target_states.get(fk) != "ENTITLED_AVAILABLE"
    ]

    change_type = PlanChangeType.DOWNGRADE if is_downgrade_change else PlanChangeType.UPGRADE

    return {
        "eligible": not has_blocking_blockers(blockers),
        "blockers": blockers_to_dict(blockers),
        "change_type": change_type.value,
        "from_plan_id": subscription.plan_id,
        "to_plan_id": plan_id,
        "from_plan_code": subscription.plan_code.value if subscription.plan_code else None,
        "to_plan_code": target_plan.code.value,
        "effective_at": effective_at.isoformat(),
        "renewal_anchor_date": subscription.renewal_anchor_date.isoformat() if subscription.renewal_anchor_date else None,
        "entitlement_delta": {
            "gained": gained,
            "lost": lost,
            "current_states": current_states,
            "target_states": target_states,
        },
        "proration_preview": proration,
    }


# ── Schedule ───────────────────────────────────────────────────────────────

def schedule_plan_change(
    db: Session,
    organization_id: int,
    plan_id: int,
    billing_cycle: BillingCycle,
    effective_at: Optional[datetime] = None,
    requested_by: Optional[str] = None,
) -> BillingPlanChange:
    """Schedule a plan change. For downgrades, effective_at defaults to
    renewal_anchor_date per Section 13/J3. Blockers checked; if any
    blocking, change status = BLOCKED for ops review."""
    try:
        subscription = _get_subscription(db, organization_id)
    except Exception as e:
        raise BadRequestException(f"Could not retrieve subscription: {e}")

    try:
        target_plan = _get_plan_by_id(db, plan_id)
    except Exception as e:
        raise BadRequestException(f"Target plan not found: {e}")

    if subscription.plan_id == plan_id:
        raise BadRequestException("Target plan is the same as current plan")

    # a retry (or double submit) must not leave two open changes to the same plan
    duplicate = next((c for c in get_pending_changes(db, organization_id) if c.to_plan_id == plan_id), None)
    if duplicate is not None:
        raise BadRequestException(
            f"A change to the {target_plan.name or target_plan.code.value} plan is already {duplicate.status.value} for this "
            f"organization (change #{duplicate.id}). Cancel it before scheduling another."
        )

    is_downgrade_change = _is_downgrade(
        subscription.plan_code.value if subscription.plan_code else "FREE",
        target_plan.code.value,
    )

    # Resolve effective_at: downgrades take effect at renewal anchor,
    # otherwise use now (for upgrades or when renewal anchor is absent).
    if is_downgrade_change and not effective_at:
        effective_at = subscription.renewal_anchor_date
    if not effective_at:
        effective_at = datetime.now(timezone.utc).replace(tzinfo=None)

    blockers = detect_all_blockers(db, organization_id, target_plan.code.value)
    blockers_blocked = has_blocking_blockers(blockers)

    from app.modules.billing.entitlement_service import compute_entitlement_snapshot
    from app.modules.billing.feature_keys import FEATURE_KEYS

    current_states = {}
    target_states = {}
    for fk in FEATURE_KEYS:
        try:
            current = check_entitlement(db, organization_id, fk)
            current_states[fk] = current["state"]
        except Exception:
            current_states[fk] = "UNKNOWN"

    from app.modules.billing.models import PlanEntitlementMapping
    target_mappings = (
        db.query(PlanEntitlementMapping)
        .filter(
            PlanEntitlementMapping.plan_code == target_plan.code,
        )
        .all()
    )
    target_map_by_key = {m.feature_key: m.state for m in target_mappings}
    from app.modules.billing.plan_baseline import baseline_included

    for fk in FEATURE_KEYS:
        try:
            mapped = target_map_by_key.get(fk)
            if mapped is None:
                included = baseline_included(target_plan.code, fk)
                mapped = "ENTITLED_NOT_CONFIGURED" if included is None else ("ENTITLED_AVAILABLE" if included else "NOT_ENTITLED")
            target_states[fk] = mapped
        except Exception:
            target_states[fk] = "UNKNOWN"

    gained = [
        fk for fk in FEATURE_KEYS
        if target_states.get(fk) == "ENTITLED_AVAILABLE"
        and current_states.get(fk) != "ENTITLED_AVAILABLE"
    ]
    lost = [
        fk for fk in FEATURE_KEYS
        if current_states.get(fk) == "ENTITLED_AVAILABLE"
        and target_states.get(fk) != "ENTITLED_AVAILABLE"
    ]

    # Normalise requested_by to a plain string (email or identifier)
    if isinstance(requested_by, str):
        normalised_requested_by = requested_by
    else:
        # If a user/object was passed, try to extract an identifier
        try:
            normalised_requested_by = str(requested_by.email) if hasattr(requested_by, "email") else str(requested_by)
        except Exception:
            normalised_requested_by = None

    change = BillingPlanChange(
        organization_id=organization_id,
        change_type=PlanChangeType.DOWNGRADE if is_downgrade_change else PlanChangeType.UPGRADE,
        from_plan_id=subscription.plan_id,
        to_plan_id=plan_id,
        billing_cycle=billing_cycle,
        effective_at=effective_at,
        status=PlanChangeStatus.BLOCKED if blockers_blocked else PlanChangeStatus.SCHEDULED,
        blockers_snapshot=blockers_to_dict(blockers),
        proration_preview=None,
        entitlement_delta={"gained": gained, "lost": lost},
        requested_by=normalised_requested_by,
    )
    db.add(change)
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        raise BadRequestException(f"Database error while scheduling plan change: {e}")

    db.refresh(change)

    _safe_sync_impact_items(db, change, blockers)

    try:
        _invalidate_entitlement_cache(organization_id)
    except Exception as e:
        logger.warning("[plan_change] Cache invalidation failed: %s", e)

    if blockers_blocked:
        logger.warning(
            "[plan_change] Org %d downgrade BLOCKED — %d blocking blockers",
            organization_id, sum(1 for b in blockers if b.severity == "blocking"),
        )

    return change


# ── DowngradeImpactItem persistence (ZHR-COM-ENT-001 §14) ──────────────────

def _impact_severity(blocker_severity: str) -> DowngradeImpactSeverity:
    """Map a Blocker severity to the Section 14 vocabulary. Unknown/check-error
    severities fail closed to BLOCKING so a broken check can never slip a
    downgrade through silently."""
    try:
        return DowngradeImpactSeverity(blocker_severity)
    except ValueError:
        return DowngradeImpactSeverity.BLOCKING


def _sync_impact_items(db: Session, change: BillingPlanChange, blockers) -> None:
    """Replace the durable per-change impact rows with the current blocker
    set. Called at schedule time and again at execution-time re-check so the
    concrete downgrade_impact_item rows always mirror the resolved blockers
    instead of only living in the JSON blockers_snapshot."""
    db.query(DowngradeImpactItem).filter(
        DowngradeImpactItem.plan_change_id == change.id
    ).delete(synchronize_session=False)
    for b in blockers:
        db.add(DowngradeImpactItem(
            plan_change_id=change.id,
            feature_key=b.feature_key,
            severity=_impact_severity(b.severity),
            remediation=b.message,
        ))
    db.commit()


def _safe_sync_impact_items(db: Session, change: BillingPlanChange, blockers) -> None:
    """The impact rows are a mirror of blockers_snapshot (already committed on the change), so a failure here must not
    fail the request. It must roll back, though: a failed flush leaves the session unusable, and the next write on it
    (the audit row) would then raise and turn an already-saved change into a 500."""
    try:
        _sync_impact_items(db, change, blockers)
    except Exception:
        db.rollback()
        logger.exception("[plan_change] Impact sync failed for change %s", change.id)


def _resolve_impact_items(db: Session, change: BillingPlanChange) -> None:
    """Mark every outstanding impact item for a change as resolved once the
    change executes (the feared loss actually happened — the item is now a
    historical auditable record, no longer an open concern)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = (
        db.query(DowngradeImpactItem)
        .filter(
            DowngradeImpactItem.plan_change_id == change.id,
            DowngradeImpactItem.resolved_at.is_(None),
        )
        .all()
    )
    for r in rows:
        r.resolved_at = now
    if rows:
        db.commit()


# ── Cancel scheduled change ───────────────────────────────────────────────

def cancel_plan_change(
    db: Session,
    change_id: int,
    cancel_reason: Optional[str] = None,
    canceled_by: Optional[str] = None,
) -> BillingPlanChange:
    """Cancel a scheduled plan change. Only SCHEDULED or BLOCKED can be canceled."""
    change = db.query(BillingPlanChange).filter(BillingPlanChange.id == change_id).first()
    if not change:
        raise NotFoundException(f"BillingPlanChange not found: id={change_id}")

    if change.status not in (PlanChangeStatus.SCHEDULED, PlanChangeStatus.BLOCKED):
        raise BadRequestException(
            f"Cannot cancel plan change in status '{change.status.value}'"
        )

    change.status = PlanChangeStatus.CANCELED
    change.cancel_reason = cancel_reason
    change.canceled_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(change)

    logger.info(
        "[plan_change] Change %d canceled by %s: %s",
        change_id, canceled_by, cancel_reason,
    )
    return change


# ── Get pending changes for org ───────────────────────────────────────────

def get_pending_changes(
    db: Session,
    organization_id: int,
) -> list[BillingPlanChange]:
    """Return all scheduled/blocked changes for an org."""
    return (
        db.query(BillingPlanChange)
        .filter(
            BillingPlanChange.organization_id == organization_id,
            BillingPlanChange.status.in_([
                PlanChangeStatus.SCHEDULED,
                PlanChangeStatus.BLOCKED,
            ]),
        )
        .order_by(BillingPlanChange.effective_at.asc())
        .all()
    )


def get_all_plan_changes(
    db: Session,
    organization_id: Optional[int] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
):
    """Plan changes across the platform or for one org, newest first.

    Without page/limit: the plain list (capped at LEGACY_LIST_CAP). With them: (rows, total) for that page."""
    from app.core.pagination import legacy_list, page_of, wants_page

    q = db.query(BillingPlanChange)
    if organization_id:
        q = q.filter(BillingPlanChange.organization_id == organization_id)
    q = q.order_by(BillingPlanChange.created_at.desc())
    if not wants_page(page, limit):
        return legacy_list(q, "/billing/plan-changes")
    out = page_of(q.order_by(BillingPlanChange.id.desc()), page, limit)     # id breaks created_at ties for stable pages
    return out["items"], out["total"]


# ── Execute due changes (called by scheduler job) ─────────────────────────

def execute_due_changes(db: Session) -> dict:
    """Execute all plan changes where effective_at <= now and status in
    (SCHEDULED, BLOCKED). Re-checks blockers at execution time.

    Returns summary dict with executed/blocked/failed counts."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    due = (
        db.query(BillingPlanChange)
        .filter(
            BillingPlanChange.effective_at <= now,
            BillingPlanChange.status.in_([
                PlanChangeStatus.SCHEDULED,
                PlanChangeStatus.BLOCKED,
            ]),
        )
        .all()
    )

    executed = 0
    blocked = 0
    failed = 0
    results = []

    for change in due:
        try:
            blockers = detect_all_blockers(db, change.organization_id, change.to_plan.code.value)
            if has_blocking_blockers(blockers):
                change.status = PlanChangeStatus.BLOCKED
                change.blockers_snapshot = blockers_to_dict(blockers)
                db.commit()
                _safe_sync_impact_items(db, change, blockers)
                blocked += 1
                results.append({
                    "change_id": change.id,
                    "status": "blocked",
                    "reason": f"{sum(1 for b in blockers if b.severity == 'blocking')} blockers still active",
                })
                continue

            change.status = PlanChangeStatus.EXECUTING
            db.commit()

            subscription = _get_subscription(db, change.organization_id)
            # The customer is billed by Stripe, so the price there has to change too. If Stripe refuses, nothing
            # changes locally and the change stays BLOCKED to be retried by the next run.
            _reprice_in_stripe(db, change, subscription)
            subscription.plan_id = change.to_plan_id
            subscription.plan_code = change.to_plan.code
            subscription.billing_cycle = change.billing_cycle
            subscription.billing_metric = change.to_plan.billing_metric
            subscription.price_catalog_version = change.to_plan.catalog_version
            subscription.status = SubscriptionStatus.ACTIVE

            change.status = PlanChangeStatus.EXECUTED
            change.executed_at = now
            db.commit()

            _resolve_impact_items(db, change)
            _invalidate_entitlement_cache(change.organization_id)

            _log_plan_change_audit(db, change, "executed")
            _notify_plan_change_applied(db, change)

            executed += 1
            results.append({
                "change_id": change.id,
                "status": "executed",
                "new_plan": change.to_plan.code.value,
            })
            logger.info(
                "[plan_change] Org %d plan change executed → %s",
                change.organization_id, change.to_plan.code.value,
            )

        except Exception as e:
            logger.error(
                "[plan_change] Change %d execution failed: %s",
                change.id, e,
            )
            change.status = PlanChangeStatus.BLOCKED
            db.commit()
            failed += 1
            results.append({
                "change_id": change.id,
                "status": "failed",
                "error": str(e),
            })

    return {
        "total_due": len(due),
        "executed": executed,
        "blocked": blocked,
        "failed": failed,
        "results": results,
    }


def _notify_plan_change_applied(db: Session, change: BillingPlanChange) -> None:
    """Tell the billing contacts the scheduled change has happened (the upgrade path already confirms through
    checkout). Never raises: the change itself is done."""
    try:
        from app.modules.billing.webhook_service import send_plan_upgrade_emails

        from_plan = change.from_plan if getattr(change, "from_plan", None) is not None else (
            db.query(BillingPlan).filter(BillingPlan.id == change.from_plan_id).first() if change.from_plan_id else None)
        change_type = change.change_type.value if hasattr(change.change_type, "value") else str(change.change_type)
        send_plan_upgrade_emails(
            db,
            change.organization_id,
            previous_plan=(from_plan.name if from_plan is not None else ""),
            new_plan=change.to_plan.name,
            billing_cycle=change.billing_cycle,
            plan=change.to_plan,
            dedupe_key=f"plan-change-exec:{change.id}",
            source="scheduled_plan_change",
            is_downgrade=str(change_type).lower() == "downgrade",
        )
    except Exception as e:
        logger.error("[plan_change] Could not email the applied change %d: %s", change.id, e)


def _reprice_in_stripe(db: Session, change: BillingPlanChange, subscription) -> None:
    from app.modules.billing.models import ProviderRef
    from app.modules.billing.stripe_client import modify_subscription_price, stripe_enabled

    ref = db.query(ProviderRef).filter(ProviderRef.organization_id == change.organization_id).first()
    stripe_subscription_id = ref.stripe_subscription_id if ref else None
    if not stripe_subscription_id or not stripe_enabled():
        return  # not billed through Stripe (manual/contract billing): the local change is the whole change
    plan = change.to_plan
    annual = (change.billing_cycle.value if hasattr(change.billing_cycle, "value") else str(change.billing_cycle)).lower() == "annual"
    price_id = plan.stripe_annual_price_id if annual else plan.stripe_monthly_price_id
    if not price_id:
        from app.modules.billing.stripe_sync_service import sync_plan_to_stripe

        sync_plan_to_stripe(db, plan)
        db.refresh(plan)
        price_id = plan.stripe_annual_price_id if annual else plan.stripe_monthly_price_id
    if not price_id:
        raise RuntimeError(f"No Stripe price for plan {plan.code} ({'annual' if annual else 'monthly'})")
    modify_subscription_price(
        subscription_id=stripe_subscription_id,
        new_price_id=price_id,
        quantity=subscription.quantity or 1,
        idempotency_key=f"plan-change-exec:{change.id}",
    )


def _invalidate_entitlement_cache(organization_id: int):
    try:
        from app.modules.billing.entitlement_service import invalidate_entitlement_cache
        invalidate_entitlement_cache(organization_id)
    except Exception as e:
        logger.warning("[plan_change] Cache invalidation failed: %s", e)


def _log_plan_change_audit(db: Session, change: BillingPlanChange, action: str):
    try:
        from app.modules.billing import service
        action_map = {
            "executed": BillingAuditAction.PLAN_CHANGE_EXECUTED,
            "scheduled": BillingAuditAction.PLAN_CHANGE_SCHEDULED,
            "canceled": BillingAuditAction.PLAN_CHANGE_CANCELED,
        }
        audit_action = action_map.get(action)
        if not audit_action:
            return

        service.log_billing_audit(
            db,
            actor=change.requested_by,
            organization_id=change.organization_id,
            action=audit_action,
            entity_type="BillingPlanChange",
            entity_id=change.id,
            before={"status": "scheduled"},
            after={
                "status": change.status.value,
                "to_plan_code": change.to_plan.code.value if change.to_plan else None,
            },
        )
    except Exception as e:
        logger.warning("[plan_change] Audit log failed: %s", e)
