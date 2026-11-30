"""
tests/test_copilot_leave_action.py
-----------------------------------
The leave booking the assistant drafts, end to end through the workflow engine: draft from the user's words →
validate (balance, dates) → confirm (stale-proof token) → execute (one LeaveRequest, reason protected, idempotent).
Guards the core/adapter split: the engine (assistant/action_service) runs Zoiko HR's action (adapters/zoiko_hr/actions).
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import action_service, conversation_service
from app.modules.assistant.models import ChatConversation, ChatWorkflowExecution, WorkflowStatus
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import LeaveBalance, LeaveRequest, LeaveType, Organization, OrganizationStatus

START = dt.date.today() + dt.timedelta(days=10)
END = START + dt.timedelta(days=1)


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    db.add(Organization(id=1, name="Org1", organization_name="Org1 Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    ada = Employee(email="ada@org1.example.com", hashed_password="x", employee_code="C-1-ada", role=UserRole.EMPLOYEE,
                   first_name="Ada", last_name="User", job_title="Engineer", employment_type=EmploymentType.FULL_TIME,
                   status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=1)
    db.add(ada)
    db.commit()
    db.add(LeaveBalance(employee_id=ada.id, organization_id=1, leave_type=LeaveType.ANNUAL, total_days=10, used_days=0,
                        pending_days=0, year=START.year))
    conv = ChatConversation(organization_id=1, employee_id=ada.id, title="t")
    db.add(conv)
    db.commit()
    yield db, ada, conv
    db.close()
    eng.dispose()


def test_a_drafted_leave_request_is_booked_once_after_confirmation(world):
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"I want to take annual leave from {START.isoformat()} to {END.isoformat()} for a family trip")
    assert turn.intent is None or turn.intent == "book_leave"
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    wf = action_service.validate_workflow(db, 1, ada.id, wf_id)
    assert wf.status == WorkflowStatus.VALIDATED
    token = action_service.get_confirmation_token(db, wf)
    action_service.confirm_workflow(db, 1, ada.id, wf_id, token)
    wf = action_service.execute_workflow(db, 1, ada.id, wf_id, "key-1")
    assert wf.status == WorkflowStatus.COMPLETED
    action_service.execute_workflow(db, 1, ada.id, wf_id, "key-1")                    # same key: no second booking
    booked = db.query(LeaveRequest).filter_by(employee_id=ada.id).all()
    assert len(booked) == 1 and booked[0].start_date == START and booked[0].days == 2
    assert db.query(ChatWorkflowExecution).filter_by(workflow_id=wf_id).one().target_record_type == "leave_requests"


def test_missing_details_are_asked_for_not_guessed(world):
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(db, conv, ada, "I want to apply for leave next week")
    text = conversation_service.serialize_turn(db, turn)["answer_text"]
    assert "what type of leave" in text and "which dates" in text


def test_more_days_than_the_balance_do_not_validate(world):
    db, ada, conv = world
    far = START + dt.timedelta(days=20)
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"Book annual leave {START.isoformat()} to {far.isoformat()}")
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    assert action_service.validate_workflow(db, 1, ada.id, wf_id).status == WorkflowStatus.DRAFT


def test_the_engine_no_longer_imports_hr_modules():
    import inspect
    src = inspect.getsource(action_service)
    assert "app.modules.hr" not in src and "ADAPTER.actions" in src
