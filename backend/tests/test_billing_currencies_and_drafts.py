"""Super Admin BUG-01/02: billing currencies come from a managed list (any ISO currency can be added), and only one catalog
draft is open at a time."""
import sys, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from test_billing_plan_visibility import _as, _plan, catalog, client, db  # noqa: F401  (fixtures)
from app.modules.billing.models import PlanCode


def test_the_list_offers_many_currencies_and_every_iso_currency_can_be_added(client, catalog):
    _as(client, "super_admin")
    body = client.get("/billing/currencies").json()
    enabled = {c["code"] for c in body["enabled"]}
    assert {"USD", "EUR", "GBP", "AED", "INR", "AUD", "CAD", "SGD", "JPY", "SAR", "ZAR"} <= enabled
    assert len(body["all"]) > len(body["enabled"])
    r = client.put("/billing/currencies", json={"codes": ["USD", "INR", "LKR"]})
    assert r.status_code == 200, r.text
    assert [c["code"] for c in r.json()["enabled"]] == ["USD", "INR", "LKR"]
    assert client.put("/billing/currencies", json={"codes": ["USD", "XYZ"]}).status_code == 400
    r = client.put("/billing/currencies", json={"codes": ["INR"]})
    assert r.status_code == 400 and "still used by a plan" in r.text, "USD plans exist"


def test_a_plan_must_use_a_billing_currency(client, catalog):
    _as(client, "super_admin")
    base = {"code": "core", "catalog_version": "v9", "monthly_price": 5, "annual_price": 50}
    r = client.post("/billing/plans", json={**base, "currency": "XYZ"})
    assert r.status_code == 400 and "not one of the billing currencies" in r.text
    r = client.post("/billing/plans", json={**base, "currency": "sgd"})
    assert r.status_code < 300, r.text
    assert r.json()["currency"] == "SGD"


def test_only_one_draft_version_is_open_at_a_time(client, catalog):
    _as(client, "super_admin")
    r = client.post("/billing/catalog/versions", json={})
    assert r.status_code == 400 and "Draft version v2 is already open" in r.text
