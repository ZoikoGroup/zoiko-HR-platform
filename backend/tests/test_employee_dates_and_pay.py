"""HR Admin BUG-8/9: the server refuses impossible joining/confirmation dates and negative pay, like the forms do."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.modules.employee.service import _employment_problems


def _data(**kw):
    base = dict(date_of_joining=None, confirmation_date=None, basic_salary=None, ctc=None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_year_1000_and_3000_are_refused():
    p = _employment_problems(_data(date_of_joining=date(1000, 2, 12), confirmation_date=date(3000, 1, 1)))
    assert "before 1950" in p["date_of_joining"]
    assert "cannot be after" in p["confirmation_date"]


def test_confirmation_before_joining_is_refused():
    p = _employment_problems(_data(date_of_joining=date(2026, 2, 12), confirmation_date=date(2026, 2, 10)))
    assert p == {"confirmation_date": "Confirmation date cannot be before the joining date."}
    # an edit that sends only the confirmation date is compared with the stored joining date
    assert _employment_problems(_data(confirmation_date=date(2026, 1, 1)), stored_joining=date(2026, 2, 12))


def test_negative_pay_is_refused_and_real_values_pass():
    p = _employment_problems(_data(basic_salary=Decimal("-123432"), ctc=Decimal("-8765")))
    assert set(p) == {"basic_salary", "ctc"}
    assert _employment_problems(_data(date_of_joining=date(2026, 12, 1), confirmation_date=date(2027, 6, 1),
                                      basic_salary=Decimal("20000"), ctc=Decimal("300000"))) == {}


def test_an_edit_does_not_recheck_an_unchanged_old_value():
    stored = {"date_of_joining": date(1949, 1, 1), "confirmation_date": None, "basic_salary": None, "ctc": None}
    assert _employment_problems(_data(date_of_joining=date(1949, 1, 1)), stored=stored) == {}
