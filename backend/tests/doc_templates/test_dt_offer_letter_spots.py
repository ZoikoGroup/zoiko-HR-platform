"""HR Admin BUG-2: an offer letter is never sent with a blank, a doubled currency, the wrong period or another date."""
import io
from datetime import date, timedelta

import docx
import pytest

from app.modules.hr import offer_letter_overlay as O
from app.modules.hr import offer_letter_spots as S
from app.modules.hr import offer_letter_template as T
from tests.doc_templates.test_dt_offer_letter_template import BASE, _upload

VALUES = {"employment.pay_summary": "18,000.00 INR per month", "offer.pay_monthly": "18,000.00 INR per month",
          "offer.pay_annual": "216,000.00 INR per year", "employment.start_date": "15 December 2026",
          "employment.employment_type_label": "Full-time", "offer.probation_months": "6", "offer.notice_period_days": "30",
          "offer.response_deadline": "21 December 2026", "document.date": "10 December 2026",
          "employment.position_title": "Software Tester", "employment.work_location": "Hyderabad",
          "candidate.full_name": "Casey Candidate", "candidate.first_name": "Casey"}


def _letter(extra_rows=(), lines=()) -> bytes:
    d = docx.Document()
    d.add_paragraph("[Date]")
    d.add_paragraph("Dear [Candidate Name],")
    d.add_paragraph("We are pleased to offer you the position of [Job Title].")
    rows = [("Employment Type", "[Full-time / Part-time]"), ("Date of Joining", "[DD/MM/YYYY]"), ("Probation Period", "[X Months]"),
            ("Work Location", ""), ("Monthly Gross Salary", "₹[Amount]"), ("Annual CTC", "₹[Amount]"), ("HRA", "₹[Amount]"),
            *extra_rows]
    t = d.add_table(rows=0, cols=2)
    for a, b in rows:
        cells = t.add_row().cells
        cells[0].text, cells[1].text = a, b
    d.add_paragraph("Please sign and return this letter by [Date].")
    for line in lines:
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _filled(data, values=VALUES, mappings=()):
    d = docx.Document(io.BytesIO(O.render_docx(data, list(mappings), lambda k: values.get(k, ""))))
    return {r.cells[0].text: r.cells[1].text for t in d.tables for r in t.rows}, " | ".join(p.text for p in d.paragraphs)


def test_every_row_of_the_letter_is_filled_from_its_label():
    rows, text = _filled(_letter())
    assert rows == {"Employment Type": "Full-time", "Date of Joining": "15 December 2026", "Probation Period": "6 months",
                    "Work Location": "Hyderabad", "Monthly Gross Salary": "₹18,000.00 per month",
                    "Annual CTC": "₹216,000.00 per year"}, "no HRA row: the offer has none"
    assert text.startswith("10 December 2026 | Dear Casey Candidate,") and "return this letter by 21 December 2026." in text


def test_one_choice_for_a_date_does_not_put_that_date_everywhere():
    rows, text = _filled(_letter(), mappings=[{"text": "[Date]", "field": "offer.response_deadline"},
                                              {"text": "[Amount]", "field": "employment.pay_summary"}])
    assert text.startswith("10 December 2026 |") and "by 21 December 2026." in text
    assert "HRA" not in rows and rows["Annual CTC"] == "₹216,000.00 per year"


def test_no_probation_leaves_the_row_out():
    rows, _ = _filled(_letter(), {**VALUES, "offer.probation_months": "0"})
    assert "Probation Period" not in rows


@pytest.mark.parametrize("key,before,after,expected", [
    ("employment.pay_summary", "a salary of ₹", " per month.", ("18,000.00", 0)),
    ("employment.pay_summary", "a salary of INR ", "", ("18,000.00 per month", 0)),
    ("employment.pay_summary", "a salary of ", " INR per month", ("18,000.00", 0)),
    ("employment.pay_summary", "a salary of ", " per annum", ("216,000.00 INR", 0)),
    ("employment.pay_summary", "a salary of $", "", ("INR 18,000.00 per month", 1)),
    ("offer.probation_months", "probation of ", " months", ("6", 0)),
    ("offer.probation_months", "probation of ", ".", ("6 months", 0)),
    ("offer.notice_period_days", "Notice: ", "", ("30 days", 0)),
])
def test_values_fit_the_words_around_them(key, before, after, expected):
    assert S.written(key, before, after, lambda k: VALUES.get(k, "")) == expected


def test_a_page_whose_rows_cannot_be_removed_says_not_applicable():
    words, y = [], 0
    for line in ("Date of Joining [DD/MM/YYYY]", "Annual CTC ₹[Amount]", "HRA ₹[Amount]", "Shift [Odd Thing]"):
        x = 10
        for w in line.split():
            words.append({"t": w, "x0": x, "y0": y, "x1": x + 8 * len(w), "y1": y + 10, "line": str(y)})
            x += 8 * len(w) + 5
        y += 20
    layout = {"kind": "pdf", "pages": [{"w": 600, "h": 800, "words": words}]}
    lines = [b["text"] for b in T._visual_lines(layout)]
    got = {s["before"]: O._assemble(s, O._slot_value(s, lambda k: VALUES.get(k, ""))) if not s["field"].startswith("ask:") else None
           for s in O.slots(layout, T.completed_mappings([], lines))}
    assert got == {"Date of Joining": "15 December 2026", "Annual CTC ₹": "₹216,000.00 per year", "HRA ₹": "Not applicable",
                   "Shift": None}, "a spot nothing in the letter names is typed on each offer"


def test_sending_waits_for_every_detail_and_names_them_all_at_once(world):
    from app.modules.hr.models import RecruitmentOffer
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True})
    v = _upload(world, data=_letter(extra_rows=[("Shift Pattern", "[Odd Thing]")]), name="Offer.docx").json()
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    cand, o = _ready_offer(world)
    offer = world.db.get(RecruitmentOffer, o["id"])
    offer.probation_months = None
    offer.position = "quality-focused QA team and grow as a Software Tester"
    world.db.commit()

    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert r.status_code == 409, r.text
    missing = r.json()["detail"]["missing_fields"]
    spot = next(k for k in missing if k.startswith("letter:"))
    assert {"offer.probation_months", "employment.position_title"} <= set(missing) and "odd-thing" in spot, missing
    assert "“Shift Pattern” in your offer letter" in r.json()["detail"]["message"]
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]
    assert set(missing) <= {g["key"] for g in gaps}, "the Offers page lists the same details before sending"

    # HR says what the unknown spot is, and fills in the rest: the letter goes, and both dates agree
    found = [{**m, "field": "__blank__"} if m["text"] == "[Odd Thing]" else m for m in v["draft"]["mappings"]]
    assert world.post("a_admin", f"{BASE}/edit").status_code == 200
    r = world.put("a_admin", f"{BASE}/draft/mappings", json={"mappings": found})
    assert r.status_code == 200, r.text
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    deadline = date.today() + timedelta(days=5)
    r = world.put("a_hr", f"/hr/recruitment/offers/{o['id']}", json={
        "probation_months": 6, "position": "Software Tester", "response_deadline": deadline.isoformat(), "work_location": "York"})
    assert r.status_code == 200, r.text
    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert r.status_code == 200, r.text
    world.db.expire_all()
    from app.modules.doc_templates.models import GeneratedDocument
    doc = world.db.get(GeneratedDocument, world.db.get(RecruitmentOffer, o["id"]).document_id)
    assert doc.due_by.date() == deadline, "“Please sign by” is the date the letter prints"


def test_a_passed_deadline_is_not_sent(world):
    from app.modules.hr.models import RecruitmentOffer
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    _upload(world, data=_letter(), name="Offer.docx")
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    _cand, o = _ready_offer(world)
    world.db.get(RecruitmentOffer, o["id"]).response_deadline = date.today() - timedelta(days=1)
    world.db.commit()
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]
    assert "offer.response_deadline" in {g["key"] for g in gaps}


def test_a_filled_in_samples_table_is_suggested_from_its_labels():
    blocks = [{"type": "table", "columns": ["Position", "QA Engineer"],
               "rows": [["Date of Joining", "12/12/2026"], ["Annual CTC", "₹12,00,000"], ["HRA", "₹1,00,000"], ["Notice Period", "30"]]}]
    found = {m["text"]: m["field"] for m in T.detect(blocks, [], keep_design=True)}
    assert found["QA Engineer"] == "employment.position_title" and found["12/12/2026"] == "employment.start_date"
    assert found["₹12,00,000"] == "offer.pay_annual" and "30" not in found


def test_a_sentence_in_a_cv_is_not_a_job_title():
    from app.modules.hr.cv_parser import _extract_position
    assert _extract_position("To join in a role - quality-focused QA team and grow as a Software Tester\nSoftware Tester\n") == "Software Tester"


def test_employer_details_come_from_the_organization_and_only_when_valid(world):
    """HR Admin BUG-1/6: what "Use my organization's details" fills in."""
    from app.modules.hr.models import Organization
    actor_org = world.db.query(Organization).order_by(Organization.id).first()
    actor_org.country, actor_org.tax_number = "United Kingdom", "GB123456789"
    world.db.commit()
    r = world.get("a_admin", "/hr/reference/employer-details")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["entity_country"], body["entity_id_type"], body["entity_tax_id"]) == ("GB", "vat", "GB123456789")
    actor_org.country, actor_org.tax_number = "United States", "12-3456789"
    world.db.commit()
    assert world.get("a_admin", "/hr/reference/employer-details").json()["entity_tax_id"] == "01234567", "the UK entity's own number"
    actor_org.country, actor_org.tax_number = "United Kingdom", "not a number"
    world.db.commit()
    assert world.get("a_admin", "/hr/reference/employer-details").json()["entity_tax_id"] == "01234567"
    assert world.get("a_emp", "/hr/reference/employer-details").status_code == 403
