"""M6.2: "Prepare the onboarding for <new hire>" through the workflow agent, against the real onboarding and document
services. The plan lists only what is still needed (and why something cannot be done yet); nothing runs until the HR
person confirms; outward steps (task owners notified, the new hire e-mailed) need their own confirmation; the welcome
letter is prepared in Generated documents and never issued by the agent; asking again afterwards finds nothing to do.
"""
from datetime import date, timedelta

import pytest

from app.config import settings
from app.modules.assistant import agent_intents, orchestration_service as orch
from app.modules.assistant.agent import service
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr.models import (OnboardingChecklist, OnboardingChecklistItem, OnboardingDocument, OnboardingNewHire)

SETUP = "/hr/onboarding/document-setup"


@pytest.fixture
def agent(world, monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    db = world.db
    db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.AGENT_ENABLED, is_enabled=True))
    template = OnboardingChecklist(organization_id=1, name="IT setup", category="IT", status="pending")
    db.add(template)
    db.commit()
    db.add(OnboardingChecklistItem(organization_id=1, checklist_id=template.id, title="Create laptop account",
                                   assignee_employee_id=world.u["a_manager"].id))
    from app.modules.hr import onboarding_flow, onboarding_org_settings as OS
    s = onboarding_flow.get_settings(db, 1)
    s.auto_template_ids = [template.id]
    s.required_document_categories = sorted(OS.active_keys(db, 1))[:1]
    hire = OnboardingNewHire(organization_id=1, candidate_name="Nora Newstarter", email="nora.newstarter@example.com",
                             position="Analyst", joining_date=date.today() + timedelta(days=14), status="offer_accepted",
                             work_country="GB", manager_id=world.u["a_manager"].id)
    db.add(hire)
    db.commit()
    sent = {"invite": [], "tasks": []}
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_onboarding_invite", lambda to, *a, **k: sent["invite"].append(to) or True)
    monkeypatch.setattr(email_service, "send_onboarding_task_assigned", lambda to, *a, **k: sent["tasks"].append(to) or True)
    return world, hire, template, sent


def _left_for(world, who, name, today=None):
    from app.modules.assistant.adapters.zoiko_hr import person_status
    from app.modules.assistant.copilot_core import next_actions
    return next_actions.render_person(person_status.lookup(world.db, world.u[who], name, today=today))


def _steps(plan_json):
    return {s["step_id"]: s for s in plan_json["steps"]}


def test_onboarding_requests_are_routed_to_the_agent_and_document_requests_to_drafting():
    assert orch.classify_intent("Prepare the onboarding for Nora Newstarter") == "agent_plan"
    assert orch.classify_intent("Start onboarding for Nora") == "agent_plan"
    assert orch.classify_intent("Complete the onboarding preparation for Nora") == "agent_plan"
    assert orch.classify_intent("Prepare the onboarding documents for Nora") == "draft_request"
    assert orch.classify_intent("Prepare an onboarding checklist for Nora") == "draft_request"
    assert orch.classify_intent("How do I start onboarding for a new hire?") != "agent_plan"


def test_the_plan_says_what_is_needed_and_why_the_letter_cannot_be_prepared_yet(agent):
    world, hire, template, sent = agent
    out = agent_intents.prepare(world.db, world.u["a_hr"], 101, "Prepare the onboarding for Nora Newstarter")
    assert out.plan_id and not out.restricted
    plan = service.serialize(world.db, world.u["a_hr"], service.get(world.db, world.u["a_hr"], out.plan_id))
    steps = _steps(plan)
    assert steps["assign_checklists"]["state"] == "proposed" and steps["assign_checklists"]["kind"] == "outward"
    assert "'IT setup'" in steps["assign_checklists"]["detail"] and "1 task owner(s) are notified" in steps["assign_checklists"]["detail"]
    assert steps["request_documents"]["state"] == "proposed"
    assert steps["prepare_welcome_letter"]["state"] == "unavailable"            # no employee account yet
    assert "employee account" in steps["prepare_welcome_letter"]["failure_message"]
    assert steps["send_portal_invite"]["state"] == "proposed" and steps["send_portal_invite"]["kind"] == "outward"
    assert "Nothing has been done yet" in out.text and "can't be done yet" in out.text
    # building the plan changed nothing
    assert world.db.query(OnboardingChecklist).filter_by(onboarding_new_hire_id=hire.id).count() == 0
    assert world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=hire.id).count() == 0
    assert sent == {"invite": [], "tasks": []}


def test_confirmed_steps_run_through_the_onboarding_services_and_the_letter_is_never_issued(agent):
    world, hire, template, sent = agent
    r = world.post("a_admin", SETUP, json={"country": "GB", "attestation_accepted": True, "signed_name": "Avery Admin"})
    assert r.status_code == 200, r.text                                         # the welcome letter is released for GB
    hr = world.u["a_hr"]
    # before the employee account exists (it is created at offer acceptance) the letter is not attempted: said plainly
    early = _steps(service.serialize(world.db, hr, service.create(world.db, hr, goal_id="prepare_onboarding",
                                                                   subject_id=hire.id)))
    assert early["prepare_welcome_letter"]["state"] == "unavailable"
    assert "employee account" in early["prepare_welcome_letter"]["failure_message"]
    hire.employee_id = world.u["a_emp2"].id                                    # the account exists (day one)
    world.db.commit()
    plan = service.create(world.db, hr, goal_id="prepare_onboarding", subject_id=hire.id)
    steps = _steps(service.serialize(world.db, hr, plan))
    assert steps["prepare_welcome_letter"]["state"] == "proposed", steps["prepare_welcome_letter"]["failure_message"]
    all_steps = [s for s, v in steps.items() if v["state"] == "proposed"]
    with pytest.raises(service.AgentError) as e:                               # outward steps need their own yes
        service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=all_steps, outward_confirmed=[])
    assert e.value.code == "OUTWARD_NOT_CONFIRMED" and sorted(e.value.fields) == ["assign_checklists", "send_portal_invite"]
    service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=all_steps,
                    outward_confirmed=["assign_checklists", "send_portal_invite"])
    plan = service.run(world.db, hr, plan.id)
    out = _steps(service.serialize(world.db, hr, plan))
    assert plan.state == "completed", {k: (v["state"], v["failure_message"]) for k, v in out.items()}
    assert world.db.query(OnboardingChecklist).filter_by(onboarding_new_hire_id=hire.id, template_id=template.id).count() == 1
    assert world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=hire.id, status="requested").count() == 1
    doc = world.db.get(GeneratedDocument, out["prepare_welcome_letter"]["result"]["document_id"])
    assert doc.canonical_id == "HR-ONB-007" and doc.status not in ("ISSUED", "ACKNOWLEDGED")
    assert sent["invite"] == ["nora.newstarter@example.com"] and sent["tasks"] == [world.u["a_manager"].email]
    assert "url" not in str(out["send_portal_invite"]["result"]) and "token" not in str(out["send_portal_invite"]["result"])
    # asking again: everything is done, nothing runs twice
    again = service.create(world.db, hr, goal_id="prepare_onboarding", subject_id=hire.id)
    assert (again.state, again.stop_code) == ("completed", "NOTHING_TO_DO")
    # M6.4: "What is left for Nora?" shows the letter waiting to be issued and nothing more for the Copilot to do
    text = _left_for(world, "a_hr", "Nora")
    assert f"**Prepared, waiting for you**\n- Welcome letter {doc.document_number}: prepared, not issued yet" in text
    assert "The Copilot can prepare" not in text


def test_only_hr_of_the_organization_and_only_its_own_new_hires(agent):
    world, hire, template, sent = agent
    out = agent_intents.prepare(world.db, world.u["a_emp"], 102, "Prepare the onboarding for Nora Newstarter")
    assert out.restricted and out.plan_id is None and "Nora" not in out.text
    other = OnboardingNewHire(organization_id=2, candidate_name="Otto Outside", email="otto@example.com", position="Analyst",
                              status="offer_accepted", work_country="GB")
    world.db.add(other)
    world.db.commit()
    out = agent_intents.prepare(world.db, world.u["a_hr"], 103, "Prepare the onboarding for Otto Outside")
    assert out.plan_id is None and "couldn't find a new hire" in out.text
    with pytest.raises(service.AgentError) as e:
        service.create(world.db, world.u["a_hr"], goal_id="prepare_onboarding", subject_id=other.id)
    assert e.value.code == "SUBJECT_NOT_FOUND"


def test_a_completed_onboarding_cannot_be_planned(agent):
    world, hire, template, sent = agent
    hire.status = "completed"
    world.db.commit()
    with pytest.raises(service.AgentError) as e:
        service.create(world.db, world.u["a_hr"], goal_id="prepare_onboarding", subject_id=hire.id)
    assert e.value.code == "ONBOARDING_NOT_ACTIVE"


def test_a_chat_turn_carries_the_plan_to_the_panel_through_the_api_schema(agent):
    """The chat answer's button keeps plan_id through the response model (a dropped field would hide the panel)."""
    from app.modules.assistant import conversation_service
    from app.modules.assistant.models import ChatConversation
    from app.modules.assistant.schemas import TurnResponse
    world, hire, template, sent = agent
    conv = ChatConversation(organization_id=1, employee_id=world.u["a_hr"].id, title="t")
    world.db.add(conv)
    world.db.commit()
    turn = conversation_service.create_and_process_turn(world.db, conv, world.u["a_hr"],
                                                        "Prepare the onboarding for Nora Newstarter")
    body = TurnResponse(**conversation_service.serialize_turn(world.db, turn)).model_dump()
    action = next(a for a in body["next_actions"] if a["type"] == "agent_plan")
    plan = service.get(world.db, world.u["a_hr"], action["plan_id"])
    assert plan.subject_id == hire.id and plan.state == "proposed" and plan.turn_id == turn.id
    assert "Nothing has been done yet" in body["answer_text"]


# ── M6.4: "What is left for …" ───────────────────────────────────────────────────────────────────────────────────────
def test_what_is_left_says_what_the_copilot_can_still_prepare_without_doing_anything(agent):
    from app.modules.assistant.models import ChatAgentPlan
    world, hire, template, sent = agent
    text = _left_for(world, "a_hr", "Nora")
    assert "**The Copilot can prepare**" in text
    assert "- Assign onboarding checklists: Assign 'IT setup'; 1 task owner(s) are notified" in text
    assert "- Prepare the welcome letter: can't be done yet. The welcome letter is prepared for the new hire's employee account" in text
    assert "- Send the pre-onboarding portal invite: E-mail the pre-onboarding portal link to Nora Newstarter" in text
    assert 'Ask "Prepare the onboarding for Nora Newstarter" to do these. Nothing runs until you confirm.' in text
    assert "Prepared, waiting for you" not in text                       # no letter yet
    # looking changed nothing: no plan, no checklist, no e-mail
    assert world.db.query(ChatAgentPlan).count() == 0
    assert world.db.query(OnboardingChecklist).filter_by(onboarding_new_hire_id=hire.id).count() == 0
    assert sent == {"invite": [], "tasks": []}


def test_what_is_left_points_to_an_open_plan_and_to_a_step_that_did_not_complete(agent, monkeypatch):
    from fastapi import HTTPException

    from app.modules.hr import onboarding_flow
    world, hire, template, sent = agent
    hr = world.u["a_hr"]
    plan = service.create(world.db, hr, goal_id="prepare_onboarding", subject_id=hire.id)
    text = _left_for(world, "a_hr", "Nora")
    assert "is waiting for your confirmation in the chat where you asked" in text and 'Ask "Prepare' not in text

    def refuse(*a, **k):
        raise HTTPException(status_code=400, detail="The portal is closed for this organization.")
    monkeypatch.setattr(onboarding_flow, "issue_portal_link", refuse)
    service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=["send_portal_invite"],
                    outward_confirmed=["send_portal_invite"])
    assert service.run(world.db, hr, plan.id).state == "failed"
    text = _left_for(world, "a_hr", "Nora")
    line = next(l for l in text.splitlines() if l.startswith("- Send the pre-onboarding portal invite"))
    assert "your last attempt on" in line and "did not complete" in line, line
    assert 'Ask "Prepare the onboarding for Nora Newstarter"' in text


def test_what_is_left_shows_no_copilot_steps_when_the_agent_is_off(agent, monkeypatch):
    world, hire, template, sent = agent
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", False)
    text = _left_for(world, "a_hr", "Nora")
    assert text.startswith("**Nora Newstarter (Analyst)") and "Copilot" not in text


def test_overdue_items_come_first(agent):
    from app.modules.hr import service as hr_service
    world, hire, template, sent = agent
    world.db.commit()
    hr_service.assign_checklist_template(world.db, hire.id, template.id, 1)
    item = (world.db.query(OnboardingChecklistItem).join(OnboardingChecklist, OnboardingChecklistItem.checklist_id == OnboardingChecklist.id)
            .filter(OnboardingChecklist.onboarding_new_hire_id == hire.id).one())
    item.due_date = date.today() - timedelta(days=2)
    world.db.add(OnboardingDocument(organization_id=1, onboarding_new_hire_id=hire.id, title="Passport", category="id_proof",
                                    status="requested"))
    world.db.commit()
    text = _left_for(world, "a_hr", "Nora", today=hire.joining_date + timedelta(days=1))   # after the first day
    heading, rest = text.split("\n", 1)
    assert "· 2 overdue**" in heading, heading
    groups = [l for l in text.splitlines() if l.startswith("**")][1:]
    assert groups[0] == "**Overdue (2)**", groups
    assert "- Create laptop account (overdue since" in text
    assert "- Passport: waiting for Nora to upload it (joining date has passed)" in text
    before = _left_for(world, "a_hr", "Nora", today=date.today())         # before joining: the document is not late
    assert "· 1 overdue**" in before.splitlines()[0] and "joining date has passed" not in before
