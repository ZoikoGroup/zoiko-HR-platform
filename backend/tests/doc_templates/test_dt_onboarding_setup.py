"""One-step onboarding document setup: an organization admin attests the unchanged starters of the commencement / welcome
letter (HR-ONB-007) and the onboarding checklist (HR-ONB-004) for a country, after which an approved Copilot draft (D9)
can be handed to them."""
from app.modules.doc_templates import copilot_drafts
from app.modules.doc_templates.models import EmployerEntity, JurisdictionPack, TemplateApprovalRecord, TemplateVariant

URL = "/hr/onboarding/document-setup"


def _body(**kw):
    return {"country": "GB", "attestation_accepted": True, "signed_name": "Avery Admin", **kw}


def test_overview_lists_both_templates_and_who_may_attest(world):
    r = world.get("a_hr", URL, params={"country": "GB"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["can_attest"] is False and d["entity"]["legal_name"] == "Tenant A Employer Ltd"
    assert {t["canonical_id"]: t["state"] for t in d["templates"]} == {"HR-ONB-007": "ready_from_starter",
                                                                       "HR-ONB-004": "ready_from_starter"}
    assert world.get("a_admin", URL).json()["can_attest"] is True
    assert world.get("a_emp", URL).status_code == 403


def test_only_an_org_admin_with_the_typed_name_can_release(world):
    assert world.post("a_hr", URL, json=_body()).status_code == 403
    r = world.post("a_admin", URL, json=_body(signed_name="Someone Else"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "NAME_MISMATCH"
    assert world.post("a_admin", URL, json=_body(attestation_accepted=False)).status_code == 422
    assert world.db.query(TemplateVariant).filter(TemplateVariant.canonical_id.in_(("HR-ONB-007", "HR-ONB-004")),
                                                  TemplateVariant.owner_organization_id == 1).count() == 0


def test_setup_needs_an_employing_legal_entity(world):
    world.db.query(EmployerEntity).filter_by(organization_id=1).update({"status": "inactive"})
    world.db.commit()
    r = world.post("a_admin", URL, json=_body())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NO_EMPLOYER_ENTITY"


def test_setup_releases_both_and_a_copilot_welcome_letter_can_then_be_handed_off(world):
    assert copilot_drafts.check(world.db, world.u["a_hr"], "welcome_letter", world.u["a_emp"].id) is not None
    r = world.post("a_admin", URL, json=_body())
    assert r.status_code == 200, r.text
    assert sorted(r.json()["released"]) == ["HR-ONB-004", "HR-ONB-007"]
    pack = world.db.query(JurisdictionPack).filter_by(country="GB", owner_organization_id=1, scope_type="TENANT").one()
    assert pack.status == "ACTIVE" and pack.attested_by == world.u["a_admin"].id
    v = world.db.query(TemplateVariant).filter_by(pack_id=pack.id, canonical_id="HR-ONB-007", status="ACTIVE").one()
    assert v.released_by == v.reviewed_by == world.u["a_admin"].id and v.legal_review["mode"] == "STARTER_SINGLE_ADMIN_ATTESTATION"
    assert world.db.query(TemplateApprovalRecord).filter_by(variant_id=v.id).one().record_pdf_sha256
    assert copilot_drafts.check(world.db, world.u["a_hr"], "welcome_letter", world.u["a_emp"].id) is None
    assert copilot_drafts.check(world.db, world.u["a_hr"], "onboarding_checklist", world.u["a_emp"].id) is None
    again = world.post("a_admin", URL, json=_body()).json()                       # running it again changes nothing
    assert again["released"] == [] and {t["state"] for t in again["templates"]} == {"released"}
    # the other organization is untouched
    assert world.get("b_admin", URL, params={"country": "GB"}).json()["pack"] is None
