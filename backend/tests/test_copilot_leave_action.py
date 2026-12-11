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


@pytest.mark.parametrize("text,expected", [
    ("I want to take annual leave from 01-12-2026 to 03-12-2026 for a family trip",
     ("annual", "2026-12-01", "2026-12-03", "a family trip")),
    ("vacation 28 Dec to 2 Jan because of a wedding", ("annual", "2026-12-28", "2027-01-02", "a wedding")),
    ("annual leave Dec 5th to Dec 7th", ("annual", "2026-12-05", "2026-12-07", None)),
    ("wfh on 3rd December 2026 as my kid is unwell", ("work_from_home", "2026-12-03", "2026-12-03", "my kid is unwell")),
    ("apply annual leave for 3 days from 4 december", ("annual", "2026-12-04", "2026-12-06", None)),
])
def test_dates_types_and_reasons_are_read_from_how_people_write(text, expected):
    from app.modules.assistant.adapters.zoiko_hr import actions
    today = dt.date(2026, 11, 30)
    start, end = actions._extract_dates(text, today)
    assert (actions._extract_leave_type(text), start, end, actions._extract_reason(text)) == expected


def test_the_whole_message_is_never_stored_as_the_reason(world):
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"Book annual leave {START.isoformat()} to {END.isoformat()}")
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    fields = action_service._fields_dict(db, wf_id)
    assert not fields.get("reason")


def test_no_balance_set_up_goes_to_the_approver_like_apply_leave(world):
    """Leaves → Apply Leave accepts a type with no balance set up and lets the approver decide; so does the copilot."""
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"Book sick leave {START.isoformat()} to {END.isoformat()}")
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    assert action_service.validate_workflow(db, 1, ada.id, wf_id).status == WorkflowStatus.VALIDATED


def test_a_booking_reserves_the_days_on_the_balance(world):
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"Book annual leave {START.isoformat()} to {END.isoformat()} for a family wedding")
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    wf = action_service.validate_workflow(db, 1, ada.id, wf_id)
    action_service.confirm_workflow(db, 1, ada.id, wf_id, action_service.get_confirmation_token(db, wf))
    action_service.execute_workflow(db, 1, ada.id, wf_id, "key-2")
    assert db.query(LeaveBalance).filter_by(employee_id=ada.id, leave_type=LeaveType.ANNUAL).one().pending_days == 2


def _validated(db, ada, conv, text):
    turn = conversation_service.create_and_process_turn(db, conv, ada, text)
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    return wf_id, action_service.validate_workflow(db, 1, ada.id, wf_id)


def _messages(db, wf_id):
    from app.modules.assistant.models import ChatWorkflowValidation
    return [v.message for v in db.query(ChatWorkflowValidation).filter_by(workflow_id=wf_id) if not v.passed]


def test_leave_overlapping_an_existing_request_does_not_validate_like_apply_leave(world):
    """M6.0: the Copilot runs the same checks as Leaves → Apply Leave (hr.service.check_leave_application)."""
    db, ada, conv = world
    db.add(LeaveRequest(employee_id=ada.id, organization_id=1, leave_type=LeaveType.ANNUAL, start_date=END,
                        end_date=END + dt.timedelta(days=2), days=3))
    db.commit()
    wf_id, wf = _validated(db, ada, conv, f"Book annual leave {START.isoformat()} to {END.isoformat()} for a family wedding")
    assert wf.status == WorkflowStatus.DRAFT
    assert any("overlaps these dates" in m for m in _messages(db, wf_id))


def test_a_clash_made_after_confirmation_is_refused_at_execution_and_nothing_is_written(world):
    db, ada, conv = world
    wf_id, wf = _validated(db, ada, conv, f"Book annual leave {START.isoformat()} to {END.isoformat()} for a family wedding")
    assert wf.status == WorkflowStatus.VALIDATED, _messages(db, wf_id)
    action_service.confirm_workflow(db, 1, ada.id, wf_id, action_service.get_confirmation_token(db, wf))
    # meanwhile the same days are requested on the Leaves screen
    db.add(LeaveRequest(employee_id=ada.id, organization_id=1, leave_type=LeaveType.ANNUAL, start_date=START,
                        end_date=START, days=1))
    db.commit()
    wf = action_service.execute_workflow(db, 1, ada.id, wf_id, "key-clash")
    assert wf.status == WorkflowStatus.FAILED                       # a plain refusal, not a reconciliation case
    assert db.query(LeaveRequest).filter_by(employee_id=ada.id).count() == 1
    assert any("overlaps these dates" in m for m in _messages(db, wf_id))
    from app.modules.assistant.models import ChatWorkflowReconciliation
    assert db.query(ChatWorkflowReconciliation).count() == 0
    bal = db.query(LeaveBalance).filter_by(employee_id=ada.id).one()
    assert bal.pending_days == 0                                    # nothing reserved


def test_a_reason_is_required_where_apply_leave_requires_one(world):
    db, ada, conv = world
    wf_id, wf = _validated(db, ada, conv, f"Book annual leave {START.isoformat()} to {END.isoformat()}")
    assert wf.status == WorkflowStatus.DRAFT and "Give a reason of at least 10 characters." in _messages(db, wf_id)


def test_a_request_of_a_removed_action_type_can_be_viewed_but_not_run(world):
    """Requests started by an assistant action that was later removed (e.g. "prepare_onboarding" from PR #122) stay
    viewable; checking, confirming or running them says so plainly instead of failing with a server error."""
    from app.core.exceptions import BadRequestException
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(
        db, conv, ada, f"I want to take annual leave from {START.isoformat()} to {END.isoformat()} for a family trip")
    wf_id = next(a["workflow_id"] for a in conversation_service.serialize_turn(db, turn)["next_actions"])
    wf = action_service.get_workflow(db, 1, ada.id, wf_id)
    wf.workflow_type = "prepare_onboarding"
    db.commit()
    assert action_service.get_workflow(db, 1, ada.id, wf_id).workflow_type == "prepare_onboarding"   # still viewable
    for call in (lambda: action_service.validate_workflow(db, 1, ada.id, wf_id),
                 lambda: action_service.confirm_workflow(db, 1, ada.id, wf_id, "x"),
                 lambda: action_service.execute_workflow(db, 1, ada.id, wf_id, "key-x")):
        with pytest.raises(BadRequestException) as e:
            call()
        assert "can no longer do this kind of request" in str(e.value.detail if hasattr(e.value, "detail") else e.value)
    assert db.query(LeaveRequest).count() == 0
