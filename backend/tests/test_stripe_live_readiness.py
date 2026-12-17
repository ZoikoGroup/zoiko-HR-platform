"""
Fixes found by running the billing flows end to end against Stripe test mode (2026-12-11).

  * A second failed payment after an earlier recovery reopens the organization's single case row (it used to
    hit the unique index and fail the whole webhook with a 500).
  * The day-10 / day-20 / day-45 notices each go out once per episode (the day-10 notice used to block the
    later ones), carry the real overdue amount, and a notice that reached no one is retried.
  * Paying after restrictions began sends the "service restored" notice.
  * invoice.payment_failed / invoice.finalized / invoice.voided keep the stored invoice status in step.
  * The overdue email goes once per collection attempt: a redelivered or replayed event does not resend it.
  * A duplicate checkout refunded by the guard tells the customer, once, and is safe to run again.
  * Restricted keys (rk_) enable Stripe; a customer missing in this Stripe mode is reported as unusable.
  * A subscription ended in Stripe blocks sign-in with an "ended" message, not the evaluation one.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.modules.billing import delinquency_service as ds
from app.modules.billing import webhook_service as ws
from app.modules.billing.models import (
    BillingInvoice,
    BillingSubscription,
    DelinquencyCase,
    DelinquencyCaseStatus,
    DelinquencyStage,
    ProviderRef,
    SubscriptionStatus,
)
from app.modules.billing.webhook_service import process_webhook_event
from app.modules.hr.models import Organization, OrganizationStatus


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Organization(id=1, name="Northwind", status=OrganizationStatus.ACTIVE))
    session.add(BillingSubscription(organization_id=1, status=SubscriptionStatus.ACTIVE, plan_code="core"))
    session.add(ProviderRef(organization_id=1, stripe_customer_id="cus_1", stripe_subscription_id="sub_1"))
    session.commit()
    yield session
    session.close()
    engine.dispose()


def _failed(event_id, invoice_id="in_1", attempt=1, amount=700):
    return {
        "id": event_id,
        "type": "invoice.payment_failed",
        "data": {"object": {
            "id": invoice_id, "customer": "cus_1", "subscription": "sub_1", "status": "open",
            "amount_due": amount, "amount_paid": 0, "amount_remaining": amount, "currency": "usd",
            "attempt_count": attempt, "hosted_invoice_url": "https://invoice.stripe.com/i/x",
        }},
    }


def _paid(event_id, invoice_id="in_1", amount=700):
    return {
        "id": event_id,
        "type": "invoice.paid",
        "data": {"object": {"id": invoice_id, "customer": "cus_1", "subscription": "sub_1", "status": "paid",
                            "amount_due": amount, "amount_paid": amount, "currency": "usd"}},
    }


# ── Delinquency case lifecycle ──────────────────────────────────────────────

def test_a_failure_after_an_earlier_recovery_reopens_the_case(db):
    with patch.object(ws, "_send_past_due_emails"), patch.object(ws, "_send_receipt_emails", create=True):
        assert process_webhook_event(db, _failed("evt_f1"))["status"] == "ok"
        process_webhook_event(db, _paid("evt_p1"))
        case = db.query(DelinquencyCase).one()
        assert case.status == DelinquencyCaseStatus.RECOVERED

        result = process_webhook_event(db, _failed("evt_f2", invoice_id="in_2"))
    assert result["status"] == "ok"
    case = db.query(DelinquencyCase).one()  # still one row: reopened, not inserted
    assert case.status == DelinquencyCaseStatus.OPEN
    assert case.stage == DelinquencyStage.RECOVERY
    assert case.recovered_at is None and case.terminated_at is None


def test_each_stage_notice_goes_out_once_with_the_real_amount(db):
    db.add(BillingInvoice(organization_id=1, stripe_invoice_id="in_9", amount_due_cents=700,
                          amount_paid_cents=0, currency="USD", status="open"))
    db.commit()
    case = ds.open_case(db, 1, failed_at=datetime.utcnow() - timedelta(days=11))
    sent = []

    def fake_notice(_db, org_id, stage, days_overdue, amounts=None, **kw):
        sent.append((stage, amounts))
        return {"sent": 1}

    with patch("app.services.email_service.send_delinquency_notice", side_effect=fake_notice):
        ds.run_delinquency_walk(db)
        ds.run_delinquency_walk(db)  # same day again: nothing new
        case.failed_at = datetime.utcnow() - timedelta(days=21)
        db.commit()
        ds.run_delinquency_walk(db)
        case.failed_at = datetime.utcnow() - timedelta(days=46)
        db.commit()
        ds.run_delinquency_walk(db)
        ds.run_delinquency_walk(db)

    assert [s for s, _ in sent] == ["DAY_10_RESTRICT", "DAY_20_RESTRICT", "DAY_45_TERMINATION"]
    assert sent[0][1] == {"currency": "USD", "overdue_amount": "7.00"}


def test_a_notice_that_reached_no_one_is_tried_again(db):
    ds.open_case(db, 1, failed_at=datetime.utcnow() - timedelta(days=11))
    calls = []
    with patch("app.services.email_service.send_delinquency_notice",
               side_effect=lambda *a, **k: calls.append(1) or {"sent": 0}):
        ds.run_delinquency_walk(db)
        ds.run_delinquency_walk(db)
    assert len(calls) == 2


def test_recovery_after_restrictions_sends_the_service_restored_notice(db):
    ds.open_case(db, 1, failed_at=datetime.utcnow() - timedelta(days=11))
    stages = []
    with patch("app.services.email_service.send_delinquency_notice",
               side_effect=lambda _db, org, stage, **k: stages.append(stage) or {"sent": 1}):
        ds.run_delinquency_walk(db)
        ds.recover(db, 1)
    assert stages == ["DAY_10_RESTRICT", "RECOVERED"]


def test_recovery_before_any_restriction_sends_no_restored_notice(db):
    ds.open_case(db, 1)
    with patch("app.services.email_service.send_delinquency_notice") as notice:
        ds.recover(db, 1)
    notice.assert_not_called()


# ── Invoice records and overdue emails ──────────────────────────────────────

def test_a_failed_payment_records_the_invoice_as_open(db):
    db.add(BillingInvoice(organization_id=1, stripe_invoice_id="in_1", amount_due_cents=700,
                          amount_paid_cents=0, currency="USD", status="draft"))
    db.commit()
    with patch.object(ws, "_send_past_due_emails"):
        process_webhook_event(db, _failed("evt_f1"))
    assert db.query(BillingInvoice).one().status == "open"


@pytest.mark.parametrize("event_type,status", [
    ("invoice.finalized", "open"), ("invoice.voided", "void"), ("invoice.marked_uncollectible", "uncollectible"),
])
def test_invoice_status_events_update_the_stored_invoice(db, event_type, status):
    process_webhook_event(db, {"id": f"evt_{status}", "type": event_type, "data": {"object": {
        "id": "in_5", "customer": "cus_1", "subscription": "sub_1", "status": status,
        "amount_due": 1200, "amount_paid": 0, "currency": "usd"}}})
    assert db.query(BillingInvoice).filter_by(stripe_invoice_id="in_5").one().status == status


def test_the_overdue_email_goes_once_per_collection_attempt(db):
    sends = []
    with patch.object(ws, "_send_to_billing_recipients", side_effect=lambda _db, org, fn: sends.append(org)):
        ws._send_past_due_emails(db, 1, _failed("e1")["data"]["object"])
        ws._send_past_due_emails(db, 1, _failed("e1")["data"]["object"])  # redelivered / replayed
        ws._send_past_due_emails(db, 1, _failed("e2", attempt=2)["data"]["object"])  # Stripe's next retry
    assert len(sends) == 2


# ── Duplicate checkout ──────────────────────────────────────────────────────

def test_the_duplicate_refund_is_told_to_the_customer_once(db, monkeypatch):
    monkeypatch.setattr(ws, "retrieve_subscription", lambda sid: {"id": sid, "status": "active"})
    monkeypatch.setattr(ws, "cancel_and_refund_duplicate_subscription", lambda sid: {
        "cancelled": sid, "refund_id": "re_9", "amount_cents": 1200, "currency": "USD"})
    sends = []
    with patch.object(ws, "_send_to_billing_recipients", side_effect=lambda _db, org, fn: sends.append(org)):
        ws._handle_duplicate_checkout(db, 1, "sub_second")
        ws._handle_duplicate_checkout(db, 1, "sub_second")
    assert len(sends) == 1


def test_cancel_and_refund_is_safe_to_run_again():
    from app.modules.billing import stripe_client

    calls = []
    fake = SimpleNamespace(
        Subscription=SimpleNamespace(
            retrieve=lambda sid: SimpleNamespace(id=sid, status="canceled", latest_invoice="in_2"),
            cancel=lambda sid: calls.append("cancel"),
        ),
        Refund=SimpleNamespace(
            list=lambda **kw: SimpleNamespace(data=[{"id": "re_1", "amount": 1200, "currency": "usd"}]),
            create=lambda **kw: calls.append("refund"),
        ),
    )
    with patch.object(stripe_client, "get_stripe", return_value=fake), \
            patch.object(stripe_client, "payment_intent_for_invoice", return_value="pi_1"):
        out = stripe_client.cancel_and_refund_duplicate_subscription("sub_dup")
    assert calls == []  # already cancelled and already refunded
    assert out == {"cancelled": "sub_dup", "refund_id": "re_1", "amount_cents": 1200, "currency": "USD"}


# ── Keys and modes ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("key,enabled", [
    ("sk_live_abc", True), ("rk_live_abc", True), ("sk_test_abc", True), ("pk_live_abc", False), ("", False),
])
def test_live_and_restricted_keys_enable_stripe(key, enabled):
    from app.modules.billing import stripe_client, stripe_sync_service

    with patch.object(stripe_client.settings, "STRIPE_SECRET_KEY", key):
        assert stripe_client.stripe_enabled() is enabled
        assert stripe_sync_service.stripe_enabled() is enabled


def test_a_customer_missing_in_this_stripe_mode_is_not_usable():
    from app.modules.billing import stripe_client

    class Missing(Exception):
        code = "resource_missing"

    def retrieve(cid):
        if cid == "cus_test_only":
            raise Missing("No such customer: 'cus_test_only'")
        if cid == "cus_down":
            raise RuntimeError("connection reset")
        return {"id": cid, "deleted": cid == "cus_deleted"}

    fake = SimpleNamespace(Customer=SimpleNamespace(retrieve=retrieve))
    with patch.object(stripe_client, "get_stripe", return_value=fake):
        assert stripe_client.customer_usable("cus_test_only") is False
        assert stripe_client.customer_usable("cus_deleted") is False
        assert stripe_client.customer_usable("cus_ok") is True
        assert stripe_client.customer_usable("cus_down") is True  # a blip never creates a second customer
        assert stripe_client.customer_usable(None) is False


# ── Subscription ended in Stripe ────────────────────────────────────────────

def test_an_ended_subscription_blocks_sign_in_with_the_ended_message(db):
    from app.modules.billing.service import evaluation_access_block_reason

    sub = db.query(BillingSubscription).one()
    sub.status = SubscriptionStatus.CANCELED
    db.commit()
    reason = evaluation_access_block_reason(db, 1)
    assert reason and "subscription has ended" in reason and "evaluation" not in reason.lower()
