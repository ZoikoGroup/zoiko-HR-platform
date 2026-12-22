"""An uploaded placeholder template ("[Company Address]", "[Percentage]% of your base salary", "[monthly / bi-weekly]"):
each spot is read for what it is, the spots no detail fills are typed on the offer (or once for every letter), and the
letter is drawn with every paragraph set again around its new words: nothing overlaps, shrinks or runs off the page."""
import io
from datetime import date, timedelta

import fitz
import pytest

from app.modules.doc_templates import storage
from app.modules.hr import offer_letter_overlay as O
from app.modules.hr import offer_letter_spots as S
from app.modules.hr import offer_letter_template as T
from tests.doc_templates.test_dt_offer_letter_template import BASE, _upload

BODY = ("We have spent a great deal of time looking for someone who does not just meet the bar, but raises it. After speaking "
        "with you, the team is excited to invite you to join our company as our next [Job Title] in the [Department Name] team.")


def _rockstar_pdf() -> bytes:
    """A letter like the one a browser saves from a template: a right-aligned company block, label/value rows, a paragraph
    whose placeholder runs over a line end, a table cell of several lines and bullets."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFont("Helvetica-Bold", 20)
    c.drawString(51, h - 70, "ROCKSTAR ORG")
    c.setFont("Helvetica", 9)
    c.drawRightString(544, h - 72, "[Company Street Address, City, State, Zip Code]")
    c.drawRightString(544, h - 84, "[Company Website] | [HR Email Address]")
    c.setLineWidth(2.5)
    c.line(51, h - 96, 544, h - 96)
    y = h - 126
    for label, value in (("Date:", "December 22, 2026"), ("Candidate Name:", "[Candidate Full Name]"),
                         ("Address:", "[Candidate Address]"), ("Email:", "[Candidate Email]")):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(51, y, label)
        c.setFont("Helvetica", 10)
        c.drawString(149, y, value)
        y -= 18
    c.setFont("Helvetica", 10.5)
    y -= 20
    c.drawString(51, y, "Dear [Candidate First Name],")
    y -= 26
    for line in _wrap(BODY, "Helvetica", 10.5, 493):
        c.drawString(51, y, line)
        y -= 16
    y -= 10
    c.drawString(51, y, "You will be reporting directly to [Manager Name], [Manager Title], starting on [Start Date].")
    y -= 30
    c.setFont("Helvetica", 9.8)
    cell = ("[Currency & Amount] per year, paid on a [monthly / bi-weekly] schedule and subject to standard tax deductions. "
            "Eligible for a bonus of up to [Percentage]% of your base salary.")
    c.drawString(59, y, "Base Salary")
    for line in _wrap(cell, "Helvetica", 9.8, 346):
        c.drawString(182, y, line)
        y -= 15
    c.line(51, y + 6, 544, y + 6)
    y -= 20
    c.setFont("Helvetica", 10.5)
    for line in ("Time Off: [Number] days of paid vacation annually.",
                 "Gear & Setup: A dedicated home-office/equipment stipend of [Amount] for your tools.",
                 "Growth: Annual learning and development budget of [Amount] for courses."):
        c.drawString(65, y, line)
        y -= 20
    y -= 10
    c.drawString(51, y, "To accept, please sign and return this letter via [DocuSign / email reply to HR] by that date.")
    y -= 16
    c.drawString(51, y, "Questions? Reach out directly at [Your Email] or [Your Phone Number].")
    y -= 30
    c.drawString(51, y, "Best regards,")
    c.drawString(51, y - 30, "[Your Name]")
    c.drawString(51, y - 44, "[Your Title], Rockstar Org")
    c.save()
    return buf.getvalue()


def _small_pdf() -> bytes:
    """A short placeholder letter: the candidate's name and role, and spots that no detail of an offer fills."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 10.5)
    y = A4[1] - 90
    for line in ("OFFER OF EMPLOYMENT", "Dear [Candidate Full Name],",
                 "We are pleased to offer you the position of [Job Title], paid on a [monthly / bi-weekly] schedule.",
                 "You are eligible for a bonus of up to [Percentage]% of your base salary.",
                 "Please return this letter via [DocuSign / email reply to HR] by that date."):
        c.drawString(51, y, line)
        y -= 22
    c.save()
    return buf.getvalue()


def _wrap(text, font, size, width):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and stringWidth(trial, font, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur]


def _template(data: bytes) -> dict:
    layout = T._layout_of("pdf", data)
    source = T._visual_lines(layout)
    mappings = [{k: v for k, v in m.items() if k != "paragraphs"} for m in T.detect(source, [], keep_design=True)]
    return {"kind": "pdf", "mode": "keep_design", "original_key": "mem", "layout": layout, "blocks": source,
            "mappings": T._with_company(mappings, T._company_lines("pdf", data, source), [])}


def test_a_templates_placeholders_are_read_for_what_they_are():
    found = {m["text"]: m["field"] for m in _template(_rockstar_pdf())["mappings"]}
    assert found["[Company Street Address, City, State, Zip Code]"] == "employer.registered_address", "never the candidate's"
    assert found["[Company Website]"] == "employer.website" and found["[HR Email Address]"] == "employer.hr_contact_email"
    assert found["[Your Email]"] == "employer.hr_contact_email" and found["[Your Phone Number]"] == "employer.phone"
    assert found["[Your Name]"] == "employer.signatory_name" and found["[Your Title]"] == "employer.signatory_title"
    assert found["[Manager Title]"] == "employment.manager_title"
    assert found["[DocuSign / email reply to HR]"] == "" and found["[monthly / bi-weekly]"] == ""
    assert "Candidate Name" not in found, "a label of the recipient block is never the candidate's name"
    assert not any("[" in t and not t.startswith("[") for t in found), "no detail is made of a placeholder and its neighbours"
    assert T.field_for_label("Full-time / Part-time") == "employment.employment_type_label"
    assert T.field_for_label("Recruiter / HR Contact") == "employer.hr_contact_name", "two names of one detail"
    assert T.field_for_label("Candidate Phone") == "", "the candidate's phone is never the company's"
    assert T.field_for_label("Country") == "employment.work_country_name"
    assert T.choices_in("monthly / bi-weekly") == ["monthly", "bi-weekly"] and T.choices_in("DD/MM/YYYY") == []


def test_each_spot_nothing_fills_is_listed_once_in_its_sentence():
    t = _template(_rockstar_pdf())
    spots = [s for s in T.letter_spots(t) if s["field"].startswith(S.ASK)]
    owns = [s["own"] for s in spots]
    assert owns.count("Amount") == 2, "the equipment stipend and the learning budget are two spots, and neither is the salary"
    assert {"monthly / bi-weekly", "Percentage", "Number", "DocuSign / email reply to HR"} <= set(owns)
    keys = [s["key"] for s in spots]
    assert len(keys) == len(set(keys)), "every spot has its own key"
    choice = next(s for s in spots if s["own"] == "monthly / bi-weekly")
    assert choice["choices"] == ["monthly", "bi-weekly"] and "paid on a [monthly / bi-weekly] schedule" in choice["snippet"]
    pay = [s for s in T.letter_spots(t) if s["own"] == "Currency & Amount"]
    assert pay and pay[0]["field"] in S.PAY, "the salary's own spot is still the pay"


def _render(t: dict, data: bytes, values: dict, monkeypatch) -> fitz.Page:
    monkeypatch.setattr(T, "_original", lambda tt, key="original_key": data)
    pdf, _html = T._render_kept_design(t, lambda k: values.get(k, ""), "Offer letter")
    return fitz.open(stream=pdf, filetype="pdf")[0]


VALUES = {"candidate.full_name": "Ravuri Rugvedh", "candidate.first_name": "Ravuri", "candidate.email": "ravuri@example.com",
          "candidate.postal_address": "Flat 12B, Lake View Apartments, Banjara Hills, Hyderabad 500034",
          "employment.position_title": "Full-Stack Developer (Platform)", "employment.department": "Management",
          "employment.manager_name": "Rugvedh Ravuri", "employment.manager_title": "Engineering Manager",
          "employment.start_date": "22 December 2026", "document.date": "22 December 2026",
          "employment.pay_summary": "7,20,000.00 INR per year", "offer.pay_annual": "7,20,000.00 INR per year",
          "employer.registered_address": "Plot 12, HITEC City, Hyderabad, Telangana 500081",
          "employer.website": "www.rockstar.example.com", "employer.hr_contact_email": "hr@rockstar.example.com",
          "employer.phone": "+91 90000 00000", "employer.signatory_name": "Asha Rao", "employer.signatory_title": "CEO"}


def _overlaps(page) -> list:
    words = page.get_text("words")
    bad = []
    for i, a in enumerate(words):
        for b in words[i + 1:]:
            ix = min(a[2], b[2]) - max(a[0], b[0])
            iy = min(a[3], b[3]) - max(a[1], b[1])
            if ix > 1.0 and iy > 2.0:
                bad.append((a[4], b[4]))
    return bad


def _reading_text(page) -> str:
    """The page's words in reading order: lines top to bottom (words sharing a baseline), each left to right.
    get_text(sort=True) is not used: PyMuPDF 2.x splits words ("Anal yst") when redrawn lines sit beside the template's."""
    lines: list[list] = []
    for w in sorted(page.get_text("words"), key=lambda w: (w[3], w[0])):
        if lines and abs(lines[-1][0][3] - w[3]) < 2.0:
            lines[-1].append(w)
        else:
            lines.append([w])
    return " ".join(" ".join(w[4] for w in sorted(line, key=lambda w: w[0])) for line in lines)


def test_the_letter_is_set_again_around_its_new_words(monkeypatch):
    data = _rockstar_pdf()
    t = _template(data)
    typed = {s["key"]: {"Percentage": "10", "Number": "24", "Amount": "INR 50,000"}.get(s["own"], (s["choices"] or ["x"])[0])
             for s in T.letter_spots(t) if s["field"].startswith(S.ASK)}
    page = _render(t, data, {**VALUES, "offer.letter_values": __import__("json").dumps(typed)}, monkeypatch)
    text = _reading_text(page)
    assert "[" not in text, "no placeholder is left"
    assert "join our company as our next Full-Stack Developer (Platform) in the Management team" in text, \
        "a value that runs over the line end moves the words after it along"
    assert "paid on a monthly schedule" in text and "up to 10% of your base salary" in text
    assert "stipend of INR 50,000 for your tools" in text and "7,20,000.00 INR per year" in text
    assert "Rugvedh Ravuri, Engineering Manager, starting on 22 December 2026" in text
    assert "Candidate Name:" in text and "Ravuri Rugvedh" in text, "the labels stay, the values sit beside them"
    assert "Plot 12, HITEC City" in text and "hr@rockstar.example.com" in text
    assert not _overlaps(page), _overlaps(page)
    words = page.get_text("words")
    assert max(w[2] for w in words) <= 545, "nothing runs past the right margin"
    sizes = {round(s["size"], 1) for b in page.get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]
             if "Developer" in s["text"]}
    assert sizes and min(sizes) >= 9.5, f"the role is drawn at the paragraph's size, not squeezed: {sizes}"
    right = [w for w in words if w[4] == "500081"]
    assert right and abs(right[0][2] - 544) < 1.5, "a right-aligned line stays flush right"


def test_hr_types_the_spots_on_the_offer_and_the_letter_is_made_with_them(world):
    from app.modules.doc_templates.models import GeneratedDocument
    from app.modules.hr.models import RecruitmentOffer
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True})
    r = _upload(world, data=_small_pdf(), name="Offer Letter.pdf")
    assert r.status_code == 200, r.text
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    _cand, o = _ready_offer(world)
    offer = world.db.get(RecruitmentOffer, o["id"])
    offer.response_deadline = date.today() + timedelta(days=5)
    world.db.commit()

    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]
    spots = [g for g in gaps if g.get("action") == "letter_value"]
    assert spots and all(g["spot"]["key"] and g["spot"]["snippet"] for g in spots), "each is typed in where it is listed"
    assert len({g["key"] for g in spots}) == len(spots)
    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert r.status_code == 409 and any(k.startswith("letter:") for k in r.json()["detail"]["missing_fields"])

    bad = world.put("a_hr", f"/hr/recruitment/offers/{o['id']}/letter-values", json={"values": {"not|a|spot": "x"}})
    assert bad.status_code == 422
    values = {g["spot"]["key"]: (g["spot"]["choices"] or ["12"])[0] for g in spots}
    frequency = next(g["spot"]["key"] for g in spots if g["spot"]["own"] == "monthly / bi-weekly")
    r = world.put("b_admin", f"/hr/recruitment/offers/{o['id']}/letter-values", json={"values": values})
    assert r.status_code in (403, 404), "another organisation never fills in this offer"
    r = world.put("a_admin", f"/hr/recruitment/offers/{o['id']}/letter-values", json={"values": values, "every_offer": [frequency]})
    assert r.status_code == 200, r.text
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]
    assert not [g for g in gaps if g.get("action") == "letter_value"], gaps
    settings = world.get("a_admin", BASE).json()["active"]["spots"]
    assert next(s for s in settings if s["key"] == frequency)["fixed"] == "monthly", "the same words in every letter"

    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert r.status_code == 200, r.text
    world.db.expire_all()
    doc = world.db.get(GeneratedDocument, world.db.get(RecruitmentOffer, o["id"]).document_id)
    text = _reading_text(fitz.open(stream=storage.get_store().get(doc.pdf_path), filetype="pdf")[0])
    assert "paid on a monthly schedule" in text and "via DocuSign by that date" in text
    assert "[" not in text

    # the next offer only types what is particular to it: the pay frequency is the organisation's own words now
    _c2, o2 = _ready_offer(world)
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o2['id']}/letter/readiness").json()["missing_details"]
    left = {g["spot"]["key"] for g in gaps if g.get("action") == "letter_value"}
    assert frequency not in left and left, left
    r = world.put("a_admin", f"{BASE}/spots", json={"spots": {frequency: ""}})
    assert r.status_code == 200, r.text
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o2['id']}/letter/readiness").json()["missing_details"]
    assert frequency in {g["spot"]["key"] for g in gaps if g.get("action") == "letter_value"}, "back to each offer"
    assert world.put("a_admin", f"{BASE}/spots", json={"spots": {frequency: "text:"}}).status_code == 422


def test_a_template_stored_with_the_old_suggestions_is_read_with_the_current_ones():
    stored = [{"text": "[Company Street Address, City]", "field": "candidate.postal_address", "why": "A placeholder in your template."},
              {"text": "[Your Name]", "field": "candidate.full_name", "why": "A placeholder in your template."},
              {"text": "[Date]", "field": "offer.response_deadline", "why": "A placeholder in your template."},
              {"text": "[Odd]", "field": "employer.phone", "why": "A placeholder in your template.", "chosen": True},
              {"text": "Candidate Name", "field": "candidate.full_name", "why": "The first line of the recipient block."},
              {"text": "[Candidate Full Name], Address:, [Candidate Address]", "field": "candidate.postal_address",
               "why": "The recipient's address lines."}]
    got = {m["text"]: m["field"] for m in T.current_suggestions(stored)}
    assert got == {"[Company Street Address, City]": "employer.registered_address", "[Your Name]": "employer.signatory_name",
                   "[Date]": "offer.response_deadline", "[Odd]": "employer.phone"}


@pytest.mark.parametrize("before,expected", [("Your annual salary will be ", True), ("equipment stipend of ", False),
                                             ("learning budget of ", False), ("Monthly stipend: ", True)])
def test_a_bare_amount_is_the_pay_only_when_its_sentence_says_so(before, expected):
    assert S.about_pay(before) is expected
