"""BUG-10: emails read as a message from a person — signed by the sender (or the org's HR contact), replies reach that
person — and BUG-9: times show a readable zone ("Kolkata time, UTC+05:30") instead of "Asia/Kolkata"."""
from datetime import date

import pytest

from app.config import settings
from app.modules.hr.recruitment_notify import zone_label
from app.services import email_service
from test_email_templates import _send_and_capture

BASE = {"subject": "s", "candidate_name": "KIRAN kumar", "position": "UI developer", "organization_name": "Zoiko",
        "interview_type_label": "Video call", "date_display": "Mon, Dec 07, 2026", "message": None}


@pytest.fixture(autouse=True)
def email_env(monkeypatch):
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.zoikohr.com")
    monkeypatch.setattr(settings, "HR_EMAIL_ASSET_BASE_URL", "https://app.zoikohr.com/email")
    monkeypatch.setattr(settings, "HR_EMAIL_INLINE_LOGO", False)


def _branding(hr_name="", hr_email=""):
    def get(organization_id=None, db=None):
        b = dict(email_service._BRANDING_DEFAULTS)
        if organization_id:
            b.update(company_name="Zoiko", tenant_name="Zoiko", org_hr_name=hr_name, org_hr_email=hr_email)
        return b
    return get


def test_greets_by_first_name_and_has_no_fact_table(monkeypatch):
    monkeypatch.setattr(email_service, "_get_org_branding", _branding())
    out = email_service.render_email("interview_cleared.html", BASE, organization_id=7)
    assert "Hi KIRAN," in out.text and "Hello" not in out.text
    assert 'class="stack detail-label' not in out.html, "no label/value table repeating the message"
    assert "What happens next" in out.text and "reply to this email" in out.text


def test_signed_by_the_sender_then_the_hr_contact_then_the_team(monkeypatch):
    monkeypatch.setattr(email_service, "_get_org_branding", _branding(hr_name="Neha Iyer", hr_email="hr@zoiko.test"))
    by_sender = email_service.render_email("interview_cleared.html", {
        **BASE, **email_service.sender_context({"name": "Priya Shah", "title": "Talent Acquisition Lead", "email": "priya@zoiko.test"})},
        organization_id=7).html
    assert "Priya Shah</strong>" in by_sender and "Talent Acquisition Lead, Zoiko" in by_sender
    by_hr = email_service.render_email("interview_cleared.html", BASE, organization_id=7).html
    assert "Neha Iyer</strong>" in by_hr and "People team, Zoiko" in by_hr
    monkeypatch.setattr(email_service, "_get_org_branding", _branding())
    assert "The Zoiko Team</strong>" in email_service.render_email("interview_cleared.html", BASE, organization_id=7).html


def test_sender_context_from_an_employee_like_object():
    class Emp:
        first_name, last_name, job_title, email = "Priya", "Shah", "Recruiter", "priya@zoiko.test"
    assert email_service.sender_context(Emp()) == {"sender_name": "Priya Shah", "sender_title": "Recruiter", "sender_email": "priya@zoiko.test"}
    assert email_service.sender_context(None) == {} and email_service.sender_context({"email": "x@y.z"}) == {}


def test_replies_go_to_the_sender_else_the_org_hr_contact(monkeypatch):
    monkeypatch.setattr(email_service, "_get_org_branding", _branding(hr_name="Neha", hr_email="hr@zoiko.test"))
    msg = _send_and_capture(monkeypatch, email="kiran@mail.test", template_name="interview_cleared.html",
                            context={**BASE, **email_service.sender_context({"name": "Priya Shah", "email": "priya@zoiko.test"})},
                            organization_id=7)
    assert msg["Reply-To"] == "priya@zoiko.test"
    msg = _send_and_capture(monkeypatch, email="kiran@mail.test", template_name="interview_cleared.html", context=BASE, organization_id=7)
    assert msg["Reply-To"] == "hr@zoiko.test"


def test_interview_times_name_the_zone_as_people_read_it():
    assert zone_label("Asia/Kolkata", date(2026, 12, 7)) == "Kolkata time, UTC+05:30"
    assert zone_label("America/New_York", date(2026, 7, 1)) == "New York time, UTC-04:00"
    assert zone_label("UTC") == "UTC, UTC+00:00"
    assert zone_label("Not/AZone") == "Not/AZone" and zone_label(None) == ""
