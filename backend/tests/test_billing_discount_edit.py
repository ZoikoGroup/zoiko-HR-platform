"""Super Admin BUG-06: discounts can be edited (expired ones stay read-only), and the approver is a real admin,
not free text; the campaign id refuses symbol-only junk."""
import sys, pathlib
from datetime import date, datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from test_billing_plan_visibility import _as, client, db  # noqa: F401  (fixtures)
from app.modules.billing.models import BillingDiscount
from app.modules.employee.models import Employee, UserRole
from app.modules.hr.models import Organization


def _person(db, email, role, org_id=None, active=True):
    e = Employee(email=email, hashed_password="x", employee_code="C-" + email, first_name=email.split("@")[0].title(),
                 last_name="Admin", role=role, organization_id=org_id, department_id=None, job_title="Admin",
                 date_of_joining=date(2026, 1, 1), is_active=active)
    db.add(e); db.commit()
    return e


def _setup(db):
    db.add(Organization(id=48, name="Acme", code="ACME")); db.commit()
    _person(db, "boss@zoiko.com", UserRole.SUPER_ADMIN)
    _person(db, "bill@acme.com", UserRole.BILLING_ADMIN, org_id=48)
    _person(db, "bill@other.com", UserRole.BILLING_ADMIN, org_id=99)
    _person(db, "gone@zoiko.com", UserRole.SUPER_ADMIN, active=False)
    _person(db, "emp@acme.com", UserRole.EMPLOYEE, org_id=48)


START = (datetime.utcnow() + timedelta(days=1)).replace(microsecond=0)
BASE = {"organization_id": 48, "campaign_or_contract_id": "CAMPAIGN-2026", "approver": "boss@zoiko.com",
        "currency": "USD", "effective_start": START.isoformat(), "is_stackable": True,
        "discount_type": "percent", "percent_off": 10}


def test_approvers_are_the_active_super_admins_only(client, db):
    _setup(db); _as(client, "super_admin")
    emails = {a["email"] for a in client.get("/billing/discounts/approvers", params={"org_id": 48}).json()["list"]}
    assert emails == {"boss@zoiko.com"}


def test_random_approver_or_junk_campaign_is_refused(client, db):
    _setup(db); _as(client, "super_admin")
    for approver in ["0*))*@)_*@", "Tester", "emp@acme.com", "bill@other.com", "bill@acme.com", "gone@zoiko.com"]:
        r = client.post("/billing/discounts", json={**BASE, "approver": approver})
        assert r.status_code == 422 and "approver" in r.text, (approver, r.text)
    for cid in ["0*))*@)_*@", "@@@", "-x"]:
        assert client.post("/billing/discounts", json={**BASE, "campaign_or_contract_id": cid}).status_code == 422, cid
    r = client.post("/billing/discounts", json={**BASE, "approver": "Boss@Zoiko.com"})
    assert r.status_code == 200, r.text
    assert r.json()["approver"] == "boss@zoiko.com"


def test_a_discount_can_be_edited_but_an_expired_one_cannot(client, db):
    _setup(db); _as(client, "super_admin")
    d = client.post("/billing/discounts", json=BASE).json()
    end = (START + timedelta(days=30)).isoformat()
    r = client.put(f"/billing/discounts/{d['id']}", json={"effective_end": end, "package_eligibility": "advanced",
                                                          "is_stackable": False, "approver": "boss@zoiko.com",
                                                          "discount_type": "amount", "amount_off": 25.5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["package_eligibility"] == "advanced" and body["is_stackable"] is False and body["approver"] == "boss@zoiko.com"
    assert body["discount_type"] == "amount" and body["amount_off"] == 25.5 and body["value_label"] == "USD 25.50 off each invoice"
    assert body["status"] == "Scheduled"
    assert client.put(f"/billing/discounts/{d['id']}", json={"approver": "Tester"}).status_code == 422
    r = client.put(f"/billing/discounts/{d['id']}", json={"effective_end": (START - timedelta(days=5)).isoformat()})
    assert r.status_code == 422 and "before the start" in r.text

    old = BillingDiscount(organization_id=48, campaign_or_contract_id="2024-Q4", approver="sree",
                          effective_start=datetime(2026, 10, 1), effective_end=datetime(2026, 10, 31), is_stackable=True)
    db.add(old); db.commit()
    r = client.put(f"/billing/discounts/{old.id}", json={"package_eligibility": "core"})
    assert r.status_code == 400 and "expired" in r.text
