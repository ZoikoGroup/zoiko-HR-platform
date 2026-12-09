"""Recruitment QA BUG-15: an offer's start date and response deadline are not in the past, and the deadline is on or
before the start date; dates already saved may stay when the offer is edited."""
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest
from fastapi.exceptions import RequestValidationError

from app.modules.hr.recruitment_service import _check_offer_dates

T = date.today()


def errors(values, offer=None):
    try:
        _check_offer_dates(values, offer)
        return {}
    except RequestValidationError as e:
        return {err["loc"][-1]: err["msg"] for err in e.errors()}


def test_past_dates_are_refused_on_their_fields():
    got = errors({"joining_date": T - timedelta(days=5), "response_deadline": (T - timedelta(days=7)).isoformat()})
    assert got == {"joining_date": "The proposed start date cannot be in the past.",
                   "response_deadline": "The response deadline cannot be in the past."}


def test_deadline_after_the_start_is_refused():
    got = errors({"joining_date": T + timedelta(days=3), "response_deadline": T + timedelta(days=10)})
    assert got == {"response_deadline": "The response deadline must be on or before the proposed start date."}
    # against the start date already saved on the offer too
    assert "response_deadline" in errors({"response_deadline": T + timedelta(days=10)}, NS(joining_date=T + timedelta(days=3), response_deadline=None))


@pytest.mark.parametrize("values", [{}, {"joining_date": None}, {"joining_date": T, "response_deadline": T},
                                    {"joining_date": T + timedelta(days=30), "response_deadline": T + timedelta(days=7)},
                                    {"response_deadline": T - timedelta(days=1)}])
def test_valid_dates_pass(values):
    assert errors(values) == {}


def test_an_unchanged_saved_date_may_stay():
    old = T - timedelta(days=40)
    assert errors({"joining_date": old}, NS(joining_date=old, response_deadline=None)) == {}
