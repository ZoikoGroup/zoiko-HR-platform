"""Signing lines with their caption under them ("Authorized representative"): both signatures land on their own line."""
import io

import fitz
import pytest
from PIL import Image, ImageDraw

from app.modules.hr import offer_letter_signing as S


def _png():
    im = Image.new("RGBA", (300, 110), (0, 0, 0, 0))
    ImageDraw.Draw(im).line((10, 90, 150, 10, 290, 80), fill=(20, 20, 60, 255), width=5)
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _letter(drawn: bool, company="Authorized representative", side_by_side=False):
    d = fitz.open()
    p = d.new_page(width=595, height=842)
    p.insert_text((68, 80), "The candidate may sign below to verify signature-field placement.", fontsize=10)

    def line(x, y):
        p.draw_line((x, y), (x + 145, y)) if drawn else p.insert_text((x, y), "_" * 28, fontsize=9)
    rows = [(68, 150, "Candidate signature"), (340, 150, company)] if side_by_side else [(68, 150, "Candidate signature"), (68, 192, company)]
    for x, y, caption in rows:
        line(x, y)
        p.insert_text((x, y + 19), caption, fontsize=8)
        if not side_by_side:
            line(300, y)
            p.insert_text((300, y + 19), "Date", fontsize=8)
    return d.tobytes()


@pytest.mark.parametrize("drawn", [True, False])
def test_the_company_signature_is_printed_on_the_authorized_representative_line(drawn):
    pdf = _letter(drawn)
    spots = S.find_spots(pdf, "Meera Krishnan")
    _page, box = spots["employer"]
    assert abs(box.y1 - 195) < 4 and abs(box.x0 - 70) < 4 and box.height >= 20
    _page, x, y, free, day = spots["candidate"]
    assert abs(x - 70) < 4 and abs(y - 151) < 4 and free > 20, "on the line, not beside its caption"
    assert abs(day[1] - 302) < 4 and abs(day[2] - 151) < 4
    out, info = S.prepare(pdf, signer_name="Meera Krishnan", employer_signature=_png(), employer_date="31 December 2026")
    assert info == {"employer_spot": True, "employer_signed": True, "candidate_spot": "letter"}
    page = fitz.open("pdf", out)[0]
    dates = page.search_for("31 December 2026")
    assert len(dates) == 1 and abs(dates[0].x0 - 302) < 4 and 176 < dates[0].y0 and dates[0].y1 < 196, "only the company's date line"
    placed = page.get_image_rects(page.get_images()[0][0])[0]
    assert placed.intersects(fitz.Rect(68, 172, 215, 196)) and not any(
        placed.intersects(r) for r in page.search_for("Candidate signature") + page.search_for("Authorized representative"))


def test_side_by_side_lines_each_get_their_own_signature():
    spots = S.find_spots(_letter(True, side_by_side=True))
    assert spots["employer"][1].x0 > 335 and spots["candidate"][1] < 80


@pytest.mark.parametrize("text,yes", [("Authorized representative", True), ("Authorised Representative   Date", True), ("Employer's signature", True),
                                      ("Authorized Signatory & Stamp", True), ("Signature of authorised signatory", True), ("Authorised by: ______", True),
                                      ("Company representative will contact you", False), ("Candidate signature", False), ("Company", False),
                                      ("Please contact the HR representative", False)])
def test_which_captions_name_the_company(text, yes):
    assert S.is_company_caption(text) is yes
    assert S.has_employer_spot([text], []) is yes


def test_a_table_border_is_not_a_signing_line():
    d = fitz.open()
    p = d.new_page()
    p.draw_rect(fitz.Rect(68, 150, 250, 180))
    p.insert_text((72, 165), "Candidate signature", fontsize=8)
    assert not S._rules(p)


def test_the_date_goes_after_a_date_label_beside_the_line_and_only_with_a_signature():
    d = fitz.open()
    p = d.new_page()
    p.insert_text((68, 100), "Authorised Signatory: ____________________   Date: ______________", fontsize=10)
    pdf = d.tobytes()
    signed = fitz.open("pdf", S.prepare(pdf, employer_signature=_png(), employer_date="31 December 2026")[0])[0]
    at = signed.search_for("31 December 2026")
    assert len(at) == 1 and at[0].x0 > signed.search_for("Date:")[0].x1 - 1 and abs(at[0].y1 - 102) < 5
    unsigned = fitz.open("pdf", S.prepare(pdf, employer_date="31 December 2026")[0])
    assert not unsigned[0].search_for("31 December 2026"), "no date without the company's signature"
