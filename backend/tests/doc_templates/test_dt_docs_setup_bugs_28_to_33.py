"""HR Admin bugs 28-33: file order and limit, the source viewer, the original download, probation and leave types."""
from app.modules.hr import docs_setup as DS
from app.modules.hr import onboarding_package as P
from tests.doc_templates.test_dt_docs_setup import _accept_all, _docx, _on, _props, _session, _upload, no_ai  # noqa: F401

BASE = "/hr/onboarding/docs-setup/sessions"
HANDBOOK = _docx([(1, "Probation Policy"), "Effective from 01 January 2027", "Probation: 6 months. Notice period: 15 days during probation.",
                  "You have completed your 6 month probation and are confirmed from 04 July 2027.", (1, "Leave Policy"),
                  "Casual leave: 12 days per year.", "Sick leave: 10 days per year.", "Earned leave: 18 days per year.",
                  "Maternity leave: 26 weeks."], header="Acme Analytics")


def _reviewed(world, name="07_handbook.docx", data=HANDBOOK):
    sid = _session(world)["id"]
    r = _upload(world, sid, name, data, label="handbook")
    assert r.status_code == 200, r.text
    r = world.post("a_admin", f"{BASE}/{sid}/analyse")
    assert r.json()["status"] == "review", r.text
    return sid


def test_files_are_listed_by_name_and_the_limit_is_explained(world, monkeypatch):
    sid = _session(world)["id"]
    for name in ("02_contract.docx", "10_policy.docx", "01_offer.docx"):
        assert _upload(world, sid, name, _docx([name, "Some text for " + name])).status_code == 200
    files = world.get("a_admin", f"{BASE}/{sid}").json()["files"]
    assert [f["filename"] for f in files] == ["01_offer.docx", "02_contract.docx", "10_policy.docx"]
    monkeypatch.setattr(DS, "MAX_FILES", 3)
    r = _upload(world, sid, "11_extra.docx", _docx(["Extra"]))
    assert r.status_code >= 400 and "You can upload up to" in r.text


def test_the_source_opens_highlighted_and_downloads_unchanged(world, no_ai):  # noqa: F811
    import fitz
    sid = _reviewed(world)
    src = next(p for p in _props(world, sid) if p["target_key"] == "leave_entitlement.sick")["sources"][0]
    link = world.get("a_admin", f"{BASE}/{sid}/files/{src['file_id']}/view", params={"chunk": src["chunk_id"]}).json()["url"].split("#")[0]
    original = world.client.get(link)
    assert original.content == HANDBOOK and "07_handbook.docx" in original.headers["content-disposition"]
    shown = world.client.get(f"{link}/preview", params={"chunk": src["chunk_id"]})
    assert shown.status_code == 200 and shown.content[:4] == b"%PDF"
    pdf = fitz.open(stream=shown.content, filetype="pdf")
    page = pdf[int(shown.headers["x-preview-page"]) - 1]
    marks = [page.get_textbox(a.rect) for a in page.annots()]
    assert marks and "Sick leave" in " ".join(marks) and "Maternity" not in " ".join(marks)
    assert world.client.get("/hr/onboarding/docs-setup/file/not-a-token/preview").status_code in (403, 404, 410)


def test_probation_is_a_length_and_every_leave_type_is_saved(world, no_ai):  # noqa: F811
    sid = _reviewed(world)
    props = _props(world, sid)
    probation = [p for p in props if p["target_key"].endswith("assessment_months")]
    assert [(p["label"], p["proposed_value"], p["conflict_group"]) for p in probation] == [("Probation period", 6, None)]
    clause = [p["proposed_value"] for p in props if (p["target"], p["target_key"]) == ("clause", "probation")]
    assert all("Policy" not in c and "completed" not in c and "January" not in c for c in clause)
    leave = {p["target_key"]: p for p in props if p["target_key"].startswith("leave_entitlement")}
    assert {k: p["proposed_value"] for k, p in leave.items()} == {
        "leave_entitlement.casual": "12 days per year", "leave_entitlement.sick": "10 days per year",
        "leave_entitlement.earned": "18 days per year", "leave_entitlement.maternity": "26 weeks"}
    assert all(p["decision"] == "accepted" and not p["conflict_group"] for p in leave.values())
    url = f"{BASE}/{sid}/proposals/{leave['leave_entitlement.sick']['id']}"
    assert world.client.patch(url, json={"decision": "edited", "final_value": "some"}, headers=world._h("a_admin")).status_code >= 400
    assert world.client.patch(url, json={"decision": "edited", "final_value": "8 days"}, headers=world._h("a_admin")).status_code == 200
    _accept_all(world, sid)
    r = world.client.post(f"{BASE}/{sid}/apply", headers={**world._h("a_admin"), "Idempotency-Key": "bugs-28-33"})
    assert r.status_code == 200, r.text
    cfg = P.get_config(world.db, 1)
    assert {t["key"]: t["value"] for t in cfg["leave_types"]} == {
        "casual": "12 days per year", "sick": "8 days", "earned": "18 days per year", "maternity": "26 weeks"}
    assert set(cfg["leave_entitlement"].split("; ")) == {
        "Casual leave: 12 days per year", "Sick leave: 8 days", "Earned leave: 18 days per year", "Maternity leave: 26 weeks"}


def test_leave_typed_as_one_line_keeps_both_forms_in_step(world):
    actor = world.u["a_admin"]
    P.save_config(world.db, actor, {"leave_entitlement": "Casual leave: 5 days; Sick leave: 6 days per year"})
    assert [t["value"] for t in P.get_config(world.db, 1)["leave_types"]] == ["5 days", "6 days per year"]
    cfg = P.get_config(world.db, 1)
    P.save_config(world.db, actor, {k: cfg[k] for k in ("leave_entitlement", "leave_types")})
    assert P.get_config(world.db, 1)["leave_entitlement"] == cfg["leave_entitlement"], "saving a form back changes nothing"
