"""Recruitment QA BUG-2: a requisition's target start date cannot be in the past (one day of slack for time zones);
a date already saved may stay when the requisition is edited."""
from datetime import date, timedelta

import pytest
from fastapi.exceptions import RequestValidationError

from app.modules.hr.recruitment_service import PAST_START_MESSAGE, _check_target_start_date


def test_past_date_refused_on_its_field():
    with pytest.raises(RequestValidationError) as err:
        _check_target_start_date({"target_start_date": date.today() - timedelta(days=3)})
    (problem,) = err.value.errors()
    assert problem["loc"] == ("body", "target_start_date")
    assert problem["msg"] == PAST_START_MESSAGE


@pytest.mark.parametrize("days", [-1, 0, 30])
def test_today_future_and_a_day_of_slack_accepted(days):
    _check_target_start_date({"target_start_date": date.today() + timedelta(days=days)})


def test_no_date_and_unchanged_saved_date_accepted():
    _check_target_start_date({})
    _check_target_start_date({"target_start_date": None})
    old = date.today() - timedelta(days=60)
    _check_target_start_date({"target_start_date": old}, current=old)
    with pytest.raises(RequestValidationError):
        _check_target_start_date({"target_start_date": old}, current=old + timedelta(days=1))
