"""Recruitment › Settings › "Your offer letter": an organisation uploads a sample letter, confirms which details are filled
in, previews it and uses it; every offer letter is then generated from its wording, filled from the offer and the candidate."""
import io

import pytest

from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import DocumentEvent, GeneratedDocument
from app.modules.hr import offer_letter_template as T

BASE = "/hr/recruitment/offer-letter-template"


@pytest.fixture(autouse=True)
def _no_word_converter(monkeypatch):
    """Word files are tested in their wording mode unless a test supplies a converter (servers may have none)."""
    from app.modules.hr import offer_letter_overlay as O
    monkeypatch.setattr(O, "docx_converter_available", lambda: False)


def _sample_docx() -> bytes:
    from docx import Document
    d = Document()
    for line in ("February 21, 2026", "Satti Harish Reddy", "301, Meghana Residency,", "Hyderabad, Telangana – 500091",
                 "INTERNSHIP OFFER LETTER", "Dear Satti Harish Reddy,",
                 "We are pleased to extend to you an offer from Tenant A Employer Ltd for the role of AI/ML Intern (Generative AI). "
                 "Your internship starts on March 2, 2026.",
                 "Your stipend is INR 25,000 per month.",
                 "+1-800-484-5574  info@zoikoindustries.com"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _upload(world, who="a_admin", data=None, name="Internship offer.docx"):
    return world.post(who, f"{BASE}/upload", files={"file": (name, data or _sample_docx(),
                                                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})


def _by_field(view):
    return {m["field"]: m["text"] for m in view["draft"]["mappings"]}


def test_uploading_a_sample_finds_its_details_and_suggests_fields(world):
    r = _upload(world)
    assert r.status_code == 200, r.text
    v = r.json()
    found = _by_field(v)
    assert found["candidate.full_name"] == "Satti Harish Reddy"
    assert "Meghana Residency" in found["candidate.postal_address"]
    assert found["document.date"] == "February 21, 2026" and found["employment.start_date"] == "March 2, 2026"
    assert found["employment.position_title"] == "AI/ML Intern (Generative AI)"
    assert found["employment.pay_summary"] == "INR 25,000 per month"
    assert "info@zoikoindustries.com" in found[T.REMOVE], "letterhead contact lines are offered for removal"
    assert v["active"] is None and v["can_edit"] is True
    assert {"key": "candidate.full_name", "label": "Candidate full name", "group": "Candidate"} in v["field_options"]


def test_only_hr_and_admins_set_it_up_and_other_files_are_refused(world):
    assert _upload(world, who="a_emp").status_code == 403
    assert world.get("a_emp", BASE).status_code == 403
    assert _upload(world, data=b"just text", name="letter.txt").status_code == 422
    assert _upload(world, data=b"\xd0\xcf\x11\xe0old", name="letter.doc").status_code == 422
    assert world.get("b_admin", BASE).json()["draft"] is None, "another organisation never sees the draft"


def test_the_preview_shows_fill_in_spots_and_never_the_sample_persons_details(world):
    _upload(world)
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "Priya Sharma" in html and "Data Analyst" in html and "INR 12,00,000 per year" in html, "an example candidate"
    assert "[" not in html.split("<body", 1)[1], "never a bracketed placeholder"
    assert "Satti Harish Reddy" not in html and "Meghana" not in html and "info@zoikoindustries.com" not in html
    assert "INTERNSHIP OFFER LETTER" in html


def test_a_letter_must_say_where_the_name_goes_and_mappings_are_validated(world):
    v = _upload(world).json()
    kept = [{**m, "field": ""} if m["field"] in ("candidate.full_name", "candidate.first_name") else m for m in v["draft"]["mappings"]]
    assert world.put("a_admin", f"{BASE}/draft/mappings", json={"mappings": kept}).status_code == 200
    r = world.post("a_admin", f"{BASE}/activate")
    assert r.status_code == 422 and "candidate's name" in r.text
    bad = world.put("a_admin", f"{BASE}/draft/mappings", json={"mappings": [{"text": "x y", "field": "candidate.salary_secret"}]})
    assert bad.status_code == 422
    # a person may add their own: replace "Hyderabad" (part of the address line) is ignored once the address is mapped
    extra = v["draft"]["mappings"] + [{"text": "internship", "field": "employment.employment_type_label"}]
    saved = world.put("a_admin", f"{BASE}/draft/mappings", json={"mappings": extra}).json()
    assert any(m["text"] == "internship" for m in saved["draft"]["mappings"])


def _issue_offer(world):
    from tests.doc_templates.test_dt_recruitment import _issue, _ready_offer
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    cand, o = _ready_offer(world)
    cand.location = "5 River Road, York"              # the organisation's letter prints the address: it must be there
    world.db.commit()
    letter, _token = _issue(world, o)
    return o, world.db.get(GeneratedDocument, letter["id"])


def test_offer_letters_are_generated_from_the_organisations_letter_filled_from_the_offer(world):
    _upload(world)
    act = world.post("a_admin", f"{BASE}/activate")
    assert act.status_code == 200, act.text
    v = act.json()
    assert v["draft"] is None and v["active"]["name"] == "Internship offer"
    assert {f["key"] for f in v["active"]["fields"]} >= {"candidate.full_name", "employment.position_title", "document.date"}

    o, doc = _issue_offer(world)
    text = " ".join(renderer.pdf_text(storage.get_store().get(doc.pdf_path)).split())
    assert "INTERNSHIP OFFER LETTER" in text and "Dear Casey Candidate" in text
    assert "role of Analyst" in text and "Tenant A Employer Ltd" in text
    assert "Satti Harish Reddy" not in text and "Meghana" not in text and "25,000" not in text
    ev = world.db.query(DocumentEvent).filter_by(document_id=doc.id, event_type="organisation_template").one()
    assert ev.detail["name"] == "Internship offer"
    readiness = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()
    wording = next(s for s in readiness["steps"] if s["key"] == "wording")
    assert "Internship offer" in wording["detail"]


def test_an_unsent_letter_follows_the_wording_in_use_and_stopping_returns_to_the_standard_letter(world):
    from tests.doc_templates.test_dt_recruitment import _candidate, _offer
    from tests.doc_templates.p2_support import activate, signatory
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    signatory(world)
    activate(world.db, "HR-HIR-011")
    activate(world.db, "HR-HIR-019")
    o = _offer(world, _candidate(world))
    assert world.post("a_admin", f"/hr/recruitment/offers/{o['id']}/approve", json={"comment": "ok"}).status_code == 200
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter").status_code == 201
    first = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"]

    _upload(world)
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    second = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"]
    assert second != first, "the standard-wording letter (never sent) is replaced by one in the organisation's wording"
    html = world.get("a_hr", f"/hr/generated-documents/{second}/preview").json()["html"]
    assert "INTERNSHIP OFFER LETTER" in html

    assert world.delete("a_admin", f"{BASE}/active").json()["active"] is None
    third = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"]
    assert third != second
    assert "INTERNSHIP OFFER LETTER" not in world.get("a_hr", f"/hr/generated-documents/{third}/preview").json()["html"]


def test_the_letter_in_use_can_be_reopened_to_change_its_fields(world):
    _upload(world)
    world.post("a_admin", f"{BASE}/activate")
    v = world.post("a_admin", f"{BASE}/edit").json()
    assert v["active"] is not None and v["draft"] is not None, "the letter stays in use while it is edited"
    assert _by_field(v)["candidate.full_name"] == "Satti Harish Reddy"
    assert world.delete("a_admin", f"{BASE}/draft").json()["draft"] is None


@pytest.mark.parametrize("blocks,expected", [
    ([{"type": "paragraph", "text": "Dear Ann Lee, welcome Ann Lee."}], "Dear {{candidate.full_name}}, welcome {{candidate.full_name}}."),
])
def test_mapping_replaces_every_occurrence(blocks, expected):
    out = T.apply_mapping(blocks, [{"text": "Ann Lee", "field": "candidate.full_name"}])
    assert out[0]["text"] == expected


# ── a photo or screenshot of the letter ──────────────────────────────────────────────────────────────────────────────
OCR_TEXT = """ZOiKO
INDUSTRIES

February 21, 2026

Satti Harish Reddy
301, Meghana Residency,
Hyderabad, Telangana 500091,
India

INTERNSHIP OFFER LETTER

Dear Satti Harish Reddy,

We are pleased to extend to you an offer from Tenant A Employer Ltd for the role of AI/ML Intern (Generative AI).

+1-800-484-5574

a | info@zoikoindustries.com www.zoikoindustries.com

9 | 17, 2nd floor, 7th Main Road, Bengaluru (560038), India
"""


def _png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, "PNG")
    return buf.getvalue()


def test_a_picture_of_the_letter_is_read_and_its_letterhead_lines_are_offered_for_removal(world, monkeypatch):
    from app.modules.hr import docs_setup
    monkeypatch.setattr(docs_setup, "ocr_image", lambda data: OCR_TEXT)
    r = _upload(world, data=_png(), name="offer.png")
    assert r.status_code == 200, r.text
    v = r.json()
    found = _by_field(v)
    assert found["candidate.full_name"] == "Satti Harish Reddy" and found["document.date"] == "February 21, 2026"
    removed = [m["text"] for m in v["draft"]["mappings"] if m["field"] == T.REMOVE]
    assert {"ZOiKO", "INDUSTRIES"} <= set(removed), "the logo read as text sits above the date"
    assert any(t.startswith("9 | 17, 2nd floor") for t in removed), "the footer address next to its icon"
    assert any("read from a picture" in w for w in v["draft"]["warnings"])
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "INTERNSHIP OFFER LETTER" in html and "ZOiKO" not in html and "Indiranagar" not in html and "2nd floor" not in html


def test_a_picture_is_refused_clearly_when_text_recognition_is_not_installed(world, monkeypatch):
    from app.modules.hr import docs_setup

    def no_ocr(data):
        raise RuntimeError("OCR is not available on this server: Tesseract is not installed.")
    monkeypatch.setattr(docs_setup, "ocr_image", no_ocr)
    r = _upload(world, data=_png(), name="offer.jpg")
    assert r.status_code == 422 and "Word (.docx) or PDF" in r.text


# ── a PDF (or picture) template keeps its design: only the details are redrawn ──────────────────────────────────────
def _sample_pdf() -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFillColorRGB(0.11, 0.30, 0.48)                     # the template's own design: a navy band and a pale panel
    c.rect(0, 800, 595, 42, stroke=0, fill=1)
    c.setFillColorRGB(0.85, 0.92, 0.98)
    c.rect(60, 300, 470, 300, stroke=0, fill=1)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 11)
    y = 740
    for line in ("February 21, 2026", "", "Satti Harish Reddy", "301, Meghana Residency,", "Hyderabad, Telangana 500091,", "India", "",
                 "INTERNSHIP OFFER LETTER", "", "Dear Satti Harish Reddy,", "",
                 "We are pleased to extend to you an offer for the role of AI/ML Intern (Generative AI).",
                 "This offer is contingent upon background verification."):
        if line:
            c.drawString(72, y, line)
        y -= 16
    c.save()
    return buf.getvalue()


def test_a_pdf_template_keeps_its_design_and_only_the_details_change(world):
    import fitz
    v = _upload(world, data=_sample_pdf(), name="Zoiko offer.pdf").json()
    assert v["draft"]["mode"] == "keep_design"
    assert T.REMOVE not in {o["key"] for o in v["field_options"]}, "nothing is removed from a kept design"
    found = _by_field(v)
    assert found["candidate.full_name"] == "Satti Harish Reddy" and found["employment.position_title"] == "AI/ML Intern (Generative AI)"
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "data:image/jpeg;base64," in html, "the preview shows the template's own page"
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200

    _o, doc = _issue_offer(world)
    pdf = storage.get_store().get(doc.pdf_path)
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    text = " ".join(page.get_text().split())
    words = page.get_text("words")

    def on_line_of(anchor, word):
        ys = [w[3] for w in words if w[4] == anchor]
        return any(abs(w[3] - y) < 3 for w in words if w[4] == word for y in ys)
    assert on_line_of("Dear", "Candidate,"), "the name is redrawn after “Dear” and its comma kept"
    assert on_line_of("of", "Analyst."), "the role is redrawn in its sentence, full stop kept"
    assert "INTERNSHIP OFFER LETTER" in text and "background verification" in text
    assert "Satti" not in text and "Meghana" not in text and "AI/ML" not in text, "the sample person's details are gone"
    fills = {tuple(round(x, 2) for x in d["fill"]) for d in page.get_drawings() if d.get("fill")}
    assert (0.11, 0.3, 0.48) in fills and (0.85, 0.92, 0.98) in fills, "the template's background is untouched"
    assert "data:image/jpeg;base64," in storage.get_store().get(doc.rendered_html_path).decode()


def test_overlapping_details_and_glued_punctuation():
    from app.modules.hr import offer_letter_overlay as O
    words = [{"t": t, "x0": i * 50, "y0": 0, "x1": i * 50 + 40, "y1": 12, "line": "1"}
             for i, t in enumerate(["offer", "from", "Zoiko", "Industries", "Pvt.", "Limited", "(hereafter)"])]
    words += [{"t": t, "x0": i * 50, "y0": 20, "x1": i * 50 + 40, "y1": 32, "line": "2"}
              for i, t in enumerate(["Dear", "Satti", "Reddy,"])]
    layout = {"kind": "pdf", "pages": [{"w": 595, "h": 842, "words": words}]}
    got = O.slots(layout, [{"text": "Zoiko Industries", "field": "employer.trading_name"},
                           {"text": "Zoiko Industries Pvt. Limited", "field": "employer.legal_name"},
                           {"text": "Satti Reddy", "field": "candidate.full_name"}])
    assert [s["field"] for s in got] == ["employer.legal_name", "candidate.full_name"], "the longer detail wins its words"
    assert got[0]["suffix"] == "(hereafter)" and got[1]["suffix"] == "," and got[1]["glue"] is True
    assert O._assemble(got[1], "Casey Candidate") == "Casey Candidate,"



# ── a Word template with placeholders keeps its own design (filled in the file itself, then converted) ──────────────
def _placeholder_docx() -> bytes:
    from docx import Document
    d = Document()
    d.sections[0].header.paragraphs[0].text = "ACME HEADER"
    for line in ("EMPLOYMENT OFFER LETTER", "Date: [Date of Issue]", "Candidate: [Candidate Full Name]",
                 "Address: [Candidate Address]", "Dear [Candidate First Name],",
                 "This letter sets out the terms for the position of [Job Title], starting on [Start Date].",
                 "Please sign and return it to [Recruiter / HR Contact] by [Date].", "[Authorised Signatory Name]", "[Title]",
                 "Our motto: [Odd Thing]"):
        p = d.add_paragraph()
        p.add_run(line).bold = line.startswith("EMPLOYMENT")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_placeholders_are_recognised_by_their_labels():
    assert T.field_for_label("Candidate First Name") == "candidate.first_name"
    assert T.field_for_label("Candidate Full Name") == "candidate.full_name"
    assert T.field_for_label("Job Title") == "employment.position_title"
    assert T.field_for_label("Title") == "employer.signatory_title"
    assert T.field_for_label("Date", "return it to HR by ") == "offer.response_deadline"
    assert T.field_for_label("Date of Issue") == "document.date"
    assert T.field_for_label("Favourite colour") == ""
    found = {m["text"]: m["field"] for m in T.detect([{"type": "paragraph", "text": "Dear [Candidate First Name], see [Odd Thing]."}], [])}
    assert found == {"[Candidate First Name]": "candidate.first_name", "[Odd Thing]": ""}


def test_a_word_template_is_filled_in_the_file_and_keeps_its_design(world, monkeypatch):
    import docx
    from app.modules.hr import offer_letter_overlay as O
    converted = []

    def fake_pdf(data: bytes) -> bytes:                       # stands in for LibreOffice / Word: keeps the filled file
        converted.append(data)
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        for i, p in enumerate(docx.Document(io.BytesIO(data)).paragraphs):
            c.drawString(40, 800 - i * 14, p.text)
        c.save()
        return buf.getvalue()
    monkeypatch.setattr(O, "docx_converter_available", lambda: True)
    monkeypatch.setattr(O, "docx_to_pdf", fake_pdf)

    v = _upload(world, data=_placeholder_docx(), name="Acme offer.docx").json()
    assert v["draft"]["mode"] == "keep_design"
    found = _by_field(v)
    assert found["candidate.first_name"] == "[Candidate First Name]" and found["offer.response_deadline"] == "[Date]"
    assert not any("letterhead" in w for w in v["draft"]["warnings"]), "the file's own header is kept, not replaced"
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    _o, doc = _issue_offer(world)

    filled = docx.Document(io.BytesIO(converted[-1]))
    text = " | ".join(p.text for p in filled.paragraphs)
    assert "Dear Casey," in text and "position of Analyst," in text and "Candidate: Casey Candidate" in text
    assert "[" not in text and "]" not in text, "no placeholder is ever printed"
    assert "Odd Thing" not in text and "Our motto" not in text, "a placeholder naming no detail is removed (and its bare label)"
    assert "Address: 5 River Road, York" in text
    assert filled.sections[0].header.paragraphs[0].text == "ACME HEADER", "the file's own header stays"
    assert filled.paragraphs[0].runs[0].bold, "formatting is kept"
    assert "data:image/jpeg;base64," in storage.get_store().get(doc.rendered_html_path).decode()



def test_a_label_left_empty_is_dropped_from_a_word_letter():
    import docx
    from app.modules.hr import offer_letter_overlay as O
    filled = docx.Document(io.BytesIO(O.render_docx(_placeholder_docx(), [{"text": "[Candidate Address]", "field": "candidate.postal_address"}],
                                                    lambda k: "" if k == "candidate.postal_address" else "X")))
    text = " | ".join(p.text for p in filled.paragraphs)
    assert "Address:" not in text and "[" not in text


def test_the_organisations_letter_is_never_sent_with_a_detail_missing(world):
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True}).status_code == 200
    _upload(world)
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    cand, o = _ready_offer(world)
    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "OFFER_INFORMATION_MISSING" and detail["missing_fields"] == ["candidate.postal_address"]
    assert "candidate postal address" in detail["message"]
    gaps = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["missing_details"]
    assert [(g["key"], g["level"]) for g in gaps] == [("candidate.postal_address", "required")], "pay and signatory are not false gaps"
    cand.location = "5 River Road, York"
    world.db.commit()
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send").status_code == 200
