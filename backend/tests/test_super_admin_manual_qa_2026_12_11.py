"""Manual Super Admin QA (2026-12-11): what the API now refuses with a clear reason instead of accepting or failing."""

from datetime import date
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.modules.billing.schemas import PlanCreateRequest, PlanUpdateRequest
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole


@pytest.fixture
def client():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    root = Employee(email="root@example.com", hashed_password="x", employee_code="ROOT1", role=UserRole.SUPER_ADMIN,
                    first_name="Root", last_name="Admin", job_title="t", employment_type=EmploymentType.FULL_TIME,
                    status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=None)
    s.add(root)
    s.commit()
    from app.main import app
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: root
    c = TestClient(app, raise_server_exceptions=False)
    c.db = s
    yield c
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)
    s.close()
    engine.dispose()


def test_an_incident_needs_a_real_title_and_an_existing_organization(client):
    assert client.post("/super-admin/command-center/incidents", json={"title": "", "severity": "high"}).status_code == 422
    assert client.post("/super-admin/command-center/incidents", json={"title": "$$$$", "severity": "high"}).status_code == 422
    missing = client.post("/super-admin/command-center/incidents",
                          json={"title": "Payroll export latency", "severity": "high", "organization_id": 999999})
    assert missing.status_code == 404                               # was a 500 from the foreign key
    ok = client.post("/super-admin/command-center/incidents", json={"title": "Payroll export latency", "severity": "high"})
    assert ok.status_code == 200 and ok.json()["title"] == "Payroll export latency"


def test_a_discount_for_an_organization_that_does_not_exist_is_a_404(client):
    r = client.post("/billing/discounts", json={"organization_id": 999999, "campaign_or_contract_id": "SPRING-2027",
                                                "approver": "root@example.com", "effective_start": "2027-01-01T00:00:00",
                                                "discount_type": "percent", "percent_off": 10})
    assert r.status_code == 404, r.text                             # was a 500 from the foreign key


def test_the_command_center_period_is_bounded(client):
    assert client.get("/super-admin/command-center/overview", params={"days": 0}).status_code == 422
    assert client.get("/super-admin/command-center/overview", params={"days": 100000}).status_code == 422


@pytest.mark.parametrize("price", [-1, 0, 12.555, 2_000_000, "abc"])
def test_a_plan_price_must_be_positive_with_two_decimals_at_most(price):
    with pytest.raises(Exception):
        PlanUpdateRequest(monthly_price=price)
    with pytest.raises(Exception):
        PlanCreateRequest(code="core", catalog_version="ZHR-COM-BILL-001-v2", monthly_price=price, annual_price=120)


def test_a_valid_or_blank_plan_price_is_kept():
    assert PlanUpdateRequest(monthly_price=12.5).monthly_price == 12.5
    assert PlanUpdateRequest(monthly_price=None).monthly_price is None


def test_a_used_confirmation_reads_as_a_sentence():
    from app.modules.super_admin.router import _CONFIRMATION_MESSAGES
    assert _CONFIRMATION_MESSAGES["confirmation_token_already_used"].startswith("This confirmation has already been used")


def test_every_billing_currency_has_a_name():
    from app.core import regions
    assert all(code in regions.CURRENCY_NAMES for code in regions.all_currencies())
