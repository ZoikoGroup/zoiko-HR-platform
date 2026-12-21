"""Recruitment › Settings › "Your offer letter": an organisation uploads a sample letter, confirms which details are filled
in, previews it and uses it; every offer letter is then generated from its wording, filled from the offer and the candidate."""
import io

import pytest

from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import DocumentEvent, GeneratedDocument
from app.modules.hr import offer_letter_template as T

BASE = "/hr/recruitment/offer-letter-template"


def _text_pdf(data: bytes) -> bytes:
    """Stands in for LibreOffice / Word: a PDF of the Word file's paragraphs (one line each), so its text can be read."""
    import docx
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i, p in enumerate(docx.Document(io.BytesIO(data)).paragraphs):
        c.drawString(40, 800 - i * 14, p.text)
    c.save()
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _word_converter(monkeypatch):
    """Only the uploaded letter's own design is used (2026-12-02): Word files need a converter, supplied here."""
    from app.modules.hr import offer_letter_overlay as O
    monkeypatch.setattr(O, "docx_converter_available", lambda: True)
    monkeypatch.setattr(O, "docx_to_pdf", _text_pdf)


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
    assert T.REMOVE not in found, "the letter is kept exactly as designed: its own letterhead lines stay"
    assert v["draft"]["mode"] == "keep_design"
    assert v["active"] is None and v["can_edit"] is True
    assert {"key": "candidate.full_name", "label": "Candidate full name", "group": "Candidate"} in v["field_options"]


def test_only_hr_and_admins_set_it_up_and_other_files_are_refused(world):
    assert _upload(world, who="a_emp").status_code == 403
    assert world.get("a_emp", BASE).status_code == 403
    assert _upload(world, data=b"just text", name="letter.txt").status_code == 422
    assert _upload(world, data=b"\xd0\xcf\x11\xe0old", name="letter.doc").status_code == 422
    assert world.get("b_admin", BASE).json()["draft"] is None, "another organisation never sees the draft"


def test_the_preview_shows_fill_in_spots_and_never_the_sample_persons_details(world, monkeypatch):
    from app.modules.hr import offer_letter_overlay as O
    filled = []
    monkeypatch.setattr(O, "docx_to_pdf", lambda data: (filled.append(data), _text_pdf(data))[1])
    _upload(world)
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "data:image/jpeg;base64," in html and 'data-zhr-letterhead' not in html, "the uploaded design, not the letterhead"
    import docx
    text = " | ".join(p.text for p in docx.Document(io.BytesIO(filled[-1])).paragraphs)
    assert "Priya Sharma" in text and "Data Analyst" in text, "an example candidate"
    assert "[" not in text, "never a bracketed placeholder"
    assert "Satti Harish Reddy" not in text and "Meghana" not in text
    assert "INTERNSHIP OFFER LETTER" in text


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
    from app.modules.doc_templates.models import GeneratedDocument
    made = world.db.get(GeneratedDocument, second)
    assert "INTERNSHIP OFFER LETTER" in renderer.pdf_text(storage.get_store().get(made.pdf_path))
    assert "data:image/jpeg;base64," in storage.get_store().get(made.rendered_html_path).decode(), "on the uploaded design"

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


def _layout_of_text(text: str) -> dict:
    """The page layout text recognition would give for these lines (one word box after another, one line per row)."""
    words = []
    for row, line in enumerate(text.splitlines()):
        x = 20
        for w in line.split():
            words.append({"t": w, "x0": x, "y0": 20 + row * 22, "x1": x + 9 * len(w), "y1": 36 + row * 22, "line": f"1-1-{row}"})
            x += 9 * len(w) + 8
    return {"kind": "image", "pages": [{"w": 900, "h": 40 + 22 * len(text.splitlines()), "words": words}]}


def test_a_picture_of_the_letter_is_read_and_kept_as_designed(world, monkeypatch):
    from PIL import Image
    from app.modules.hr import docs_setup, offer_letter_overlay as O
    monkeypatch.setattr(docs_setup, "ocr_image", lambda data: OCR_TEXT)
    monkeypatch.setattr(O, "layout_from_image", lambda data: _layout_of_text(OCR_TEXT))
    buf = io.BytesIO()
    Image.new("RGB", (900, 40 + 22 * len(OCR_TEXT.splitlines())), "white").save(buf, "PNG")
    r = _upload(world, data=buf.getvalue(), name="offer.png")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["draft"]["mode"] == "keep_design" and v["draft"]["kind"] == "image"
    found = _by_field(v)
    assert found["candidate.full_name"] == "Satti Harish Reddy" and found["document.date"] == "February 21, 2026"
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "data:image/jpeg;base64," in html and 'data-zhr-letterhead' not in html, "the picture itself, not the letterhead"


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
    assert [(g["key"], g["level"]) for g in gaps if g["level"] == "required"] == [("candidate.postal_address", "required")], \
        "pay and signatory are not false gaps"
    assert {g["key"] for g in gaps if g["level"] != "required"} <= {"employer.phone", "employer.email"}, \
        "the company's contacts the letter prints are recommended (Company Profile), never a reason to hold it back"
    cand.location = "5 River Road, York"
    world.db.commit()
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send").status_code == 200


def test_a_word_file_keeps_its_design_without_libreoffice_or_word(world, monkeypatch):
    """Servers have neither LibreOffice nor Microsoft Word: the built-in drawing keeps a Word letter's design."""
    from app.modules.hr import docx_pdf, offer_letter_overlay as O, onboarding_docx_master as M
    monkeypatch.setattr(M, "available", lambda: False)
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    monkeypatch.setattr(O, "docx_to_pdf", lambda data: docx_pdf.to_pdf(data))
    r = _upload(world)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["draft"]["mode"] == "keep_design" and v["draft"]["kind"] == "docx"
    assert _by_field(v)["candidate.full_name"] == "Satti Harish Reddy"
    html = world.get("a_admin", f"{BASE}/preview").json()["html"]
    assert "data:image/jpeg;base64," in html and "data-zhr-letterhead" not in html, "drawn on the Word file's own design"


def test_the_built_in_word_drawing_keeps_header_footer_and_placed_pictures():
    import fitz
    from docx import Document
    from docx.shared import Cm
    from app.modules.hr import docx_pdf
    from PIL import Image
    d = Document()
    logo = io.BytesIO()
    Image.new("RGB", (80, 40), (6, 80, 141)).save(logo, "PNG")
    d.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(logo.getvalue()), width=Cm(3))
    d.sections[0].footer.paragraphs[0].text = "www.acme.example | hr@acme.example"
    d.add_paragraph("Dear Priya Sharma,")
    d.add_paragraph("Your stipend is INR 25,000 per month.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Manager", "Anita Rao"
    buf = io.BytesIO()
    d.save(buf)
    pdf = docx_pdf.to_pdf(buf.getvalue())
    assert pdf, "drawn"
    doc = fitz.open("pdf", pdf)
    text = " ".join(doc[0].get_text().split())
    assert "Dear Priya Sharma," in text and "INR 25,000" in text and "Anita Rao" in text
    assert "www.acme.example" in text, "the footer is on the page"
    footer_y = next(b[3] for b in doc[0].get_text("blocks") if "acme.example" in b[4])
    assert footer_y > doc[0].rect.height * 0.85, "near the bottom, where Word puts it"
    assert doc[0].get_images(), "the header logo is drawn"


def test_a_letter_already_made_on_the_standard_letterhead_is_remade_on_the_uploaded_design(world):
    from app.modules.doc_templates.models import GeneratedDocument
    from tests.doc_templates.test_dt_recruitment import _candidate, _offer
    from tests.doc_templates.p2_support import activate, signatory
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    signatory(world)
    activate(world.db, "HR-HIR-011")
    activate(world.db, "HR-HIR-019")
    _upload(world)
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    o = _offer(world, _candidate(world))
    assert world.post("a_admin", f"/hr/recruitment/offers/{o['id']}/approve", json={"comment": "ok"}).status_code == 200
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter").status_code == 201
    first = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"]
    doc = world.db.get(GeneratedDocument, first)
    assert "data:image/jpeg;base64," in storage.get_store().get(doc.rendered_html_path).decode(), "made on the uploaded design"

    # a letter made on the standard letterhead (as before this fix) and never sent is replaced when the offer is opened
    from app.core.cache_middleware import invalidate_org_reads
    from app.modules.doc_templates import letterhead_design
    doc.rendered_html_path = storage.get_store().put(doc.organization_id, "old-letter.html",
                                                     f'<div {letterhead_design.HTML_MARK}>old</div>'.encode(),
                                                     encrypt=bool(doc.files_encrypted))
    world.db.commit()
    # changed straight in the database, not through the API: the cached offer reads (Redis, as in CI) must not answer
    invalidate_org_reads(doc.organization_id, "/hr/recruitment")
    second = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"]
    assert second != first
    redone = world.db.get(GeneratedDocument, second)
    assert "data:image/jpeg;base64," in storage.get_store().get(redone.rendered_html_path).decode()


def test_blank_lines_are_filled_from_their_labels_and_signing_lines_are_left():
    m = {x["text"]: x["field"] for x in T.completed_mappings([], [
        "Date: ________", "Name of the candidate ..........", "Signature: ________  Date: ______"])}
    assert m["Date: ________"] == "keep|Date:|document.date"
    assert m["Name of the candidate .........."] == "keep|Name of the candidate|candidate.full_name"
    assert not any("Signature" in k for k in m), "the candidate signs and dates by hand"
    out = T.apply_mapping([{"type": "paragraph", "text": "Date: ________"}], T.completed_mappings([], ["Date: ________"]))
    assert out[0]["text"] == "Date: {{document.date}}"


def test_the_amended_offer_letter_uses_the_organisations_letter_too():
    assert "HR-HIR-017" in T.LETTER_IDS


def test_there_is_no_default_offer_letter_only_the_uploaded_one(world, monkeypatch):
    """With no uploaded letter, no offer letter is made, previewed or reported ready; once one is uploaded, it is used."""
    from tests.doc_templates.test_dt_recruitment import _candidate, _offer
    from tests.doc_templates.p2_support import activate, signatory
    monkeypatch.setattr(T, "REQUIRE_OWN", True)
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    signatory(world)
    activate(world.db, "HR-HIR-011")
    activate(world.db, "HR-HIR-019")
    o = _offer(world, _candidate(world))
    assert world.post("a_admin", f"/hr/recruitment/offers/{o['id']}/approve", json={"comment": "ok"}).status_code == 200
    r = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "OFFER_LETTER_TEMPLATE_REQUIRED", r.text
    steps = {s["key"]: s for s in world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/readiness").json()["steps"]}
    assert steps["wording"]["ok"] is False and steps["wording"]["fix"]["href"] == "/zoiko-hr/recruitment/settings#own-offer-letter"

    _upload(world)
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter").status_code == 201
