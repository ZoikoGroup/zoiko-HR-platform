"""Workflow agent: reminders, delays, approvals and record updates (doc 01 §5), against the real product services.

Nothing runs until the HR person confirms the plan and each step that notifies someone; the same item is not chased
twice in a day (escalations: a week); work with no one to tell is listed for HR, not guessed; nobody is told about their
own review or approval; the record update fills only empty fields from onboarding and never changes pay, title or status;
employees cannot use any of it.
"""
from datetime import date, datetime, timedelta

import pytest

from app.config import settings
from app.modules.assistant import agent_intents, orchestration_service as orch
from app.modules.assistant.agent import service
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.employee.models import Employee
from app.modules.hr.models import (LeaveRequest, LeaveType, OnboardingChecklist, OnboardingChecklistItem, OnboardingNewHire,
                                   ProbationReview, RequestStatus)
from app.modules.super_admin.models import Notification, NotificationTarget

TODAY = date.today()


@pytest.fixture
def agent(world, monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    world.db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.AGENT_ENABLED, is_enabled=True))
    world.db.commit()
    return world


def _inbox(world, who) -> list[Notification]:
    ref = str(world.u[who].id)
    return (world.db.query(Notification).join(NotificationTarget, NotificationTarget.notification_id == Notification.id)
            .filter(NotificationTarget.kind == "user", NotificationTarget.ref == ref).order_by(Notification.id).all())


def _plan(world, text, who="a_hr", turn=500):
    out = agent_intents.prepare(world.db, world.u[who], turn, text)
    assert out.plan_id, out.text
    hr = world.u[who]
    return service.get(world.db, hr, out.plan_id), out


def _steps(world, plan, who="a_hr"):
    return {s["step_id"]: s for s in service.serialize(world.db, world.u[who], plan)["steps"]}


def _run_all(world, plan, who="a_hr"):
    steps = _steps(world, plan, who)
    chosen = [k for k, v in steps.items() if v["state"] == "proposed"]
    outward = [k for k in chosen if steps[k]["kind"] == "outward"]
    service.confirm(world.db, world.u[who], plan.id, fingerprint=plan.fingerprint, steps=chosen, outward_confirmed=outward)
    return service.run(world.db, world.u[who], plan.id)


def _hire_with_tasks(world, *tasks):
    db = world.db
    hire = OnboardingNewHire(organization_id=1, candidate_name="Nora Newstarter", email="nora@example.com", position="Analyst",
                             joining_date=TODAY - timedelta(days=3), status="in_progress")
    db.add(hire)
    db.commit()
    cl = OnboardingChecklist(organization_id=1, onboarding_new_hire_id=hire.id, name="IT setup", category="IT", status="pending")
    db.add(cl)
    db.commit()
    for title, owner, days_late in tasks:
        db.add(OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title=title, due_date=TODAY - timedelta(days=days_late),
                                       assignee_employee_id=world.u[owner].id if owner else None))
    db.commit()
    return hire


# ── routing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_new_goals_are_recognised_in_the_chat_and_personal_requests_are_not():
    for text in ("Send reminders for overdue tasks", "Chase overdue tasks", "Escalate overdue work", "Escalate delays",
                 "Chase pending approvals", "Remind the approvers", "Update the employee record for Quinn Other",
                 "Update Quinn Other's record"):
        assert orch.classify_intent(text) == "agent_plan", text
    goals = {t: agent_intents.requested_goal(t) for t in ("Send reminders", "Escalate delays", "Chase pending approvals",
                                                           "Update Quinn Other's record")}
    assert list(goals.values()) == ["send_reminders", "escalate_delays", "chase_approvals", "update_employee_record"]
    for text in ("Remind me to call Sam tomorrow", "How do I send reminders?", "Update my profile",
                 "What approvals are pending?", "Update the record"):
        assert agent_intents.requested_goal(text) is None, text


def test_employees_and_managers_cannot_use_these_goals(agent):
    for who in ("a_emp", "a_manager"):
        for text in ("Send reminders for overdue tasks", "Chase pending approvals", "Update Quinn Other's record"):
            out = agent_intents.prepare(agent.db, agent.u[who], 600, text)
            assert out.restricted and out.plan_id is None, (who, text)


# ── send_reminders ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_reminders_go_to_the_owners_of_overdue_work_once_a_day_and_unowned_work_is_listed(agent):
    w = agent
    _hire_with_tasks(w, ("Create laptop account", "a_manager", 2), ("Order badge", None, 1), ("Book desk", "a_signer", -3))
    w.db.add(ProbationReview(organization_id=1, employee_id=w.u["a_emp"].id, review_number=1,
                             scheduled_date=TODAY - timedelta(days=1), status="SCHEDULED"))   # reviewer: a_emp's manager
    w.db.commit()
    plan, out = _plan(w, "Send reminders for overdue tasks")
    steps = _steps(w, plan)
    assert steps["remind_onboarding_tasks"]["state"] == "proposed" and steps["remind_onboarding_tasks"]["kind"] == "outward"
    assert "1 person about 1 overdue onboarding task" in steps["remind_onboarding_tasks"]["detail"]
    assert steps["remind_probation_reviewers"]["state"] == "proposed"
    assert steps["remind_clearance_tasks"]["state"] == "not_needed"
    assert "Order badge" in out.text and "Assign them in Onboarding" in out.text          # no owner: for HR
    assert "Book desk" not in out.text                                                    # not due yet
    assert _inbox(w, "a_manager") == []                                                   # nothing sent before confirming

    with pytest.raises(service.AgentError) as e:                                         # outward steps need their own yes
        service.confirm(w.db, w.u["a_hr"], plan.id, fingerprint=plan.fingerprint,
                        steps=["remind_onboarding_tasks", "remind_probation_reviewers"], outward_confirmed=[])
    assert e.value.code == "OUTWARD_NOT_CONFIRMED"
    plan = _run_all(w, plan)
    assert plan.state == "completed"
    titles = [n.title for n in _inbox(w, "a_manager")]
    assert titles == ["Onboarding task overdue", "Probation review overdue"]
    assert "Create laptop account" in _inbox(w, "a_manager")[0].message
    assert _inbox(w, "a_emp") == []                                                       # never about their own review

    again, _ = _plan(w, "Send reminders for overdue tasks", turn=501)
    steps = _steps(w, again)
    assert steps["remind_onboarding_tasks"]["state"] == "not_needed"
    assert "in the last 24 hours" in steps["remind_onboarding_tasks"]["detail"]
    assert steps["remind_probation_reviewers"]["state"] == "not_needed"


def test_the_organization_is_always_the_requesters_own(agent):
    plan, _ = _plan(agent, "Send reminders")
    assert plan.subject_type == "organization" and plan.subject_id == 1
    with pytest.raises(service.AgentError) as e:
        service.create(agent.db, agent.u["a_hr"], goal_id="send_reminders", subject_id=2)
    assert e.value.status == 404


# ── escalate_delays ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_work_overdue_three_days_goes_to_the_owners_manager_once_a_week(agent):
    w = agent
    _hire_with_tasks(w, ("Set up payroll", "a_emp", 5), ("Order chair", "a_emp2", 4), ("Fresh task", "a_emp", 1))
    plan, out = _plan(w, "Escalate overdue work")
    steps = _steps(w, plan)
    assert steps["escalate_overdue"]["state"] == "proposed"
    assert "1 manager about 1 item" in steps["escalate_overdue"]["detail"]
    assert "Order chair" in out.text and "Follow these up yourself" in out.text            # a_emp2 has no manager
    plan = _run_all(w, plan)
    assert plan.state == "completed"
    [n] = _inbox(w, "a_manager")
    assert n.title == "Overdue work in your team" and "Set up payroll" in n.message and "5 days overdue" in n.message
    assert "Fresh task" not in n.message
    assert _inbox(w, "a_emp") == []
    again, _ = _plan(w, "Escalate overdue work", turn=502)
    assert _steps(w, again)["escalate_overdue"]["state"] == "not_needed"


# ── chase_approvals ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_waiting_leave_requests_are_chased_with_their_approver_and_never_the_requester(agent):
    w = agent
    w.db.add(LeaveRequest(organization_id=1, employee_id=w.u["a_emp"].id, leave_type=list(LeaveType)[0],
                          start_date=TODAY + timedelta(days=10), end_date=TODAY + timedelta(days=11), days=2,
                          status=RequestStatus.PENDING, reason="private reason", created_at=datetime.utcnow() - timedelta(days=3)))
    w.db.add(LeaveRequest(organization_id=1, employee_id=w.u["a_emp2"].id, leave_type=list(LeaveType)[0],
                          start_date=TODAY + timedelta(days=20), end_date=TODAY + timedelta(days=20), days=1,
                          status=RequestStatus.PENDING, created_at=datetime.utcnow()))           # just asked: not chased
    w.db.commit()
    plan, _ = _plan(w, "Chase pending approvals")
    steps = _steps(w, plan)
    assert steps["remind_leave_approvers"]["state"] == "proposed"
    assert "about 1 leave request" in steps["remind_leave_approvers"]["detail"]
    assert steps["remind_document_approvers"]["state"] == "not_needed"
    plan = _run_all(w, plan)
    assert plan.state == "completed"
    [n] = _inbox(w, "a_manager")
    assert n.title == "Leave requests waiting for you" and "private reason" not in n.message
    assert _inbox(w, "a_emp") == [] and _inbox(w, "a_hr") == []                           # not the requester, not the asker
    again, _ = _plan(w, "Chase pending approvals", turn=503)
    assert _steps(w, again)["remind_leave_approvers"]["state"] == "not_needed"


# ── update_employee_record ───────────────────────────────────────────────────────────────────────────────────────────

def _joined(world, **profile):
    emp = world.u["a_emp2"]
    emp.phone, emp.current_address, emp.emergency_contacts, emp.pincode, emp.city = None, None, None, None, "Leeds"
    world.db.add(OnboardingNewHire(organization_id=1, candidate_name="Quinn Other", email=emp.email, position="Analyst",
                                   status="completed", employee_id=emp.id, phone="07700 900123",
                                   manager_id=world.u["a_manager"].id, profile_details=profile))
    world.db.commit()
    return emp


def test_the_record_update_fills_only_empty_fields_from_onboarding_after_confirmation(agent):
    w = agent
    emp = _joined(w, address="1 High Street", city="London", postal_code="SW1A 1AA", emergency_contact_name="Sam Other",
                  emergency_contact_relation="Sibling", emergency_contact_phone="07700 900456",
                  verified={"emergency_contacts": [{"name": "Sam Other", "relationship": "Sibling", "primaryPhone": "+44 7700 900456",
                                                    "alternatePhone": "", "address": "2 Low Road", "isPrimary": True}]})
    before = {"job_title": emp.job_title, "status": emp.status, "ctc": emp.ctc, "role": emp.role}
    plan, out = _plan(w, "Update the employee record for Quinn Other")
    steps = _steps(w, plan)
    fill = steps["fill_from_onboarding"]
    assert fill["state"] == "proposed" and fill["kind"] == "internal"
    for word in ("phone", "address", "postal code", "emergency contact", "reporting manager"):
        assert word in fill["detail"], word
    assert "city" not in fill["detail"]                                                   # Leeds is kept
    assert steps["ask_for_missing_details"]["state"] == "not_needed"
    assert "never changed by the Copilot" in out.text
    w.db.refresh(emp)
    assert emp.phone is None                                                              # nothing changed yet

    plan = _run_all(w, plan)
    assert plan.state == "completed", {k: (v["state"], v["failure_code"], v["failure_message"]) for k, v in _steps(w, plan).items()}
    w.db.refresh(emp)
    assert emp.phone and emp.current_address == "1 High Street" and emp.pincode == "SW1A 1AA"
    assert emp.city == "Leeds" and emp.reporting_manager_id == w.u["a_manager"].id
    assert emp.emergency_contacts and emp.emergency_contacts[0]["name"] == "Sam Other"
    assert {"job_title": emp.job_title, "status": emp.status, "ctc": emp.ctc, "role": emp.role} == before
    again, _ = _plan(w, "Update Quinn Other's record", turn=504)
    assert _steps(w, again)["fill_from_onboarding"]["state"] == "not_needed"


def test_a_value_the_record_does_not_accept_is_not_copied_and_the_person_is_asked_instead(agent):
    w = agent
    emp = _joined(w, address="1 High Street", emergency_contact_name="Sam Other", emergency_contact_phone="07700 900456")
    w.db.query(OnboardingNewHire).filter_by(employee_id=emp.id).update({"phone": "12345"})     # not a phone number
    w.db.commit()
    plan, out = _plan(w, "Update Quinn Other's record")
    steps = _steps(w, plan)
    assert "emergency contact" not in steps["fill_from_onboarding"]["detail"]          # no relationship or home address
    assert "phone" not in steps["fill_from_onboarding"]["detail"]                      # the record's phone rules refuse it
    assert "not accepted by the employee record" in out.text
    assert steps["ask_for_missing_details"]["state"] == "proposed"
    assert steps["ask_for_missing_details"]["detail"].endswith("phone number, emergency contact in My Profile")
    plan = _run_all(w, plan)
    assert plan.state == "completed"
    w.db.refresh(emp)
    assert emp.current_address == "1 High Street" and not emp.emergency_contacts
    [n] = _inbox(w, "a_emp2")
    assert n.link == "/employee/profile" and emp.phone is None


def test_missing_contact_details_are_asked_for_once_a_week_and_never_on_your_own_record(agent):
    w = agent
    emp = w.u["a_emp"]
    emp.phone, emp.emergency_contacts = None, None
    w.db.commit()
    plan, _ = _plan(w, "Update the employee record for " + f"{emp.first_name} {emp.last_name}")
    steps = _steps(w, plan)
    assert steps["fill_from_onboarding"]["state"] == "not_needed"                          # did not join through onboarding
    ask = steps["ask_for_missing_details"]
    assert ask["state"] == "proposed" and ask["kind"] == "outward"
    assert "phone number" in ask["detail"] and "emergency contact" in ask["detail"]
    plan = _run_all(w, plan)
    [n] = _inbox(w, "a_emp")
    assert n.title == "Please complete your profile" and n.link == "/employee/profile"
    again, _ = _plan(w, "Update the employee record for " + f"{emp.first_name} {emp.last_name}", turn=505)
    assert _steps(w, again)["ask_for_missing_details"]["state"] == "not_needed"

    out = agent_intents.prepare(w.db, w.u["a_hr"], 506, "Update Harper People's record")
    assert out.plan_id is None and "your own record" in out.text
