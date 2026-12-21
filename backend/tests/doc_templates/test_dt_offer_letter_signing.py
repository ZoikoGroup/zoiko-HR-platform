"""Signatures on the organisation's own offer letter (2026-12-21): the candidate's signature lands on the letter's own
signature line (never on a sentence that only mentions signing), a letter without one gets an acceptance line, and a
letter with a signing block for the company carries the authorised signatory's signature before it is sent."""
import io

from app.modules.doc_templates import renderer
from app.modules.hr import offer_letter_signing as S


def _png(colour, size=(300, 90)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


def _letter(lines) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842))
    c.setFont("Helvetica", 11)
    y = 780
    for line in lines:
        if line:
            c.drawString(56, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def _count(pdf, rect, test):
    import fitz
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    pix = page.get_pixmap(dpi=72, clip=fitz.Rect(*rect))
    return sum(1 for i in range(0, len(pix.samples), pix.n) if test(*pix.samples[i:i + 3]))


SIMPLE = ["Dear Casey Candidate,", "We are delighted to offer you the position of Analyst.",
          "Please sign and return a copy of this letter by 28 December 2026.", "", "Sincerely,", "", "",
          "Dana Director", "Director"]


def test_a_sentence_about_signing_is_not_a_place_to_sign():
    assert not S.is_signing_line("Please sign and return a copy of this letter by 28 December 2026.")
    assert S.is_signing_line("Signature: ____________")
    assert S.is_signing_line("Candidate's signature")
    assert S.is_signing_line("Authorised Signatory")


def test_the_candidate_signs_on_an_added_line_and_the_company_signs_above_its_signer():
    pdf, info = S.prepare(_letter(SIMPLE), signer_name="Dana Director", employer_signature=_png((20, 60, 200)),
                          candidate_name="Casey Candidate")
    assert info == {"employer_spot": True, "employer_signed": True, "candidate_spot": "added"}
    text = " ".join(renderer.pdf_text(pdf).split())
    assert "Accepted and agreed by Casey Candidate" in text and "Signature:" in text
    # the company's signature sits between "Sincerely," and the signer's name (lines at y=700 and y=640 from the bottom)
    assert _count(pdf, (56, 145, 210, 202), lambda r, g, b: b > 150 and r < 80) > 50
    assert S.anchored_parties(pdf) >= {"candidate"}

    stamped = renderer.stamp_signatures(pdf, [{"party": "candidate", "image": _png((200, 20, 20)), "typed": "",
                                               "date": "21 December 2026"}])
    assert "21 December 2026" in renderer.pdf_text(stamped)
    import fitz
    page = fitz.open(stream=stamped, filetype="pdf")[0]
    sign_line = page.search_for("Signature:")[0]
    reds = _count(stamped, (sign_line.x1, sign_line.y0 - 45, sign_line.x1 + 200, sign_line.y1),
                  lambda r, g, b: r > 180 and g < 60 and b < 60)
    assert reds > 50, "the candidate's signature is on their signature line"
    please = page.search_for("Please sign and return")[0]
    assert _count(stamped, (please.x0, please.y0 - 30, please.x1, please.y1),
                  lambda r, g, b: r > 180 and g < 60 and b < 60) == 0, "never on the sentence about signing"


def test_a_letter_with_its_own_lines_is_signed_on_them():
    lines = ["Dear Casey Candidate,", "We are delighted to offer you the position of Analyst.", "",
             "For Acme Industries Ltd", "", "", "Authorised Signatory", "", "Accepted by the candidate", "", "",
             "Signature: ________________    Date: __________"]
    spots = S.find_spots(_letter(lines))
    assert spots["employer"] is not None and spots["candidate"] is not None
    page, x, line_bottom, _free, date_spot = spots["candidate"]
    assert date_spot is not None and date_spot[1] > x
    import fitz
    doc = fitz.open(stream=_letter(lines), filetype="pdf")
    assert abs(line_bottom - doc[0].search_for("Signature:")[0].y1) < 2
    assert abs(spots["employer"][1].y1 - doc[0].search_for("Authorised Signatory")[0].y1) < 3
    pdf, info = S.prepare(_letter(lines), employer_signature=None)
    assert info["candidate_spot"] == "letter" and info["employer_spot"] and not info["employer_signed"]
    assert "Accepted and agreed" not in renderer.pdf_text(pdf), "nothing added when the letter has its own line"


def test_a_signing_block_for_the_company_is_seen_in_the_uploaded_letter():
    assert S.has_employer_spot(SIMPLE, [{"field": "employer.signatory_name", "text": "Dana Director"}])
    assert S.has_employer_spot(["For Acme Ltd", "Authorised Signatory"], [])
    assert not S.has_employer_spot(["Dear Casey,", "Please sign and return this letter.", "Candidate signature: ____"], [])
