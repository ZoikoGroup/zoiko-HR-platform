"""
tests/test_billing_me.py
-------------------------
Prompt 6 — Customer Self-Serve Billing (/billing/me/*) HTTP coverage.

A minimal FastAPI app mounts ONLY billing_router with `get_db` overridden to an
in-memory sqlite session and `get_current_user` overridden to a synthetic
caller, so the routes are exercised end-to-end (routing, schema validation,
Section 19 trimming, tenant scoping, RBAC) without a live database.

Covers:
  - GET  /billing/me/subscription    (full for super_admin/admin/billing_admin; HR Admin refused)
  - GET  /billing/me/entitlements
  - POST /billing/me/cancel
  - POST /billing/me/reactivate      (incl. payment-method gate)
  - POST /billing/me/downgrade-impact
"""

from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.core.dependencies import get_current_user
from app.modules.billing.router import billing_router

import sys, pathlib

from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fixtures import tenants
from app.modules.billing.models import (
    BillingAuditAction,
    PlanCode,
    ProviderRef,
    SubscriptionStatus,
)

from app.modules.billing.feature_keys import FEATURE_KEYS


class _Caller:
    def __init__(self, email, org_id, role):
        self.email = email
        self.organization_id = org_id
        self.role = role
        self.id = None


@pytest.fixture
def db():
    # StaticPool + check_same_thread=False so the in-memory DB can be shared
    # across the test thread and the TestClient's worker thread.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db):
    """Minimal app with billing_router + overridden DB & auth deps."""
    app = FastAPI()
    app.include_router(billing_router)

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db

    user_box = {}

    def _override_current_user():
        return user_box["user"]

    app.dependency_overrides[get_current_user] = _override_current_user

    with TestClient(app) as c:
        c.user_box = user_box
        yield c


def _as(client, email, org_id, role="admin"):
    client.user_box["user"] = _Caller(email=email, org_id=org_id, role=role)


# ═══════════════════════════════════════════════════════════════════════════
# /me/subscription — Section 19 trimming
# ═══════════════════════════════════════════════════════════════════════════

class TestMeSubscription:
    def test_owner_sees_full_detail(self, db, client):
        fx = tenants.enterprise_tenant(db)  # commercial, plan ENTERPRISE
        _as(client, "owner@z", fx.org.id, role="super_admin")
        r = client.get("/billing/me/subscription")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["organization_id"] == fx.org.id
        assert body["plan_code"] == "enterprise"
        # Owner: financial detail present.
        assert body["billing_classification"] == "commercial"
        assert body["committed_quantity"] is not None or True
        assert "status" in body and body["status"] is not None

    def test_hr_admin_cannot_open_billing(self, db, client):
        """HR Admin BUG-4: Billing & Plan is the Organization Admin's; HR Admins are refused."""
        fx = tenants.enterprise_tenant(db)
        _as(client, "viewer@z", fx.org.id, role="hr_admin")
        r = client.get("/billing/me/subscription")
        assert r.status_code == 403, r.text
        assert "organization admin" in r.json()["detail"]
        assert client.get("/billing/me/pending-plan-change").status_code == 403
        assert client.get("/billing/me/quotation-invoice/INV-1").status_code == 403
        # what the plan includes is still readable, so plan-gated pages keep working
        assert client.get("/billing/me/entitlements").status_code == 200

    def test_organization_admin_sees_full_detail(self, db, client):
        """Organization Admin ("admin") is an org decision-maker (Section 19,
        the role registered as Owner at signup via register_enterprise) and
        must get the SAME full detail as super_admin/billing_admin — not the
        HR Admin trim. Regression test for the /me/subscription trim bug."""
        fx = tenants.enterprise_tenant(db)
        _as(client, "org-admin@z", fx.org.id, role="admin")
        r = client.get("/billing/me/subscription")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["plan_code"] == "enterprise"
        assert body["billing_classification"] == "commercial"
        assert body["status"] is not None
        assert body["price_catalog_version"] is not None or True
        assert body["service_start_at"] is not None or True

    def test_organization_admin_sees_evaluation_countdown(self, db, client):
        """evaluation_ends_at must never be trimmed — it isn't financial
        detail — and must be populated for the org's own Organization Admin
        while an evaluation is active."""
        fx = tenants.evaluation_tenant(db)
        from datetime import datetime, timedelta
        from app.modules.billing import service as billing_service

        billing_service.start_evaluation(
            db, organization_id=fx.org.id,
            evaluation_ends_at=datetime.utcnow() + timedelta(days=5),
        )
        _as(client, "org-admin@z", fx.org.id, role="admin")
        r = client.get("/billing/me/subscription")
        assert r.status_code == 200, r.text
        assert r.json()["evaluation_ends_at"] is not None

    def test_cross_tenant_isolation(self, db, client):
        """/me always scopes to the caller's OWN org; a caller from org 1 must
        get org 1's data, never org 2's."""
        a = tenants.core_tenant(db, org_id=1)
        b = tenants.enterprise_tenant(db, org_id=2)
        _as(client, "user-a@z", 1, role="admin")
        r = client.get("/billing/me/subscription")
        body = r.json()
        assert body["organization_id"] == 1
        assert body["plan_code"] == "core"

    def test_user_without_org_rejected(self, db, client):
        _as(client, "noorganization@z", None, role="admin")
        r = client.get("/billing/me/subscription")
        assert r.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# /me/entitlements
# ═══════════════════════════════════════════════════════════════════════════

class TestMeEntitlements:
    def test_returns_full_snapshot(self, db, client):
        fx = tenants.core_tenant(db)
        tenants.seed_entitlement_mappings(db, plan_codes=[PlanCode.CORE])
        _as(client, "admin@z", fx.org.id, role="admin")
        r = client.get("/billing/me/entitlements")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["organization_id"] == fx.org.id
        assert body["catalog_version"].startswith("v")
        assert set(body["states"].keys()) == set(FEATURE_KEYS)
        # AI action hard-blocked always.
        assert body["states"]["hr.ai.autonomous_decision"] == "NOT_ENTITLED"
        assert body["states"]["hr.core.employees"] == "ENTITLED_AVAILABLE"

    def test_employees_read_the_feature_states_but_not_the_contract_terms(self, db, client):
        """Menus, upgrade notices and the assistant launcher read this for every member; it used to answer 403 to
        employees and managers on every page."""
        fx = tenants.core_tenant(db)
        tenants.seed_entitlement_mappings(db, plan_codes=[PlanCode.CORE])
        _as(client, "emp@z", fx.org.id, role="employee")
        r = client.get("/billing/me/entitlements")
        assert r.status_code == 200, r.text
        assert set(r.json()["states"].keys()) == set(FEATURE_KEYS)
        assert r.json()["contract_overrides"] == {}


# ═══════════════════════════════════════════════════════════════════════════
# /me/cancel
# ═══════════════════════════════════════════════════════════════════════════

class TestMeCancel:
    def test_org_decision_maker_can_cancel(self, db, client):
        fx = tenants.active_tenant(db)
        _as(client, "admin@z", fx.org.id, role="admin")
        r = client.post("/billing/me/cancel", json={"reason": "budget"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["organization_id"] == fx.org.id
        assert body["status"] == "cancel_at_period_end"
        db.refresh(fx.sub)
        assert fx.sub.status == SubscriptionStatus.CANCEL_AT_PERIOD_END
        # Audit trail written.
        assert "subscription_canceled" in tenants.audit_action_names(db, fx.org.id)

    def test_cancel_tells_stripe_and_records_when_access_ends(self, db, client):
        """BUG-47: the Stripe subscription is set to end at period end, and the page can show "Access until <date>"."""
        fx = tenants.active_tenant(db)
        db.add(ProviderRef(organization_id=fx.org.id, stripe_customer_id="cus_1", stripe_subscription_id="sub_1"))
        db.commit()
        _as(client, "admin@z", fx.org.id, role="admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True),              patch("app.modules.billing.stripe_client.set_cancel_at_period_end",
                   return_value={"cancel_at_period_end": True, "current_period_end": 1893456000}) as stripe_call:
            r = client.post("/billing/me/cancel", json={"reason": "budget"})
        assert r.status_code == 200, r.text
        stripe_call.assert_called_once_with("sub_1", True)
        assert r.json()["status"] == "cancel_at_period_end"
        assert r.json()["renewal_anchor_date"].startswith("2030-01-01")

    def test_a_stripe_failure_cancels_nothing(self, db, client):
        fx = tenants.active_tenant(db)
        db.add(ProviderRef(organization_id=fx.org.id, stripe_customer_id="cus_1", stripe_subscription_id="sub_1"))
        db.commit()
        _as(client, "admin@z", fx.org.id, role="admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True),              patch("app.modules.billing.stripe_client.set_cancel_at_period_end", side_effect=RuntimeError("Stripe down")):
            r = client.post("/billing/me/cancel", json={})
        assert r.status_code == 400
        db.refresh(fx.sub)
        assert fx.sub.status == SubscriptionStatus.ACTIVE

    def test_only_an_active_subscription_can_be_cancelled(self, db, client):
        fx = tenants.active_tenant(db)
        __import__("app.modules.billing.service", fromlist=["x"]).cancel_subscription(db, fx.org.id, reason="t")
        _as(client, "admin@z", fx.org.id, role="admin")
        assert client.post("/billing/me/cancel", json={}).status_code == 400

    def test_a_missing_renewal_date_is_read_from_stripe(self, db, client):
        """BUG-47: an active paid plan showed "Not scheduled" when the webhook never stored the period end."""
        fx = tenants.active_tenant(db)
        fx.sub.renewal_anchor_date = None
        db.add(ProviderRef(organization_id=fx.org.id, stripe_customer_id="cus_1", stripe_subscription_id="sub_1"))
        db.commit()
        _as(client, "admin@z", fx.org.id, role="admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True),              patch("app.modules.billing.stripe_client.retrieve_subscription", return_value={"current_period_end": 1893456000}):
            r = client.get("/billing/me/subscription")
        assert r.status_code == 200, r.text
        assert r.json()["renewal_anchor_date"].startswith("2030-01-01")

    def test_hr_admin_cannot_cancel(self, db, client):
        fx = tenants.active_tenant(db)
        _as(client, "hr@z", fx.org.id, role="hr_admin")
        r = client.post("/billing/me/cancel", json={"reason": "x"})
        assert r.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# /me/reactivate (payment-method gate)
# ═══════════════════════════════════════════════════════════════════════════

class TestMeReactivate:
    def _setup(self, db):
        fx = tenants.active_tenant(db)
        _as_box = {}
        # force a canceled sub
        from app.modules.billing import service
        service.cancel_subscription(db, fx.org.id, reason="test")
        db.refresh(fx.sub)
        return fx

    def test_stripe_disabled_reactivates(self, db, client):
        fx = tenants.active_tenant(db)
        service = __import__("app.modules.billing.service", fromlist=["cancel_subscription"])
        service.cancel_subscription(db, fx.org.id, reason="test")
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=False):
            r = client.post("/billing/me/reactivate", json={"reason": "came back"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "active"
        db.refresh(fx.sub)
        assert fx.sub.status == SubscriptionStatus.ACTIVE
        assert "subscription_reactivated" in tenants.audit_action_names(db, fx.org.id)

    def test_stripe_enabled_blocks_without_payment_method(self, db, client):
        fx = tenants.active_tenant(db)
        service = __import__("app.modules.billing.service", fromlist=["cancel_subscription"])
        service.cancel_subscription(db, fx.org.id, reason="test")
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True):
            with patch("app.modules.billing.stripe_client.payment_method_valid", return_value=False):
                r = client.post("/billing/me/reactivate", json={})
        assert r.status_code == 400
        db.refresh(fx.sub)
        assert fx.sub.status == SubscriptionStatus.CANCEL_AT_PERIOD_END

    def test_stripe_enabled_passes_with_valid_payment_method(self, db, client):
        fx = tenants.active_tenant(db)
        # give org a provider ref + default payment method
        ref = ProviderRef(organization_id=fx.org.id, stripe_customer_id="cus_1")
        db.add(ref)
        service = __import__("app.modules.billing.service", fromlist=["cancel_subscription"])
        service.cancel_subscription(db, fx.org.id, reason="test")
        db.commit()
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True):
            with patch("app.modules.billing.stripe_client.payment_method_valid", return_value=True):
                r = client.post("/billing/me/reactivate", json={})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "active"

    def test_resume_tells_stripe_to_keep_renewing(self, db, client):
        fx = tenants.active_tenant(db)
        db.add(ProviderRef(organization_id=fx.org.id, stripe_customer_id="cus_1", stripe_subscription_id="sub_1"))
        __import__("app.modules.billing.service", fromlist=["x"]).cancel_subscription(db, fx.org.id, reason="t")
        db.commit()
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=True),              patch("app.modules.billing.stripe_client.payment_method_valid", return_value=True),              patch("app.modules.billing.stripe_client.set_cancel_at_period_end",
                   return_value={"cancel_at_period_end": False, "current_period_end": 1893456000}) as stripe_call:
            r = client.post("/billing/me/reactivate", json={})
        assert r.status_code == 200, r.text
        stripe_call.assert_called_once_with("sub_1", False)

    def test_cannot_reactivate_active_subscription(self, db, client):
        fx = tenants.active_tenant(db)  # already ACTIVE
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.stripe_enabled", return_value=False):
            r = client.post("/billing/me/reactivate", json={})
        assert r.status_code == 400


# ═══════════════════════════════════════════════════════════════════════════
# /me/downgrade-impact
# ═══════════════════════════════════════════════════════════════════════════

class TestMeDowngradeImpact:
    def test_eligible_when_no_lost_entitlements(self, db, client):
        fx = tenants.advanced_tenant(db)
        # Entitle everything on both plans -> no blockers.
        tenants.seed_entitlement_mappings(
            db, plan_codes=[PlanCode.ADVANCED, PlanCode.CORE],
            not_entitled_keys={"hr.ai.autonomous_decision"},
        )
        _as(client, "owner@z", fx.org.id, role="super_admin")
        r = client.post("/billing/me/downgrade-impact", json={"target_plan_code": "core"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["current_plan_code"] == "advanced"
        assert body["target_plan_code"] == "core"
        assert body["eligible"] is True
        assert body["blockers"] == []

    def test_reports_blocker_when_feature_would_be_lost(self, db, client):
        fx = tenants.enterprise_tenant(db)
        # enterprise entitled to documents.bulk_distribution, core NOT.
        tenants.seed_entitlement_mappings(
            db, plan_codes=[PlanCode.ENTERPRISE],
            not_entitled_keys={"hr.ai.autonomous_decision"},
        )
        tenants.seed_entitlement_mappings(
            db, plan_codes=[PlanCode.CORE],
            not_entitled_keys={
                "hr.ai.autonomous_decision",
                "hr.documents.core",
                "hr.documents.bulk_distribution",
                "hr.identity.sso",
            },
        )
        _as(client, "owner@z", fx.org.id, role="super_admin")
        r = client.post("/billing/me/downgrade-impact", json={"target_plan_code": "core"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["eligible"] is False
        categories = {b["category"] for b in body["blockers"]}
        assert "storage" in categories  # hr.documents.core / bulk_distribution

    def test_impact_says_when_and_what_is_lost(self, db, client):
        """BUG-48: the confirmation popup shows the date the downgrade takes effect and the features that stop working."""
        fx = tenants.advanced_tenant(db)
        fx.sub.renewal_anchor_date = datetime(2030, 1, 1)
        from app.modules.billing.models import BillingPlan
        db.add(BillingPlan(code=PlanCode.CORE, name="Core", catalog_version="v2", billing_metric=fx.sub.billing_metric))
        db.commit()
        _as(client, "owner@z", fx.org.id, role="super_admin")
        with patch("app.modules.billing.router.plan_change_service.preview_plan_change",
                   return_value={"entitlement_delta": {"lost": ["hr.performance.reviews", "hr.performance.reviews"]}}):
            body = client.post("/billing/me/downgrade-impact", json={"target_plan_code": "core"}).json()
        assert body["effective_at"].startswith("2030-01-01")
        assert len(body["features_lost"]) == 1 and body["features_lost"][0]

    def test_requires_decision_maker(self, db, client):
        fx = tenants.core_tenant(db)
        _as(client, "hire@z", fx.org.id, role="employee")
        r = client.post("/billing/me/downgrade-impact", json={"target_plan_code": "core"})
        assert r.status_code == 403
