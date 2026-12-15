"""HR Admin BUG-1/6 (the organization's details on an offer) and BUG-4 (names in e-mails)."""
import pytest

from app.core import business_ids
from app.core.person_names import display_name
from app.services.email_service import with_display_names


@pytest.mark.parametrize("raw,shown", [
    ("Farhan hasir", "Farhan Hasir"), ("farhan hasir", "Farhan Hasir"), ("anne-marie o'neil", "Anne-Marie O'Neil"),
    ("YASWANTH BABU P", "YASWANTH BABU P"), ("Ronald McDonald", "Ronald McDonald"), ("Maria de la Cruz", "Maria de la Cruz"),
    ("there", "there"), ("HR team", "HR team"), ("casey@example.com", "casey@example.com"), ("", ""), (None, None)])
def test_names_are_written_with_capitals(raw, shown):
    assert display_name(raw) == shown


def test_every_place_a_name_appears_in_an_email_is_corrected():
    ctx = with_display_names({"requester_name": "Farhan hasir", "full_name": "asha rao", "org_name": "acme labs",
                              "subject": "Farhan hasir asked for your approval", "message": "farhan is here; Farhan hasir wrote."})
    assert ctx["requester_name"] == "Farhan Hasir" and ctx["full_name"] == "Asha Rao"
    assert ctx["subject"].startswith("Farhan Hasir asked") and "Farhan Hasir wrote" in ctx["message"]
    assert ctx["org_name"] == "acme labs", "an organization's name is its own"


def test_the_us_and_eu_have_a_choice_of_identifier():
    assert len(business_ids.format_for("US")["ids"]) > 1 and len(business_ids.format_for("DE")["ids"]) > 1
    assert business_ids.format_for("US")["postal_label"] == "ZIP code"
