"""A table of an organisation's own form, filled in online: its printed labels are kept and its headings are filled in."""
from types import SimpleNamespace

from app.modules.hr import onboarding_package_forms as F

BLOCKS = [{"t": "table", "headers": ["Company", "{{company.short_name}}"], "rows": [
    ["Employee Name", "{{worker.full_name}}"], ["Employee ID", "____________"], ["Aadhaar", "XXXX XXXX ____"]]}]


def _items(monkeypatch):
    ctx = SimpleNamespace(values={"company.short_name": "Acme", "worker.full_name": "Kavya Menon"},
                          field_value=lambda k: "", clause_value=lambda k: None)
    monkeypatch.setattr(F, "_context", lambda *a: ctx)
    monkeypatch.setattr(F.R, "blocks", lambda *a, **k: BLOCKS)
    return F.schema(None, SimpleNamespace(candidate_name="Kavya Menon"), "org:X")


def test_labels_are_fixed_and_headings_filled(monkeypatch):
    table = _items(monkeypatch)[0]
    assert table["headers"] == ["Company", "Acme"], "never a raw {{code}}"
    assert [r[0].get("fixed") for r in table["rows"]] == [True, True, True]
    assert table["rows"][0][1]["value"] == "Kavya Menon"
    assert table["rows"][1][1] == {"value": "", "placeholder": ""}
    assert table["rows"][2][1]["placeholder"] == "XXXX XXXX ____"


def test_labels_survive_into_the_filled_document(monkeypatch):
    items = _items(monkeypatch)
    answers = F.clean_answers(items, {"b0": [["", "Kavya Menon"], ["typed over", "KC-014"], ["", ""]]})
    assert answers["b0"] == [["Employee Name", "Kavya Menon"], ["Employee ID", "KC-014"], ["Aadhaar", ""]]
    filled = F.fill_blocks(BLOCKS, answers)[0]
    assert filled["rows"][1] == ["Employee ID", "KC-014"]
    # a form sent before labels were kept: the label comes from the document
    old = F.fill_blocks(BLOCKS, {"b0": [["", "Kavya Menon"], ["", "KC-014"], ["", ""]]})[0]
    assert [r[0] for r in old["rows"]] == ["Employee Name", "Employee ID", "Aadhaar"]
