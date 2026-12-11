"""Check that the Stripe ids stored in the database exist under the Stripe key now configured.

Run this when switching from test keys to live keys (or the other way round). Stripe test-mode and live-mode
objects are separate: a customer, subscription or price created with sk_test_... does not exist for sk_live_...,
so every organization that paid with a test card, and every plan synced in test mode, still points at test ids.

What it checks, read-only by default:
  * plans: the Stripe product and monthly/annual price ids of every active plan;
  * organizations: the Stripe customer and subscription ids each organization has on record.

    python -m scripts.stripe_mode_check            # report only, changes nothing
    python -m scripts.stripe_mode_check --apply    # also repair what it can (see below)

With --apply:
  * plans whose ids are not found are re-synced to Stripe (new product/prices are created in the current mode);
  * organizations whose customer/subscription ids are not found have those stale ids cleared, so they can
    check out again. Their subscription status is NOT changed: decide for each listed organization whether it
    should keep access (for example a QA organization) or be moved back to an evaluation.

Only "No such ..." answers from Stripe count as missing. Any other error (network, permissions) is reported
and nothing is changed for that row.
"""
import argparse
import sys

sys.path.insert(0, ".")

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.modules.billing.models import BillingPlan, ProviderRef  # noqa: E402
from app.modules.billing.stripe_client import get_stripe, stripe_enabled  # noqa: E402


def _mode() -> str:
    key = (settings.STRIPE_SECRET_KEY or "").strip()
    return "LIVE" if "_live_" in key else "TEST" if "_test_" in key else "UNKNOWN"


def _exists(fetch, object_id):
    """True / False when Stripe says it exists or not; None when Stripe could not be asked."""
    if not object_id:
        return True
    try:
        fetch(object_id)
        return True
    except Exception as exc:  # stripe.error.InvalidRequestError for a missing object
        if getattr(exc, "code", None) == "resource_missing" or "No such" in str(exc):
            return False
        print(f"    ! could not check {object_id}: {exc}")
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="re-sync missing plan prices and clear stale org ids")
    args = parser.parse_args()

    if not stripe_enabled():
        print("Stripe is not configured (HR_STRIPE_SECRET_KEY is empty). Nothing to check.")
        return 1
    stripe = get_stripe()
    print(f"Stripe key mode: {_mode()}{'  (APPLY)' if args.apply else '  (report only)'}\n")

    db = SessionLocal()
    problems = 0
    try:
        print("Plans")
        from app.modules.billing.stripe_sync_service import sync_plan_to_stripe

        for plan in db.query(BillingPlan).filter(BillingPlan.is_active.is_(True)).order_by(BillingPlan.id).all():
            ids = [plan.stripe_product_id, plan.stripe_monthly_price_id, plan.stripe_annual_price_id]
            if not any(ids):
                continue
            checks = [
                _exists(stripe.Product.retrieve, plan.stripe_product_id),
                _exists(stripe.Price.retrieve, plan.stripe_monthly_price_id),
                _exists(stripe.Price.retrieve, plan.stripe_annual_price_id),
            ]
            label = f"  plan {plan.id} {getattr(plan.code, 'value', plan.code)} {plan.catalog_version}"
            if all(c is True for c in checks):
                print(f"{label}: ok")
                continue
            if any(c is None for c in checks):
                print(f"{label}: could not be checked")
                problems += 1
                continue
            problems += 1
            print(f"{label}: ids not found in this Stripe mode")
            if args.apply and plan.is_published:
                result = sync_plan_to_stripe(db, plan)
                print(f"    re-synced: {result.get('monthly_price_id')} / {result.get('annual_price_id')}")

        print("\nOrganizations")
        for ref in db.query(ProviderRef).order_by(ProviderRef.organization_id).all():
            if not (ref.stripe_customer_id or ref.stripe_subscription_id):
                continue
            customer = _exists(stripe.Customer.retrieve, ref.stripe_customer_id)
            subscription = _exists(stripe.Subscription.retrieve, ref.stripe_subscription_id)
            label = f"  org {ref.organization_id}"
            if customer is True and subscription is True:
                print(f"{label}: ok")
                continue
            if customer is None or subscription is None:
                print(f"{label}: could not be checked")
                problems += 1
                continue
            problems += 1
            print(f"{label}: customer {ref.stripe_customer_id} / subscription {ref.stripe_subscription_id} not found in this Stripe mode")
            if args.apply:
                ref.stripe_customer_id = None
                ref.stripe_subscription_id = None
                ref.stripe_payment_method_id = None
                ref.stripe_latest_invoice_id = None
                db.commit()
                print("    cleared; review this organization's subscription status")
    finally:
        db.close()

    print(f"\n{problems} problem(s) found." + ("" if args.apply or not problems else " Re-run with --apply to repair."))
    return 0 if not problems else 2


if __name__ == "__main__":
    raise SystemExit(main())
