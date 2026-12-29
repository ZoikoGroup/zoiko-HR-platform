"""HR Admin BUG-1 to BUG-9 of the offer documents: what is missing is highlighted (never blank), a numbered placeholder is no
choice, the panel shows what is filled, and the manager's and signatory's names and titles are their own."""
import io
import re
from datetime import date, timedelta

import docx
import fitz
import pytest

from app.modules.doc_templates import storage
from app.modules.hr import offer_letter_overlay as O
from app.modules.hr import offer_letter_spots as S
from app.modules.hr import offer_letter_template as T
from tests.doc_templates.test_dt_offer_letter_fill_ins import _small_pdf, _template
from tests.doc_templates.test_dt_offer_letter_template import BASE, _upload

VALUES = {"candidate.full_name": "Yash Rao", "employment.position_title": "Manual testing", "employment.manager_name": "Morgan Lee",
          "employment.manager_title": "QA Lead", "offer.hours_per_week": "40", "employer.signatory_name": "Chris Admin",
          "employer.signatory_title": "HR Director", "employer.legal_name": "Acme Ltd",
          "offer.benefits_summary": "- Paid leave\n- Public holidays\n- Insurance"}


def _word() -> bytes:
    d = docx.Document()
    d.add_paragraph("Dear [Candidate Name],")
    for t in ("Job title: [Job Title]", "Reporting to: [Reporting Manager Name / Designation]",
              "Working hours: [Hours per week], [Working Days and Timings]", "Benefits: [Benefits]",
              "[Responsibility 1]", "[Responsibility 2]"):
        d.add_paragraph(t, style="List Bullet")
    for t in ("Sincerely,", "[Authorised Signatory Name]", "[Designation]", "[Company Name]"):
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _word_template(data):
    return {"kind": "docx", "mode": "keep_design", "original_key": f"mem{len(data)}", "blocks": T._blocks_from_docx(data)[0], "mappings": []}


def _draw(monkeypatch, t, data, values, must_fill=frozenset()):
    monkeypatch.setattr(T, "_original", lambda *_a, **_k: data)
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    pdf, _html = T._render_kept(t, lambda k: values.get(k, ""), "Offer letter", must_fill=set(must_fill))
    return pdf, " ".join(" ".join(p.get_text() for p in fitz.open(stream=pdf, filetype="pdf")).split())


@pytest.mark.parametrize("own,choices", [("Responsibility 1", []), ("Address Line 2", []), ("Benefit 3", []), ("4 years", ["4 years"]),
                                         ("1-year", ["1-year"]), ("e.g. 10%", ["10%"]), ("INR 50,000", ["INR 50,000"])])
def test_a_numbered_placeholder_is_never_a_choice(own, choices):
    assert S.example_choice(own) == choices


@pytest.mark.parametrize("label,field", [
    ("Authorised Signatory Designation", "employer.signatory_title"), ("Signatory Title", "employer.signatory_title"),
    ("Reporting Manager Designation", "employment.manager_title"), ("Reporting Manager Name / Designation", "employment.manager_name"),
    ("Reporting Manager & Designation", "employment.manager_name"), ("Reporting Manager", "employment.manager_name"),
    ("Job Title", "employment.position_title"), ("Designation", "employment.position_title"),
    ("Candidate Designation", "employment.position_title")])
def test_another_persons_title_is_never_the_job_offered(label, field):
    assert T.field_for_label(label) == field


def test_a_bare_designation_belongs_to_the_person_it_stands_by():
    assert S.resolve("Designation", above=["We look forward to it.", "Sincerely,", "Chris Admin"]) == "employer.signatory_title"
    assert S.resolve("Name", above=["Yours sincerely,"]) == "employer.signatory_name"
    assert S.resolve("Designation", "Reporting to: ") == "employment.manager_name"
    assert S.resolve("Designation", "Reporting to: [Manager Name], ") == "employment.manager_title"
    assert S.resolve("Designation", "Designation: ") == "employment.position_title"
    assert S.resolve("Name", above=["Sincerely,", "Chris", "Candidate acceptance"]) == "candidate.full_name"
    assert S.resolve("Designation", above=["Sincerely,"], mapped="employment.department") == "employment.department", "a person's choice"


def test_what_is_missing_is_highlighted_in_a_word_letter(monkeypatch):
    data = _word()
    t = _word_template(data)
    pdf, text = _draw(monkeypatch, t, data, VALUES)
    assert "Working hours: 40 hours per week, [Working Days and Timings]" in text
    assert "[Responsibility 1]" in text and "[Responsibility 2]" in text
    assert "Reporting to: Morgan Lee" in text and "Chris Admin HR Director Acme Ltd" in text
    assert O.has_missing_marks(pdf)
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    spot = page.search_for("[Responsibility 1]")[0]
    assert any(d.get("fill") and fitz.Rect(d["rect"]).intersects(spot) for d in page.get_drawings()), "marked on the page"

    keys = {s["own"]: s["key"] for s in T.letter_spots(t) if s["field"].startswith(S.ASK)}
    typed = {keys["Working Days and Timings"]: "Monday to Friday", keys["Responsibility 1"]: "Test", keys["Responsibility 2"]: "Report"}
    pdf, text = _draw(monkeypatch, t, data, {**VALUES, "offer.letter_values": __import__("json").dumps(typed)})
    assert "[" not in text and "40 hours per week, Monday to Friday" in text and not O.has_missing_marks(pdf)


def test_a_missing_detail_of_the_offer_is_highlighted_too(monkeypatch):
    data = _word()
    values = {k: v for k, v in VALUES.items() if k != "employment.manager_name"}
    _pdf, text = _draw(monkeypatch, _word_template(data), data, values, {"employment.manager_name"})
    assert "Reporting to: [Manager name]" in text


def test_the_benefits_start_on_a_new_line_with_the_same_bullet(monkeypatch):
    data = _word()
    pdf, _text = _draw(monkeypatch, _word_template(data), data, VALUES)
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    words = page.get_text("words")
    # by the start of each word: fonts differ between machines, and some join letters ("fi") into one character
    names = ("Bene", "Paid", "Publ", "Insur")
    place = {n: w for n in names for w in words if re.sub(r"^[^A-Za-z]+", "", w[4]).startswith(n)}
    assert set(place) == set(names), [w[4] for w in words]
    tops = [round(place[w][1]) for w in names]
    assert tops == sorted(set(tops)), tops
    lefts = {round(place[w][0]) for w in names[1:]}
    assert len(lefts) == 1, lefts
    assert S.listed("- A\n- B", "Benefits: ") == "\n• A\n• B" and S.listed("One", "Benefits: ") == "One"
    assert S.listed("- A.\n- B", "You also get ") == "A; B"


def test_a_pdf_letter_highlights_its_open_spots(monkeypatch):
    data = _small_pdf()
    pdf, text = _draw(monkeypatch, _template(data), data, VALUES)
    assert "[monthly / bi-weekly]" in text and "[Percentage]%" in text and O.has_missing_marks(pdf)


def test_a_picture_letter_highlights_its_open_spot():
    from PIL import Image
    img = Image.new("RGB", (200, 60), "white")
    O._tint(img, (10, 10, 60, 30))
    assert img.getpixel((20, 20)) == O.HIGHLIGHT and img.getpixel((150, 50)) == (255, 255, 255)
    assert O._marked_parts(["40 hours, [Working", "Days] x"], 1, ["[Working Days]"]) == [(0, 5)]


def test_a_spot_whose_letters_the_font_joins_is_highlighted_too(monkeypatch):
    d = docx.Document()
    d.add_paragraph("Dear [Candidate Name], please bring your [Certified Fitness Class].")
    buf = io.BytesIO()
    d.save(buf)
    pdf, _text = _draw(monkeypatch, _word_template(buf.getvalue()), buf.getvalue(), VALUES)
    assert any(x.get("fill") for x in fitz.open(stream=pdf, filetype="pdf")[0].get_drawings()) and O.has_missing_marks(pdf)


def test_hours_are_not_the_working_days_and_timings():
    key = "working-days-and-timings|hours-per-week|"
    assert S.wrong_value(key, "40") and S.wrong_value(key, "40 hours")
    assert not S.wrong_value(key, "Monday to Friday, 9 AM to 6 PM") and not S.wrong_value(key, "09:00 - 18:00")
    assert not S.wrong_value("percentage|of-up-to|of-your", "10")
    assert T.usable_values({key: "40", "a|b|c": "40"}) == {"a|b|c": "40"}, "a value saved before is asked for again"


def test_the_panel_the_letter_and_sending_agree(world, monkeypatch):
    from app.modules.doc_templates import service
    from app.modules.doc_templates.models import GeneratedDocument
    from app.modules.hr.models import RecruitmentCandidate, RecruitmentOffer, RecruitmentRequisition
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True})
    d = docx.Document()
    for t in ("Dear [Candidate Name],", "We offer you the position of [Job Title].", "Working hours: [Hours per week], [Working Days and Timings]",
              "[Responsibility 1]"):
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    assert _upload(world, data=buf.getvalue(), name="Offer.docx").status_code == 200
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    _c, o = _ready_offer(world)
    offer = world.db.get(RecruitmentOffer, o["id"])
    offer.response_deadline, offer.hours_per_week = date.today() + timedelta(days=5), 40
    cand = world.db.get(RecruitmentCandidate, offer.candidate_id)
    req = world.db.get(RecruitmentRequisition, cand.requisition_id) if cand.requisition_id else None
    if req is None:
        req = RecruitmentRequisition(title=offer.position, department="QA", organization_id=offer.organization_id)
        world.db.add(req)
        world.db.flush()
        cand.requisition_id = req.id
    req.job_description_id, req.description = None, "Responsibilities:\n- Run the test cases\n- Track the open bugs"
    world.db.commit()
    url = f"/hr/recruitment/offers/{o['id']}"

    def spots():
        gaps = world.get("a_hr", f"{url}/letter/readiness").json()["missing_details"]
        return {g["spot"]["own"]: g["spot"] for g in gaps if g.get("spot")}
    now = spots()
    assert now["Working Days and Timings"]["snippet"] == "…hours: 40 hours per week, [Working Days and Timings]" \
        or "40 hours per week, [Working Days and Timings]" in now["Working Days and Timings"]["snippet"], now
    assert now["Working Days and Timings"]["example"] == "Monday to Friday, 9 AM to 6 PM"
    assert now["Responsibility 1"]["choices"] == ["Run the test cases.", "Track the open bugs."], "real ones"

    assert world.get("a_hr", f"{url}/document").json()["letter"], "made on its own once the offer is ready"
    world.db.expire_all()
    doc = world.db.get(GeneratedDocument, world.db.get(RecruitmentOffer, o["id"]).document_id)
    assert O.has_missing_marks(storage.get_store().get(doc.pdf_path))
    from fastapi import HTTPException
    from app.modules.employee.models import Employee
    actor = world.db.get(Employee, doc.requested_by)
    with pytest.raises(HTTPException) as refused:
        service.issue(world.db, doc, actor)
    assert refused.value.status_code == 409, "no way of issuing sends a letter with highlighted details"
    world.db.rollback()

    key = now["Working Days and Timings"]["key"]
    assert world.put("a_hr", f"{url}/letter-values", json={"values": {key: "40"}}).status_code == 422
    r = world.put("a_hr", f"{url}/letter-values", json={"values": {key: "Monday to Friday", now["Responsibility 1"]["key"]: "Run the test cases."}})
    assert r.status_code == 200, r.text
    assert not spots()
    r = world.post("a_hr", f"{url}/letter/send")
    assert r.status_code == 200, r.text
    world.db.expire_all()
    doc = world.db.get(GeneratedDocument, world.db.get(RecruitmentOffer, o["id"]).document_id)
    sent = storage.get_store().get(doc.pdf_path)
    assert not O.has_missing_marks(sent) and "[" not in fitz.open(stream=sent, filetype="pdf")[0].get_text()


# ── HR Admin BUG-1 (2026-12-29): "Working hours: 40 hours, 40" ───────────────────────────────────────────────────────
def test_the_working_pattern_of_the_offer_fills_the_timings(monkeypatch):
    data = _word()
    t = _word_template(data)
    key = next(s["key"] for s in T.letter_spots(t) if s["own"] == "Working Days and Timings")

    def line(pattern, typed=None):
        values = {**VALUES, "employment.work_pattern": pattern}
        if typed:
            values["offer.letter_values"] = __import__("json").dumps({key: typed})
        return _draw(monkeypatch, t, data, values)[1]
    assert "Working hours: 40 hours per week, Mon–Fri" in line("Mon–Fri")
    assert "Working hours: 40 hours per week, Mon–Fri" in line("Mon–Fri", "40"), "a 40 saved earlier gives way to the pattern"
    again = line("Mon–Fri, 40 hours per week")
    assert "40 hours per week, Mon–Fri" in again and again.count("40 hours") == 1, "the hours are not repeated"
    assert "40 hours per week, Monday to Friday, 9 AM to 6 PM" in line("Mon–Fri", "Monday to Friday, 9 AM to 6 PM"), "typed text wins"
    assert "[Working Days and Timings]" in line("40"), "a pattern with no days or times is still asked for"


def test_the_pattern_without_the_weekly_hours():
    assert S.timings_of("Mon–Fri (40 hrs/week)") == "Mon–Fri"
    assert S.timings_of("40 hours per week, Mon–Fri, 9:30–18:30") == "Mon–Fri, 9:30–18:30"
    assert S.timings_of("Mon–Fri, 8 hours per day") == "Mon–Fri, 8 hours per day"
    assert S.timings_of("40") == S.timings_of("40 hours") == S.timings_of(None) == ""


def test_the_hours_say_per_week_once():
    hours = {"offer.hours_per_week": "40"}.get
    assert S.written("offer.hours_per_week", "Working hours: ", ", x", hours)[0] == "40 hours per week"
    assert S.written("offer.hours_per_week", "Hours per week: ", "", hours)[0] == "40 hours"
    assert S.written("offer.hours_per_week", "", " per week", hours)[0] == "40 hours"
    assert S.written("offer.hours_per_week", "", " hours per week", hours)[0] == "40"
