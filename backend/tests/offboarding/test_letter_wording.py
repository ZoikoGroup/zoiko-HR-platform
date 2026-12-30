"""A leaving letter issued before the last working day says what will happen, not that it already has."""
from types import SimpleNamespace

import pytest

from app.modules.hr.offboarding import documents as D


def _doc(kind, issued):
    return SimpleNamespace(kind=kind, title=D.TITLES[kind], content={
        "org": {"name": "Acme"}, "employee_name": "Kavya Menon", "employee_code": "E1", "designation": "Analyst",
        "date_of_joining": "2026-03-02", "last_working_day": "2027-02-28", "issued_on": issued, "case_number": "EXT-1",
        "settlement": {"currency": "INR", "earnings": [{"label": "Salary", "amount": 100000}],
                       "deductions": [{"label": "Tax", "amount": 10000}], "net_amount": 90000}})


@pytest.mark.parametrize("kind, before, after", [
    ("relieving_letter", "will be relieved", "has been relieved"), ("experience_letter", "last working day is", "worked with Acme as Analyst from")])
def test_wording_follows_the_last_working_day(kind, before, after):
    early, late = " ".join(D._body(_doc(kind, "2026-12-30"))), " ".join(D._body(_doc(kind, "2027-02-28")))
    assert before in early and after not in early
    assert after in late and before not in late


def test_settlement_amounts_are_grouped_the_indian_way():
    import fitz
    text = fitz.open(stream=D.render_pdf(_doc("settlement_statement", "2027-03-01")), filetype="pdf")[0].get_text()
    assert "1,00,000.00" in text and "-10,000.00" in text and "90,000.00" in text
