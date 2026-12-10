"""
Workflow Agent, documents (AI-005, AI-006; brief s.3C): "Prepare the onboarding documents / the NDA and affidavit for <hire>".

The organization's own approved package documents (Job Description, Daily KPI, NDA, Affidavit of Employment Exclusivity ...):
checked with the package's own readiness rules, every gap named with where to fix it, and only the ready ones put in the hire's
prepared queue after the asker approves the plan. The Copilot never writes document wording and never sends, issues or signs.
"""
import pytest

from app.modules.assistant import action_service, conversation_service
from app.modules.assistant.models import ChatConversation, WorkflowStatus
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr import onboarding_package as P
from app.modules.hr.models import OnboardingDocument
from tests.doc_templates.test_dt_offer_package import (ANALYST, GOVERNING_LAW, INPUTS, SETTINGS, V2_PROFILE, _all_clauses, _new_hire)


@pytest.fixture(autouse=True)
def _v2_terms(world):
    from types import SimpleNamespace
    from app.modules.hr import company_profile, onboarding_profiles
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    company_profile.save_profile(world.db, actor, V2_PROFILE)
    onboarding_profiles.save_role(world.db, actor, "analyst", ANALYST)


def _ask(world, who, text):
    person = world.u[who]
    conv = ChatConversation(organization_id=person.organization_id, employee_id=person.id, title="t")
    world.db.add(conv)
    world.db.commit()
    turn = conversation_service.create_and_process_turn(world.db, conv, person, text)
    out = conversation_service.serialize_turn(world.db, turn)
    wf = next((a["workflow_id"] for a in out["next_actions"] if a["type"] == "review_workflow"), None)
    return out["answer_text"], wf


def _ready(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": {
        **_all_clauses(), "governing_law": {"text": GOVERNING_LAW}}}).status_code == 200


def _card(world, who, wf):
    from app.modules.assistant.action_router import _serialize
    return _serialize(world.db, action_service.get_workflow(world.db, 1, world.u[who].id, wf))


def _approve_and_run(world, who, wf, key="k1"):
    p = world.u[who]
    w = action_service.validate_workflow(world.db, 1, p.id, wf)
    assert w.status == WorkflowStatus.VALIDATED, [(v.rule_name, v.message) for v in w.validations]
    action_service.confirm_workflow(world.db, 1, p.id, wf, action_service.get_confirmation_token(world.db, w))
    return action_service.execute_workflow(world.db, 1, p.id, wf, key)


def _queued(world, h):
    world.db.refresh(h)
    return set(((h.profile_details or {}).get("_package") or {}).get("queued") or {})


ALL4 = "Prepare the Job Description, NDA, Affidavit of Employment Exclusivity and Daily KPI for Nora Newstarter"


def test_missing_details_are_named_with_where_to_fix_them_and_nothing_is_prepared(world):
    h, _ = _new_hire(world)                                              # no company clauses, no per-hire inputs yet
    answer, wf = _ask(world, "a_hr", "Prepare the NDA for Nora Newstarter")
    assert wf is not None
    card = _card(world, "a_hr", wf)
    assert card["title"] == "Prepare documents" and card["editable"] is False
    assert any("Non-Disclosure Agreement" in n and "Missing" in n for n in card["notes"]), card["notes"]
    w = action_service.validate_workflow(world.db, 1, world.u["a_hr"].id, wf)
    assert w.status == WorkflowStatus.DRAFT
    msg = " ".join(v.message for v in w.validations if not v.passed)
    assert "Nothing can be prepared yet" in msg and "Fill these in" in msg
    assert _queued(world, h) == set()


def test_ready_documents_are_queued_for_hr_after_approval_and_nothing_is_sent(world):
    _ready(world)
    h, _ = _new_hire(world)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    mail_before = len(world.mail)
    answer, wf = _ask(world, "a_hr", ALL4)
    card = _card(world, "a_hr", wf)
    assert "Nora Newstarter" in card["summary"]
    # what is ready is planned; what is not is explained, with the missing mandatory detail named (AI-006)
    assert "Job Description" in card["plan"][0] and "Daily Key Performance Indicators" in card["plan"][0]
    assert "Non-Disclosure Agreement" not in card["plan"][0]
    gaps = " ".join(card["notes"])
    assert "Can't prepare Non-Disclosure Agreement" in gaps and "Can't prepare Affidavit of Employment Exclusivity" in gaps
    assert "postal address" in gaps
    assert _queued(world, h) == set(), "nothing happens before the approval"

    wfo = _approve_and_run(world, "a_hr", wf)
    assert wfo.status == WorkflowStatus.COMPLETED
    assert _queued(world, h) == {"job_description", "daily_kpi"}, "only the ready ones are queued; the others are held"
    held = ((world.db.refresh(h) or h).profile_details or {}).get("_package", {}).get("auto_held", {})
    assert {"nda", "exclusivity_affidavit"} <= set(held)
    view = P.package_view(world.db, h)
    assert all(d["state"] in ("not_sent", "declined") for d in view["documents"]), "prepared is not sent"
    assert not world.db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == h.id,
                                                          OnboardingDocument.document_id.isnot(None)).count()
    assert len(world.mail) == mail_before, "no e-mail went out"
    lines = _card(world, "a_hr", wf)["result_lines"]
    assert any("Prepared for HR to review and send" in l for l in lines) and any("Held, missing details" in l for l in lines)
    assert any("Nothing was sent" in l for l in lines)

    # the gap is filled; asking again prepares the rest and does not touch what is already prepared
    ok = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs",
                   json={"values": {**INPUTS, "worker.postal_address": "1 Test Road, Leeds LS1 1AA"}})
    assert ok.status_code == 200, ok.text
    answer2, wf2 = _ask(world, "a_hr", ALL4)
    card2 = _card(world, "a_hr", wf2)
    assert "Non-Disclosure Agreement" in card2["plan"][0] and "Affidavit of Employment Exclusivity" in card2["plan"][0]
    assert any("Already prepared" in n for n in card2["notes"])
    _approve_and_run(world, "a_hr", wf2, key="k2")
    assert _queued(world, h) == {"job_description", "daily_kpi", "nda", "exclusivity_affidavit"}
    assert len(world.mail) == mail_before
    assert not world.db.query(GeneratedDocument).filter(GeneratedDocument.status.in_(("ISSUED", "EXECUTED"))).count(), "nothing issued or signed"

    answer3, wf3 = _ask(world, "a_hr", ALL4)                             # everything prepared: nothing left to do
    w3 = action_service.validate_workflow(world.db, 1, world.u["a_hr"].id, wf3)
    assert w3.status == WorkflowStatus.DRAFT
    assert any("Already done" in v.message for v in w3.validations if not v.passed)


def test_the_whole_package_is_what_onboarding_documents_means(world):
    _ready(world)
    h, _ = _new_hire(world)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    answer, wf = _ask(world, "a_hr", "Prepare the onboarding documents for Nora Newstarter")
    card = _card(world, "a_hr", wf)
    assert card["plan"] or card["notes"], "every unsent package document is either planned or explained"
    listed = " ".join(card["plan"] + card["notes"])
    assert "Non-Disclosure Agreement" in listed and "Job Description" in listed


@pytest.mark.parametrize("who", ["a_emp", "a_manager"])
def test_an_employee_or_manager_is_refused_before_anything_is_drafted(world, who):
    _new_hire(world)
    answer, wf = _ask(world, who, "Prepare the NDA for Nora Newstarter")
    assert wf is None and "HR admins" in answer


def test_another_organizations_new_hire_is_not_found(world):
    _new_hire(world)
    answer, wf = _ask(world, "a_hr", "Prepare the NDA for Somebody Else")
    card = _card(world, "a_hr", wf)
    w = action_service.validate_workflow(world.db, 1, world.u["a_hr"].id, wf)
    assert w.status == WorkflowStatus.DRAFT and "couldn't find" in answer
    assert card["plan"] == []
