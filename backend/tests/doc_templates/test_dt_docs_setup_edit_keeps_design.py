"""Onboarding QA BUG-33: editing an uploaded Word document's wording keeps the file's design — only the edited text
changes, alignment / bold / tables stay — and the preview fills the company's own details."""
import io

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH

from app.modules.hr import onboarding_docx_master as DM


def _file():
    d = docx.Document()
    h = d.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = h.add_run("Job Application Form")
    r.bold = True
    p = d.add_paragraph("Please complete all sections in block letters.")
    right = d.add_paragraph("Ref: HR-005")
    right.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Position Applied For", "[Position]"
    t.cell(1, 0).text, t.cell(1, 1).text = "Department", "[Department]"
    d.add_paragraph("I confirm the details are true.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BEFORE = [{"type": "heading", "text": "Job Application Form"},
          {"type": "paragraph", "text": "Please complete all sections in block letters."},
          {"type": "paragraph", "text": "Ref: HR-005"},
          {"type": "table", "columns": ["Position Applied For", "{{employment.job_title}}"], "rows": [["Department", "{{employment.department}}"]]},
          {"type": "paragraph", "text": "I confirm the details are true."}]


def _read(data):
    d = docx.Document(io.BytesIO(data))
    return d, [p for p in d.paragraphs]


def test_an_edited_paragraph_changes_and_nothing_else_moves():
    after = [dict(b) for b in BEFORE]
    after[1] = {"type": "paragraph", "text": "Please complete every section in capital letters."}
    out = DM.apply_block_edits(_file(), BEFORE, after)
    d, ps = _read(out)
    assert ps[1].text == "Please complete every section in capital letters."
    assert ps[0].alignment == WD_ALIGN_PARAGRAPH.CENTER and ps[0].runs[0].bold, "heading untouched"
    assert ps[2].alignment == WD_ALIGN_PARAGRAPH.RIGHT, "the right-aligned line keeps its alignment"
    assert d.tables[0].cell(0, 0).text == "Position Applied For"


def test_heading_text_edit_keeps_its_alignment_and_bold():
    after = [dict(b) for b in BEFORE]
    after[0] = {"type": "heading", "text": "Job Application FM"}
    d, ps = _read(DM.apply_block_edits(_file(), BEFORE, after))
    assert ps[0].text == "Job Application FM" and ps[0].alignment == WD_ALIGN_PARAGRAPH.CENTER and ps[0].runs[0].bold


def test_a_table_cell_edit_lands_in_its_cell_with_tokens():
    after = [dict(b) for b in BEFORE]
    after[3] = {"type": "table", "columns": ["Role applied for", "{{employment.job_title}}"], "rows": [["Department", "{{employment.department}}"]]}
    d, _ = _read(DM.apply_block_edits(_file(), BEFORE, after))
    assert d.tables[0].cell(0, 0).text == "Role applied for"
    assert d.tables[0].cell(0, 1).text == "[Position]", "an unedited cell stays as uploaded (its mapped field fills it at issue)"


def test_added_and_removed_paragraphs():
    after = [BEFORE[0], BEFORE[1], {"type": "paragraph", "text": "Attach a recent photograph."}, BEFORE[3], BEFORE[4]]   # Ref removed, one added
    d, ps = _read(DM.apply_block_edits(_file(), BEFORE, after))
    texts = [p.text for p in ps if p.text]
    assert "Ref: HR-005" not in texts and "Attach a recent photograph." in texts
    assert texts.index("Attach a recent photograph.") == 2


def test_a_table_row_added_lands_in_the_files_table():
    after = [dict(b) for b in BEFORE]
    after[3] = {**BEFORE[3], "rows": BEFORE[3]["rows"] + [["Source", "Referral"]]}
    d, _ = _read(DM.apply_block_edits(_file(), BEFORE, after))
    assert [[c.text for c in r.cells] for r in d.tables[0].rows][2] == ["Source", "Referral"]
    assert d.tables[0].cell(0, 1).text == "[Position]"


def test_no_edit_returns_the_file_as_it_is():
    data = _file()
    assert DM.apply_block_edits(data, BEFORE, [dict(b) for b in BEFORE]) == data


def test_the_preview_prints_the_companys_own_details_and_an_example_new_hire(monkeypatch):
    seen = {}

    def fake_draw(kind, data, master, token_value, field_value, title, logo=None, org_name=""):
        seen.update(legal=token_value("company.legal_name"), phone=token_value("company.phone"),
                    worker=token_value("worker.full_name"))
        return {"pdf": b"%PDF-1.4"}
    monkeypatch.setattr(DM, "_draw", fake_draw)
    out = DM.preview_file(_file(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", [], "Form", "Zoiko",
                          known={"company.legal_name": "Zoiko Pvt Limited", "company.phone": "+91 83739 72927"})
    assert out == b"%PDF-1.4"
    assert seen["legal"] == "Zoiko Pvt Limited" and seen["phone"] == "+91 83739 72927"
    assert seen["worker"], "the new hire is an example person"
