"""Billing decisions (2026-12-11):

* an organization whose access stopped for a billing reason (subscription ended, evaluation over) still lets its
  ADMIN sign in, to Billing & Plan only (402 BILLING_REQUIRED elsewhere); billing admins and everyone else are refused,
  and a suspended organization lets nobody in;
* at day 45 of an unpaid invoice the Stripe subscription is cancelled too, once;
* discounts carry a value (percent or fixed amount) and are put on the organization's Stripe subscription as coupons;
  only Super Admins manage and approve them;
* the public demo / pricing forms refuse names like "99";
* incidents move open → investigating → resolved, and service health figures are checked.
"""
import sys, pathlib
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from app.database import Base, get_db
from app.core.dependencies import get_current_user
from app.core.exceptions import UnauthorizedException
from app.core.security import hash_password
from app.modules.billing import delinquency_service as ds
from app.modules.billing import discount_service
from app.modules.billing.models import (
    BillingDiscount, BillingSubscription, DelinquencyStage, ProviderRef, SubscriptionStatus,
)
from app.modules.employee import service as employee_service
from app.modules.employee.models import Employee, UserRole
from app.modules.employee.schema import LoginRequest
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


def _person(db, email, role, org_id=1):
    db.add(Employee(email=email, hashed_password=hash_password("SecurePass123!"), employee_code="E-" + email,
                    first_name="Pat", last_name="Person", role=role, organization_id=org_id, job_title="Staff",
                    date_of_joining=date(2026, 1, 1), is_active=True))
    db.commit()


def _login(db, email):
    return employee_service.login_employee(db, LoginRequest(email=email, password="SecurePass123!"))


def _end_subscription(db, org_status=OrganizationStatus.ACTIVE):
    from app.core import org_access
    db.query(BillingSubscription).update({"status": SubscriptionStatus.CANCELED})
    db.query(Organization).update({"status": org_status})
    db.commit()
    org_access.invalidate_org_access(1)


# ── Billing-only sign-in ────────────────────────────────────────────────────────

@pytest.fixture
def api(db):
    app = FastAPI()

    @app.get("/billing/me/subscription")
    def billing_page(user=Depends(get_current_user)):
        return {"ok": user.email}

    @app.get("/hr/employees")
    def hr_page(user=Depends(get_current_user)):
        return {"ok": user.email}

    def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    from app.core.exceptions import ZoikoException
    from fastapi.responses import JSONResponse

    @app.exception_handler(ZoikoException)
    def _zoiko(_req, exc):
        return JSONResponse(status_code=exc.status_code, content={"code": exc.error_code, "detail": exc.message})

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def test_an_admin_of_an_ended_subscription_signs_in_to_billing_only(db, api):
    _person(db, "admin@northwind-traders.com", UserRole.ADMIN)
    _end_subscription(db)
    token = _login(db, "admin@northwind-traders.com")["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert api.get("/billing/me/subscription", headers=auth).status_code == 200
    r = api.get("/hr/employees", headers=auth)
    assert r.status_code == 402 and r.json()["code"] == "BILLING_REQUIRED"
    assert "Billing & Plan" in r.json()["detail"]


@pytest.mark.parametrize("role", [UserRole.BILLING_ADMIN, UserRole.HR_ADMIN, UserRole.MANAGER, UserRole.EMPLOYEE])
def test_nobody_but_the_admin_signs_in_after_the_subscription_ends(db, role):
    _person(db, "someone@northwind-traders.com", role)
    _end_subscription(db)
    with pytest.raises(UnauthorizedException):
        _login(db, "someone@northwind-traders.com")


def test_a_suspended_organization_lets_nobody_in(db):
    _person(db, "admin@northwind-traders.com", UserRole.ADMIN)
    _end_subscription(db, org_status=OrganizationStatus.SUSPENDED)
    with pytest.raises(UnauthorizedException):
        _login(db, "admin@northwind-traders.com")


# ── Day 45 cancels the Stripe subscription ──────────────────────────────────────

class _FakeSubs:
    def __init__(self, status="past_due"):
        self.status = status
        self.cancelled = []
        self.modified = []
        self.discounts = []

    def retrieve(self, sub_id, **kw):
        return {"id": sub_id, "status": self.status, "currency": "usd",
                "discounts": [{"source": {"coupon": c}} for c in self.discounts]}

    def cancel(self, sub_id, **kw):
        self.cancelled.append((sub_id, kw))
        self.status = "canceled"

    def modify(self, sub_id, discounts=None, **kw):
        self.modified.append(discounts)
        self.discounts = [d["coupon"] for d in discounts] if discounts else []


class _FakeCoupons:
    def __init__(self):
        self.made = []

    def create(self, idempotency_key=None, **params):
        self.made.append(params)
        return {"id": f"co_{len(self.made)}"}


def _fake_stripe(status="past_due"):
    return SimpleNamespace(Subscription=_FakeSubs(status), Coupon=_FakeCoupons())


def test_day_45_cancels_the_stripe_subscription_once(db):
    stripe = _fake_stripe()
    case = ds.open_case(db, 1, failed_at=datetime.utcnow() - timedelta(days=46))
    with patch("app.modules.billing.stripe_client.get_stripe", return_value=stripe), \
         patch("app.modules.billing.stripe_client.stripe_enabled", return_value=True), \
         patch("app.services.email_service.send_delinquency_notice", return_value={"sent": 1}):
        ds.run_delinquency_walk(db)
        ds.run_delinquency_walk(db)
    db.refresh(case)
    assert case.stage == DelinquencyStage.DAY_45_TERMINATION
    assert stripe.Subscription.cancelled == [("sub_1", {"invoice_now": False, "prorate": False})]


def test_day_45_cancel_failing_in_stripe_does_not_stop_the_walk(db):
    stripe = _fake_stripe()
    stripe.Subscription.cancel = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stripe down"))
    ds.open_case(db, 1, failed_at=datetime.utcnow() - timedelta(days=46))
    with patch("app.modules.billing.stripe_client.get_stripe", return_value=stripe), \
         patch("app.modules.billing.stripe_client.stripe_enabled", return_value=True), \
         patch("app.services.email_service.send_delinquency_notice", return_value={"sent": 1}):
        ds.run_delinquency_walk(db)       # no exception


# ── Discounts in Stripe ─────────────────────────────────────────────────────────

def _discount(db, **kw):
    d = BillingDiscount(organization_id=1, campaign_or_contract_id=kw.pop("cid", "SPRING-2027"), approver="boss@zoiko.com",
                        currency=kw.pop("currency", "USD"), effective_start=kw.pop("start", datetime.utcnow() - timedelta(days=1)),
                        effective_end=kw.pop("end", None), is_stackable=kw.pop("stackable", True), **kw)
    db.add(d); db.commit()
    return d


def _sync(db, stripe):
    with patch("app.modules.billing.stripe_client.get_stripe", return_value=stripe), \
         patch("app.modules.billing.stripe_client.stripe_enabled", return_value=True):
        return discount_service.sync_org_discounts(db, 1)


def test_a_percent_discount_becomes_a_coupon_on_the_subscription(db):
    d = _discount(db, discount_type="percent", percent_off=15)
    stripe = _fake_stripe("active")
    assert _sync(db, stripe)["status"] == "ok"
    assert stripe.Coupon.made[0]["percent_off"] == 15.0 and stripe.Coupon.made[0]["duration"] == "forever"
    assert stripe.Subscription.discounts == ["co_1"]
    db.refresh(d)
    assert d.applied_subscription_id == "sub_1" and discount_service.status_of(d) == "Applied"
    _sync(db, stripe)                             # nothing changed: Stripe is not touched again
    assert len(stripe.Subscription.modified) == 1 and len(stripe.Coupon.made) == 1


def test_a_non_stackable_discount_is_the_only_one_and_a_wrong_currency_amount_waits(db):
    _discount(db, cid="A", discount_type="percent", percent_off=5)
    only = _discount(db, cid="B", discount_type="percent", percent_off=20, stackable=False)
    eur = _discount(db, cid="C", discount_type="amount", amount_off_cents=1000, currency="EUR")
    stripe = _fake_stripe("active")
    _sync(db, stripe)
    db.refresh(only); db.refresh(eur)
    assert stripe.Subscription.discounts == [only.stripe_coupon_id]
    assert eur.applied_subscription_id is None


def test_an_ended_or_future_discount_is_not_applied_and_comes_off(db):
    d = _discount(db, discount_type="percent", percent_off=10)
    stripe = _fake_stripe("active")
    _sync(db, stripe)
    d.effective_end = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    _sync(db, stripe)
    assert stripe.Subscription.discounts == []
    db.refresh(d)
    assert d.applied_subscription_id is None and discount_service.status_of(d) == "Expired"
    later = _discount(db, cid="LATER", discount_type="percent", percent_off=10, start=datetime.utcnow() + timedelta(days=3))
    _sync(db, stripe)
    assert discount_service.status_of(later) == "Scheduled" and stripe.Subscription.discounts == []


def test_a_package_limited_discount_only_applies_to_that_package(db):
    d = _discount(db, discount_type="percent", percent_off=10, package_eligibility="advanced")
    stripe = _fake_stripe("active")
    _sync(db, stripe)
    assert stripe.Subscription.discounts == []
    db.query(BillingSubscription).update({"plan_code": "advanced"}); db.commit()
    _sync(db, stripe)
    db.refresh(d)
    assert stripe.Subscription.discounts == [d.stripe_coupon_id]


def test_a_stripe_refusal_is_kept_on_the_discount(db):
    d = _discount(db, discount_type="percent", percent_off=10)
    stripe = _fake_stripe("active")
    stripe.Subscription.modify = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("No such coupon"))
    assert _sync(db, stripe)["status"] == "error"
    db.refresh(d)
    assert "No such coupon" in d.apply_error and discount_service.status_of(d) == "Failed"


def test_a_discount_with_a_time_limit_is_a_repeating_coupon(db):
    _discount(db, discount_type="amount", amount_off_cents=2550, end=datetime.utcnow() + timedelta(days=89))
    stripe = _fake_stripe("active")
    _sync(db, stripe)
    made = stripe.Coupon.made[0]
    assert made["amount_off"] == 2550 and made["currency"] == "usd"
    assert made["duration"] == "repeating" and made["duration_in_months"] == 3


# ── Discount API: Super Admin only ──────────────────────────────────────────────

from test_billing_plan_visibility import _as, client  # noqa: E402,F401  (fixture: billing router with a fake caller)


def test_a_billing_admin_cannot_see_or_change_discounts(client, db):
    _as(client, "billing_admin")
    assert client.get("/billing/discounts").status_code == 403
    assert client.post("/billing/discounts", json={}).status_code in (403, 422)


@pytest.mark.parametrize("body,needle", [
    ({}, "percent or a fixed amount"),
    ({"discount_type": "percent"}, "percent to take off"),
    ({"discount_type": "percent", "percent_off": 150}, "at most 100"),
    ({"discount_type": "percent", "percent_off": 0}, "more than 0"),
    ({"discount_type": "amount", "amount_off": 12.345}, "2 decimals"),
])
def test_a_discount_needs_a_sensible_value(client, db, body, needle):
    db.add(Employee(email="boss@zoiko.com", hashed_password="x", employee_code="SA1", first_name="Boss", last_name="Admin",
                    role=UserRole.SUPER_ADMIN, organization_id=None, job_title="Admin", date_of_joining=date(2026, 1, 1)))
    db.commit()
    _as(client, "super_admin")
    base = {"organization_id": 1, "campaign_or_contract_id": "SPRING-2027", "approver": "boss@zoiko.com",
            "effective_start": (datetime.utcnow() + timedelta(days=1)).isoformat()}
    r = client.post("/billing/discounts", json={**base, **body})
    assert r.status_code == 422 and needle in r.text, r.text


def test_a_discount_can_be_removed(client, db):
    db.add(Employee(email="boss@zoiko.com", hashed_password="x", employee_code="SA1", first_name="Boss", last_name="Admin",
                    role=UserRole.SUPER_ADMIN, organization_id=None, job_title="Admin", date_of_joining=date(2026, 1, 1)))
    db.commit()
    _as(client, "super_admin")
    r = client.post("/billing/discounts", json={
        "organization_id": 1, "campaign_or_contract_id": "SPRING-2027", "approver": "boss@zoiko.com",
        "effective_start": (datetime.utcnow() + timedelta(days=1)).isoformat(), "discount_type": "percent", "percent_off": 10})
    assert r.status_code == 200, r.text
    assert r.json()["value_label"] == "10% off" and r.json()["status"] == "Scheduled"
    assert client.delete(f"/billing/discounts/{r.json()['id']}").status_code in (200, 204)
    assert db.query(BillingDiscount).count() == 0
    assert client.delete(f"/billing/discounts/{r.json()['id']}").status_code == 404


# ── Public request forms ────────────────────────────────────────────────────────

from app.modules.sales_leads.schema import lead_text_problem  # noqa: E402


@pytest.mark.parametrize("field,value,ok", [
    ("full_name", "99", False), ("full_name", "aaaa", False), ("full_name", "@@", False),
    ("full_name", "Priya Sharma", True), ("full_name", "Mary-Jane O'Neil", True), ("full_name", "José Núñez", True),
    ("company", "99", False), ("company", "@@@", False), ("company", "3M", True), ("company", "H&M", True),
    ("country", "12", False), ("country", "Côte d'Ivoire", True), ("country", "Guinea-Bissau", True),
])
def test_public_request_names_must_read_as_names(field, value, ok):
    assert (lead_text_problem(field, value) is None) == ok, (field, value)


# ── Incidents and service health ────────────────────────────────────────────────

from app.modules.super_admin.command_center_schemas import IncidentStatusUpdate, ServiceHealthUpdate  # noqa: E402


@pytest.mark.parametrize("body", [
    {"status": "sideways"}, {"status": "healthy", "availability_pct": 101}, {"status": "healthy", "availability_pct": -1},
    {"status": "healthy", "availability_pct": 99.12345}, {"status": "healthy", "latency_p95_ms": -5},
    {"status": "healthy", "notes": "x" * 501},
])
def test_service_health_figures_are_checked(body):
    with pytest.raises(Exception):
        ServiceHealthUpdate(**body)


def test_service_health_accepts_real_figures():
    u = ServiceHealthUpdate(status="warning", availability_pct=99.95, latency_p95_ms=240, notes="  slow   exports ")
    assert u.notes == "slow exports"
    with pytest.raises(Exception):
        IncidentStatusUpdate(status="closed")
    assert IncidentStatusUpdate(status="investigating").status == "investigating"


def test_checkout_carries_the_organizations_discount(db):
    _discount(db, discount_type="percent", percent_off=10, package_eligibility="advanced")
    stripe = _fake_stripe("active")
    with patch("app.modules.billing.stripe_client.get_stripe", return_value=stripe), \
         patch("app.modules.billing.stripe_client.stripe_enabled", return_value=True):
        assert discount_service.checkout_coupon(db, 1, "core", "USD") is None        # other package
        assert discount_service.checkout_coupon(db, 1, "advanced", "USD") == "co_1"


def test_a_checkout_session_sends_the_coupon_to_stripe():
    from app.modules.billing import stripe_client
    seen = {}

    class _Sessions:
        @staticmethod
        def create(**params):
            seen.update(params)
            return SimpleNamespace(id="cs_1", url="https://checkout.stripe.com/c/cs_1")

    fake = SimpleNamespace(checkout=SimpleNamespace(Session=_Sessions))
    with patch.object(stripe_client, "get_stripe", return_value=fake), \
         patch.object(stripe_client, "stripe_enabled", return_value=True):
        stripe_client.create_checkout_session(price_id="price_1", org_id=1, customer_id="cus_1", coupon_id="co_9",
                                              success_url="http://localhost:5173/ok", cancel_url="http://localhost:5173/no")
    assert seen["discounts"] == [{"coupon": "co_9"}]
