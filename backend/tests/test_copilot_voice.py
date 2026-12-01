"""
tests/test_copilot_voice.py
----------------------------
M4 voice (AI-012, AI-013): the organization can turn voice off; a person's consent is kept as audit evidence and can be
withdrawn; a spoken question is recorded as such (with its turn and in analytics) and is otherwise the same
conversation; no audio ever reaches the server.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import conversation_service, guardrails, voice_consent
from app.modules.assistant.models import (
    ChatAuditEvent, ChatConversation, ChatOperationalControl, ChatTurn, ControlType, CopilotEvent,
)
from app.modules.assistant.schemas import TurnCreate
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import Organization, OrganizationStatus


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
    conv = ChatConversation(organization_id=1, employee_id=ada.id, title="t")
    db.add(conv)
    db.commit()
    yield db, ada, conv
    db.close()
    eng.dispose()


def test_voice_is_on_until_the_organization_turns_it_off(world):
    db, ada, _ = world
    assert guardrails.is_voice_enabled(db, 1, ada.id)
    db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.VOICE_KILL_SWITCH, is_enabled=True))
    db.commit()
    assert not guardrails.is_voice_enabled(db, 1, ada.id)
    assert guardrails.is_generation_enabled(db, 1, ada.id)              # turning voice off leaves typing alone


def test_consent_is_audit_evidence_and_can_be_withdrawn(world):
    db, ada, _ = world
    assert not voice_consent.has_consented(db, 1, ada.id)
    voice_consent.record(db, 1, ada.id, True)
    db.commit()
    assert voice_consent.has_consented(db, 1, ada.id)
    voice_consent.record(db, 1, ada.id, False)
    db.commit()
    assert not voice_consent.has_consented(db, 1, ada.id)
    history = db.query(ChatAuditEvent).filter_by(event_type=voice_consent.EVENT).order_by(ChatAuditEvent.id).all()
    assert [e.payload["given"] for e in history] == [True, False]       # nothing is overwritten
    assert not voice_consent.has_consented(db, 2, ada.id)               # consent is per organization


def test_a_spoken_question_is_recorded_as_voice_in_the_same_conversation(world):
    db, ada, conv = world
    typed = conversation_service.create_and_process_turn(db, conv, ada, "hi")
    spoken = conversation_service.create_and_process_turn(db, conv, ada, "what are the upcoming holidays",
                                                          input_mode="voice")
    assert (typed.conversation_id, spoken.conversation_id) == (conv.id, conv.id)
    assert (typed.sequence_no, spoken.sequence_no) == (1, 2)
    assert db.get(ChatTurn, spoken.id).input_mode == "voice"
    assert db.get(ChatTurn, typed.id).input_mode is None
    modes = {e.turn_id: e.input_mode for e in db.query(CopilotEvent).all()}
    assert modes.get(spoken.id) == "voice" and modes.get(typed.id) == "text"


def test_only_text_or_voice_is_accepted_as_the_input_mode():
    assert TurnCreate(text="hi", input_mode="voice").input_mode == "voice"
    with pytest.raises(Exception):
        TurnCreate(text="hi", input_mode="audio")


def test_no_audio_field_exists_anywhere():
    """Voice is text the person did not type: no table stores audio."""
    for table in Base.metadata.tables.values():
        for col in table.columns:
            assert "audio" not in col.name and "recording" not in col.name, f"{table.name}.{col.name}"
