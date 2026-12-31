"""An organisation's own onboarding forms: the new hire's details fill the boxes, HR types the rest on the page, and both are
written into the organisation's own Word file."""
import copy
import io

import docx
import pytest

from app.modules.doc_templates import storage
from app.modules.hr import offer_letter_overlay as O
from app.modules.hr import onboarding_autofill as AF
from app.modules.hr import onboarding_docx_master as DM
from app.modules.hr import onboarding_package as P
from app.modules.hr.models import OnboardingDocument
from tests.doc_templates.test_dt_org_documents_everywhere import _text, _v2_terms  # noqa: F401  (_v2_terms: autouse fixture)
from tests.doc_templates.test_dt_package_org import _hire, _ready, _release


@pytest.fixture(autouse=True)
def _built_in_drawing(monkeypatch):
    monkeypatch.setattr(O, "_word_exe", lambda: None)
    monkeypatch.setattr(DM, "available", lambda: False)


def _grid(d, rows):
    """Boxes with a bold label and an empty line under it, two in a row (the form in the user's screenshot)."""
    t = d.add_table(rows=len(rows), cols=2)
    t.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, label in enumerate(row):
            cell = t.cell(r, c)
            if label:
                cell.paragraphs[0].add_run(label).bold = True
                cell.add_paragraph("")


def _form() -> bytes:
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "ACME LETTERHEAD"
    d.add_heading("Employee Personal Information Form", 1)
    d.add_paragraph("Please check every detail.")
    d.add_heading("A. Employment details", 2)
    _grid(d, [["Employee full legal name", "Preferred name"], ["Employee ID (HR to assign)", "Job title / designation"],
              ["Department / team", "Reporting manager"], ["Work location", "Employment type"], ["Date of joining", "Work email address"]])
    d.add_heading("B. Personal and contact details", 2)
    _grid(d, [["Date of birth (if required)", "Personal email"], ["Bank account number", "Passport number"]])
    d.add_heading("C. Emergency contact", 2)
    _grid(d, [["Full name", "Relationship"], ["Phone number", "Address"]])
    d.add_heading("D. Declaration", 2)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(1, 0).text = "Employee signature", "Name"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _setup(world, data=None):
    _ready(world)
    r = world.post("a_admin", "/hr/onboarding/docs-setup/docx-import", files={"file": ("form.docx", data or _form())},
                   data={"title": "Personal Information Form"})
    assert r.status_code == 200, r.text
    _release(world, r.json()["variant_id"])
    cid = r.json()["canonical_id"]
    assert world.post("a_admin", "/hr/onboarding/package/documents", json={"canonical_id": cid, "mode": "ACKNOWLEDGE"}).status_code == 200
    h, _ = _hire(world)
    return h, "org:" + cid


def _view(world, h, cat):
    return P.document_edit_view(world.db, h, cat)


def _cells(data: bytes) -> list:
    return [c.text for t in docx.Document(io.BytesIO(data)).tables for row in t.rows for c in row.cells]


def _box(cells, label):
    return next(c for c in cells if c.startswith(label))


def test_the_new_hires_details_fill_the_boxes_and_the_file_keeps_its_design(world):
    h, cat = _setup(world)
    data, _name = P.document_docx(world.db, h, cat)
    cells = _cells(data)
    assert _box(cells, "Employee full legal name") == "Employee full legal name\nNora Newstarter"
    assert _box(cells, "Personal email") == f"Personal email\n{h.email}"
    assert "\n" in _box(cells, "Job title / designation").strip() and "\n" in _box(cells, "Date of joining").strip()
    for untouched in ("Bank account number", "Passport number", "Full name", "Relationship", "Phone number", "Employee signature", "Name"):
        assert _box(cells, untouched).strip() == untouched, untouched
    d = docx.Document(io.BytesIO(data))
    assert d.sections[0].header.paragraphs[0].text == "ACME LETTERHEAD"
    ps = d.tables[0].cell(0, 0).paragraphs
    assert len(ps) == 2 and ps[0].runs[0].bold and not any(r.bold for r in ps[1].runs), "the answer goes on the empty line, not bold"
    pdf = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/{cat}/preview.pdf")
    assert pdf.status_code == 200 and "Nora Newstarter" in _text(pdf.content)
    empty = _view(world, h, cat)["empty_boxes"]
    assert "Preferred name" in empty and "Employee full legal name" not in empty


def test_what_hr_types_is_written_into_the_word_file_and_sent(world):
    h, cat = _setup(world)
    view = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/{cat}/edit")
    assert view.status_code == 200, view.text
    content = copy.deepcopy(view.json()["content"])
    grid = next(b for b in content if b["type"] == "table")
    assert grid["columns"][1] == "Preferred name"
    grid["columns"][1] = "Preferred name<br/>Nory"
    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/{cat}/edit", json={"content": content})
    assert r.status_code == 200, r.text
    world.db.expire_all()
    cells = _cells(P.document_docx(world.db, h, cat)[0])
    assert _box(cells, "Preferred name") == "Preferred name\nNory"
    assert _box(cells, "Employee full legal name").endswith("Nora Newstarter")
    body = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package", json={"categories": [cat]}).json()
    assert cat in {i["category"] for i in body["issued"]}, body
    world.db.expire_all()
    row = world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id, category=cat).one()
    assert P.issued_meta(row)["layout"] == "word"
    text = _text(storage.get_store().get(row.file_path))
    assert "Nory" in text and "Nora Newstarter" in text and "ACME LETTERHEAD" in text
    assert _box(_cells(P.document_docx(world.db, h, cat)[0]), "Preferred name").endswith("Nory")


def test_a_detail_known_after_hr_saved_still_fills_its_box_but_a_cleared_one_stays_empty(world):
    from app.modules.hr.onboarding_autofill import fill
    blocks = [{"type": "table", "columns": ["Preferred name", "Personal email"], "rows": [["City", "Country"]]}]
    out, _ = fill(blocks, lambda k: "X", only={"preferred name", "city"})
    assert out[0]["columns"] == ["Preferred name<br/>X", "Personal email"] and out[0]["rows"] == [["City<br/>X", "Country"]]


@pytest.mark.parametrize("label,context,key", [
    ("Employee full legal name", "", "full_name"), ("Job title / designation", "", "position"), ("Employee ID (HR to assign)", "", "employee_id"),
    ("Date of joining:", "", "start_date"), ("Work email address", "", "work_email"), ("E-mail", "", "email"),
    ("Name", "emergency contact", "emergency_name"), ("Phone number", "emergency contact", "emergency_phone"),
    ("Address", "emergency contact", None), ("Name", "nominee details", None), ("Phone", "previous employer", None),
    ("Bank name", "", None), ("PAN number", "", None), ("Employee signature", "", None), ("Date", "", None), ("Reason for leaving", "", None)])
def test_what_a_label_asks_for(label, context, key):
    assert AF.key_of(label, context) == key


def test_lists_and_beside_boxes():
    known = lambda k: {"full_name": "Nora", "email": "n@x.test"}.get(k, "")  # noqa: E731
    beside = [{"type": "table", "columns": ["Full name", ""], "rows": [["Email", "____"], ["City", ""]]}]
    out, empty = AF.fill(beside, known)
    assert out[0] == {"type": "table", "columns": ["Full name", "Nora"], "rows": [["Email", "n@x.test"], ["City", ""]]} and empty == ["City"]
    listing = [{"type": "table", "columns": ["Name", "Email", "Phone"], "rows": [["", "", ""], ["", "", ""]]}]
    assert AF.fill(listing, known)[0] == listing, "column headings of a list are left alone"
    line = [{"type": "paragraph", "text": "Employee name: ________"}, {"type": "paragraph", "text": "Name: ________"}]
    assert [b["text"] for b in AF.fill(line, known)[0]] == ["Employee name: Nora", "Name: ________"]


def test_values_are_printed_as_plain_text():
    assert AF._clean("<b>A</b> {{worker.full_name}}\n**B**") == "A { {worker.full_name} } B"


def test_a_pdf_design_can_be_sent(world, monkeypatch):
    h, cat = _setup(world)
    real = DM._draw
    monkeypatch.setattr(DM, "_draw", lambda *a, **k: {x: y for x, y in real(*a, **k).items() if x != "docx"})
    body = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package", json={"categories": [cat]})
    assert body.status_code == 200 and cat in {i["category"] for i in body.json()["issued"]}, body.text


