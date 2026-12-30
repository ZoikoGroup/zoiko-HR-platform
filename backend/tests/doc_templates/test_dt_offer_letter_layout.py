"""The organisation's own offer letter keeps its layout from the PDF to the Word file and to the PDF the candidate gets, its
pay table is filled for each offer, and the editor shows the filled-in details as labels."""
import io

import docx
import fitz
import pytest

from app.modules.hr import docx_layout, offer_letter_overlay as O, offer_letter_spots as S, offer_letter_template as T, pdf_to_docx


def _letter_pdf() -> bytes:
    d = fitz.open()
    p = d.new_page(width=595, height=842)
    title = "Northwind Traders Ltd"
    p.insert_text((297.5 - fitz.get_text_length(title, fontname="hebo", fontsize=18) / 2, 80), title, fontsize=18, fontname="hebo")
    for y, t in ((120, "Date: 4 March 2026"), (150, "Dear Alex Morgan,"),
                 (175, "We are pleased to offer you the position of Data Analyst with us.")):
        p.insert_text((72, y), t, fontsize=10)
    rows = [("Component", "Annual Amount"), ("Basic Salary", "2,00,000"), ("House Rent Allowance", "80,000"), ("Total", "2,80,000")]
    for i, (a, b) in enumerate(rows):
        top = 210 + i * 22
        fill = (0.09, 0.22, 0.38) if i == 0 else None
        for x0, x1 in ((72, 372), (372, 523)):
            p.draw_rect((x0, top, x1, top + 22), color=(0.8, 0.85, 0.9), fill=fill)
        ink = (1, 1, 1) if i == 0 else (0, 0, 0)
        p.insert_text((82, top + 15), a, fontsize=10, color=ink)
        x = 382 if i == 0 else 500 - fitz.get_text_length(b, fontsize=10)
        if i:
            p.insert_text((x - 8, top + 15), "n", fontname="zadb", fontsize=10)       # a font without a rupee sign: a black block
        p.insert_text((x, top + 15), b, fontsize=10, color=ink)
    return d.tobytes()


def _tables(word: bytes) -> list:
    return [[[c.text for c in r.cells] for r in t.rows] for t in docx.Document(io.BytesIO(word)).tables]


def test_pdf_table_becomes_a_word_table_with_rupee_signs():
    word = pdf_to_docx.convert(_letter_pdf())
    rows = _tables(word)[0]
    assert [r[0] for r in rows] == ["Component", "Basic Salary", "House Rent Allowance", "Total"]
    assert rows[1][1].replace(" ", "") == "₹2,00,000", "the black block is written as the sign it stands for"


def test_built_in_renderer_keeps_the_letters_positions():
    """Used where neither Word nor LibreOffice is installed: the centred title and the table columns stay where they were."""
    out = fitz.open(stream=docx_layout.to_pdf(pdf_to_docx.convert(_letter_pdf())), filetype="pdf")
    page = out[0]
    lines = {"".join(s["text"] for s in ln["spans"]).replace("\xa0", " "): fitz.Rect(ln["bbox"])
             for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])}
    title = lines["Northwind Traders Ltd"]
    assert abs((title.x0 + title.x1) / 2 - page.rect.width / 2) < 6
    left, right = lines["Basic Salary"], lines["₹2,00,000"]
    assert abs(left.y0 - right.y0) < 3 and right.x0 > 372 and right.x1 < 523
    assert len(out) == 1


@pytest.mark.parametrize("own, typed, printed", [
    ("BASIC_SALARY", "600000", "6,00,000.00 INR"), ("OTHER_BENEFITS_COMPONENT_PAY", "28000", "28,000.00 INR"),
    ("BASIC_SALARY", "6 lakh per year", "6 lakh per year"), ("GRADE", "2024", "2024"), ("BASIC_SALARY", "", "")])
def test_pay_amount_typed_as_a_bare_number_is_written_as_money(own, typed, printed):
    assert S.pay_amount(own, typed, "INR", "IN") == printed


def test_pay_table_parts_are_typed_on_each_offer():
    word = T._with_pay_spots(pdf_to_docx.convert(_letter_pdf()))
    cells = [r[1] for r in _tables(word)[0]]
    assert "[BASIC_SALARY]" in cells[1] and "[HOUSE_RENT_ALLOWANCE]" in cells[2]
    assert "2,00,000" not in "".join(cells), "nobody else's pay is left in the letter"


def test_a_detail_is_only_replaced_as_whole_words():
    assert O._whole("Anu starts on annual leave", "anu") == 0
    assert O._whole("the annual leave", "anu") == -1
    assert O._whole("Dear Anu,", "Anu") == 5


def test_editor_shows_details_as_labels_and_puts_untouched_words_back():
    from app.modules.hr import docx_import
    d = docx.Document()
    d.add_paragraph("Dear Alex Morgan,")
    d.add_paragraph("We are pleased to offer you the position of Data Analyst.")
    buf = io.BytesIO()
    d.save(buf)
    word = buf.getvalue()
    blocks = docx_import.convert(word)["blocks"]
    draft = {"mappings": [{"id": "1", "text": "Alex Morgan", "field": "candidate.full_name"},
                          {"id": "2", "text": "Data Analyst", "field": "employment.position_title"}], "spot_fields": {}}
    shown, behind = T._labelled(blocks, draft, word)
    texts = [b.get("text") for b in shown]
    assert "Dear {{candidate.full_name}}," in texts
    assert any("{{employment.position_title}}" in (t or "") for t in texts)
    assert [b.get("text") for b in T._unlabelled(shown, behind)] == [b.get("text") for b in blocks]
