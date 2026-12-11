"""Super Admin BUG-07: an evaluation can be extended (an ended one is reopened, which restores sign-in), and an
ended evaluation can still be converted to a paid plan. A converted one can do neither."""
import sys, pathlib
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from test_evaluation_end_blocks_login import _get_evaluation, _login, _register, db  # noqa: F401  (fixture)
from test_billing_plan_visibility import _plan
from fastapi.exceptions import RequestValidationError
from app.core.exceptions import UnauthorizedException, ZoikoException
from app.modules.billing import service as billing_service
from app.modules.billing.models import BillingCycle, BillingSubscription, EvaluationStatus, PlanCode, SubscriptionStatus


def test_extend_an_active_evaluation_and_reopen_an_ended_one(db):
    org_id, data = _register(db)
    ev = _get_evaluation(db, org_id)
    later = datetime.utcnow() + timedelta(days=40)
    ev, before = billing_service.extend_evaluation(db, ev.id, later)
    assert before["status"] == "active" and abs((ev.evaluation_ends_at - later).total_seconds()) < 1
    with pytest.raises(RequestValidationError):  # not later than the current end
        billing_service.extend_evaluation(db, ev.id, datetime.utcnow() + timedelta(days=5))
    with pytest.raises(RequestValidationError):  # in the past
        billing_service.extend_evaluation(db, ev.id, datetime.utcnow() - timedelta(days=1))

    billing_service.end_evaluation(db, ev.id)
    from app.core import org_access
    assert org_access.get_org_access(db, org_id).evaluation_block_reason      # ended: the admin is on Billing & Plan only
    ev, before = billing_service.extend_evaluation(db, ev.id, datetime.utcnow() + timedelta(days=7))
    assert before["status"] == "evaluation_ended" and ev.status == EvaluationStatus.ACTIVE
    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == org_id).first()
    assert sub.status == SubscriptionStatus.EVALUATION
    assert _login(db, data)["access_token"]
    assert not org_access.get_org_access(db, org_id).evaluation_block_reason  # reopened: full access again


def test_an_ended_evaluation_can_be_converted_but_not_extended_after(db):
    org_id, data = _register(db)
    ev = _get_evaluation(db, org_id)
    billing_service.end_evaluation(db, ev.id)
    plan = _plan(db, PlanCode.CORE, "Core", "v1", True)
    billing_service.convert_evaluation(db, evaluation_id=ev.id, plan_id=plan.id, billing_cycle=BillingCycle.MONTHLY,
                                       quantity_basis="10 employees", commercial_effective_at=datetime.utcnow(),
                                       approver="boss@zoiko.com")
    db.refresh(ev)
    assert ev.status == EvaluationStatus.CONVERTED
    assert _login(db, data)["access_token"]
    with pytest.raises(ZoikoException, match="converted"):
        billing_service.extend_evaluation(db, ev.id, datetime.utcnow() + timedelta(days=7))
