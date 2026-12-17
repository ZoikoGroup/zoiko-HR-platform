"""Apply organization discounts in Stripe.

A discount (BillingDiscount) takes a percent or a fixed amount off an organization's subscription between its start
and end dates. Each discount gets its own Stripe coupon, and the organization's Stripe subscription carries the
coupons of every discount that applies today:

  * started (effective_start <= now) and not ended (no effective_end, or it is still ahead);
  * has a value (records made before discounts had one apply to nothing);
  * the package matches when one is set (core / advanced / enterprise);
  * an amount discount is in the subscription's currency (Stripe refuses anything else).

A non-stackable discount is never combined with another: when one applies it is the only coupon on the subscription.

sync_org_discounts() makes the subscription match that list. It is idempotent and is called when a discount is
created, changed or removed, when a checkout completes or the plan changes, and once a day (start and end dates).
Nothing here raises: a Stripe failure is stored on the discount (apply_error) and retried on the next sync.
"""
import logging
import math
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing.models import BillingDiscount, BillingSubscription, ProviderRef, SubscriptionStatus

logger = logging.getLogger("zoiko.billing.discounts")

# Subscriptions a coupon can sit on. A cancelled one has nothing left to discount.
_DISCOUNTABLE = {
    SubscriptionStatus.ACTIVE,
    SubscriptionStatus.PAST_DUE,
    SubscriptionStatus.RESTRICTED,
}


def describe_value(discount: BillingDiscount) -> str:
    if discount.discount_type == "percent" and discount.percent_off is not None:
        return f"{Decimal(discount.percent_off).normalize():f}% off"
    if discount.discount_type == "amount" and discount.amount_off_cents:
        return f"{(discount.currency or 'USD').upper()} {discount.amount_off_cents / 100:,.2f} off each invoice"
    return "No value set"


def status_of(discount: BillingDiscount, now: Optional[datetime] = None) -> str:
    """One word for the Discounts page: Scheduled, Applied, Waiting, Expired, No value, Failed."""
    now = now or datetime.utcnow()
    if not discount.discount_type:
        return "No value"
    if discount.effective_end and discount.effective_end <= now:
        return "Expired"
    if discount.effective_start and discount.effective_start > now:
        return "Scheduled"
    if discount.apply_error:
        return "Failed"
    if discount.applied_subscription_id:
        return "Applied"
    return "Waiting"


def _plan_code(subscription: Optional[BillingSubscription]) -> Optional[str]:
    code = getattr(subscription, "plan_code", None)
    return getattr(code, "value", code) if code else None


def applicable_discounts(db: Session, organization_id: int, subscription: Optional[BillingSubscription],
                         currency: Optional[str] = None, now: Optional[datetime] = None) -> list[BillingDiscount]:
    """The discounts that should be on the organization's subscription today, honouring stackability."""
    now = now or datetime.utcnow()
    plan = _plan_code(subscription)
    rows = (
        db.query(BillingDiscount)
        .filter(BillingDiscount.organization_id == organization_id, BillingDiscount.discount_type.isnot(None))
        .order_by(BillingDiscount.effective_start.desc(), BillingDiscount.id.desc())
        .all()
    )
    live = []
    for d in rows:
        if d.effective_start and d.effective_start > now:
            continue
        if d.effective_end and d.effective_end <= now:
            continue
        if d.package_eligibility and plan and d.package_eligibility.lower() != str(plan).lower():
            continue
        if d.discount_type == "amount" and currency and (d.currency or "USD").upper() != currency.upper():
            continue
        live.append(d)
    exclusive = [d for d in live if not d.is_stackable]
    return exclusive[:1] if exclusive else live


def _months_left(discount: BillingDiscount, now: datetime) -> Optional[int]:
    if not discount.effective_end:
        return None
    days = (discount.effective_end - max(now, discount.effective_start or now)).days
    return max(1, math.ceil(days / 30))


def _read(obj, key):
    if obj is None:
        return None
    try:
        return obj[key]
    except Exception:
        return getattr(obj, key, None)


def _current_coupons(stripe_sub) -> list[str]:
    """Coupon ids on a subscription read with expand=["discounts"]. Newer Stripe API versions keep the coupon under
    discount.source.coupon, older ones under discount.coupon; either may be an id or an object."""
    out = []
    for d in _read(stripe_sub, "discounts") or []:
        if isinstance(d, str):
            continue  # not expanded
        coupon = _read(_read(d, "source"), "coupon") or _read(d, "coupon")
        cid = coupon if isinstance(coupon, str) else _read(coupon, "id")
        if cid:
            out.append(cid)
    return out


def ensure_coupon(stripe, discount: BillingDiscount, now: Optional[datetime] = None) -> str:
    """The Stripe coupon for this discount, made once (and again after its value changes)."""
    if discount.stripe_coupon_id:
        return discount.stripe_coupon_id
    now = now or datetime.utcnow()
    params = {
        "name": (discount.campaign_or_contract_id or f"Discount {discount.id}")[:40],
        "metadata": {"zoiko_discount_id": str(discount.id), "organization_id": str(discount.organization_id)},
    }
    if discount.discount_type == "percent":
        params["percent_off"] = float(discount.percent_off)
    else:
        params["amount_off"] = int(discount.amount_off_cents)
        params["currency"] = (discount.currency or "USD").lower()
    months = _months_left(discount, now)
    if months is None:
        params["duration"] = "forever"
    else:
        params["duration"] = "repeating"
        params["duration_in_months"] = months
    stamp = (discount.updated_at or discount.created_at or now).strftime("%Y%m%d%H%M%S")
    coupon = stripe.Coupon.create(idempotency_key=f"zoiko-discount-{discount.id}-{stamp}", **params)
    discount.stripe_coupon_id = coupon["id"] if isinstance(coupon, dict) else coupon.id
    return discount.stripe_coupon_id


def sync_org_discounts(db: Session, organization_id: int, now: Optional[datetime] = None) -> dict:
    """Make the organization's Stripe subscription carry exactly the coupons of the discounts that apply today."""
    from app.modules.billing.stripe_client import get_stripe, stripe_enabled

    now = now or datetime.utcnow()
    if not stripe_enabled():
        return {"status": "stripe_disabled"}
    ref = db.query(ProviderRef).filter(ProviderRef.organization_id == organization_id).first()
    sub_id = ref.stripe_subscription_id if ref else None
    subscription = (
        db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    )
    all_rows = db.query(BillingDiscount).filter(BillingDiscount.organization_id == organization_id).all()
    if not sub_id or subscription is None or subscription.status not in _DISCOUNTABLE:
        for d in all_rows:
            d.applied_subscription_id = None
        db.commit()
        return {"status": "no_subscription"}

    stripe = get_stripe()
    try:
        stripe_sub = stripe.Subscription.retrieve(sub_id, expand=["discounts"])
        try:
            currency = stripe_sub["currency"]
        except Exception:
            currency = getattr(stripe_sub, "currency", None)
    except Exception as e:
        logger.warning("[discounts] could not read subscription %s for org %d: %s", sub_id, organization_id, e)
        return {"status": "error", "error": str(e)}

    wanted = applicable_discounts(db, organization_id, subscription, currency=currency, now=now)
    coupons = []
    for d in wanted:
        try:
            coupons.append(ensure_coupon(stripe, d, now))
            d.apply_error = None
        except Exception as e:
            d.apply_error = str(e)[:500]
            logger.error("[discounts] coupon for discount %d (org %d) failed: %s", d.id, organization_id, e)
    try:
        # Only touch Stripe when the coupons differ: every change raises customer.subscription.updated.
        if sorted(_current_coupons(stripe_sub)) != sorted(coupons):
            stripe.Subscription.modify(sub_id, discounts=[{"coupon": c} for c in coupons] if coupons else "")
    except Exception as e:
        for d in wanted:
            d.apply_error = str(e)[:500]
        db.commit()
        logger.error("[discounts] applying coupons to %s (org %d) failed: %s", sub_id, organization_id, e)
        return {"status": "error", "error": str(e)}

    on = {d.id for d in wanted if d.stripe_coupon_id in coupons}
    for d in all_rows:
        if d.id in on:
            if d.applied_subscription_id != sub_id or d.applied_at is None:
                d.applied_at = now
            d.applied_subscription_id = sub_id
        else:
            d.applied_subscription_id = None
    db.commit()
    return {"status": "ok", "coupons": coupons}


def checkout_coupon(db: Session, organization_id: int, plan_code: str, currency: str) -> Optional[str]:
    """The one coupon to put on a new Checkout (Stripe Checkout takes a single discount); the full set is applied
    to the subscription by sync_org_discounts once the checkout completes."""
    from app.modules.billing.stripe_client import get_stripe, stripe_enabled

    if not stripe_enabled():
        return None
    from types import SimpleNamespace

    probe = SimpleNamespace(plan_code=plan_code)
    wanted = applicable_discounts(db, organization_id, probe, currency=currency)
    if not wanted:
        return None
    try:
        coupon = ensure_coupon(get_stripe(), wanted[0])
        db.commit()
        return coupon
    except Exception as e:
        logger.error("[discounts] checkout coupon for org %d failed: %s", organization_id, e)
        return None


def sync_all(db: Session) -> dict:
    """Daily: start and end discounts on their dates."""
    org_ids = [r[0] for r in db.query(BillingDiscount.organization_id).distinct().all()]
    done = 0
    for org_id in org_ids:
        try:
            sync_org_discounts(db, org_id)
            done += 1
        except Exception as e:  # never let one organization stop the rest
            db.rollback()
            logger.error("[discounts] daily sync failed for org %d: %s", org_id, e)
    return {"organizations": len(org_ids), "synced": done}
