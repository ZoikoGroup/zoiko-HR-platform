"""
tests/test_evaluation_end_blocks_login.py
------------------------------------------
ZHR-14 regression: ending an evaluation from the super-admin
"Evaluations & Trials" page (POST /billing/evaluations/{id}/end) must revoke
platform access immediately. Previously only *overdue ACTIVE* evaluations were
caught by the login/per-request gates, so a manually ended evaluation left the
org fully usable — the user could still log in.

Fixed behavior pinned here:
  1. An ACTIVE evaluation still allows login (no false positive).
  2. Overdue ACTIVE evaluation blocks login. The evaluation/subscription are
     NOT flipped on the auth hot path any more (Part B: the gate is a pure read)
     — expire_overdue_evaluations() (the 10-minute scheduler interval job, and
     the 02:10 daily cron) does the bookkeeping, and the test drives it directly.
  3. A super-admin ended evaluation blocks login, and the subscription moves
      to EVALUATION_EXPIRED so entitlements stop resolving.
  4. A converted (paid) org keeps login even though its evaluation is no longer
     ACTIVE.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.core.exceptions import UnauthorizedException
from app.modules.employee import service as employee_service
from app.modules.employee.schema import LoginRequest, RegisterRequest
from app.modules.billing import service as billing_service
from app.modules.billing.models import (
    EvaluationStatus,
    OrganizationEvaluation,
    SubscriptionStatus,
    BillingSubscription,
)


@pytest.fixture
def db():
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


def _register(db, email: str = "admin@z-test.example", org_name: str = "Z Test Co"):
    data = RegisterRequest(
        name="Zulu Admin",
        email=email,
        password="SecurePass123!",
        organization=org_name,
        plan_code="core",
        billing_cycle="monthly",
    )
    result = employee_service.register_enterprise(db, data)
    return result["organization_id"], data


def _login(db, data) -> dict:
    return employee_service.login_employee(db, LoginRequest(
        email=data.email,
        password=data.password,
    ))


def _staff(db, org_id, email, role):
    """Another person in the organization, signing in with the same password as the admin."""
    from datetime import date
    from app.core.security import hash_password
    from app.modules.employee.models import Employee
    from app.modules.employee.schema import LoginRequest as _LR

    db.add(Employee(email=email, hashed_password=hash_password("SecurePass123!"), employee_code="S-" + email,
                    first_name="Sam", last_name="Staff", role=role, organization_id=org_id, job_title="Staff",
                    date_of_joining=date(2026, 1, 1), is_active=True))
    db.commit()
    return _LR(email=email, password="SecurePass123!")


def _get_evaluation(db, org_id) -> OrganizationEvaluation:
    return (
        db.query(OrganizationEvaluation)
        .filter(OrganizationEvaluation.organization_id == org_id)
        .order_by(OrganizationEvaluation.created_at.desc())
        .first()
    )


def test_active_evaluation_still_allows_login(db):
    org_id, data = _register(db)
    assert _login(db, data)["access_token"]
    db.refresh(_get_evaluation(db, org_id))
    assert _get_evaluation(db, org_id).status == EvaluationStatus.ACTIVE


def test_overdue_active_evaluation_blocks_login_and_ends(db):
    org_id, data = _register(db)
    evaluation = _get_evaluation(db, org_id)
    evaluation.evaluation_ends_at = datetime.utcnow() - timedelta(days=1)
    db.commit()

    # The admin still signs in, to Billing & Plan only, so they can choose a plan; everyone else is refused.
    assert _login(db, data)["access_token"]
    from app.modules.employee.models import UserRole
    for i, role in enumerate([UserRole.EMPLOYEE, UserRole.HR_ADMIN, UserRole.BILLING_ADMIN]):
        with pytest.raises(UnauthorizedException):
            employee_service.login_employee(db, _staff(db, org_id, f"staff{i}@z-test.example", role))

    # The gate denied access; the state flip is the scheduler/service's job
    # (Part B made the auth path read-only), so drive it here like the
    # 10-minute interval job does.
    billing_service.expire_overdue_evaluations(db)

    db.refresh(evaluation)
    assert evaluation.status == EvaluationStatus.EVALUATION_ENDED
    sub = db.query(BillingSubscription).filter(
        BillingSubscription.organization_id == org_id
    ).first()
    assert sub.status == SubscriptionStatus.EVALUATION_EXPIRED


def test_superadmin_ended_evaluation_blocks_login_and_expires_subscription(db):
    org_id, data = _register(db)
    evaluation = _get_evaluation(db, org_id)
    assert evaluation.status == EvaluationStatus.ACTIVE
    assert _login(db, data)["access_token"]

    billing_service.end_evaluation(db, evaluation.id)

    assert _login(db, data)["access_token"]          # the admin, to choose a plan
    from app.modules.employee.models import UserRole
    with pytest.raises(UnauthorizedException):
        employee_service.login_employee(db, _staff(db, org_id, "emp@z-test.example", UserRole.EMPLOYEE))

    sub = db.query(BillingSubscription).filter(
        BillingSubscription.organization_id == org_id
    ).first()
    assert sub.status == SubscriptionStatus.EVALUATION_EXPIRED


def test_converted_org_still_allows_login_after_evaluation_ended(db):
    org_id, data = _register(db)
    evaluation = _get_evaluation(db, org_id)

    sub = db.query(BillingSubscription).filter(
        BillingSubscription.organization_id == org_id
    ).first()
    sub.status = SubscriptionStatus.ACTIVE
    db.commit()
    evaluation.status = EvaluationStatus.CONVERTED
    db.commit()

    assert _login(db, data)["access_token"]


def test_access_gate_helper_reflects_end_and_conversion(db):
    org_id, data = _register(db)
    assert billing_service.evaluation_access_block_reason(db, org_id) is None

    billing_service.end_evaluation(db, _get_evaluation(db, org_id).id)
    assert billing_service.evaluation_access_block_reason(db, org_id) is not None