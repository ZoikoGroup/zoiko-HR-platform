"""Editing an onboarding document for the whole organisation, and no document held for clause wording (HR Admin BUG-28);
"Fill in" addresses (BUG-34)."""
import copy

import pytest

from app.modules.doc_templates import renderer
from app.modules.doc_templates.models import TemplateVariant
from app.modules.hr import onboarding_clause_text as CT
from app.modules.hr import onboarding_package as P
from app.modules.hr import onboarding_package_content as C
from app.modules.hr import onboarding_package_render as R
from tests.doc_templates.test_dt_offer_package import ANALYST, INPUTS, SETTINGS, V2_PROFILE, _new_hire

BASE = "/hr/onboarding/package/documents"


@pytest.fixture(autouse=True)
def _company(world):
    from types import SimpleNamespace
    from app.modules.hr import company_profile, onboarding_profiles
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    assert world.put("a_admin", "/hr/onboarding/package/settings", json=SETTINGS).status_code == 200      # no clause wording
    company_profile.save_profile(world.db, actor, V2_PROFILE)
    onboarding_profiles.save_role(world.db, actor, "analyst", ANALYST)


def _text(pdf: bytes) -> str:
    return " ".join(renderer.pdf_text(pdf).split())


def _hire(world, **kw):
    h, _token = _new_hire(world, **kw)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    world.db.refresh(h)
    return h


def _with_address(world, **kw):
    h, token = _new_hire(world, **kw)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    assert world.client.put(f"/public/onboarding/{token}/details", json={
        "address": "5 River Road", "city": "York", "postal_code": "YO1 1AA", "country": "United Kingdom"}).status_code == 200
    world.db.refresh(h)
    return h


def _pdf(world, h, category):
    r = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/{category}/preview.pdf")
    assert r.status_code == 200, r.text
    return _text(r.content)


def _open(world, category="nda", who="a_admin"):
    r = world.get(who, f"{BASE}/{category}/content")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_document_is_never_held_for_clause_wording_and_prints_no_gap(world):
    h = _hire(world)
    docs = {d["category"]: d for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"]}
    assert not any(d["missing_clauses"] for d in docs.values())
    text = _pdf(world, h, "nda")
    for clutter in ("clause wording", "Not used.", "{{", "Counsel to"):
        assert clutter not in text, clutter
    assert "Remedies" not in text, "a section with no wording is left out"
    assert "Non-Competition" in text and "Nothing in this document stops" in text, "standard wording still prints"
    assert world.get("a_admin", "/hr/onboarding/settings-gaps").json()["clauses"] == []


def test_left_out_sections_close_up_in_numbering_and_contents(world):
    ctx = R.RenderContext(mode="issue", values={}, clauses={})
    blocks = R.content_for("employment_contract", ctx)
    nums = [b["num"] for b in blocks if b.get("t") == "clause" and b.get("num")]
    assert nums == [str(i) for i in range(1, len(nums) + 1)]
    toc = next(b for b in blocks if b.get("t") == "toc")
    assert [str(n) for n, _t in toc["entries"] if n] == nums
    titles = {b["title"] for b in blocks if b.get("t") == "clause"}
    assert "Remedies" not in titles and {"Remedies", "Probation"} <= {C.CLAUSES[k][0] for k in ctx.left_out}
    template = R.RenderContext(mode="template")
    assert any("remedies" in str(b) for b in R.content_for("employment_contract", template)), "the blank set shows every place"


def test_a_forms_blocks_keep_their_position_so_saved_answers_stay_with_their_question(world):
    ctx = R.RenderContext(mode="issue", values={}, clauses={})
    kept = R.blocks("job_application", ctx, keep_positions=True)
    assert len(kept) == len(R.expand(C.blocks_for("job_application"), ctx)) and any(b.get("t") == "blank" for b in kept)
    assert not any(b.get("t") == "blank" for b in R.blocks("job_application", ctx))


def test_references_to_section_numbers_are_never_renumbered():
    def section(n, item):
        return {"t": "clause", "num": n, "title": f"T{n}", "items": [item]}
    blocks = [section("1", "One"), section("2", {"t": "hook", "key": "remedies"}), section("3", "As section 1 says.")]
    out, left = CT.without_empty(blocks, lambda k: None)
    assert [b.get("num") for b in out if b.get("t") == "clause"] == ["1", "3"] and left == ["remedies"]


def test_wording_saved_earlier_and_a_company_name_ending_in_a_full_stop(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={
        "clauses": {"remedies": {"text": "The Company may ask a court for an injunction."}}}).status_code == 200
    h = _hire(world)
    assert "ask a court for an injunction" in _pdf(world, h, "nda"), "wording already saved keeps printing"
    ctx = R.RenderContext(mode="issue", values={"company.legal_name": "Acme Pvt. Ltd."})
    assert R.inline("with {{company.legal_name}}. This letter", ctx)[0] == "with Acme Pvt. Ltd. This letter"
    assert R.inline("**{{company.legal_name}}**. Next", ctx)[0] == "<b>Acme Pvt. Ltd.</b> Next"
    assert R.inline("{{company.legal_name}}, Leeds", ctx)[0] == "Acme Pvt. Ltd., Leeds"


@pytest.mark.parametrize("category", C.CATEGORIES)
def test_every_document_opens_as_plain_text_and_can_be_saved_and_released(world, category):
    doc = _open(world, category)
    assert doc["editable"] and doc["version"] == 0 and not doc["own_version"]
    assert not any(b["type"] == "clause" for b in doc["content"]) and "{{clause:" not in str(doc["content"])
    content = copy.deepcopy(doc["content"])
    content.insert(1, {"type": "paragraph", "text": "Added by our organisation."})
    r = world.put("a_admin", f"{BASE}/{category}/content", json={"content": content, "version": 0})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1
    again = _open(world, category)
    assert again["own_version"] and again["version"] == 1 and "Added by our organisation." in str(again["content"])
    r = world.get("a_admin", f"/hr/onboarding/package/test/{category}/preview.pdf?role=analyst")
    assert r.status_code == 200 and "Added by our organisation." in _text(r.content)


def test_the_admin_edits_any_wording_and_new_hires_get_it_at_once(world):
    before = _with_address(world)
    sent = world.post("a_admin", f"/hr/onboarding/new-hires/{before.id}/send-package", json={"categories": ["nda"]})
    assert sent.status_code == 200, sent.text
    assert [d["category"] for d in sent.json()["issued"]] == ["nda"], sent.text
    doc = _open(world)
    assert "Remedies" in doc["left_out"]
    content = copy.deepcopy(doc["content"])
    first = next(b for b in content if b["type"] == "section")
    first["items"] = ["Our own first section."]
    preview = world.post("a_admin", f"{BASE}/nda/content/preview.pdf", json={"content": content})
    assert preview.status_code == 200 and "Our own first section." in _text(preview.content)
    assert world.db.query(TemplateVariant).filter_by(owner_organization_id=1).count() == 0, "a preview saves nothing"
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": content, "version": 0}).status_code == 200
    h = _hire(world, email="second@example.com")
    assert "Our own first section." in _pdf(world, h, "nda")
    third = _with_address(world, email="third@example.com")
    out = world.post("a_admin", f"/hr/onboarding/new-hires/{third.id}/send-package", json={"categories": ["nda"]}).json()
    assert [d["category"] for d in out["issued"]] == ["nda"], "text shown only when a value is set never holds the document"
    assert "Our own first section." not in _pdf(world, before, "nda"), "a document already sent never changes"
    # an older window cannot overwrite the newer wording
    r = world.put("a_admin", f"{BASE}/nda/content", json={"content": doc["content"], "version": 0})
    assert r.status_code == 409 and "Someone else changed" in r.text
    # a second edit follows the first; the first is kept as history
    content[0] = {"type": "heading", "text": "Our NDA", "level": 1}
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": content, "version": 1}).json()["version"] == 2
    rows = world.db.query(TemplateVariant).filter_by(owner_organization_id=1).order_by(TemplateVariant.version).all()
    assert [v.status for v in rows] == ["RETIRED", "ACTIVE"]
    # and the standard document is one click away
    r = world.delete("a_admin", f"{BASE}/nda/content?version=2")
    assert r.status_code == 200, r.text
    assert _open(world)["version"] == 0


def test_only_the_organisation_admin_changes_a_document(world):
    doc = _open(world, who="a_hr")
    assert not doc["editable"] and "organisation admin" in doc["blocked_reason"]
    r = world.put("a_hr", f"{BASE}/nda/content", json={"content": doc["content"], "version": 0})
    assert r.status_code == 403
    assert world.delete("a_hr", f"{BASE}/nda/content").status_code == 403
    assert world.get("a_admin", f"{BASE}/made_up/content").status_code == 404
    content = copy.deepcopy(_open(world)["content"])
    content[1] = {"type": "paragraph", "text": "Tenant A only."}
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": content}).status_code == 200
    assert "Tenant A only." not in str(_open(world, who="b_admin")["content"])


def test_the_signature_block_and_unknown_fields_are_protected(world):
    doc = _open(world)
    r = world.put("a_admin", f"{BASE}/nda/content", json={"content": [b for b in doc["content"] if b["type"] != "signature_block"]})
    assert r.status_code == 422 and "signature block" in r.text
    bad = doc["content"] + [{"type": "paragraph", "text": "{{worker.made_up}}"}]
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": bad}).status_code == 422
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": []}).status_code == 422
    assert world.db.query(TemplateVariant).filter_by(owner_organization_id=1).count() == 0
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": doc["content"]}).json()["saved"] is False


def test_details_inside_saved_clause_wording_become_ordinary_fields(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={
        "clauses": {"remedies": {"text": "Report it to {{speak_up_channel}}."}}}).status_code == 200
    doc = _open(world)
    assert "{{clause.speak_up_channel}}" in str(doc["content"])
    content = doc["content"] + []
    content.insert(1, {"type": "paragraph", "text": "Read {{clause.employee_privacy_notice_url}}."})
    assert world.put("a_admin", f"{BASE}/nda/content", json={"content": content}).status_code == 200
    h = _hire(world)
    assert "Report it to Harper People" in _pdf(world, h, "nda") or "hr@tenant-a.example.com" in _pdf(world, h, "nda")
    nda = next(d for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"] if d["category"] == "nda")
    assert "clause.employee_privacy_notice_url" in [f["key"] for f in nda["missing_fields"]], "a detail with no value is still asked for"


def test_each_gap_says_which_field_fills_it(world):
    from app.modules.hr import onboarding_setup_check as SC
    assert SC._with_fill_path({"key": "company.phone", "settings_path": "/x#company-profile"})["fill_path"].endswith("#cp-phone")
    assert SC._with_fill_path({"key": "role.offer_responsibilities", "settings_path": P._settings_path("role.offer_responsibilities")}
                              )["fill_path"] == P._settings_path("role.offer_responsibilities")
    docs = world.get("a_admin", "/hr/onboarding/package/test").json()["documents"]
    assert all(g["fill_path"].startswith("/zoiko-hr/onboarding/settings#") for d in docs for g in d["settings_gaps"])
