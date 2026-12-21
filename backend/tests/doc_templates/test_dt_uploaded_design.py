"""Onboarding › Settings › Set up with AI (2026-12-03): an organisation's own uploaded template (Word or PDF) is the design
of the documents its new hires receive, exactly like its own offer letter. Only the person's details change, nothing is
left as a placeholder, it works without LibreOffice or Microsoft Word, and signatures land on the design's own lines."""
import io

from app.modules.doc_templates import renderer
from app.modules.hr import onboarding_docx_master as DM

VALUES = {"worker.full_name": "Priya Sharma", "worker.postal_address": "12 Lake View, Hyderabad 500034",
          "employment.position_title": "Data Analyst", "employment.start_date": "2 January 2027",
          "generated_at": "3 December 2026", "employer.legal_name": "Acme Industries Pvt. Ltd."}


def _values():
    from app.modules.hr.offer_letter_template import BLANK, keep_field

    def token_value(tok):
        return VALUES.get(tok)

    def field_value(key):
        if key == BLANK:
            return ""
        label, field = keep_field(key)
        v = VALUES.get(DM.OFFER_TO_ONBOARDING.get(field, field), "")
        return f"{label} {v}".strip() if label else v
    return token_value, field_value


def _text(pdf: bytes) -> str:
    return " ".join(renderer.pdf_text(pdf).split())


def _design_pdf() -> bytes:
    """An organisation's PDF template: a coloured letterhead band, the sample person's details, a blank date line and the
    two signature blocks."""
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842))
    c.setFillColor(HexColor("#06508D"))
    c.rect(0, 780, 595, 62, fill=1, stroke=0)
    c.setFillColor(HexColor("#FFFFFF"))
    c.drawString(40, 805, "ACME INDUSTRIES - LETTER OF APPOINTMENT")
    c.setFillColor(HexColor("#000000"))
    lines = ["Date: ________", "Dear Satti Reddy,", "We are pleased to appoint you as Junior Engineer.",
             "", "For Acme Industries Pvt. Ltd.", "Authorised Signatory: ____________", "",
             "Accepted by the employee", "Employee Signature: ____________   Date: ________"]
    for i, line in enumerate(lines):
        c.drawString(40, 740 - i * 22, line)
    c.save()
    return buf.getvalue()


def test_a_pdf_template_keeps_its_design_and_only_the_details_change():
    token_value, field_value = _values()
    master = {"replacements": [{"text": "Satti Reddy", "key": "worker.full_name"},
                               {"text": "Junior Engineer", "key": "employment.position_title"}]}
    out = DM._draw("pdf", _design_pdf(), master, token_value, field_value, "Letter of appointment")
    assert out and "docx" not in out
    text = _text(out["pdf"])
    assert "ACME INDUSTRIES - LETTER OF APPOINTMENT" in text, "the template's own page is kept"
    # details are redrawn where the sample's were (the text extractor may read them back in another order)
    assert "Priya Sharma" in text and "Data Analyst" in text
    assert "Satti Reddy" not in text and "Junior Engineer" not in text
    assert "Date: 3 December 2026" in text, "a blank date line is filled from its label"
    assert "Employee Signature: ____" in text and "Authorised Signatory: ____" in text, "signing lines are left to sign on"


def test_signatures_are_stamped_on_the_designs_own_signature_lines():
    import fitz
    token_value, field_value = _values()
    out = DM._draw("pdf", _design_pdf(), {"replacements": []}, token_value, field_value, "Letter")
    from pypdf import PdfReader
    names = {str(k).lstrip("/") for k in PdfReader(io.BytesIO(out["pdf"])).named_destinations}
    assert {"zsig-candidate", "zsig-employer"} <= names
    from PIL import Image
    ink = io.BytesIO()
    Image.new("RGB", (120, 40), (10, 30, 120)).save(ink, "PNG")
    stamped = renderer.stamp_signatures(out["pdf"], [{"party": "candidate", "image": ink.getvalue(), "typed": "", "date": "4 Dec 2026"},
                                                     {"party": "employer", "image": None, "typed": "Meera Nair", "date": ""}])
    page = fitz.open("pdf", stamped)[0]
    assert page.get_images(), "the person's signature is drawn"
    assert "Meera Nair" in page.get_text(), "the employer's typed signature is drawn"
    sig_y = next(b[1] for b in page.get_text("blocks") if "Employee Signature" in b[4])
    img_y = page.get_image_rects(page.get_images()[0][0])[0].y1
    assert abs(img_y - sig_y) < 40, "on the person's own signature line"


def test_a_word_template_is_drawn_on_its_design_without_libreoffice_or_word(monkeypatch):
    import docx
    from app.modules.hr import offer_letter_overlay as O
    monkeypatch.setattr(DM, "available", lambda: False)
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "ACME LETTERHEAD"
    for line in ("Date: __________", "Dear [Candidate Name],", "Your role is {{employment.position_title}} from [Start Date].",
                 "Our motto: [Something Odd]", "Employee Signature: ____________"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    token_value, field_value = _values()
    out = DM._draw("docx", buf.getvalue(), {"replacements": []}, token_value, field_value, "Welcome")
    text = _text(out["pdf"])
    assert "ACME LETTERHEAD" in text, "the file's own header"
    assert "Date: 3 December 2026" in text and "Dear Priya Sharma," in text
    assert "Your role is Data Analyst from 2 January 2027." in text
    assert "[" not in text and "{{" not in text, "no placeholder is ever printed"
    assert "Signature: ____" in text
    filled = "\n".join(p.text for p in docx.Document(io.BytesIO(out["docx"])).paragraphs)
    assert "Dear Priya Sharma," in filled, "the filled Word file is kept for Download Word"


def test_the_set_up_preview_draws_the_uploaded_file_with_an_example_new_hire(monkeypatch):
    from app.modules.hr import offer_letter_overlay as O
    monkeypatch.setattr(DM, "available", lambda: False)
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    pdf = DM.preview_file(_design_pdf(), "application/pdf", [{"text": "Satti Reddy", "key": "worker.full_name"}],
                          "Letter of appointment", "Acme Industries Pvt. Ltd.")
    text = _text(pdf)
    assert "ACME INDUSTRIES - LETTER OF APPOINTMENT" in text and "Priya Sharma" in text, "an example new hire, in full"
    assert "Satti Reddy" not in text and "[" not in text


def test_a_scanned_pdf_has_no_design_to_fill():
    import fitz
    doc = fitz.open()
    doc.new_page()
    token_value, field_value = _values()
    assert DM._draw("pdf", doc.tobytes(), {"replacements": []}, token_value, field_value, "Scan") is None


# ── 2026-12-21: another company's sample: the organisation's own company details and logo, the sample's design ─────
def _logo(colour, size=(240, 80)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


def test_the_sample_companys_details_become_the_organisations_own():
    from app.modules.hr import docs_setup as DS
    chunks = [{"id": 1, "text": "Northwind Traders Pvt. Ltd.\n+91 80 4123 4567 | careers@northwindtraders.com\nwww.northwindtraders.com"},
              {"id": 2, "text": "Dear Satti Reddy,\nWelcome to Northwind Traders Pvt. Ltd. Everyone at Northwind is glad you are joining."},
              {"id": 3, "text": "Sincerely,\nJohn Carter\nHead of Talent Acquisition\n"
                                "Registered Office: 4th Floor, Prestige Tower, 22 MG Road, Bengaluru 560001, India"}]
    got = {p["text"]: p["key"] for p in DS.sample_company_values(chunks, {"Satti Reddy"}, ["Acme Industries Pvt. Ltd."])}
    assert got["Northwind Traders Pvt. Ltd."] == "company.legal_name"
    assert got["Northwind"] == "company.short_name"
    assert got["+91 80 4123 4567"] == "company.phone" and got["www.northwindtraders.com"] == "company.website"
    assert got["careers@northwindtraders.com"] == "company.onboarding_return_email"
    assert got["John Carter"] == "employer.signatory_name" and got["Head of Talent Acquisition"] == "employer.signatory_title"
    assert got["4th Floor, Prestige Tower, 22 MG Road, Bengaluru 560001, India"] == "employer.registered_address"
    assert "Satti Reddy" not in got, "the sample person's own details are never the company's"


def test_an_uploaded_pdf_shows_the_organisations_logo_where_the_samples_was():
    import fitz
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842))
    c.drawImage(ImageReader(io.BytesIO(_logo((220, 30, 30)))), 40, 770, width=120, height=40)
    c.drawString(40, 700, "Dear Satti Reddy,")
    c.drawString(40, 680, "We are pleased to appoint you as Junior Engineer.")
    c.save()
    token_value, field_value = _values()
    master = {"replacements": [{"text": "Satti Reddy", "key": "worker.full_name"}]}
    out = DM._draw("pdf", buf.getvalue(), master, token_value, field_value, "Letter", logo=_logo((20, 60, 200)), org_name="Acme")
    page = fitz.open(stream=out["pdf"], filetype="pdf")[0]
    pix = page.get_pixmap(dpi=72, clip=fitz.Rect(40, 32, 160, 72))
    px = [pix.samples[i:i + 3] for i in range(0, len(pix.samples), pix.n)]
    assert sum(1 for r, g, b in px if b > 150 and r < 80) > 50, "the organisation's logo is drawn there"
    assert sum(1 for r, g, b in px if r > 180 and g < 80 and b < 80) < 10, "the sample's logo is gone"
    assert "Priya Sharma" in _text(out["pdf"])


def test_a_word_files_letterhead_logo_becomes_the_organisations_and_stays_without_one():
    import docx
    from docx.shared import Cm
    d = docx.Document()
    d.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(_logo((220, 30, 30))), width=Cm(4))
    d.add_paragraph("Dear Satti Reddy,")
    buf = io.BytesIO()
    d.save(buf)
    data = buf.getvalue()
    assert DM.swap_docx_logos(data, None) == data, "no logo uploaded: the file's own logo stays"
    out = docx.Document(io.BytesIO(DM.swap_docx_logos(data, _logo((20, 60, 200)), "Acme")))
    from app.modules.hr import offer_letter_company as CO
    blip = out.sections[0].header._element.findall(".//{%s}blip" % CO.NS["a"])[0]
    part = out.sections[0].header.part.related_parts[blip.get("{%s}embed" % CO.NS["r"])]
    from PIL import Image
    im = Image.open(io.BytesIO(part.blob)).convert("RGB")
    assert im.getpixel((im.width // 2, im.height // 2))[2] > 150
