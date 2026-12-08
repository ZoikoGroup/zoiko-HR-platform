"""
tests/test_copilot_onboarding_action.py
----------------------------------------
Workflow Agent, first action beyond leave (AI-004, AI-010, AI-011): "Prepare the onboarding for Jane HR".

Asked in chat by an HR admin → the agent finds the new hire (own organization only), says what is missing and what it would do
→ nothing happens until the person approves that exact plan → it runs the New Hires screen's own onboarding steps once →
evidence and audit. Employees and managers are refused before anything is drafted; nothing is issued, signed or completed.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.core.exceptions import BadRequestException, ZoikoException
from app.database import Base
from app.modules.assistant import action_service, conversation_service, orchestration_service
from app.modules.assistant.models import (ChatActionEvidence, ChatConversation, ChatWorkflow, ChatWorkflowExecution,
                                          WorkflowStatus)
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr import onboarding_flow
from app.modules.hr.models import (OnboardingChecklist, OnboardingChecklistItem, OnboardingDocument, OnboardingNewHire,
                                   OnboardingSettings, Organization, OrganizationStatus)

TEXT = "Prepare the complete onboarding process for Jane HR at Zoiko Industries"


def _person(db, org, email, role, first):
    e = Employee(email=email, hashed_password="x", employee_code=f"C-{org}-{first}", role=role, first_name=first, last_name="User",
                 job_title="Staff", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                 date_of_joining=dt.date(2024, 1, 5), organization_id=org)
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
    hr = _person(db, 1, "hr@org1.example.com", UserRole.HR_ADMIN, "Hana")
    emp = _person(db, 1, "emp@org1.example.com", UserRole.EMPLOYEE, "Eli")
    mgr = _person(db, 1, "mgr@org1.example.com", UserRole.MANAGER, "Max")
    other_hr = _person(db, 2, "hr@org2.example.com", UserRole.HR_ADMIN, "Olga")

    # the organization's onboarding settings: one checklist template, one required document, no e-mail from the test
    tpl = OnboardingChecklist(organization_id=1, name="Standard onboarding", category="HR", status="pending")
    db.add(tpl)
    db.commit()
    db.add(OnboardingChecklistItem(organization_id=1, checklist_id=tpl.id, title="Create the laptop account", owner_role="it",
                                   assignee_employee_id=mgr.id, due_offset_days=-2))
    db.add(OnboardingSettings(organization_id=1, auto_template_ids=[tpl.id], required_document_categories=["id_proof"],
                              auto_send_portal_invite=False, portal_link_days=30, reminder_days=3,
                              require_checklists_complete=True, require_documents_approved=True))
    db.commit()
    hire = OnboardingNewHire(organization_id=1, candidate_name="Jane HR", email="jane@example.com", position="HR Executive",
                             joining_date=dt.date.today() + dt.timedelta(days=14), status="offer_accepted")
    db.add(hire)
    db.add(OnboardingNewHire(organization_id=2, candidate_name="Jane Rival", email="j@other.example.com", position="X",
                             joining_date=dt.date.today() + dt.timedelta(days=14), status="offer_accepted"))
    db.commit()
    monkeypatch.setattr(onboarding_flow, "notify_task_assignees", lambda *a, **k: 1)       # no e-mail or push from a test
    yield db, hr, emp, mgr, other_hr, hire
    db.close()
    eng.dispose()


def _ask(db, person, text=TEXT):
    conv = ChatConversation(organization_id=person.organization_id, employee_id=person.id, title="t")
    db.add(conv)
    db.commit()
    return conversation_service.create_and_process_turn(db, conv, person, text)


def _wf(db, turn):
    return next((a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"]
                 if a["type"] == "review_workflow"), None)


def _approve_and_run(db, person, wf_id, key="k1"):
    wf = action_service.validate_workflow(db, person.organization_id, person.id, wf_id)
    assert wf.status == WorkflowStatus.VALIDATED, [v.message for v in wf.validations]
    action_service.confirm_workflow(db, person.organization_id, person.id, wf_id, action_service.get_confirmation_token(db, wf))
    return action_service.execute_workflow(db, person.organization_id, person.id, wf_id, key)


# ── routing ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_request_is_recognised_and_its_neighbours_keep_their_own_routes():
    c = orchestration_service.classify_intent
    assert c(TEXT) == "prepare_onboarding"
    assert c("Complete the onboarding preparation for Jane HR at Zoiko Industries.") == "prepare_onboarding"
    assert c("Prepare the onboarding documents for Jane HR") == "prepare_documents"      # the approved package, not AI text
    assert c("Prepare a welcome letter for Ada") == "draft_request"                       # AI-assisted text keeps its own route
    assert c("How do I start onboarding?") == "navigation_help"
    assert c("how do I prepare onboarding for a new hire") == "navigation_help"
    assert c("what's left for Jane?") == "person_status"


# ── who may ask ──────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("who", ["emp", "mgr"])
def test_an_employee_or_manager_is_refused_and_nothing_is_drafted(world, who):
    db, hr, emp, mgr, *_ = world
    turn = _ask(db, {"emp": emp, "mgr": mgr}[who])
    assert _wf(db, turn) is None
    assert db.query(ChatWorkflow).count() == 0
    assert "HR admins" in conversation_service.serialize_turn(db, turn)["answer_text"]


# ── the plan, and who it is about ───────────────────────────────────────────────────────────────────────────────────
def test_hr_gets_a_plan_naming_what_would_happen_and_nothing_has_happened_yet(world):
    db, hr, *_, hire = world
    turn = _ask(db, hr)
    wf_id = _wf(db, turn)
    wf = action_service.get_workflow(db, 1, hr.id, wf_id)
    from app.modules.assistant.action_router import _serialize
    card = _serialize(db, wf)
    assert card["title"] == "Prepare onboarding" and card["editable"] is False
    assert "Jane HR" in card["summary"]
    plan = " | ".join(card["plan"])
    assert "Standard onboarding" in plan and "Identity proof" in plan or "id proof" in plan.lower()
    assert any("department" in n for n in card["notes"]), "missing record details are flagged, not hidden"
    assert db.query(OnboardingChecklist).filter(OnboardingChecklist.onboarding_new_hire_id == hire.id).count() == 0
    assert db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id).count() == 0


def test_a_new_hire_in_another_organization_is_never_found(world):
    db, hr, *_ = world
    turn = _ask(db, hr, "Prepare the onboarding for Jane Rival")
    wf = action_service.get_workflow(db, 1, hr.id, _wf(db, turn))
    assert action_service.validate_workflow(db, 1, hr.id, wf.id).status == WorkflowStatus.DRAFT
    assert "couldn't find" in conversation_service.serialize_turn(db, turn)["answer_text"]


def test_an_ambiguous_name_asks_which_person_instead_of_guessing(world):
    db, hr, *_ = world
    db.add(OnboardingNewHire(organization_id=1, candidate_name="Jane Doe", email="d@example.com", position="Analyst",
                             joining_date=dt.date.today() + dt.timedelta(days=20), status="offer_accepted"))
    db.commit()
    turn = _ask(db, hr, "Prepare the onboarding for Jane")
    assert "which of these" in conversation_service.serialize_turn(db, turn)["answer_text"]


def test_a_missing_joining_date_blocks_the_plan_and_says_so(world):
    db, hr, *_, hire = world
    hire.joining_date = None
    db.commit()
    wf = action_service.validate_workflow(db, 1, hr.id, _wf(db, _ask(db, hr)))
    assert wf.status == WorkflowStatus.DRAFT
    assert any("joining date" in v.message for v in wf.validations if not v.passed)


def test_the_details_of_an_approved_plan_cannot_be_edited(world):
    db, hr, *_ = world
    with pytest.raises(BadRequestException):
        action_service.update_fields(db, 1, hr.id, _wf(db, _ask(db, hr)), {"new_hire_id": 999})


# ── approve, run once, evidence ─────────────────────────────────────────────────────────────────────────────────────
def test_after_approval_the_screens_own_steps_run_once_and_leave_evidence(world):
    db, hr, emp, mgr, other_hr, hire = world
    wf_id = _wf(db, _ask(db, hr))
    wf = _approve_and_run(db, hr, wf_id)
    assert wf.status == WorkflowStatus.COMPLETED
    assert db.query(OnboardingChecklist).filter(OnboardingChecklist.onboarding_new_hire_id == hire.id).count() == 1
    docs = db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id).all()
    assert [d.category for d in docs if d.status == "requested"] == ["id_proof"]
    assert hire.status == "offer_accepted" and hire.employee_id is None, "preparing never completes onboarding or creates the account"
    ex = db.query(ChatWorkflowExecution).filter_by(workflow_id=wf_id).one()
    assert ex.target_record_type == "onboarding_new_hires" and ex.target_record_id == hire.id
    assert any("Checklist: 1 items" in l for l in ex.result["lines"])
    kinds = [e.evidence_type for e in db.query(ChatActionEvidence).filter_by(workflow_id=wf_id).all()]
    assert kinds == ["draft", "validated", "confirmed", "executed"]

    action_service.execute_workflow(db, 1, hr.id, wf_id, "k1")                       # same key: nothing runs twice
    assert db.query(OnboardingChecklist).filter(OnboardingChecklist.onboarding_new_hire_id == hire.id).count() == 1


def test_asking_again_when_everything_is_in_place_says_so_and_does_nothing(world):
    db, hr, *_, hire = world
    _approve_and_run(db, hr, _wf(db, _ask(db, hr)))
    wf = action_service.validate_workflow(db, 1, hr.id, _wf(db, _ask(db, hr)))
    assert wf.status == WorkflowStatus.DRAFT
    assert any("already prepared" in v.message for v in wf.validations if not v.passed)
    assert db.query(OnboardingChecklist).filter(OnboardingChecklist.onboarding_new_hire_id == hire.id).count() == 1


def test_a_changed_plan_cannot_be_executed_with_an_old_approval(world):
    db, hr, *_ = world
    wf_id = _wf(db, _ask(db, hr))
    wf = action_service.validate_workflow(db, 1, hr.id, wf_id)
    token = action_service.get_confirmation_token(db, wf)
    wf.version += 1                                                                   # the draft changed after it was validated
    db.commit()
    with pytest.raises(ZoikoException):
        action_service.confirm_workflow(db, 1, hr.id, wf_id, token)


def test_another_person_cannot_drive_my_workflow(world):
    db, hr, emp, *_ = world
    wf_id = _wf(db, _ask(db, hr))
    from app.core.exceptions import ForbiddenException
    with pytest.raises(ForbiddenException):
        action_service.validate_workflow(db, 1, emp.id, wf_id)
