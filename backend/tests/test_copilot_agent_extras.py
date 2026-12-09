"""
tests/test_copilot_agent_extras.py
-----------------------------------
The remaining Workflow Agent pieces: a change to an employee record (with a second person's approval for department and reporting
manager), reminders for overdue onboarding and exit tasks, and the morning summary Mira pushes.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.core.exceptions import ForbiddenException, ZoikoException
from app.database import Base
from app.modules.assistant import action_service, conversation_service, orchestration_service
from app.modules.assistant.adapters.zoiko_hr import digest as digest_service
from app.modules.assistant.models import ChatActionEvidence, ChatConversation, ChatWorkflow, WorkflowStatus
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr import hr_notifications
from app.modules.hr.models import (Department, OnboardingChecklist, OnboardingChecklistItem, OnboardingNewHire, Organization,
                                   OrganizationStatus)


def _person(db, org, email, role, first, last="User", **kw):
    e = Employee(email=email, hashed_password="x", employee_code=f"C-{org}-{first}", role=role, first_name=first, last_name=last,
                 job_title="Staff", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                 date_of_joining=dt.date(2024, 1, 5), organization_id=org, **kw)
    db.add(e)
    db.commit()
    return e


@pytest.fixture
def world(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for i in (1, 2):
        db.add(Organization(id=i, name=f"Org{i}", organization_name=f"Org{i} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    eng_dept = Department(organization_id=1, name="Engineering", code="ENG1")
    sales = Department(organization_id=1, name="Sales", code="SAL1")
    other = Department(organization_id=2, name="Engineering", code="ENG2")
    db.add_all([eng_dept, sales, other])
    db.commit()
    hr = _person(db, 1, "hr@org1.example.com", UserRole.HR_ADMIN, "Hana")
    hr2 = _person(db, 1, "hr2@org1.example.com", UserRole.HR_ADMIN, "Hugo")
    emp = _person(db, 1, "emp@org1.example.com", UserRole.EMPLOYEE, "Eli")
    jane = _person(db, 1, "jane@org1.example.com", UserRole.EMPLOYEE, "Jane", "Doe", department_id=sales.id)
    max_ = _person(db, 1, "max@org1.example.com", UserRole.MANAGER, "Max", "Boss")
    olga = _person(db, 2, "olga@org2.example.com", UserRole.HR_ADMIN, "Olga")
    sent = []
    monkeypatch.setattr(hr_notifications, "notify_employee", lambda db, org, ids, event, **k: sent.append((ids, event, k)))
    yield db, hr, hr2, emp, jane, max_, olga, sent
    db.close()
    eng.dispose()


def _ask(db, person, text):
    conv = ChatConversation(organization_id=person.organization_id, employee_id=person.id, title="t")
    db.add(conv)
    db.commit()
    return conversation_service.create_and_process_turn(db, conv, person, text)


def _wf(db, turn):
    return next((a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"]
                 if a["type"] == "review_workflow"), None)


def _confirm(db, person, wf_id):
    wf = action_service.validate_workflow(db, person.organization_id, person.id, wf_id)
    assert wf.status == WorkflowStatus.VALIDATED, [v.message for v in wf.validations]
    return action_service.confirm_workflow(db, person.organization_id, person.id, wf_id, action_service.get_confirmation_token(db, wf))


# ── routing ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_routing_and_neighbours():
    c = orchestration_service.classify_intent
    assert c("Change Jane Doe's job title to Senior Engineer") == "update_employee_record"
    assert c("Move Jane Doe to the Engineering department") == "update_employee_record"
    assert c("Set Jane Doe's reporting manager to Max Boss") == "update_employee_record"
    assert c("Update the phone number of Jane Doe to +44 20 7946 0000") == "update_employee_record"
    assert c("Remind everyone about the overdue onboarding tasks") == "send_task_reminders"
    assert c("Send reminders for overdue exit tasks") == "send_task_reminders"
    assert c("Change my phone number to 12345678") != "update_employee_record"          # your own profile
    assert c("Change Jane Doe's salary to 90000") != "update_employee_record"           # pay stays on the Employee screen
    assert c("how do I change a job title") != "update_employee_record"
    assert c("remind me about overdue tasks") != "send_task_reminders"


# ── employee record ─────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("who", ["emp", "mgr"])
def test_employee_and_manager_are_refused(world, who):
    db, hr, hr2, emp, jane, max_, *_ = world
    turn = _ask(db, {"emp": emp, "mgr": max_}[who], "Change Jane Doe's job title to Senior Engineer")
    assert _wf(db, turn) is None and db.query(ChatWorkflow).count() == 0


def test_a_job_title_change_needs_one_approval_and_is_recorded(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Change Jane Doe's job title to Senior Engineer"))
    from app.modules.assistant.action_router import _serialize
    card = _serialize(db, action_service.get_workflow(db, 1, hr.id, wf_id))
    assert card["needs_second_approval"] is False and "Senior Engineer" in card["plan"][0]
    _confirm(db, hr, wf_id)
    action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    db.refresh(jane)
    assert jane.job_title == "Senior Engineer"
    kinds = [e.evidence_type for e in db.query(ChatActionEvidence).filter_by(workflow_id=wf_id).all()]
    assert kinds == ["draft", "validated", "confirmed", "executed"]
    drafted = db.query(ChatActionEvidence).filter_by(workflow_id=wf_id, evidence_type="draft").one().payload["fields"]
    assert "value" not in drafted


def test_a_phone_number_never_appears_in_the_result(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Update the phone number of Jane Doe to +44 20 7946 0000"))
    _confirm(db, hr, wf_id)
    wf = action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    assert wf.status == WorkflowStatus.COMPLETED
    db.refresh(jane)
    assert jane.phone.replace(" ", "") == "+442079460000"
    assert "7946" not in str(wf.execution.result)


def test_a_department_change_cannot_run_without_a_second_person(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Move Jane Doe to the Engineering department"))
    _confirm(db, hr, wf_id)
    with pytest.raises(ZoikoException) as e:
        action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    assert e.value.status_code == 409
    with pytest.raises(ForbiddenException):                                           # not their own request
        action_service.decide_second_approval(db, 1, hr, wf_id, True)
    with pytest.raises(ForbiddenException):                                           # an employee has no authority
        action_service.decide_second_approval(db, 1, emp, wf_id, True)
    assert [w.id for w in action_service.pending_second_approvals(db, 1, hr2)] == [wf_id]
    assert action_service.pending_second_approvals(db, 1, hr) == []
    assert action_service.pending_second_approvals(db, 1, emp) == []
    action_service.decide_second_approval(db, 1, hr2, wf_id, True)
    wf = action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    assert wf.status == WorkflowStatus.COMPLETED
    db.refresh(jane)
    assert db.get(Department, jane.department_id).name == "Engineering" and jane.department_id != 2
    assert "second_approved" in [e.evidence_type for e in db.query(ChatActionEvidence).filter_by(workflow_id=wf_id).all()]


def test_another_organizations_admin_cannot_approve_or_see_it(world):
    db, hr, hr2, emp, jane, max_, olga, _ = world
    wf_id = _wf(db, _ask(db, hr, "Move Jane Doe to the Engineering department"))
    _confirm(db, hr, wf_id)
    assert action_service.pending_second_approvals(db, 2, olga) == []
    from app.core.exceptions import NotFoundException
    with pytest.raises(NotFoundException):
        action_service.decide_second_approval(db, 2, olga, wf_id, True)


def test_a_decline_cancels_it_and_nothing_changes(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Set Jane Doe's reporting manager to Max Boss"))
    _confirm(db, hr, wf_id)
    wf = action_service.decide_second_approval(db, 1, hr2, wf_id, False, "not now")
    assert wf.status == WorkflowStatus.CANCELLED
    db.refresh(jane)
    assert jane.reporting_manager_id is None


def test_a_manager_cannot_report_to_their_own_report(world):
    db, hr, hr2, emp, jane, max_, *_ = world
    jane.reporting_manager_id = None
    max_.reporting_manager_id = jane.id
    db.commit()
    wf = action_service.validate_workflow(db, 1, hr.id, _wf(db, _ask(db, hr, "Set Jane Doe's reporting manager to Max Boss")))
    assert wf.status == WorkflowStatus.DRAFT
    assert any("report" in v.message for v in wf.validations if not v.passed)


def test_unknown_or_ambiguous_names_ask_again_and_other_orgs_are_invisible(world):
    db, hr, hr2, emp, jane, max_, olga, _ = world
    t = _ask(db, hr, "Change Olga User's job title to Director")
    assert "couldn't find" in conversation_service.serialize_turn(db, t)["answer_text"]
    t = _ask(db, hr, "Move Jane Doe to the Marketing department")
    assert "Marketing" in conversation_service.serialize_turn(db, t)["answer_text"]
    t = _ask(db, hr, "Move Jane Doe to the Engineering department")                  # org 2's Engineering is never offered
    wf = action_service.get_workflow(db, 1, hr.id, _wf(db, t))
    assert action_service._fields_dict(db, wf.id)["value_id"] == 1


def test_a_second_approval_is_tied_to_the_exact_plan(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Move Jane Doe to the Engineering department"))
    wf = _confirm(db, hr, wf_id)
    action_service.decide_second_approval(db, 1, hr2, wf_id, True)
    assert action_service.second_approved(db, wf)
    wf.version += 1                                                                    # the plan changed afterwards
    db.commit()
    assert not action_service.second_approved(db, wf)


# ── reminders ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _late_task(db, assignee, due_days=-3, title="Create the laptop account"):
    hire = OnboardingNewHire(organization_id=1, candidate_name="Nina New", email="n@example.com", position="X",
                             joining_date=dt.date.today() + dt.timedelta(days=5), status="offer_accepted")
    db.add(hire)
    db.commit()
    cl = OnboardingChecklist(organization_id=1, name="Std", category="HR", status="pending", onboarding_new_hire_id=hire.id)
    db.add(cl)
    db.commit()
    db.add(OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title=title, owner_role="it",
                                   assignee_employee_id=assignee.id, due_date=dt.date.today() + dt.timedelta(days=due_days)))
    db.commit()


def test_reminders_go_to_task_owners_only_after_approval(world):
    db, hr, hr2, emp, jane, max_, olga, sent = world
    _late_task(db, max_)
    _late_task(db, max_, title="Order the badge")
    _late_task(db, jane, due_days=4, title="Not due yet")
    wf_id = _wf(db, _ask(db, hr, "Remind everyone about the overdue onboarding tasks"))
    from app.modules.assistant.action_router import _serialize
    card = _serialize(db, action_service.get_workflow(db, 1, hr.id, wf_id))
    assert card["plan"] == ["Remind Max Boss: 2 onboarding tasks"] and sent == []
    _confirm(db, hr, wf_id)
    action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    assert len(sent) == 1 and sent[0][0] == [max_.id] and sent[0][1] == "onboarding.task_overdue"
    assert "Order the badge" in sent[0][2]["message"]
    action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")
    assert len(sent) == 1, "the same approval never sends twice"


def test_nothing_overdue_means_nothing_to_send_and_employees_are_refused(world):
    db, hr, hr2, emp, *_ = world
    wf = action_service.validate_workflow(db, 1, hr.id, _wf(db, _ask(db, hr, "Remind everyone about the overdue onboarding tasks")))
    assert wf.status == WorkflowStatus.DRAFT
    assert _wf(db, _ask(db, emp, "Remind everyone about the overdue onboarding tasks")) is None


# ── morning summary ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_morning_summary_is_counts_only_once_a_day_and_can_be_turned_off(world):
    db, hr, hr2, emp, jane, max_, olga, sent = world
    _late_task(db, max_)
    n = digest_service.send_for_organization(db, 1)
    assert n >= 1 and all(s[1] == "assistant.daily_digest" for s in sent)
    assert not any("Nina" in str(s[2]) for s in sent), "no names in the notification"
    assert {i for s in sent for i in s[0]} <= {hr.id, hr2.id, max_.id}, "employees are never sent one"
    assert digest_service.send_for_organization(db, 1) == 0, "once a day"
    sent.clear()
    hr.notification_preferences = {"assistant_digest": False}
    db.commit()
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    digest_service.send_for_organization(db, 1, today=tomorrow)
    assert hr.id not in {i for s in sent for i in s[0]}


def test_the_second_approver_is_told_in_what_needs_to_be_done_next(world):
    db, hr, hr2, emp, jane, *_ = world
    wf_id = _wf(db, _ask(db, hr, "Move Jane Doe to the Engineering department"))
    _confirm(db, hr, wf_id)
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    mine = {s.key: s for s in ADAPTER.work_items(db, hr2, None)}
    assert "second_approvals" in mine and "Jane Doe" in mine["second_approvals"].items[0].text
    assert "second_approvals" not in {s.key for s in ADAPTER.work_items(db, hr, None)}, "the asker is not asked to approve their own"


# ── over HTTP, as the screens call it ───────────────────────────────────────────────────────────────────────────────
def test_the_whole_second_approval_flow_over_http(world, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.dependencies import get_current_user
    from app.database import get_db
    from app.modules.assistant.router import assistant_router
    monkeypatch.setattr("app.modules.assistant.plan_gate.check_entitlement", lambda db, org, key: {"state": "entitled"})
    db, hr, hr2, emp, jane, *_ = world
    api = FastAPI()
    api.include_router(assistant_router)
    box = {"user": hr}
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: box["user"]
    c = TestClient(api, raise_server_exceptions=False)

    wf_id = _wf(db, _ask(db, hr, "Move Jane Doe to the Engineering department"))
    v = c.post(f"/assistant/workflows/{wf_id}/validate").json()
    assert v["status"] == "validated" and v["needs_second_approval"] is True
    r = c.post(f"/assistant/workflows/{wf_id}/confirm", json={"confirmation_token": v["confirmation_token"]})
    assert r.status_code == 200 and r.json()["second_approved"] is False
    assert c.post(f"/assistant/workflows/{wf_id}/execute", headers={"Idempotency-Key": "a"}).status_code == 409
    assert c.post(f"/assistant/workflows/{wf_id}/second-approval", json={"approve": True}).status_code == 403   # my own request
    assert c.get("/assistant/workflows/approvals/pending").json() == []

    box["user"] = hr2
    pending = c.get("/assistant/workflows/approvals/pending").json()
    assert [p["id"] for p in pending] == [wf_id] and pending[0]["requested_by"] == "Hana User"
    assert c.post(f"/assistant/workflows/{wf_id}/second-approval", json={"approve": True}).status_code == 200

    box["user"] = hr
    assert c.post(f"/assistant/workflows/{wf_id}/execute", headers={"Idempotency-Key": "a"}).json()["status"] == "completed"
    db.refresh(jane)
    assert db.get(Department, jane.department_id).name == "Engineering"

    box["user"] = emp
    assert c.get("/assistant/workflows/approvals/pending").json() == []
