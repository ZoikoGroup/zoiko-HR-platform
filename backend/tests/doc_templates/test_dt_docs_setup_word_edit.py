"""Set up with AI › Preview & edit (2026-12-24): any edit made in the app lands in the Word file, and a PDF template becomes
a Word file that can be edited the same way."""
import copy
import io
import os

import docx
import pytest
from docx.enum.text import WD_BREAK
from docx.shared import RGBColor

from app.modules.hr import docx_edit as E
from app.modules.hr import docx_import as DI
from app.modules.hr import pdf_to_docx as P

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures", "docs_setup")


def _file() -> bytes:
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "ACME LETTERHEAD"
    d.add_heading("Offer letter", 1)
    p = d.add_paragraph("Dear ")
    p.add_run("[Name]").bold = True
    p.add_run(", welcome to ")
    red = p.add_run("Acme")
    red.font.color.rgb, red.italic = RGBColor(255, 0, 0), True
    p.add_run(" from today.")
    d.add_paragraph("")
    d.add_paragraph("First item", style="List Bullet")
    d.add_paragraph("Second item", style="List Bullet")
    d.add_paragraph("Closing words.")
    t = d.add_table(rows=2, cols=2)
    t.style = "Table Grid"
    for r, row in enumerate((("Part", "Amount"), ("Basic", "100"))):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    end = d.add_paragraph("Before the break.")
    end.add_run().add_break(WD_BREAK.PAGE)
    d.add_paragraph("On the next page.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _edit(change, data=None):
    data = data or _file()
    before = DI.convert(data)["blocks"]
    after = copy.deepcopy(before)
    after = change(after) or after
    out = E.apply(data, before, after)
    assert out is not None
    shown = DI.convert(out)["blocks"]
    bare = lambda bs: [{k: v for k, v in b.items() if k != "id"} for b in bs]   # noqa: E731
    return docx.Document(io.BytesIO(out)), bare(shown), bare(after)


def _at(blocks, text):
    return next(i for i, b in enumerate(blocks) if text in str(b.get("text") or b.get("items") or b.get("columns")))


def test_what_is_shown_after_an_edit_is_what_was_typed():
    def change(b):
        b[0]["text"] = "Offer of employment"
        b[1]["text"] = "Dear **[Name]**, a warm **welcome** to Acme<br/>from today."
    d, shown, wanted = _edit(change)
    assert shown == wanted
    p = d.paragraphs[1]
    acme = next(r for r in p.runs if "Acme" in r.text)
    assert acme.italic and acme.font.color.rgb == RGBColor(255, 0, 0), "words that stay keep their own format"
    assert d.sections[0].header.paragraphs[0].text == "ACME LETTERHEAD"


def test_bold_can_be_switched_off():
    d, shown, wanted = _edit(lambda b: b[1].update(text=b[1]["text"].replace("**", "")))
    assert shown == wanted and not any(r.bold for r in d.paragraphs[1].runs)


def test_table_rows_and_columns_are_added_and_removed_in_the_file():
    def add(b):
        t = b[_at(b, "Part")]
        t["columns"] = ["Part", "Amount", "Note"]
        t["rows"] = [["Basic", "100", "monthly"], ["Bonus", "20", "yearly"]]
    d, shown, wanted = _edit(add)
    assert shown == wanted and d.tables[0].style.name == "Table Grid"
    d, shown, wanted = _edit(lambda b: b[_at(b, "Part")].update(columns=["Amount"], rows=[["100"]]))
    assert shown == wanted


def test_a_new_table_a_new_heading_and_a_new_list():
    def change(b):
        i = _at(b, "Closing")
        b[i:i] = [{"type": "heading", "text": "Benefits", "level": 2, "id": "n1"},
                  {"type": "list", "style": "bullet", "items": ["Health", "Leave"], "id": "n2"},
                  {"type": "table", "columns": ["A", "B"], "rows": [["1", "2"]], "id": "n3"},
                  {"type": "paragraph", "text": "**Bold** start", "id": "n4"}]
    d, shown, wanted = _edit(change)
    texts = [b.get("text") for b in shown]
    assert "Benefits" in texts and "**Bold** start" in texts
    assert {"type": "table", "columns": ["A", "B"], "rows": [["1", "2"]]} in shown
    assert next(b for b in shown if b.get("text") == "Benefits")["type"] == "heading"
    assert any("Health" in str(b.get("items")) for b in shown) and len(d.tables) == 2


def test_parts_are_moved_and_removed():
    def change(b):
        b.insert(0, b.pop(_at(b, "Closing")))
        b.pop(_at(b, "Dear"))
    _d, shown, wanted = _edit(change)
    assert shown == wanted


def test_a_paragraph_becomes_a_heading_a_list_and_back():
    def change(b):
        i, j = _at(b, "Closing"), _at(b, "First item")
        b[i] = {"type": "heading", "text": "Closing words.", "level": 1, "id": b[i]["id"]}
        b[j] = {"type": "paragraph", "text": "First item", "id": b[j]["id"]}
    _d, shown, wanted = _edit(change)
    assert shown == wanted


def test_page_breaks_are_kept_removed_and_added():
    _d, shown, wanted = _edit(lambda b: b[_at(b, "Before the")].update(text="Just before the break."))
    assert shown == wanted and any(b["type"] == "page_break" for b in shown)
    _d, shown, wanted = _edit(lambda b: [x for x in b if x["type"] != "page_break"])
    assert shown == wanted
    _d, shown, wanted = _edit(lambda b: b.insert(1, {"type": "page_break", "id": "nb"}))
    assert shown == wanted


def test_alignment_is_written_and_cleared():
    _d, shown, wanted = _edit(lambda b: b[_at(b, "Closing")].update(style="right"))
    assert shown == wanted


def test_typed_list_numbers_are_counted_again():
    d = docx.Document()
    for i, t in enumerate(("One", "Two", "Three"), 1):
        d.add_paragraph(f"{i}. {t}", style="List Paragraph" if "List Paragraph" in [s.name for s in d.styles] else "List Number")
    buf = io.BytesIO()
    d.save(buf)
    out, shown, _w = _edit(lambda b: b[0].update(items=["One", "New", "Two", "Three"]), buf.getvalue())
    assert [p.text for p in out.paragraphs] == ["1. One", "2. New", "3. Two", "4. Three"]


def test_text_in_links_and_content_controls_is_shown_and_editable():
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    d = docx.Document()
    p = d.add_paragraph("Write to ")
    p._p.append(parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtContent><w:r><w:t>hr@old.example</w:t></w:r></w:sdtContent></w:sdt>'))
    buf = io.BytesIO()
    d.save(buf)
    assert DI.convert(buf.getvalue())["blocks"][0]["text"] == "Write to hr@old.example"
    _d, shown, wanted = _edit(lambda b: b[0].update(text="Write to hr@new.example"), buf.getvalue())
    assert shown == wanted


def test_a_filled_field_keeps_the_format_around_it():
    from app.modules.hr import onboarding_docx_master as DM
    out, left = DM.fill(_file(), lambda tok: "Priya Sharma" if tok == "worker.full_name" else None, [
        {"text": "[Name]", "key": "worker.full_name", "confirmed": True}])
    p = docx.Document(io.BytesIO(out)).paragraphs[1]
    assert p.text == "Dear Priya Sharma, welcome to Acme from today." and not left
    assert [r.text for r in p.runs if r.bold] == ["Priya Sharma"]
    assert next(r for r in p.runs if r.text == "Acme").italic


def test_the_preview_names_a_detail_that_is_not_filled_in_yet(monkeypatch):
    from app.modules.hr import onboarding_docx_master as DM
    seen = {}
    monkeypatch.setattr(DM, "_draw", lambda kind, data, master, token_value, field_value, title, **k: (
        seen.update(legal=token_value("company.cin"), own=token_value("custom.shift_allowance")) or {"pdf": b"%PDF"}))
    DM.preview_file(_file(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", [], "Form", "")
    assert seen["legal"].startswith("\u2039") and seen["own"] == "\u2039Shift allowance\u203a"


@pytest.fixture(scope="module")
def branded_pdf() -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Table

    def page(c, d):
        c.setFillColor(colors.HexColor("#0B3B6F"))
        c.rect(0, A4[1] - 60, A4[0], 60, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(56, A4[1] - 36, "Acme Industries")
        c.setFillColor(colors.grey)
        c.setFont("Helvetica", 8)
        c.drawString(56, 24, "12 MG Road, Bengaluru")
        c.drawRightString(A4[0] - 56, 24, f"Page {d.page} of 2")
    b = ParagraphStyle("b", fontName="Times-Roman", fontSize=11, leading=15, spaceAfter=8)
    h = ParagraphStyle("h", parent=b, fontName="Times-Bold", fontSize=13)
    long = "You are on <b>probation for six months</b> from the day you join, and either side may end the employment by giving fifteen days of written notice. " * 3
    story = [Paragraph("OFFER OF EMPLOYMENT", ParagraphStyle("t", parent=b, fontName="Times-Bold", fontSize=18, leading=22, alignment=1)),
             Paragraph("Dear [Candidate Name],", b), Paragraph("1. Pay", h),
             Table([["Component", "Monthly"], ["Basic", "50,000"]], colWidths=[200, 130],
                   style=[("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE8F5"))]),
             Paragraph("2. Documents", h),
             ListFlowable([ListItem(Paragraph(x, b)) for x in ("Proof of identity", "Degree certificate")], bulletType="bullet"),
             Paragraph("3. Probation", h)] + [Paragraph(long, b)] * 9 + [Paragraph("Employee Signature: ____________", b)]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, topMargin=90, bottomMargin=60, leftMargin=56, rightMargin=56).build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def test_a_pdf_becomes_an_editable_word_file(branded_pdf):
    word = P.convert(branded_pdf)
    blocks = DI.convert(word)["blocks"]
    assert blocks[0] == {"type": "heading", "text": "OFFER OF EMPLOYMENT", "level": 1, "style": "center", "id": "u1"}
    assert {"type": "table", "columns": ["Component", "Monthly"], "rows": [["Basic", "50,000"]]} in [{k: v for k, v in b.items() if k != "id"} for b in blocks]
    assert next(b for b in blocks if b["type"] == "list")["items"] == ["Proof of identity", "Degree certificate"]
    paragraphs = [b["text"] for b in blocks if b["type"] == "paragraph" and "probation" in b["text"]]
    assert len(paragraphs) == 9 and all(t == paragraphs[0] for t in paragraphs), "wrapped lines and page ends are joined again"
    assert "**probation for six months**" in paragraphs[0]
    d = docx.Document(io.BytesIO(word))
    assert "Acme Industries" in "".join(p.text for p in d.sections[0].header.paragraphs), "the letterhead is the Word header"
    foot = "".join(p.text for p in d.sections[0].footer.paragraphs)
    assert "12 MG Road" in foot and "of" in foot
    fields = [x.text.strip() for x in d.sections[0].footer._element.iter() if x.tag.endswith("}instrText")]
    assert fields == ["PAGE", "NUMPAGES"], "the page number is one Word counts itself"
    assert "Acme Industries" not in str(blocks) and "Page 1" not in str(blocks)
    assert d.sections[0].header._element.findall(".//{*}anchor"), "its colours stay behind the text"


def test_edits_of_a_pdf_land_in_its_word_file(branded_pdf):
    def change(b):
        b[1]["text"] = "Hello [Candidate Name],"
        b[3]["rows"].append(["Allowance", "20,000"])
        b.append({"type": "paragraph", "text": "Added at the end.", "id": "n1"})
    d, shown, wanted = _edit(change, P.convert(branded_pdf))
    assert shown == wanted and d.sections[0].header.paragraphs


@pytest.mark.parametrize("name", ["contract.pdf", "handbook.pdf"])
def test_the_sample_pdfs_are_read_in_full(name):
    import fitz
    with open(os.path.join(FIXTURES, name), "rb") as fh:
        data = fh.read()
    d = docx.Document(io.BytesIO(P.convert(data)))
    words = " ".join(p.text for p in d.paragraphs).split()
    assert words == " ".join(page.get_text() for page in fitz.open(stream=data, filetype="pdf")).split()


def test_a_scanned_pdf_has_no_text_to_convert():
    with open(os.path.join(FIXTURES, "nda_scanned.pdf"), "rb") as fh:
        assert P.convert(fh.read()) is None
    assert P.word_of(b"%PDF-broken") is None


@pytest.fixture(scope="module")
def web_pdf() -> bytes:
    """A page as a browser prints it: every cell of a table draws its own piece of line, codes stand out in their own colour,
    and the lines to sign on are drawn, not typed."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    H = A4[1]

    def text(x, y, t, font="Helvetica", size=10, color=(0.1, 0.1, 0.1)):
        c.setFillColorRGB(*color)
        c.setFont(font, size)
        c.drawString(x, H - y, t)
        return x + c.stringWidth(t, font, size)

    def box(x0, y0, x1, y1, color):
        c.setFillColorRGB(*color)
        c.rect(x0, H - y1, x1 - x0, y1 - y0, fill=1, stroke=0)
    code = dict(font="Courier-Bold", size=9, color=(0.06, 0.46, 0.43))
    text(51, 70, "Offer of Employment", "Helvetica-Bold", 18)
    box(51, 80, 544, 81.5, (0.12, 0.23, 0.37))
    text(text(51, 110, "You are offered the position of "), 110, "[JOB_TITLE]", **code)
    for x0, x1, t in ((51, 316, "Component"), (316, 544, "Amount")):
        box(x0, 140, x1, 164, (0.12, 0.23, 0.37))
        text(x0 + 8, 155, t, "Helvetica-Bold", 9, (1, 1, 1))
    for i, (a, b) in enumerate((("Basic Salary", "[BASIC_SALARY]"), ("Special Allowance", "[SPECIAL_ALLOWANCE]"))):
        y = 164 + 25 * (i + 1)
        text(59, y - 9, a, size=9)
        text(324, y - 9, b, **code)
        for x0, x1 in ((51, 316), (316, 544)):
            box(x0, y - 0.75, x1, y, (0.8, 0.84, 0.88))
    text(51, 240, "Please sign and return a copy of this letter.")
    text(59, 280, "For Acme Industries Pvt. Ltd.:", "Helvetica-Bold", 9)
    text(305, 280, "Candidate Acceptance:", "Helvetica-Bold", 9)
    box(59, 320.7, 250, 321.4, (0.2, 0.25, 0.33))
    box(305, 320, 497, 320.7, (0.2, 0.25, 0.33))
    text(59, 335, "[AUTHORIZED_SIGNATORY_NAME]", **code)
    text(305, 335, "[CANDIDATE_FULL_NAME]", **code)
    c.save()
    return buf.getvalue()


def test_a_page_printed_from_a_browser_keeps_its_table_lines_and_signing_lines(web_pdf):
    word = P.convert(web_pdf)
    d = docx.Document(io.BytesIO(word))
    assert [[c.text for c in r.cells] for r in d.tables[0].rows] == [
        ["Component", "Amount"], ["Basic Salary", "[BASIC_SALARY]"], ["Special Allowance", "[SPECIAL_ALLOWANCE]"]]
    assert [round(c.width.pt) for c in d.tables[0].rows[0].cells] == [265, 228]
    xml = d.tables[0]._tbl.xml
    assert 'w:fill="1F3B5E"' in xml and 'w:color="CCD6E0"' in xml, "its heading colour and the lines under its rows"
    title = next(p for p in d.paragraphs if p.text == "Offer of Employment")
    assert "w:pBdr" in title._p.xml, "the line under the title moves with it"
    offered = next(p for p in d.paragraphs if "position of" in p.text)
    assert len({(r.font.name, str(r.font.color.rgb), r.font.bold) for r in offered.runs}) == 1, "what is filled in looks like its sentence"
    sign = next(p for p in d.paragraphs if p.text and not p.text.strip())
    assert sum(bool(r.font.underline) for r in sign.runs) == 2, "one line to sign on per person"


def test_names_side_by_side_are_filled_in_their_own_column(web_pdf):
    from app.modules.hr import docs_setup as DS
    from app.modules.hr import onboarding_docx_master as DM
    names = {"employer.signatory_name": "Meera Krishnan", "worker.full_name": "Rohan Deshmukh", "employment.position_title": "Analyst Inc."}
    reps = DS.blank_placeholders([{"id": "c", "text": "[JOB_TITLE] [AUTHORIZED_SIGNATORY_NAME] [CANDIDATE_FULL_NAME]"}])
    filled, _left = DM.fill(P.convert(web_pdf), lambda k: names.get(k, "x"), reps)
    assert "Meera Krishnan\tRohan Deshmukh" in [p.text for p in docx.Document(io.BytesIO(filled)).paragraphs]


def test_signatures_go_on_the_drawn_lines(web_pdf):
    from pypdf import PdfReader
    from app.modules.hr import onboarding_docx_master as DM
    marks = PdfReader(io.BytesIO(DM.add_sign_anchors(web_pdf))).named_destinations
    at = {k.split("sig-")[1]: (round(float(v["/Left"])), round(842 - float(v["/Top"]))) for k, v in marks.items() if "sig-" in k}
    assert at["employer"][0] == 63 and at["candidate"][0] == 309, "not on the sentence asking to sign"
    assert all(315 <= y <= 322 for _x, y in at.values())


def test_a_font_without_a_name_is_told_by_its_letter_widths():
    from app.modules.hr.pdf_font_widths import LETTERS, WIDTHS

    class Page:
        def __init__(self, look, spread=0.0):
            x, chars = 0.0, []
            for ch in "Offer of Employment Agreement":
                chars.append({"c": ch, "origin": (x, 0)})
                x += ((WIDTHS[look][LETTERS.index(ch)] if ch in LETTERS else 250) / 1000 + spread) * 10
            self.raw = {"blocks": [{"lines": [{"spans": [{"font": "Type3 (4 0 R)", "size": 10, "chars": chars}]}]}]}

        def get_fonts(self):
            return [(4, "n/a", "Type3", "", "F4", "")]

        def get_text(self, *_a, **_k):
            return self.raw
    for look in (("Arial", False, False), ("Arial", True, False), ("Georgia", True, False), ("Times New Roman", False, False)):
        assert P._nameless_fonts(Page(look)) == {"Type3 (4 0 R)": look}
    assert P._nameless_fonts(Page(("Arial", True, False), spread=0.08)) == {"Type3 (4 0 R)": ("Arial", True, False)}, "letters set apart"


def test_a_narrower_table_found_by_the_pdf_library_never_replaces_the_full_one(web_pdf, monkeypatch):
    """A newer PyMuPDF sees the same rows in a narrower box and would lose the table's width and its own lines."""
    import fitz
    from types import SimpleNamespace as NS
    page = fitz.open("pdf", web_pdf)[0]
    full = P._lined_tables(page, {})[0]
    rows = [NS(cells=[(51, 140, 300, 164), (300, 140, 430, 164)], bbox=(51, 140, 430, 164)) for _ in full["rows"]]
    part = NS(row_count=len(rows), col_count=2, bbox=(51, 140, 430, 214), rows=rows, extract=lambda: full["rows"])
    monkeypatch.setattr(type(page), "find_tables", lambda self, **k: NS(tables=[part]))
    got = P._tables(page)
    assert len(got) == 1 and round(sum(got[0]["widths"])) == 493


def test_a_signature_block_never_splits_over_two_pages(web_pdf):
    ps = docx.Document(io.BytesIO(P.convert(web_pdf))).paragraphs
    at = [i for i, p in enumerate(ps) if not p.text.strip() and "\t" in p.text]
    assert at, "the drawn signing lines are in the file"
    for i in at:
        assert ps[i - 1].paragraph_format.keep_with_next and ps[i].paragraph_format.keep_with_next
