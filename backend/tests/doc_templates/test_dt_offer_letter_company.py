"""Recruitment › Settings › "Your offer letter": only the sample letter's design and structure are used. Its company's name,
short name, address, phone, e-mail, website, registration number, signer and logo become the organisation's own in every
letter (Company Profile and the logo uploaded in Onboarding settings)."""
import io

import pytest

from app.modules.doc_templates import storage
from app.modules.hr import offer_letter_company as C, offer_letter_overlay as O, offer_letter_template as T

BASE = "/hr/recruitment/offer-letter-template"
RED = (200, 40, 40)

LINES = [
    "Northwind Traders Pvt. Ltd.", "+91 80 4123 4567 | careers@northwindtraders.com", "www.northwindtraders.com",
    "February 21, 2026", "Satti Harish Reddy", "301, Meghana Residency,", "Hyderabad, Telangana 500091",
    "OFFER OF EMPLOYMENT", "Dear Satti Harish Reddy,",
    "We are delighted to offer you the position of Data Analyst at Northwind Traders Pvt. Ltd.",
    "Your joining date will be March 2, 2026 and your annual salary will be INR 9,00,000 per annum.",
    "Everyone at Northwind looks forward to working with you.",
    "Please sign and return a copy of this letter by February 28, 2026.",
    "Sincerely,", "John Carter", "Head of Talent Acquisition",
    "Registered Office: 4th Floor, Prestige Tower, 22 MG Road, Bengaluru 560001, India", "CIN U74999KA2015PTC080000",
]


def _logo_png(colour=RED, size=(240, 120)) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((4, 4, size[1] - 4, size[1] - 4), fill=colour + (255,))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _sample_pdf() -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFillColorRGB(0.95, 0.45, 0.1)                       # the design: an orange band along the top
    c.rect(0, h - 14, w, 14, stroke=0, fill=1)
    c.drawImage(ImageReader(io.BytesIO(_logo_png())), 56, h - 92, 120, 60, mask="auto")
    c.setFillColorRGB(0.2, 0.2, 0.2)
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 56, h - 56, LINES[0])
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 56, h - 70, LINES[1])
    c.drawRightString(w - 56, h - 82, LINES[2])
    y = h - 140
    c.setFillColorRGB(0, 0, 0)
    for line in LINES[3:16]:
        c.setFont("Helvetica", 11)
        c.drawString(56, y, line)
        y -= 20
    c.setFillColorRGB(0.11, 0.3, 0.48)
    c.rect(0, 0, w, 40, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica", 8.5)
    c.drawString(56, 24, LINES[16])
    c.drawString(56, 12, LINES[17])
    c.save()
    return buf.getvalue()


@pytest.fixture
def company(world):
    """Tenant A's Company Profile: its own contacts and signer."""
    from app.modules.hr import company_profile as CP
    data = {"legal_name": "Tenant A Employer Ltd", "short_name": "Tenant A", "phone": "+44 20 7946 0000",
            "general_email": "hello@tenanta.example", "website": "https://www.tenanta.example/",
            "signatory_name": "Morgan Signer", "signatory_title": "Head of People"}
    CP.save_profile(world.db, world.u["a_admin"], data)
    return data


def test_the_sample_company_details_are_found_and_linked_to_the_organisations():
    found = {m["text"]: m["field"] for m in C.detect(LINES, taken={"satti harish reddy",
                                                                    "301, meghana residency, hyderabad, telangana 500091"})}
    assert found["Northwind Traders Pvt. Ltd."] == "employer.legal_name"
    assert found["Northwind"] == "employer.trading_name"
    assert found["+91 80 4123 4567"] == "employer.phone"
    assert found["careers@northwindtraders.com"] == "employer.hr_contact_email"
    assert found["www.northwindtraders.com"] == "employer.website"
    assert found["U74999KA2015PTC080000"] == "employer.registration_number"
    assert found["4th Floor, Prestige Tower, 22 MG Road, Bengaluru 560001, India"] == "employer.registered_address"
    assert found["John Carter"] == "employer.signatory_name" and found["Head of Talent Acquisition"] == "employer.signatory_title"
    assert not any("Satti" in t or "Meghana" in t for t in found), "the candidate's details are never the company's"


def test_the_organisations_own_letter_does_not_swap_its_name_for_itself():
    found = {m["text"]: m["field"] for m in C.detect(["Welcome to Tenant A Employer Ltd.", "Tenant A is growing."],
                                                     taken=set(), org_names=["Tenant A Employer Ltd"])}
    assert "Tenant A" not in found and "Tenant A Employer" not in found


def test_a_pdf_sample_keeps_its_design_but_shows_the_organisations_company_and_logo(world, company):
    import fitz
    world.remove_signature(1)   # a brand-new organisation: no signatory signature yet
    r = world.post("a_admin", f"{BASE}/upload", files={"file": ("Northwind offer.pdf", _sample_pdf(), "application/pdf")})
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    by_field = {m["field"]: m["text"] for m in draft["mappings"]}
    assert by_field["employer.legal_name"] == "Northwind Traders Pvt. Ltd."
    assert by_field["offer.response_deadline"] == "February 28, 2026", "“… by 28 February” is the date to reply by"
    swap = draft["company"]
    assert swap["logos_found"] == 1
    rows = {d["field"]: d for d in swap["details"]}
    assert rows["employer.legal_name"]["value"] == "Tenant A Employer Ltd" and not rows["employer.legal_name"]["missing"]

    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    from app.modules.hr import recruitment_documents as RD
    gap = RD._employer_signature_gap(world.db, world.u["a_admin"].organization_id)
    assert [g["key"] for g in gap] == ["employer.signature"], "a letter with a signing block waits for the company's signature"
    r = world.client.post("/hr/onboarding/package/signature", files={"file": ("sig.png", _logo_png(colour=(20, 60, 200)), "image/png")},
                          headers=world._h("a_admin"))
    assert r.status_code == 200, r.text
    assert RD._employer_signature_gap(world.db, world.u["a_admin"].organization_id) == []
    from tests.doc_templates.test_dt_offer_letter_template import _issue_offer
    _o, doc = _issue_offer(world)
    pdf = fitz.open(stream=storage.get_store().get(doc.pdf_path), filetype="pdf")
    page = pdf[0]
    text = " ".join(page.get_text().split())
    assert "Northwind" not in text and "northwindtraders" not in text and "Prestige Tower" not in text and "John Carter" not in text
    assert "U74999" not in text and "CIN" in text and "01234567" in text, "the sample's registration number becomes the organisation's"
    assert "Tenant A Employer Ltd" in text and "OFFER OF EMPLOYMENT" in text and "Casey Candidate" in text
    fills = {tuple(round(x, 2) for x in d["fill"]) for d in page.get_drawings() if d.get("fill")}
    assert (0.95, 0.45, 0.1) in fills and (0.11, 0.3, 0.48) in fills, "the sample's design is kept"
    pix = page.get_pixmap(dpi=72, clip=fitz.Rect(56, 32, 176, 92))
    reds = sum(1 for i in range(0, len(pix.samples), pix.n)
               if pix.samples[i] > 180 and pix.samples[i + 1] < 80 and pix.samples[i + 2] < 80)
    assert reds < 10, "the sample's red logo is gone"
    sincerely, signer = page.search_for("Sincerely")[0], page.search_for("Dana Director")[0]
    pix = page.get_pixmap(dpi=72, clip=fitz.Rect(signer.x0, sincerely.y1, signer.x0 + 150, signer.y0))
    blues = sum(1 for i in range(0, len(pix.samples), pix.n) if pix.samples[i + 2] > 150 and pix.samples[i] < 80)
    assert blues > 30, "the company's signature is printed between the closing and the signer before it is sent"
    assert "Accepted and agreed by Casey Candidate" in text, "the candidate's signature line is on the letter"


def test_the_organisations_logo_is_drawn_where_the_sample_logo_was():
    import fitz
    data = _sample_pdf()
    logos = C.pdf_logos(data)
    assert len(logos[0]) == 1 and logos[0][0]["role"] == "logo"
    doc = fitz.open(stream=data, filetype="pdf")
    C.draw_pdf_logos(doc[0], logos[0], _logo_png(colour=(20, 60, 200)), "Tenant A")
    pix = doc[0].get_pixmap(dpi=72, clip=fitz.Rect(*logos[0][0]["box"]))
    blues = sum(1 for i in range(0, len(pix.samples), pix.n)
                if pix.samples[i + 2] > 150 and pix.samples[i] < 80)
    reds = sum(1 for i in range(0, len(pix.samples), pix.n)
               if pix.samples[i] > 180 and pix.samples[i + 1] < 80 and pix.samples[i + 2] < 80)
    assert blues > 50 and reds < 10


def test_a_word_samples_header_logo_becomes_the_organisations():
    import docx
    from docx.shared import Cm
    d = docx.Document()
    d.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(_logo_png()), width=Cm(4))
    d.sections[0].footer.paragraphs[0].text = "Registered Office: 4th Floor, Prestige Tower, 22 MG Road, Bengaluru 560001, India"
    for line in LINES[3:16]:
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    ours = _logo_png(colour=(20, 60, 200), size=(300, 100))
    values = {"employer.legal_name": "Tenant A Employer Ltd", "employer.trading_name": "Tenant A",
              "employer.registered_address": "1 Long Lane, London SE1 4PG"}
    lines = T._company_lines("docx", buf.getvalue(), T._blocks_from_docx(buf.getvalue())[0])
    mappings = C.detect(lines, taken=set())
    out = docx.Document(io.BytesIO(O.render_docx(buf.getvalue(), mappings, lambda k: values.get(k, ""), ours, "Tenant A")))
    blips = out.sections[0].header._element.findall(".//{%s}blip" % C.NS["a"])
    assert len(blips) == 1
    part = out.sections[0].header.part.related_parts[blips[0].get("{%s}embed" % C.NS["r"])]
    from PIL import Image
    got = Image.open(io.BytesIO(part.blob)).convert("RGB")
    assert got.getpixel((got.width // 2, got.height // 2))[2] > 150, "the header picture is now the organisation's logo"
    assert out.sections[0].footer.paragraphs[0].text == "Registered Office: 1 Long Lane, London SE1 4PG"
    body = " | ".join(p.text for p in out.paragraphs)
    assert "Data Analyst at Tenant A Employer Ltd |" in body and "Everyone at Tenant A looks forward" in body
    assert "Northwind" not in body


def test_a_picture_samples_logo_is_found_and_replaced():
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1240, 28), fill=(240, 115, 25))                   # a band across the top: design, not a logo
    d.ellipse((120, 70, 240, 190), fill=RED)                               # the sample's logo
    words = [{"t": "Northwind", "x0": 700, "y0": 90, "x1": 900, "y1": 120, "line": "1"},
             {"t": "Dear", "x0": 118, "y0": 560, "x1": 166, "y1": 578, "line": "2"}]
    for w in words:
        d.rectangle((w["x0"], w["y0"] + 4, w["x1"], w["y1"] - 4), fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    logos = C.image_logos(buf.getvalue(), words)
    assert len(logos) == 1
    x0, y0, x1, y1 = logos[0]["box"]
    assert x0 <= 120 and y0 <= 70 and x1 >= 240 and y1 >= 190 and x1 < 600, "the logo, not the band or the text"
    C.draw_image_logos(img, logos, _logo_png(colour=(20, 60, 200)), "Tenant A", O.sans_font_path())
    assert img.getpixel((180, 130))[0] < 100 and img.getpixel((180, 130))[2] > 150, "our logo in its place"
    assert img.getpixel((600, 10)) == (240, 115, 25), "the band is untouched"


def test_a_sample_logo_with_no_logo_uploaded_shows_the_organisations_name():
    import fitz
    data = _sample_pdf()
    logos = C.pdf_logos(data)
    doc = fitz.open(stream=data, filetype="pdf")
    C.draw_pdf_logos(doc[0], logos[0], None, "Tenant A")
    assert "Tenant A" in doc[0].get_text()
