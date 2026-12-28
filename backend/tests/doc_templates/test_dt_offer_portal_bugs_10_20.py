"""HR Admin BUG-10 … BUG-20: the offer letter, the welcome e-mail and the pre-onboarding portal agree with each other."""
import io
from datetime import date, timedelta

import pytest

from app.modules.doc_templates import renderer
from app.modules.hr import offer_letter_signing as S
from app.modules.hr import onboarding_letter_documents as LD
from app.modules.hr.models import OnboardingDocument, OnboardingFormSubmission, OnboardingNewHire
from tests.doc_templates.test_dt_offer_letter_signing import _letter
from tests.doc_templates.test_dt_portal_forms_validation import GOOD_001, _errors, _put, _submit

QA_LIST = ["Government-issued ID and address proof", "Educational certificates",
           "Previous employment and relieving letters, if applicable", "Recent salary slips, if applicable",
           "Passport-size photographs"]


@pytest.fixture
def portal(world):
    from app.modules.hr import onboarding_flow
    h = OnboardingNewHire(organization_id=1, candidate_name="Anil Kumar", email="anil.kumar@gmail.com", position="Analyst",
                          joining_date=date.today() + timedelta(days=14), status="offer_accepted", work_country="IN")
    world.db.add(h)
    world.db.commit()
    token = onboarding_flow.current_portal_url(world.db, h).rsplit("/", 1)[1]
    world.db.commit()
    return h, token


def _view(world, token):
    r = world.client.get(f"/public/onboarding/{token}")
    assert r.status_code == 200, r.text
    return r.json()


# ── BUG-11: an upload for each document the letter lists ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("blocks", [
    [{"type": "heading", "text": "Documents Required"}, {"type": "list", "items": QA_LIST}],
    [{"type": "paragraph", "text": "Please submit the following documents on or before your joining date:"},
     *({"type": "paragraph", "text": f"• {i}"} for i in QA_LIST), {"type": "paragraph", "text": "We look forward to working with you."}],
])
def test_the_letters_document_list_is_read(blocks):
    items = LD.from_blocks(blocks)
    assert [(i["title"], i["optional"]) for i in items] == [
        ("Government-issued ID", False), ("Address proof", False), ("Educational certificates", False),
        ("Previous employment and relieving letters", True), ("Recent salary slips", True), ("Passport-size photographs", False)]


def test_a_letter_without_a_list_asks_for_nothing():
    assert LD.from_blocks([{"type": "paragraph", "text": "This document sets out the terms required of you."},
                           {"type": "list", "items": ["Health insurance", "Paid leave"]}]) == []


def test_each_document_is_requested_once_and_optional_ones_do_not_block(world, portal, monkeypatch):
    h, token = portal
    wanted = LD.from_blocks([{"type": "heading", "text": "Documents required"}, {"type": "list", "items": QA_LIST}])
    monkeypatch.setattr(LD, "for_hire", lambda db, hire: wanted)
    for _ in range(2):
        docs = {d["title"]: d for d in _view(world, token)["documents"]}
    assert [t for t in docs if docs[t]["optional"]] == ["Previous employment and relieving letters", "Recent salary slips"]
    assert len(docs) == 6
    assert world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id).count() == 6, "once per hire"
    owed = {o["title"] for o in _view(world, token)["submission"]["outstanding"]}
    assert "Address proof" in owed and "Recent salary slips" not in owed


# ── BUG-12: name, signature and date on the signed letter ────────────────────────────────────────────────────────────
def _drawn_signature() -> bytes:
    """A pen line in the middle of a large, empty canvas, as the portal sends it."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(380, 170), (430, 120), (470, 180), (540, 130)], fill=(200, 20, 20, 255), width=6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize("blank", ["", " ____________________"])
def test_the_candidates_name_is_printed_and_the_signature_is_large_enough_to_read(blank):
    import fitz
    lines = ["Dear Casey Candidate,", "We are pleased to make this offer.", "", "Acceptance by the candidate", "",
             f"Name:{blank}", f"Signature:{blank}", f"Date:{blank}"]
    pdf, info = S.prepare(_letter(lines), candidate_name="Casey Candidate")
    assert info["candidate_spot"] == "letter"
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    name_line = page.search_for("Name:")[0]
    assert any(abs(r.y1 - name_line.y1) < 6 and r.x0 > name_line.x1 for r in page.search_for("Casey Candidate"))

    signed = renderer.stamp_signatures(pdf, [{"party": "candidate", "image": _drawn_signature(), "typed": "", "date": "28 December 2026"}])
    page = fitz.open(stream=signed, filetype="pdf")[0]
    assert page.search_for("28 December 2026")
    pix = page.get_pixmap(dpi=72)
    data, step = pix.samples, pix.n                       # read once: each .samples is a copy of the whole page
    red = [(i % pix.width, i // pix.width) for i in range(pix.width * pix.height)
           if data[i * step] > 150 and data[i * step + 1] < 120 and data[i * step + 2] < 120]
    assert red, "the signature is drawn"
    name = page.search_for("Casey Candidate")[-1]
    assert not [1 for x, y in red if name.x0 <= x <= name.x1 and name.y0 <= y <= name.y1], "not drawn over the name"
    assert max(x for x, _ in red) - min(x for x, _ in red) >= 45, "wide enough to read"


# ── BUG-13: agreements the e-mail names are listed before HR sends them ──────────────────────────────────────────────
def test_agreements_not_sent_yet_are_listed_in_the_portal(world, portal, monkeypatch):
    from app.modules.hr import onboarding_package as P
    _h, token = portal

    class Org:
        @staticmethod
        def documents_for_hire(db, hire):
            return [{"category": "offer_letter", "title": "Offer Letter", "mode": "SIGN"},
                    {"category": "nda", "title": "NDA", "mode": "SIGN"},
                    {"category": "employment_contract", "title": "Employment Contract", "mode": "SIGN"},
                    {"category": "handbook", "title": "Handbook", "mode": "INFO"}]
    real = P._org()
    monkeypatch.setattr(P, "_org", lambda: type("O", (), {"__getattr__": lambda s, n: getattr(Org, n, None) or getattr(real, n)})())
    assert [(d["title"], d["waiting_for"]) for d in _view(world, token)["pending_documents"]] == [
        ("NDA", "hr"), ("Employment Contract", "hr")]


# ── BUG-15: phone and address asked once ─────────────────────────────────────────────────────────────────────────────
def test_the_starter_form_completes_the_contact_details(world, portal):
    h, token = portal
    before = _view(world, token)
    assert before["details_in_form"] is True
    assert "Your contact and address details" not in {o["title"] for o in before["submission"]["outstanding"]}
    assert _submit(world, token, "HR-ONB-001", GOOD_001).status_code == 200
    after = _view(world, token)
    assert after["details_in_form"] is False and after["details"]["details_submitted_at"]
    assert (after["details"]["city"], after["details"]["address"]) == ("Hyderabad", "12 MG Road")
    assert "Your contact and address details" not in {o["title"] for o in after["submission"]["outstanding"]}


# ── BUG-16: HR's own fields are not questions for the candidate ──────────────────────────────────────────────────────
def test_hr_only_fields_are_recognised():
    from app.modules.hr import onboarding_org_settings as OS
    for label in ("Employee ID", "Employee name", "From", "Full name", "Manager approval", "Reason"):
        assert OS.not_for_new_hire(label), label
    for label in ("Blood group", "T-shirt size", "Known allergies"):
        assert not OS.not_for_new_hire(label), label


# ── BUG-18: the language by name ─────────────────────────────────────────────────────────────────────────────────────
def test_a_language_is_shown_by_its_name():
    from app.modules.hr.onboarding_documents import display_value
    assert display_value({"rule": "language"}, "en") == "English"
    assert display_value({"rule": "place_name"}, "en") == "en"


# ── BUG-19: the emergency contact is someone else ────────────────────────────────────────────────────────────────────
def test_the_emergency_contact_is_someone_else_and_complete(world, portal):
    _h, token = portal
    contact = {"emergency_contact_name": "Sita Kumar", "emergency_contact_relation": "Mother", "emergency_contact_phone": "9123456780"}
    for own in ("9876543210", "+91 98765 43210"):
        r = _submit(world, token, "HR-ONB-001", {**GOOD_001, **contact, "emergency_contact_phone": own})
        assert _errors(r)["emergency_contact_phone"].startswith("This is your own number")
    r = _put(world, token, "HR-ONB-001", {**GOOD_001, **contact, "emergency_contact_name": "anil  kumar"})
    assert _errors(r)["emergency_contact_name"].startswith("This is your own name")
    r = _submit(world, token, "HR-ONB-001", {**GOOD_001, "emergency_contact_name": "Sita Kumar"})
    assert r.status_code in (400, 409, 422) and "Emergency contact phone" in r.text
    assert _submit(world, token, "HR-ONB-001", {**GOOD_001, **contact}).status_code == 200
    r = world.client.put(f"/public/onboarding/{token}/details", json={"phone": "+91 98765 43210", "emergency_contact_phone": "9876543210"})
    assert r.status_code == 422 and "own number" in r.text


def test_every_portal_form_answer_survives(world, portal):
    _h, token = portal
    assert _submit(world, token, "HR-ONB-001", GOOD_001).status_code == 200, "the contact stays optional unless the company requires it"
    assert world.db.query(OnboardingFormSubmission).filter_by(canonical_id="HR-ONB-001").one().status == "SUBMITTED"


# ── BUG-20: the error says what was being saved ──────────────────────────────────────────────────────────────────────
def test_an_unexpected_error_names_the_file():
    from app.modules.hr import docs_setup as D
    with pytest.raises(SyntaxError) as e:
        with D._saving("your documents"):
            with D._saving("“Leave form.pdf” as a template"):
                raise SyntaxError("f-string")
    assert D._applying_what(e.value) == "“Leave form.pdf” as a template"
