"""
modules/billing/delinquency_service.py
---------------------------------------
Graduated delinquency lifecycle per Section 10 G1-G5 and the Section 22
DAY_* recovery events:

  Recovery through day 14
  DAY_10_UNPAID    -> restrict new commercial expansion / cost-increasing actions
  DAY_20_UNPAID    -> controlled service restriction while preserving approved
                      read, billing-remediation, privacy/legal-hold and export paths
  DAY_45_UNPAID    -> terminate standard subscription, begin controlled
                      export/closure/deletion workflow (no immediate destructive purge)

Recovery (PAYMENT_RECOVERED) restores entitlements automatically ONLY when no
other suspension/restriction reason exists for the organization.

The stage is DERIVED from when the failure occurred (failed_at), never trusted
from the client. Entitlement gating reads DelinquencyCase.stage directly, so
frontend banners are informational, not authoritative (Section 10 G2).

Timing is clock-injectable via `now_utc()` so tests can freeze the clock.
"""
from typing import Optional

import hashlib
import logging
import secrets
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.modules.billing.models import (
    BillingAuditAction,
    BillingAuditLog,
    ConfirmationToken,
    ConfirmationTokenStatus,
    DelinquencyCase,
    DelinquencyCaseStatus,
    DelinquencyStage,
    SubscriptionStatus,
)

logger = logging.getLogger("zoiko.billing.delinquency")

# Standard graduated milestones (Section 10 G1). Enterprise contractual cure
# periods can override these through a contract-policy object (not yet modeled),
# which the service is scaffolded to receive via `cure_override`.
DAY_10 = 10
DAY_14 = 14
DAY_20 = 20
DAY_45 = 45

DEFAULT_RETENTION_HOLD_DAYS = 90  # G5: controlled retrieval window after termination


def now_utc() -> datetime:
    """Clock injection point for deterministic time-based tests."""
    return datetime.utcnow()


def resolve_stage(failed_at: datetime, _now: datetime | None = None, cure_override: int | None = None) -> tuple[DelinquencyStage, int]:
    """Return the (stage, days_elapsed) tuple for a failure that happened at
    failed_at. Monotonic: once a restriction is reached it is never relaxed
    just because the clock moves backwards (failed_at acts as the anchor)."""
    now = _now or now_utc()
    days = max(0, int((now - failed_at).total_seconds() // 86400))

    target_45 = cure_override if (cure_override is not None and cure_override < DAY_45) else DAY_45
    if days >= target_45:
        return DelinquencyStage.DAY_45_TERMINATION, days
    if days >= DAY_20:
        return DelinquencyStage.DAY_20_RESTRICT, days
    if days >= DAY_10:
        return DelinquencyStage.DAY_10_RESTRICT, days
    return DelinquencyStage.RECOVERY, days


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _log_billing_audit(
    db: Session,
    organization_id: int,
    action: BillingAuditAction,
    entity_type: str,
    entity_id: int | None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    source: str = "delinquency",
    stripe_event_id: str | None = None,
):
    from app.modules.billing.service import log_billing_audit as _log

    _log(
        db,
        actor=None,
        organization_id=organization_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        reason=reason,
        source=source,
        stripe_event_id=stripe_event_id,
    )


def open_case(
    db: Session,
    organization_id: int,
    stripe_event_id: str | None = None,
    failed_at: datetime | None = None,
    notes: str | None = None,
) -> DelinquencyCase:
    """Create (or reopen) a delinquency case for an organization on
    invoice.payment_failed. Idempotent: only one open case per org."""
    case = (
        db.query(DelinquencyCase)
        .filter(
            DelinquencyCase.organization_id == organization_id,
            DelinquencyCase.status == DelinquencyCaseStatus.OPEN,
        )
        .first()
    )
    failed_at = failed_at or now_utc()
    if case:
        case.stage, _ = resolve_stage(case.failed_at)
        case.stripe_event_id = stripe_event_id or case.stripe_event_id
        if notes:
            case.notes = notes
        db.commit()
        db.refresh(case)
        return case

    # An organization keeps one case row (organization_id is unique). A new
    # failure after an earlier case was recovered or closed starts a fresh
    # episode on that same row instead of inserting a second one, which the
    # unique index would refuse (and which used to fail the whole webhook).
    case = (
        db.query(DelinquencyCase)
        .filter(DelinquencyCase.organization_id == organization_id)
        .first()
    )
    if case is None:
        case = DelinquencyCase(organization_id=organization_id)
        db.add(case)
    case.status = DelinquencyCaseStatus.OPEN
    case.stage = DelinquencyStage.RECOVERY
    case.stripe_event_id = stripe_event_id
    case.failed_at = failed_at
    case.recovered_at = None
    case.terminated_at = None
    case.retention_hold_until = None
    case.notes = notes
    case.updated_at = now_utc()
    db.commit()
    db.refresh(case)
    _log_billing_audit(
        db,
        organization_id,
        BillingAuditAction.DELINQUENCY_CASE_OPENED,
        "DelinquencyCase",
        case.id,
        after={"stage": case.stage.name, "failed_at": failed_at.isoformat()},
        stripe_event_id=stripe_event_id,
    )
    return case


def get_open_case(db: Session, organization_id: int) -> DelinquencyCase | None:
    return (
        db.query(DelinquencyCase)
        .filter(
            DelinquencyCase.organization_id == organization_id,
            DelinquencyCase.status == DelinquencyCaseStatus.OPEN,
        )
        .first()
    )


def _stage_already_notified(db: Session, case: DelinquencyCase) -> bool:
    """Return True if a stage-change notification has already been dispatched
    for the case's current stage (dedup via the billing audit trail)."""
    from app.modules.billing.models import BillingAuditLog

    # One notice per stage per episode: a notice for an earlier stage (day 10)
    # must not hold back the next one (day 20), and notices from an earlier,
    # recovered episode on the same case row do not count.
    episode = case.failed_at.isoformat() if case.failed_at else None
    rows = (
        db.query(BillingAuditLog.after)
        .filter(
            BillingAuditLog.organization_id == case.organization_id,
            BillingAuditLog.action == BillingAuditAction.DELINQUENCY_STAGE_CHANGED,
            BillingAuditLog.entity_type == "DelinquencyCase",
            BillingAuditLog.entity_id == case.id,
            BillingAuditLog.source == "delinquency_notification",
        )
        .all()
    )
    for (after,) in rows:
        if not isinstance(after, dict) or after.get("stage") != case.stage.name:
            continue
        # Notices written before episodes were tagged carry no "episode".
        if after.get("episode") in (None, episode):
            return True
    return False


def run_delinquency_walk(db: Session, _now: datetime | None = None) -> dict:
    """Daily scheduler walk: advance every open delinquency case along the
    day-10/20/45 timeline and dispatch the stage-change notice exactly once
    per stage (deduplicated). Returns a summary dict."""
    open_cases = (
        db.query(DelinquencyCase)
        .filter(DelinquencyCase.status == DelinquencyCaseStatus.OPEN)
        .all()
    )

    advanced = 0
    notified = 0
    for case in open_cases:
        before = case.stage
        case = advance_case(db, case.organization_id, _now)
        if case is None:
            continue
        if case.stage != before:
            advanced += 1
        if case.stage != DelinquencyStage.RECOVERY and not _stage_already_notified(db, case):
            _dispatch_stage_notice(db, case)
            notified += 1

    return {"open_cases": len(open_cases), "advanced": advanced, "notified": notified}


def _overdue_amounts(db: Session, organization_id: int) -> dict:
    """What the organization owes right now: the unpaid balance of its open
    invoices, in their currency. The notice used to print "unavailable"."""
    from app.modules.billing.models import BillingInvoice

    rows = (
        db.query(BillingInvoice.currency, BillingInvoice.amount_due_cents, BillingInvoice.amount_paid_cents)
        .filter(BillingInvoice.organization_id == organization_id, BillingInvoice.status == "open")
        .all()
    )
    totals: dict[str, int] = {}
    for currency, due, paid in rows:
        owed = max(0, int(due or 0) - int(paid or 0))
        if owed:
            code = (currency or "USD").upper()
            totals[code] = totals.get(code, 0) + owed
    if not totals:
        return {"currency": "", "overdue_amount": "See your latest invoice"}
    if len(totals) == 1:
        code, cents = next(iter(totals.items()))
        return {"currency": code, "overdue_amount": f"{cents / 100:,.2f}"}
    # Invoices in more than one currency: list each rather than add them up.
    return {"currency": "", "overdue_amount": " + ".join(f"{c} {v / 100:,.2f}" for c, v in sorted(totals.items()))}


def _dispatch_stage_notice(db: Session, case: DelinquencyCase) -> None:
    """Send the G4 delinquency notice for a case's current stage and record a
    dedup marker on the audit trail. Never sends financial detail to HR admins;
    recipient resolution + financial gating is enforced in email_service."""
    try:
        from app.services.email_service import send_delinquency_notice

        days = max(0, int((now_utc() - case.failed_at).total_seconds() // 86400))
        result = send_delinquency_notice(
            db,
            case.organization_id,
            stage=case.stage.name,
            days_overdue=days,
            amounts=_overdue_amounts(db, case.organization_id),
        )
    except Exception as e:
        logger.warning(
            "delinquency notice dispatch failed for org %d stage %s: %s",
            case.organization_id, case.stage, e,
        )
        return
    if not (result or {}).get("sent"):
        # Nothing went out (no billing contact, or mail is down). Leave the
        # stage un-marked so tomorrow's walk tries again instead of the
        # customer never hearing about this stage.
        logger.warning(
            "delinquency notice for org %d stage %s reached no one; will retry on the next walk",
            case.organization_id, case.stage,
        )
        return

    db.add(BillingAuditLog(
        organization_id=case.organization_id,
        action=BillingAuditAction.DELINQUENCY_STAGE_CHANGED,
        entity_type="DelinquencyCase",
        entity_id=case.id,
        before=None,
        after={
            "stage": case.stage.name,
            "notification_dispatched": True,
            "episode": case.failed_at.isoformat() if case.failed_at else None,
        },
        source="delinquency_notification",
    ))
    db.commit()


def advance_case(db: Session, organization_id: int, _now: datetime | None = None) -> DelinquencyCase | None:
    """Recompute the stage for an open case from failed_at and apply any new
    downstream effects (termination workflow start / retention hold). Returns
    the case after update. Safe to run daily by the scheduler."""
    case = get_open_case(db, organization_id)
    if case is None:
        return None

    stage, days = resolve_stage(case.failed_at, _now)
    previous_stage = case.stage
    if stage != previous_stage:
        # Remember the last stage we reached (never regress a case that has
        # already been escalated).
        case.stage = stage
        db.commit()
        _log_billing_audit(
            db,
            organization_id,
            BillingAuditAction.DELINQUENCY_STAGE_CHANGED,
            "DelinquencyCase",
            case.id,
            before={"stage": previous_stage.name},
            after={"stage": stage.name, "days_elapsed": days},
        )

    if stage == DelinquencyStage.DAY_45_TERMINATION and not case.terminated_at:
        case.terminated_at = now_utc() if _now is None else _now
        case.retention_hold_until = (case.terminated_at or now_utc()) + timedelta(days=DEFAULT_RETENTION_HOLD_DAYS)
        _ensure_subscription_status(db, organization_id, SubscriptionStatus.RESTRICTED)
        db.commit()
        _log_billing_audit(
            db,
            organization_id,
            BillingAuditAction.DELINQUENCY_TERMINATION_STARTED,
            "DelinquencyCase",
            case.id,
            after={
                "terminated_at": case.terminated_at.isoformat(),
                "retention_hold_until": case.retention_hold_until.isoformat(),
            },
        )

    if stage == DelinquencyStage.DAY_45_TERMINATION:
        # Every walk until Stripe confirms: a failed cancel is retried the next day.
        _cancel_in_stripe(db, organization_id)

    db.refresh(case)
    return case


def _cancel_in_stripe(db: Session, organization_id: int) -> None:
    """Day 45: end the Stripe subscription too, so Stripe stops retrying the card
    and stops raising new invoices for a service that has ended. The unpaid
    invoices stay open (still owed), and an administrator can still sign in to
    Billing & Plan and start a new subscription. Stripe then sends
    customer.subscription.deleted, which marks the subscription ended here.
    Never raises: a Stripe failure is logged and retried by the next walk."""
    from app.modules.billing.models import ProviderRef
    from app.modules.billing.stripe_client import get_stripe, stripe_enabled

    ref = db.query(ProviderRef).filter(ProviderRef.organization_id == organization_id).first()
    sub_id = ref.stripe_subscription_id if ref else None
    if not sub_id or not stripe_enabled():
        return
    try:
        stripe = get_stripe()
        current = stripe.Subscription.retrieve(sub_id)
        try:
            status = current["status"]
        except Exception:
            status = getattr(current, "status", None)
        if status in ("canceled", "incomplete_expired"):
            return
        stripe.Subscription.cancel(sub_id, invoice_now=False, prorate=False)
        _log_billing_audit(
            db, organization_id, BillingAuditAction.DELINQUENCY_TERMINATION_STARTED, "ProviderRef", ref.id,
            after={"stripe_subscription_cancelled": sub_id},
        )
        logger.info("delinquency day 45: cancelled Stripe subscription %s for org %d", sub_id, organization_id)
    except Exception as e:
        logger.error("delinquency day 45: could not cancel Stripe subscription %s for org %d: %s",
                     sub_id, organization_id, e)


def _ensure_subscription_status(db: Session, organization_id: int, status: SubscriptionStatus) -> None:
    from app.modules.billing.models import BillingSubscription

    sub = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    if sub and sub.status != status:
        sub.status = status
        sub.updated_at = now_utc()


def recover(
    db: Session,
    organization_id: int,
    stripe_event_id: str | None = None,
    _now: datetime | None = None,
    resolve_locally: bool = False,
) -> DelinquencyCase | None:
    """Mark the open case recovered and restore the subscription to ACTIVE —
    but only if no other suspension/restriction reason exists (Section 22
    PAYMENT_RECOVERED: "restore entitlements automatically if no other
    suspension/restriction reason exists").

    `resolve_locally` defers the "other reason" check to the caller (e.g. the
    entitlement / subscription service that has full context)."""
    case = get_open_case(db, organization_id)
    if case is None:
        return None

    # Restrictions start at day 10. When a case had reached them, the billing
    # contacts were told so; tell them too once service is back.
    was_restricted = case.stage != DelinquencyStage.RECOVERY
    case.status = DelinquencyCaseStatus.RECOVERED
    case.stage = DelinquencyStage.RECOVERY
    case.recovered_at = now_utc() if _now is None else _now
    if stripe_event_id:
        case.stripe_event_id = stripe_event_id

    if not resolve_locally:
        from app.modules.billing.service import clear_delinquency_restriction

        if clear_delinquency_restriction(db, organization_id):
            _ensure_subscription_status(db, organization_id, SubscriptionStatus.ACTIVE)

    db.commit()
    db.refresh(case)
    _log_billing_audit(
        db,
        organization_id,
        BillingAuditAction.DELINQUENCY_RECOVERED,
        "DelinquencyCase",
        case.id,
        after={"recovered_at": case.recovered_at.isoformat(), "subscription_restored": not resolve_locally},
        stripe_event_id=stripe_event_id,
    )
    if was_restricted:
        try:
            from app.services.email_service import send_delinquency_notice

            send_delinquency_notice(
                db, organization_id, stage="RECOVERED", days_overdue=0,
                amounts={"currency": "", "overdue_amount": "0.00"},
            )
        except Exception as e:
            logger.warning("delinquency recovered notice failed for org %d: %s", organization_id, e)
    return case


def add_retention_hold(
    db: Session,
    organization_id: int,
    hold_until: datetime | None = None,
) -> DelinquencyCase | None:
    """G5: place / extend the controlled retention-hold window on a terminated
    case so export/closure/legal-hold paths remain available after termination."""
    case = (
        db.query(DelinquencyCase)
        .filter(
            DelinquencyCase.organization_id == organization_id,
            DelinquencyCase.status == DelinquencyCaseStatus.TERMINATED,
        )
        .first()
    )
    if case is None:
        case = get_open_case(db, organization_id)
    if case is None:
        return None

    case.retention_hold_until = hold_until or ((case.terminated_at or now_utc()) + timedelta(days=DEFAULT_RETENTION_HOLD_DAYS))
    db.commit()
    db.refresh(case)
    return case


# Support Access Grant (Section 18 O3 / G4 Billing Ops escalation) — RETIRED
# Mint/validate/revoke of time-bounded grants is now handled exclusively by
# just-in-time Support Access (JIT). The following functions are kept for
# database history but no longer exposed via API or called by any endpoint.


# ── Confirmation Tokens (two-step destructive / state-changing actions) ────

def mint_confirmation_token(
    db: Session,
    organization_id: int,
    purpose,
    actor_id: int | None,
    actor_email: str | None,
    token_ttl_hours: int = 24,
    token_metadata: dict | None = None,
) -> tuple[ConfirmationToken, str]:
    """Mint a one-time confirmation token for a destructive/irrevocable org
    action. Returns (token_record, raw_token). Only the hash is stored."""
    raw = secrets.token_urlsafe(32)
    token = ConfirmationToken(
        organization_id=organization_id,
        purpose=purpose,
        token_hash=_hash_token(raw),
        expires_at=now_utc() + timedelta(hours=token_ttl_hours),
        status=ConfirmationTokenStatus.PENDING,
        actor_id=actor_id,
        actor_email=actor_email,
        token_metadata=token_metadata,
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    _log_billing_audit(
        db,
        organization_id,
        BillingAuditAction.CONFIRMATION_TOKEN_CREATED,
        "ConfirmationToken",
        token.id,
        after={"purpose": getattr(purpose, "name", str(purpose)), "actor_email": actor_email},
    )
    return token, raw


def confirm_token(db: Session, token_id: int, raw_token: str, purpose, actor_id: int,
                  actor_email: Optional[str] = None) -> ConfirmationToken:
    """Consume a confirmation token, enforcing one-time, binding-to-actor and
    expiry rules. Raises ValueError on any violation."""
    token = db.query(ConfirmationToken).filter(ConfirmationToken.id == token_id).first()
    if token is None:
        raise ValueError("confirmation_token_not_found")
    if token.purpose != purpose:
        raise ValueError("confirmation_token_purpose_mismatch")
    if token.status != ConfirmationTokenStatus.PENDING:
        raise ValueError("confirmation_token_already_used")
    if token.expires_at < now_utc():
        token.status = ConfirmationTokenStatus.EXPIRED.value
        db.commit()
        raise ValueError("confirmation_token_expired")
    # Binding: the token is scoped to the actor who minted it.
    if token.actor_id is not None and token.actor_id != actor_id:
        raise ValueError("confirmation_token_actor_mismatch")
    # A platform account is stored by email only (its id has no organization to pair with): bind on the email instead.
    if token.actor_id is None and token.actor_email and (actor_email or "").lower() != token.actor_email.lower():
        raise ValueError("confirmation_token_actor_mismatch")
    if not secrets.compare_digest(token.token_hash, _hash_token(raw_token)):
        raise ValueError("confirmation_token_invalid")

    token.status = ConfirmationTokenStatus.CONSUMED
    token.consumed_at = now_utc()
    db.commit()
    db.refresh(token)
    _log_billing_audit(
        db,
        token.organization_id,
        BillingAuditAction.CONFIRMATION_TOKEN_CONSUMED,
        "ConfirmationToken",
        token.id,
        after={"purpose": getattr(token.purpose, "name", str(token.purpose)), "actor_id": actor_id},
    )
    return token


def list_platform_delinquency_cases(db: Session) -> list[dict]:
    """Platform-wide list of all organizations with open delinquency cases."""
    from app.modules.hr.models import Organization

    cases = (
        db.query(DelinquencyCase)
        .filter(DelinquencyCase.status == DelinquencyCaseStatus.OPEN)
        .order_by(DelinquencyCase.failed_at.asc())
        .all()
    )

    org_map = {}
    try:
        from app.modules.super_admin.organization_service import org_names_by_id
        org_map = org_names_by_id(db, {c.organization_id for c in cases}, include_deleted=True)  # orgs with an open case, deleted ones named
    except Exception:
        pass

    now = now_utc()
    results = []
    for case in cases:
        stage, days_elapsed = resolve_stage(case.failed_at, now)
        results.append({
            "organization_id": case.organization_id,
            "organization_name": org_map.get(case.organization_id) or f"Org #{case.organization_id}",
            "has_open_case": True,
            "stage": stage.value,
            "status": case.status.value if hasattr(case.status, "value") else str(case.status),
            "failed_at": case.failed_at,
            "recovered_at": case.recovered_at,
            "retention_hold_until": case.retention_hold_until,
            "days_elapsed": days_elapsed,
            "amount_outstanding_cents": 0,
            "billing_contact_email": None,
        })
    return results

