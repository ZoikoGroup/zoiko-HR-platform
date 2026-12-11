"""QA batch 2026-12-11: learners are employees only (HR Admin BUG-4), security e-mail times are local (Employee BUG-5),
CORS answers every reply including middleware refusals (Employee BUG-7)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException


def test_hr_admin_bug4_admin_logins_cannot_be_given_courses():
    from app.modules.hr.learning_service import check_learner
    from app.modules.employee.models import UserRole
    check_learner(SimpleNamespace(role=UserRole.EMPLOYEE, full_name="Ann"))
    check_learner(SimpleNamespace(role=UserRole.MANAGER, full_name="Ben"))
    for role in (UserRole.HR_ADMIN, UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN):
        with pytest.raises(BadRequestException) as e:
            check_learner(SimpleNamespace(role=role, full_name="Asha"))
        assert "employees only" in e.value.message


class _Db:
    def __init__(self, org):
        self.org = org
    def query(self, *a):
        return self
    def filter(self, *a):
        return self
    def first(self):
        return self.org


def test_employee_bug5_password_email_shows_the_readers_local_time(monkeypatch):
    import app.modules.hr.org_config_service as oc
    from app.modules.employee import service
    monkeypatch.setattr(oc, "get_config_value", lambda db, org, key: None)
    when = datetime(2026, 12, 10, 9, 50)
    india = _Db(SimpleNamespace(timezone="UTC", country="India"))
    assert service._local_event_time(india, SimpleNamespace(timezone=None, organization_id=1), when) == (
        "Dec 10, 2026 at 03:20 PM", "Kolkata time (UTC+05:30)")
    # the person's own zone wins
    assert service._local_event_time(india, SimpleNamespace(timezone="Europe/London", organization_id=1), when)[1] == \
        "London time (UTC+00:00)"
    # nothing known → UTC, said plainly
    unknown = _Db(SimpleNamespace(timezone="UTC", country=None))
    assert service._local_event_time(unknown, SimpleNamespace(timezone=None, organization_id=1), when) == (
        "Dec 10, 2026 at 09:50 AM", "UTC")


def test_employee_bug7_cors_is_the_outermost_middleware():
    """A refusal made by an outer middleware (plan entitlement, privacy boundary, rate limit) must still carry CORS
    headers, or the browser reports only 'Failed to fetch'."""
    from fastapi.middleware.cors import CORSMiddleware
    from app.main import app
    assert app.user_middleware[0].cls is CORSMiddleware
