"""Super Admin BUG-16/25: Run Reconciliation says what was compared and what matched; a clean run has no "Status
Mismatch" reason and no case."""
import sys, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from test_billing_plan_visibility import _as, client, db  # noqa: F401  (fixtures)
from app.modules.billing import router as billing_router_mod
from app.modules.hr.models import Organization

ROWS = [{"field": "status", "label": "Subscription status", "local": "active", "stripe": "active", "match": True},
        {"field": "quantity", "label": "Billed seats", "local": 12, "stripe": 12, "match": True}]


def test_a_clean_run_reads_as_a_match(client, db, monkeypatch):
    db.add(Organization(id=208, name="ZoikoPvtLimited", code="ZPL")); db.commit()
    monkeypatch.setattr(billing_router_mod, "stripe_enabled", lambda: True)
    monkeypatch.setattr(billing_router_mod, "reconcile_org",
                        lambda db, organization_id, actor: {"matched": True, "case_id": None, "diffs": [], "comparison": ROWS})
    _as(client, "super_admin")
    r = client.post("/billing/internal/reconcile", json={"organization_id": 208})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["matched"] is True and body["reason"] is None and body["id"] is None
    assert "ZoikoPvtLimited" in body["summary"] and "subscription status, billed seats match Stripe" in body["summary"]
    assert body["comparison"] == ROWS and body["checked_at"]


def test_a_failed_fetch_is_not_called_a_match(client, db, monkeypatch):
    monkeypatch.setattr(billing_router_mod, "stripe_enabled", lambda: True)
    monkeypatch.setattr(billing_router_mod, "reconcile_org",
                        lambda db, organization_id, actor: {"matched": False, "case_id": None, "diffs": ["stripe_fetch_error: timeout"]})
    _as(client, "super_admin")
    body = client.post("/billing/internal/reconcile", json={"organization_id": 5}).json()
    assert body["matched"] is False and body["status"] == "not_checked"
    assert "could not be completed" in body["summary"] and "timeout" in body["differences"][0]
