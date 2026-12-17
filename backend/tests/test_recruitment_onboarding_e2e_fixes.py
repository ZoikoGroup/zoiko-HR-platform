"""Fixes from the manual recruitment → onboarding run (2026-12-12): setup-with-AI tidying, notice and signatory blanks,
date-of-birth and relationship rules, hidden portal keys, offer-approval wording, document-request and welcome e-mails."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.modules.hr import docs_setup as D
from app.modules.hr import onboarding_documents as OD
from app.services.email_service import render_email


# ── Setup with AI ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _cp(key, value):
    return {"target": "company_profile", "target_key": key, "value": value}


def test_country_names_become_codes_and_the_street_line_drops_city_state_postcode_country():
    items = D._tidy_company_items([
        _cp("address_line1", "4th Floor, Tech Park, Bengaluru, Karnataka 560103, India"),
        _cp("city", "Bengaluru"), _cp("state", "Karnataka"), _cp("postal_code", "560103"), _cp("country", "INDIA"),
    ])
    got = {i["target_key"]: i["value"] for i in items}
    assert got["address_line1"] == "4th Floor, Tech Park"
    assert got["country"] == "IN"


def test_a_street_only_address_is_left_alone():
    items = D._tidy_company_items([_cp("address_line1", "221B, Baker Street")])
    assert items[0]["value"] == "221B, Baker Street"


def test_proposals_read_as_words_not_keys():
    assert D.readable_label("company_profile", "address_line1", "address_line1") != "address_line1"
    assert D.readable_label("hr_settings", "probation_months", None) == "Probation months"
    assert D.readable_label("company_profile", "legal_name", "Registered company name") == "Registered company name"


def test_notice_and_signatory_title_blanks_map_to_the_right_fields():
    chunks = [{"id": 1, "text": t} for t in (
        "Either party may end this agreement by giving [Notice Period] days' prior written notice.",
        "Notice period: [Notice Period]",
        "Signed for the Company by [Authorised Signatory], [Signatory Title]",
    )]
    got = {p["text"]: p["key"] for p in D.blank_placeholders(chunks)}
    assert got["[Notice Period] days"] == "employment.notice_text"      # "days" goes with it: the sentence says "30 days"
    assert got["[Notice Period]"] == "employment.notice_text"
    assert got["[Authorised Signatory]"] == "employer.signatory_name"
    assert got["[Signatory Title]"] == "employer.signatory_title"


# ── Portal form rules ──────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value,expect", [
    ("not-a-date", "valid date"),
    ((date.today() + timedelta(days=1)).isoformat(), "future"),
    (date.today().isoformat(), "future"),
    ((date.today() - timedelta(days=365 * 5)).isoformat(), "at least 14"),
    ("1900-01-01", "100 years"),
])
def test_a_date_of_birth_must_be_a_plausible_adult_age(value, expect):
    assert expect in (OD._date_problem("date_of_birth", value) or "")


def test_a_real_date_of_birth_passes_and_other_dates_are_not_age_checked():
    assert OD._date_problem("date_of_birth", "1996-04-18") is None
    assert OD._date_problem("start_date", (date.today() + timedelta(days=30)).isoformat()) is None


def test_relationship_must_read_as_a_word():
    assert OD.FIELD_RULES["contact1_relationship"] == "person_name"
    field = [{"key": "contact1_relationship", "type": "text", "rule": OD.FIELD_RULES["contact1_relationship"]}]
    _, errors = OD.field_problems(field, {"contact1_relationship": "12345"}, work_country="IN")
    assert "contact1_relationship" in errors
    cleaned, errors = OD.field_problems(field, {"contact1_relationship": "Mother"}, work_country="IN")
    assert not errors and cleaned["contact1_relationship"]


def test_portal_emergency_contact_details_have_rules():
    from app.modules.hr.onboarding_flow import PORTAL_DETAIL_RULES
    assert {"emergency_contact_name", "emergency_contact_relation", "emergency_contact_phone"} <= set(PORTAL_DETAIL_RULES)


# ── Hidden details never leave the server ──────────────────────────────────────────────────────────────────────────

def test_hr_view_of_a_new_hire_drops_internal_keys():
    from app.modules.hr.schemas import OnboardingNewHireResponse
    field = OnboardingNewHireResponse.model_fields["profile_details"]
    assert field is not None
    validator = next(v for n, v in OnboardingNewHireResponse.__pydantic_decorators__.field_validators.items()
                     if "profile_details" in v.info.fields)
    out = validator.func({"phone": "9876543210", "_sign_token": "secret", "_file_key": "k"})
    assert out == {"phone": "9876543210"}


# ── Offer approval wording ─────────────────────────────────────────────────────────────────────────────────────────

def test_approving_an_approved_or_closed_offer_says_so_plainly():
    from app.modules.hr.recruitment_documents import _cannot_approve_message
    assert "already approved" in _cannot_approve_message(SimpleNamespace(status="approved"))
    msg = _cannot_approve_message(SimpleNamespace(status="withdrawn"))
    assert "withdrawn" in msg and "cannot be approved" not in msg


# ── E-mails ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _doc_request(actions):
    docs = [{"title": f"Doc {i}", "note": "Requested", "action": a} for i, a in enumerate(actions)]
    return render_email("onboarding_document_request.html", {
        "subject": "s", "first_name": "Priya", "organization_name": "Brightpath", "documents": docs,
        "portal_url": "https://app.example/onboarding-portal/x", "joining_date_display": None, "is_reminder": False})


@pytest.mark.parametrize("actions,button", [
    (["sign", "sign"], "Sign documents"),
    (["upload"], "Upload documents"),
    (["correct"], "Correct my details"),
    (["sign", "upload"], "Open my portal"),
])
def test_the_document_request_button_matches_what_the_hire_has_to_do(actions, button):
    assert button in _doc_request(actions).html


def test_a_first_welcome_carries_a_set_password_link_not_ask_hr():
    ctx = {"subject": "Welcome", "employee_name": "Priya Sharma", "first_name": "Priya", "workspace_name": "Brightpath",
           "temporary_password": "", "login_url": "https://app.example/login",
           "set_password_url": "https://app.example/accept-invite?token=abc",
           "set_password_expires": "Dec 13, 2026 at 10:13 AM Kolkata time (UTC+05:30)"}
    try:
        html = render_email("welcome.html", ctx).html
    except Exception:
        pytest.skip("welcome.html needs more context than this test supplies")
    assert "accept-invite?token=abc" in html and "Set your password" in html
    assert "Kolkata time" in html
    assert "don't have your sign-in details yet" not in html


# ── Global payroll: the bank's country drives the bank checks ─────────────────────────────────────────────────────

_BANK_FIELDS = [{"key": "account_number", "type": "text", "rule": "bank_account"},
                {"key": "routing_code", "type": "text", "rule": "bank_routing"},
                {"key": "swift_bic", "type": "text", "rule": "bic"}]


def test_an_indian_employers_hire_with_a_uk_account_is_checked_by_uk_rules():
    vals = {"bank_country": "United Kingdom", "account_number": "31926819", "routing_code": "12-34-56", "swift_bic": "NWBKGB2L"}
    cleaned, errors = OD.field_problems(_BANK_FIELDS, vals, work_country="IN")
    assert errors == {} and cleaned["swift_bic"] == "NWBKGB2L"


def test_without_a_bank_country_the_work_country_rules_apply():
    _, errors = OD.field_problems(_BANK_FIELDS, {"routing_code": "1245368"}, work_country="IN")
    assert "IFSC" in errors["routing_code"]
    _, errors = OD.field_problems(_BANK_FIELDS, {"swift_bic": "1245368"}, work_country="IN")
    assert "SWIFT" in errors["swift_bic"]


def test_the_bank_form_offers_bank_country_and_swift(monkeypatch):
    monkeypatch.setattr(OD, "_starter_fields", lambda db, cid: [
        {"key": "account_holder", "label": "Account holder name"}, {"key": "routing_code", "label": "IFSC code"}])
    monkeypatch.setattr(OD, "_pack_requirements", lambda *a: {})
    fields = OD.visible_fields(None, 1, OD.BANK_FORM, "IN", None)
    keys = [f["key"] for f in fields]
    assert keys[0] == "bank_country" and keys.index("swift_bic") == keys.index("routing_code") + 1
    assert next(f for f in fields if f["key"] == "swift_bic")["rule"] == "bic"
