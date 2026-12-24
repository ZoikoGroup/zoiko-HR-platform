"""Offers (2026-12-24): a sent offer cannot be deleted or approved again, dates and pay hold on every path, an ended offer takes its
letter with it; and the organisation's own offer letter can be edited as a Word document."""
import io
import json
from datetime import date, timedelta

import docx
import pytest

from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr import offer_letter_overlay as O
from app.modules.hr import offer_letter_signing as SIG
from app.modules.hr import offer_letter_spots as S
from app.modules.hr import offer_letter_template as T
from app.modules.hr.models import RecruitmentCandidate, RecruitmentOffer
from tests.doc_templates.test_dt_docs_setup_word_edit import web_pdf  # noqa: F401
from tests.doc_templates.test_dt_offer_letter_template import _sample_docx, _text_pdf
from tests.doc_templates.test_dt_recruitment import _candidate, _issue, _offer, _ready_offer

BASE = T.router.prefix
OFFERS = "/hr/recruitment/offers"


def _approval_needed(world):
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200


# ── the life of an offer ──
def test_a_sent_offer_is_not_deleted_or_approved_again(world):
    _approval_needed(world)
    _cand, o = _ready_offer(world)
    letter, _token = _issue(world, o)
    r = world.delete("a_admin", f"{OFFERS}/{o['id']}")
    assert r.status_code == 400 and "Withdraw" in r.text
    assert world.db.get(GeneratedDocument, letter["id"]).status == "ISSUED"
    r = world.post("a_admin", f"{OFFERS}/{o['id']}/approve", json={})
    assert r.status_code == 409 and "already sent" in r.text
    world.db.expire_all()
    assert world.db.get(RecruitmentOffer, o["id"]).status.value == "pending"


@pytest.mark.parametrize("how", ["delete", "withdraw"])
def test_an_unsent_offer_that_ends_takes_its_letter_with_it(world, how):
    _approval_needed(world)
    cand, o = _ready_offer(world)
    assert world.post("a_admin", f"{OFFERS}/{o['id']}/approve", json={}).status_code == 200
    r = world.post("a_hr", f"{OFFERS}/{o['id']}/letter")
    assert r.status_code == 201, r.text
    from app.modules.hr import recruitment_service as RS
    getattr(RS, f"{how}_offer")(world.db, o["id"], 1)
    world.db.expire_all()
    assert world.db.get(GeneratedDocument, r.json()["letter"]["id"]).status == "CANCELLED"
    assert world.db.get(RecruitmentCandidate, cand.id).status.value != "offer", "the candidate is free for another offer"


def test_an_offer_nobody_approved_is_not_accepted_by_hand(world):
    _approval_needed(world)
    cand = _candidate(world)
    o = _offer(world, cand, status="pending", conditions=[])
    from app.core.exceptions import BadRequestException
    from app.modules.hr import recruitment_service as RS
    offer = world.db.get(RecruitmentOffer, o["id"])
    offer.document_id = None
    world.db.commit()
    with pytest.raises(BadRequestException, match="Approve"):
        RS.accept_offer(world.db, o["id"], 1)
    assert world.db.get(RecruitmentCandidate, cand.id).status.value != "hired"


def test_an_offer_past_its_deadline_is_not_sent_on_the_standard_letter_either(world):
    _approval_needed(world)
    _cand, o = _ready_offer(world)
    world.db.get(RecruitmentOffer, o["id"]).response_deadline = date.today() - timedelta(days=3)
    world.db.commit()
    world.post("a_admin", f"{OFFERS}/{o['id']}/approve", json={})
    r = world.post("a_hr", f"{OFFERS}/{o['id']}/letter/send")
    assert r.status_code == 409 and "deadline" in r.text


def test_the_usual_time_to_answer_never_runs_past_the_start_date(world):
    _approval_needed(world)
    start = date.today() + timedelta(days=3)
    _cand, o = _ready_offer(world, joining_date=start.isoformat())
    letter, _token = _issue(world, o)
    world.db.expire_all()
    assert world.db.get(GeneratedDocument, letter["id"]).due_by.date() == start
    assert world.db.get(RecruitmentOffer, o["id"]).response_deadline == start


def test_an_amendment_is_held_to_the_same_rules(world):
    _approval_needed(world)
    _cand, o = _ready_offer(world)
    _issue(world, o)

    def amend(**changes):
        return world.post("a_hr", f"{OFFERS}/{o['id']}/amend", json={"changes": changes})
    assert amend(salary=-5).status_code == 422
    assert amend(salary=0).status_code == 422
    assert amend(joining_date=(date.today() - timedelta(days=30)).isoformat()).status_code == 422
    assert amend(joining_date="not a date").status_code == 422
    later = (date.today() + timedelta(days=60)).isoformat()
    r = amend(salary="45000.50", joining_date=later)
    assert r.status_code == 201, r.text
    new = world.db.query(RecruitmentOffer).filter_by(amends_offer_id=o["id"]).one()
    assert float(new.salary) == 45000.5 and new.joining_date.isoformat() == later


# ── reading a template's codes ──
@pytest.mark.parametrize("code,field", [
    ("COMPANY_CIN", "employer.registration_number"), ("AUTHORIZED_SIGNATORY_TITLE", "employer.signatory_title"),
    ("AUTHORIZED_SIGNATORY_NAME", "employer.signatory_name"), ("ANNUAL_CTC", "offer.pay_annual"), ("BASIC_SALARY", ""), ("HRA", ""),
    ("EMPLOYER_PF", ""), ("PERSONAL_EMAIL", "candidate.email"), ("RESIDENTIAL_ADDRESS", "candidate.postal_address"),
    ("OFFER_EXPIRY_DATE", "offer.response_deadline"), ("OFFER_DATE", "document.date"), ("DATE_OF_JOINING", "employment.start_date"),
    ("NOTICE_PERIOD", "offer.notice_period_days"), ("BANK_NAME", ""), ("PROJECT_NAME", ""), ("employment.start_date", "employment.start_date"),
])
def test_codes_are_the_detail_they_name(code, field):
    assert T.field_for_label(code) == field


def _codes_docx() -> bytes:
    d = docx.Document()
    d.add_paragraph("Dear [CANDIDATE_FULL_NAME],")
    d.add_paragraph("Your annual pay is [ANNUAL_CTC], made up as follows:")
    t = d.add_table(rows=0, cols=2)
    for a, b in (("Component", "Annual amount"), ("Basic Salary", "[BASIC_SALARY]"), ("House Rent Allowance", "[HRA]")):
        cells = t.add_row().cells
        cells[0].text, cells[1].text = a, b
    for line in ("For [COMPANY_LEGAL_NAME]:", "", "[AUTHORIZED_SIGNATORY_NAME]", "Candidate Acceptance:", "", "[CANDIDATE_FULL_NAME]",
                 "Date: ___________________"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_pay_parts_written_as_codes_are_typed_on_each_offer_and_the_signing_date_is_left_to_the_candidate():
    data = _codes_docx()
    blocks, _w = T._blocks_from_docx(data)
    maps = T.completed_mappings(T.detect(blocks, []), list(T._texts(blocks)))
    asked = [s for s in O.docx_spots(data, maps) if s["field"].startswith(S.ASK)]
    assert [s["own"] for s in asked] == ["BASIC_SALARY", "HRA"]
    values = {"candidate.full_name": "Rohan Deshmukh", "offer.pay_annual": "INR 12,00,000 per year", "document.date": "24 December 2026",
              asked[0]["field"]: "INR 6,00,000", asked[1]["field"]: "INR 3,00,000"}
    d = docx.Document(io.BytesIO(O.render_docx(data, maps, lambda k: values.get(k, ""))))
    assert [r.cells[1].text for r in d.tables[0].rows] == ["Annual amount", "INR 6,00,000", "INR 3,00,000"]
    assert "Date: ___________________" in [p.text for p in d.paragraphs], "not today's date: the candidate writes it"


def test_a_table_left_with_only_its_heading_goes():
    data = _codes_docx()
    maps = [{"text": "[BASIC_SALARY]", "field": T.BLANK, "chosen": True}, {"text": "[HRA]", "field": T.BLANK, "chosen": True}]
    assert docx.Document(io.BytesIO(O.render_docx(data, maps, lambda k: ""))).tables == []


def test_signatures_go_under_the_headings_of_a_letter_that_never_says_signature(web_pdf):  # noqa: F811
    spots = SIG.find_spots(web_pdf, "Meera Krishnan")
    _page, box = spots["employer"]
    assert 55 <= box.x0 <= 62 and 280 <= box.y0 and box.y1 <= 321
    assert spots["candidate"][1] == pytest.approx(307, abs=4) and spots["candidate"][2] == pytest.approx(320, abs=2)
    assert SIG.has_employer_spot(["For Acme Industries Pvt. Ltd.:"], [])
    assert not SIG.has_employer_spot(["For questions, write to us"], [])


# ── the letter as a Word document ──
@pytest.fixture
def word(monkeypatch):
    monkeypatch.setattr(O, "docx_to_pdf", _text_pdf)


def _upload(world, data, name, path="upload"):
    return world.post("a_admin", f"{BASE}/{path}", files={"file": (name, data, "application/octet-stream")})


def test_the_letter_is_edited_on_the_page_and_the_choices_made_stay(world, word):
    v = _upload(world, _sample_docx(), "Offer.docx").json()
    keep = [m for m in v["draft"]["mappings"] if m["field"] != "employment.pay_summary"]
    world.put("a_admin", f"{BASE}/draft/mappings", json={"mappings": keep})
    doc = world.get("a_admin", f"{BASE}/draft/document").json()
    blocks = doc["blocks"]
    i = next(n for n, b in enumerate(blocks) if "stipend" in (b.get("text") or ""))
    blocks[i]["text"] += " You report to {{employment.manager_name}} at [WORK_LOCATION]."
    r = world.put("a_admin", f"{BASE}/draft/document", json={"blocks": blocks, "version": doc["version"]})
    assert r.status_code == 200, r.text
    d = r.json()["draft"]
    fields = {m["text"]: m["field"] for m in d["mappings"]}
    assert d["word"] == "edited" and fields["[WORK_LOCATION]"] == "employment.work_location"
    assert fields["{{employment.manager_name}}"] == "employment.manager_name"
    assert "INR 25,000 per month" not in fields, "what was set to stay as written does not come back"
    again = world.put("a_admin", f"{BASE}/draft/document", json={"blocks": blocks, "version": doc["version"]})
    assert again.status_code == 409, "an old page never overwrites newer edits"
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    active = T.active_template(world.db, 1)
    text = " ".join(p.text for p in docx.Document(io.BytesIO(T._original(active))).paragraphs)
    assert "You report to" in text and active["word"] == "edited"
    assert world.post("a_admin", f"{BASE}/edit").json()["draft"]["word"] == "edited"
    back = world.post("a_admin", f"{BASE}/draft/restore")
    assert back.status_code == 200 and back.json()["draft"]["word"] == "uploaded"
    assert "[WORK_LOCATION]" not in str(back.json()["draft"]["mappings"])


def test_the_letter_is_downloaded_edited_in_word_and_uploaded_again(world, word):
    _upload(world, _sample_docx(), "Offer.docx")
    r = world.get("a_admin", f"{BASE}/draft/document.docx")
    assert r.status_code == 200 and "Offer.docx" in r.headers["content-disposition"]
    d = docx.Document(io.BytesIO(r.content))
    d.add_paragraph("Your team is [DEPARTMENT].")
    buf = io.BytesIO()
    d.save(buf)
    v = _upload(world, buf.getvalue(), "Offer edited.docx", "draft/document")
    assert v.status_code == 200, v.text
    assert v.json()["draft"]["word"] == "replaced"
    assert {"[DEPARTMENT]": "employment.department"}.items() <= {m["text"]: m["field"] for m in v.json()["draft"]["mappings"]}.items()
    assert _upload(world, b"%PDF-1.4", "x.pdf", "draft/document").status_code in (400, 415, 422)
    assert world.get("a_emp", f"{BASE}/draft/document").status_code == 403


def test_a_pdf_becomes_word_when_edited_or_when_its_fonts_have_no_names(world, word, monkeypatch, web_pdf):  # noqa: F811
    v = _upload(world, web_pdf, "Letter.pdf").json()
    assert v["draft"]["word"] == "pdf", "a normal PDF is used as it is"
    doc = world.get("a_admin", f"{BASE}/draft/document").json()
    doc["blocks"].append({"type": "paragraph", "id": "new", "text": "We look forward to working with you, [CANDIDATE_FULL_NAME]."})
    r = world.put("a_admin", f"{BASE}/draft/document", json={"blocks": doc["blocks"], "version": doc["version"]})
    assert r.status_code == 200, r.text
    assert (r.json()["draft"]["kind"], r.json()["draft"]["word"]) == ("docx", "edited")
    assert world.post("a_admin", f"{BASE}/draft/restore").json()["draft"]["word"] == "pdf"
    monkeypatch.setattr(T, "_nameless_pdf", lambda d: True)
    v = _upload(world, web_pdf, "Letter.pdf").json()
    assert (v["draft"]["kind"], v["draft"]["word"]) == ("docx", "converted") and v["draft"]["filename"] == "Letter.pdf"


def test_a_name_that_ends_in_a_full_stop_ends_its_sentence_once():
    d = docx.Document()
    d.add_paragraph("You will join [COMPANY_LEGAL_NAME]. Welcome to [COMPANY_LEGAL_NAME] today.")
    buf = io.BytesIO()
    d.save(buf)
    maps = [{"text": "[COMPANY_LEGAL_NAME]", "field": "employer.legal_name"}]
    out = docx.Document(io.BytesIO(O.render_docx(buf.getvalue(), maps, lambda k: "Acme Pvt. Ltd."))).paragraphs[0].text
    assert out == "You will join Acme Pvt. Ltd. Welcome to Acme Pvt. Ltd. today."


def test_the_preview_shows_what_each_offer_still_types(world, word, monkeypatch):
    _upload(world, _codes_docx(), "Offer.docx")
    seen = {}
    monkeypatch.setattr(T, "_render_kept", lambda t, value_of, *a, **k: seen.update(json.loads(value_of("offer.letter_values"))) or (b"", "ok"))
    assert world.get("a_admin", f"{BASE}/preview").status_code == 200
    assert sorted(seen.values()) == ["‹Basic Salary›", "‹House Rent Allowance›"]


def test_the_company_profile_wins_over_a_stand_in_entity_named_after_the_account():
    from types import SimpleNamespace as NS
    from app.modules.doc_templates import fields as F

    def values(entity_name, lines=None):
        ctx = F.FieldContext(db=None, organization=NS(id=1, organization_name="Perf Org 001", display_name=None),
                             entity=NS(legal_name=entity_name, trading_name=None, address_lines=lines, city=None, region=None,
                                       postal_code=None, country="IN", registration_number=None, registration_type=None))
        profile = {"legal_name": "Kestrel Cloud Systems Pvt. Ltd.", "address_line1": "Floor 6", "address_city": "Hyderabad"}
        ctx.cached = lambda key, load: profile
        return F.REGISTRY["employer.legal_name"].source(ctx), F.REGISTRY["employer.registered_address"].source(ctx)
    assert values("Perf Org 001")[0] == "Kestrel Cloud Systems Pvt. Ltd."
    assert values("Kestrel UK Ltd", ["1 High Street"]) == ("Kestrel UK Ltd", "1 High Street, India")
