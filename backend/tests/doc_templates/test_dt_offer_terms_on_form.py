"""HR Admin BUG-17: the working terms an organisation's offer letter prints (hours per week, probation, notice period) are
asked for on the offer form, so the letter can be sent without a "missing details" stop after the offer is made."""
import io
from decimal import Decimal

from app.modules.hr import offer_letter_template as T
from app.modules.hr.recruitment_service import profile_weekly_hours
from tests.doc_templates.test_dt_offer_letter_template import _upload, _word_converter  # noqa: F401  (autouse fixture)

BASE = "/hr/recruitment/offer-letter-template"


def _terms_docx() -> bytes:
    from docx import Document
    d = Document()
    for line in ("OFFER OF EMPLOYMENT", "Dear [Candidate Full Name],",
                 "You will work [Hours per week] hours a week. Probation: [Probation] months.",
                 "Notice period: [Notice period] days after confirmation."):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_labels_for_the_terms_are_recognised():
    assert T.field_for_label("Notice period") == "offer.notice_period_days"
    assert T.field_for_label("Probation") == "offer.probation_months"
    assert T.field_for_label("Hours per week") == "offer.hours_per_week"


def test_weekly_hours_come_from_the_offer_types_days_and_times():
    assert profile_weekly_hours({"working_days": ["MON", "TUE", "WED", "THU", "FRI"], "start_time": "09:30", "end_time": "18:30"}) == Decimal(45)
    assert profile_weekly_hours({"working_days": ["MON"], "start_time": "", "end_time": ""}) is None
    assert profile_weekly_hours({"working_days": [], "start_time": "09:00", "end_time": "17:00"}) is None


def test_the_form_learns_which_terms_the_letter_prints_and_the_letter_is_filled_from_them(world):
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    assert world.get("a_hr", f"{BASE}/offer-fields").json() == {"letter_in_use": False, "printed": []}
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True}).status_code == 200
    up = _upload(world, data=_terms_docx(), name="Offer.docx")
    assert up.status_code in (200, 201), up.text
    act = world.post("a_admin", f"{BASE}/activate")
    assert act.status_code == 200, act.text
    got = world.get("a_hr", f"{BASE}/offer-fields").json()
    assert got["letter_in_use"] is True
    assert {"offer.hours_per_week", "offer.probation_months", "offer.notice_period_days"} <= set(got["printed"])

    cand, o = _ready_offer(world)
    gaps = {g["key"] for g in world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]}
    assert {"offer.hours_per_week", "offer.probation_months", "offer.notice_period_days"} <= gaps

    r = world.put("a_hr", f"/hr/recruitment/offers/{o['id']}", json={"hours_per_week": "40", "probation_months": 6, "notice_period_days": 30})
    assert r.status_code == 200, r.text
    assert r.json()["notice_period_days"] == 30
    gaps = {g["key"] for g in world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]}
    assert not gaps & {"offer.hours_per_week", "offer.probation_months", "offer.notice_period_days"}


def test_terms_out_of_range_are_refused(world):
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    _cand, o = _ready_offer(world)
    for body in ({"notice_period_days": -1}, {"notice_period_days": 400}, {"probation_months": 40}, {"hours_per_week": "0"}):
        assert world.put("a_hr", f"/hr/recruitment/offers/{o['id']}", json=body).status_code == 422, body
