"""M7.1: "Coordinate the offboarding for <leaver>" through the workflow agent, against the real offboarding services.

Only an exit HR already approved can be coordinated (the agent never decides exits). The plan lists only what is still
needed; nothing runs until the HR person confirms; reminders, the exit interview and the document link need their own
confirmation; overdue owners are reminded at most once a day; what needs a person (unowned tasks, access, settlement)
is listed and never done; the experience letter is only ever an AI draft.
"""
from datetime import date, datetime, timedelta

import pytest

from app.config import settings
from app.modules.assistant import agent_intents, orchestration_service as orch
from app.modules.assistant.agent import service
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.hr.models import Asset, AssetStatus
from app.modules.hr.offboarding.models import (OffboardingAssetReturn, OffboardingCase, OffboardingDocument,
                                               OffboardingInterview, OffboardingTask)

GOAL = "coordinate_offboarding"


@pytest.fixture
def agent(world, monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    db = world.db
    db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.AGENT_ENABLED, is_enabled=True))
    leaver = world.u["a_emp2"]                                                 # Quinn Other
    case = OffboardingCase(organization_id=1, employee_id=leaver.id, case_number="EX-0001", exit_type="resignation",
                           status="approved", source="employee", resignation_date=date.today() - timedelta(days=20),
                           last_working_day=date.today() + timedelta(days=10))
    db.add(case)
    db.commit()
    yesterday = date.today() - timedelta(days=1)
    db.add_all([
        OffboardingTask(organization_id=1, case_id=case.id, title="Collect laptop", owner_role="it",
                        assignee_id=world.u["a_manager"].id, due_date=yesterday, status="open"),
        OffboardingTask(organization_id=1, case_id=case.id, title="Knowledge transfer", owner_role="manager",
                        assignee_id=None, due_date=yesterday, status="open"),
        OffboardingTask(organization_id=1, case_id=case.id, title="Return badge", owner_role="employee",
                        assignee_id=leaver.id, due_date=date.today() + timedelta(days=5), status="open"),
        Asset(organization_id=1, name="Laptop", asset_tag="LT-77", status=AssetStatus.ASSIGNED, employee_id=leaver.id),
    ])
    db.commit()
    sent = {"notify": [], "mail": []}
    from app.modules.hr import hr_notifications
    monkeypatch.setattr(hr_notifications, "notify_employee",
                        lambda db, org, ids, event, **k: sent["notify"].append((event, sorted(ids))))
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_offboarding_email",
                        lambda to, **k: sent["mail"].append((to, k.get("heading"))) or True, raising=False)
    return world, case, sent


def _steps(plan_json):
    return {s["step_id"]: s for s in plan_json["steps"]}


def _plan(world, who, case):
    hr = world.u[who]
    plan = service.create(world.db, hr, goal_id=GOAL, subject_id=case.id)
    return plan, service.serialize(world.db, hr, plan)


def test_offboarding_requests_are_routed_to_the_agent_and_own_exits_are_not():
    assert orch.classify_intent("Coordinate the offboarding for Quinn Other") == "agent_plan"
    assert orch.classify_intent("Wrap up Quinn's exit") == "agent_plan"
    assert orch.classify_intent("Handle the exit process for Quinn") == "agent_plan"
    assert agent_intents.requested_goal("Coordinate Quinn Other's exit") == GOAL
    assert agent_intents._subject_name("Coordinate Quinn Other's exit") == "Quinn Other"
    assert orch.classify_intent("I want to start my exit") != "agent_plan"
    assert orch.classify_intent("How do I offboard someone?") != "agent_plan"
    assert orch.classify_intent("Do I need an exit interview for Quinn?") != "agent_plan"
    assert orch.classify_intent("Prepare an experience letter for Quinn") == "draft_request"
    assert orch.classify_intent("Prepare the onboarding for Nora") == "agent_plan"          # M6 unchanged


def test_the_plan_lists_what_is_left_and_what_needs_a_person_and_changes_nothing(agent):
    world, case, sent = agent
    out = agent_intents.prepare(world.db, world.u["a_hr"], 201, "Coordinate the offboarding for Quinn Other")
    assert out.plan_id and not out.restricted, out.text
    plan = service.serialize(world.db, world.u["a_hr"], service.get(world.db, world.u["a_hr"], out.plan_id))
    assert plan["subject_label"] == "Quinn Other (exit EX-0001)"
    steps = _steps(plan)
    assert steps["refresh_assets"]["state"] == "proposed" and "1 asset(s)" in steps["refresh_assets"]["detail"]
    chase = steps["chase_overdue"]
    assert chase["state"] == "proposed" and chase["kind"] == "outward"
    assert chase["detail"] == "Remind 1 person(s) about 1 overdue clearance task(s)"         # the unowned one is not chased
    assert steps["send_exit_interview"]["state"] == "proposed" and steps["send_exit_interview"]["kind"] == "outward"
    assert steps["send_document_link"]["state"] == "not_needed"                             # before the last day
    assert steps["prepare_experience_letter"]["state"] == "unavailable"                     # drafting is off here
    assert "Nothing has been done yet" in out.text and "For you to handle" in out.text
    assert any("have no owner" in n for n in plan["notes"])
    assert any("System access is still active" in n for n in plan["notes"])
    assert any(n.startswith("Final settlement: not started") for n in plan["notes"])
    # building the plan changed nothing
    assert world.db.query(OffboardingAssetReturn).filter_by(case_id=case.id).count() == 0
    assert world.db.query(OffboardingInterview).filter_by(case_id=case.id).count() == 0
    assert world.db.query(OffboardingTask).filter(OffboardingTask.reminded_at.isnot(None)).count() == 0
    assert sent == {"notify": [], "mail": []}


def test_confirmed_steps_run_through_the_offboarding_services_and_nothing_runs_twice(agent):
    world, case, sent = agent
    hr = world.u["a_hr"]
    plan, js = _plan(world, "a_hr", case)
    chosen = [s for s, v in _steps(js).items() if v["state"] == "proposed"]
    assert sorted(chosen) == ["chase_overdue", "refresh_assets", "send_exit_interview"]
    with pytest.raises(service.AgentError) as e:                               # outward steps need their own yes
        service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=chosen, outward_confirmed=[])
    assert e.value.code == "OUTWARD_NOT_CONFIRMED" and sorted(e.value.fields) == ["chase_overdue", "send_exit_interview"]
    service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=chosen,
                    outward_confirmed=["chase_overdue", "send_exit_interview"])
    plan = service.run(world.db, hr, plan.id)
    out = _steps(service.serialize(world.db, hr, plan))
    assert plan.state == "completed", {k: (v["state"], v["failure_message"]) for k, v in out.items()}
    assert world.db.query(OffboardingAssetReturn).filter_by(case_id=case.id, asset_tag="LT-77").count() == 1
    laptop = world.db.query(OffboardingTask).filter_by(title="Collect laptop").one()
    assert laptop.reminded_at is not None and out["chase_overdue"]["result"]["reminded_task_ids"] == [laptop.id]
    assert ("offboarding.task_overdue", [world.u["a_manager"].id]) in sent["notify"]
    assert world.db.query(OffboardingInterview).filter_by(case_id=case.id).one().status == "sent"
    assert ("offboarding.interview_requested", [case.employee_id]) in sent["notify"]
    # nothing was decided for HR: still approved, access untouched
    world.db.refresh(case)
    assert case.status == "approved" and case.access_revoked_at is None
    # asking again: the owner was reminded today, so not again (only the unowned task is left: named, not chased)
    again = _steps(_plan(world, "a_hr", case)[1])
    assert again["chase_overdue"]["state"] == "unavailable" and "have no owner" in again["chase_overdue"]["failure_message"]
    assert again["send_exit_interview"]["state"] == "not_needed"
    assert again["refresh_assets"]["state"] == "not_needed"


def test_overdue_owners_are_chased_again_only_after_a_day(agent):
    world, case, sent = agent
    world.db.query(OffboardingTask).filter_by(title="Knowledge transfer").one().assignee_id = world.u["a_manager"].id
    laptop = world.db.query(OffboardingTask).filter_by(title="Collect laptop").one()
    transfer = world.db.query(OffboardingTask).filter_by(title="Knowledge transfer").one()
    laptop.reminded_at = transfer.reminded_at = datetime.utcnow() - timedelta(hours=3)
    world.db.commit()
    chase = _steps(_plan(world, "a_hr", case)[1])["chase_overdue"]
    assert chase["state"] == "not_needed" and "last 24 hours" in chase["detail"]
    laptop.reminded_at = datetime.utcnow() - timedelta(hours=25)
    world.db.commit()
    chase = _steps(_plan(world, "a_hr", case)[1])["chase_overdue"]
    assert chase["state"] == "proposed" and chase["detail"] == "Remind 1 person(s) about 1 overdue clearance task(s)"


def test_overdue_tasks_without_an_owner_are_named_not_chased(agent):
    world, case, sent = agent
    world.db.query(OffboardingTask).filter_by(title="Collect laptop").one().status = "done"
    world.db.commit()
    chase = _steps(_plan(world, "a_hr", case)[1])["chase_overdue"]
    assert chase["state"] == "unavailable" and "1 overdue task(s) have no owner" in chase["failure_message"]


def test_after_the_last_day_the_leaver_gets_a_fresh_document_link(agent):
    world, case, sent = agent
    case.status, case.last_working_day = "exited", date.today() - timedelta(days=2)
    world.db.add(OffboardingDocument(organization_id=1, case_id=case.id, kind="relieving_letter", title="Relieving letter",
                                     content={}, access_expires_at=datetime.utcnow() - timedelta(days=1)))
    world.db.commit()
    hr = world.u["a_hr"]
    plan, js = _plan(world, "a_hr", case)
    link = _steps(js)["send_document_link"]
    assert link["state"] == "proposed" and "Relieving letter" in link["detail"]
    assert any(n.startswith("Before closing:") for n in js["notes"])
    service.confirm(world.db, hr, plan.id, fingerprint=plan.fingerprint, steps=["send_document_link"],
                    outward_confirmed=["send_document_link"])
    plan = service.run(world.db, hr, plan.id)
    out = _steps(service.serialize(world.db, hr, plan))
    assert out["send_document_link"]["state"] == "done" and out["send_document_link"]["result"] == {"links_sent": 1}
    assert [m[0] for m in sent["mail"]] == [world.u["a_emp2"].email]
    assert "token" not in str(out["send_document_link"]["result"])
    assert _steps(_plan(world, "a_hr", case)[1])["send_document_link"]["state"] == "not_needed"


def test_an_exit_waiting_for_a_decision_is_not_coordinated(agent):
    world, case, sent = agent
    case.status = "submitted"
    world.db.commit()
    out = agent_intents.prepare(world.db, world.u["a_hr"], 202, "Coordinate the offboarding for Quinn Other")
    assert out.plan_id is None and "waiting for a decision" in out.text and "does not decide exits" in out.text
    with pytest.raises(service.AgentError) as e:
        service.create(world.db, world.u["a_hr"], goal_id=GOAL, subject_id=case.id)
    assert e.value.code == "EXIT_NOT_APPROVED"


def test_only_hr_of_the_organization_and_only_its_own_leavers(agent):
    world, case, sent = agent
    out = agent_intents.prepare(world.db, world.u["a_emp"], 203, "Coordinate the offboarding for Quinn Other")
    assert out.restricted and out.plan_id is None and "Quinn" not in out.text
    other = OffboardingCase(organization_id=2, employee_id=world.u["b_emp"].id, case_number="EX-0001",
                            exit_type="resignation", status="approved", last_working_day=date.today())
    world.db.add(other)
    world.db.commit()
    out = agent_intents.prepare(world.db, world.u["a_hr"], 204, "Coordinate the offboarding for Rowan Bee")
    assert out.plan_id is None and "couldn't find anyone" in out.text
    with pytest.raises(service.AgentError) as e:
        service.create(world.db, world.u["a_hr"], goal_id=GOAL, subject_id=other.id)
    assert e.value.code == "SUBJECT_NOT_FOUND"


def test_the_experience_letter_is_only_ever_an_ai_draft(agent, monkeypatch):
    world, case, sent = agent
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", True)
    world.db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.DRAFTING_ENABLED, is_enabled=True))
    world.db.commit()
    letter = _steps(_plan(world, "a_hr", case)[1])["prepare_experience_letter"]
    # drafting is on: what still blocks it is a missing fact on the record, named plainly
    if letter["state"] == "unavailable":
        assert "Missing:" in letter["failure_message"] or "work country" in letter["failure_message"]
    else:
        assert letter["state"] == "proposed" and "not issued" in letter["detail"]
    # an issued experience letter means there is nothing to prepare
    world.db.add(OffboardingDocument(organization_id=1, case_id=case.id, kind="experience_letter",
                                     title="Experience letter", content={}))
    world.db.commit()
    assert _steps(_plan(world, "a_hr", case)[1])["prepare_experience_letter"]["state"] == "not_needed"
