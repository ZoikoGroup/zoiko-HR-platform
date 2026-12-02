"""
tests/test_copilot_voice.py
----------------------------
D10 voice (Engineering Directive pp. 2-4, Assurance V-01/V-07/V-08/V-09): off for every organization until its admin
turns speech input and read aloud on separately; the voice switch overrides both; on-device only; a person's choice is
recorded per mode against the exact notice version (a new version needs a new acknowledgment); read aloud only for
answers with no personal or pay data; a spoken question is recorded as such; no audio ever reaches the server.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import audit_service, conversation_service, guardrails, voice_policy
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


def _turn_on(db, control_type, org=1, on=True):
    db.add(ChatOperationalControl(organization_id=org, control_type=control_type, is_enabled=on))
    db.commit()


INPUT_VERSION = voice_policy.NOTICES["input"]["version"]


def test_voice_is_off_until_the_organization_turns_each_mode_on(world):
    db, ada, _ = world
    caps = voice_policy.capabilities(db, 1, ada.id)
    assert caps["mode"] == "local_only" and caps["session_limit_seconds"] == 60
    assert not caps["input"]["enabled"] and not caps["playback"]["enabled"]          # default off (V-01)
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    assert voice_policy.mode_enabled(db, 1, "input", ada.id)
    assert not voice_policy.mode_enabled(db, 1, "playback", ada.id)                  # each mode separately
    assert not voice_policy.mode_enabled(db, 2, "input")                             # per organization
    _turn_on(db, ControlType.VOICE_PLAYBACK_ENABLED)
    assert voice_policy.mode_enabled(db, 1, "playback", ada.id)


def test_a_platform_wide_enable_row_does_not_turn_voice_on_for_everyone(world):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED, org=None)
    assert not voice_policy.mode_enabled(db, 1, "input", ada.id)


@pytest.mark.parametrize("org", [1, None])
def test_the_voice_switch_overrides_both_modes_and_leaves_typing_alone(world, org):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    _turn_on(db, ControlType.VOICE_PLAYBACK_ENABLED)
    _turn_on(db, ControlType.VOICE_KILL_SWITCH, org=org)                            # the organization's or the platform's
    assert not voice_policy.mode_enabled(db, 1, "input", ada.id)
    assert not voice_policy.mode_enabled(db, 1, "playback", ada.id)
    assert guardrails.is_generation_enabled(db, 1, ada.id)


def test_acknowledgment_is_per_mode_versioned_evidence_and_can_be_revoked(world):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")
    voice_policy.record(db, 1, ada.id, mode="input", notice_version=INPUT_VERSION, locale="en-GB", choice="accepted")
    db.commit()
    assert voice_policy.acknowledged(db, 1, ada.id, "input")
    assert not voice_policy.acknowledged(db, 1, ada.id, "playback")                  # per mode
    voice_policy.record(db, 1, ada.id, mode="input", notice_version=INPUT_VERSION, locale="en-GB", choice="revoked")
    db.commit()
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")
    history = db.query(ChatAuditEvent).filter_by(event_type=voice_policy.EVENT).order_by(ChatAuditEvent.id).all()
    assert [e.payload["choice"] for e in history] == ["accepted", "revoked"]          # nothing is overwritten
    assert history[0].payload == {"mode": "input", "notice_version": INPUT_VERSION, "locale": "en-GB",
                                  "choice": "accepted", "processing_mode": "local_only"}   # no audio, no transcript
    assert not voice_policy.acknowledged(db, 2, ada.id, "input")                     # per organization


def test_accepting_needs_the_mode_enabled_and_the_current_notice(world):
    db, ada, _ = world
    with pytest.raises(voice_policy.VoiceUnavailable):
        voice_policy.record(db, 1, ada.id, mode="input", notice_version=INPUT_VERSION, locale="en", choice="accepted")
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    with pytest.raises(voice_policy.StaleNotice):
        voice_policy.record(db, 1, ada.id, mode="input", notice_version="voice-input-old", locale="en", choice="accepted")
    # declining is always possible, even with the mode off
    voice_policy.record(db, 1, ada.id, mode="playback", notice_version="x", locale="en", choice="declined")


def test_a_new_notice_version_needs_a_new_acknowledgment(world, monkeypatch):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    voice_policy.record(db, 1, ada.id, mode="input", notice_version=INPUT_VERSION, locale="en", choice="accepted")
    db.commit()
    monkeypatch.setitem(voice_policy.NOTICES, "input", {**voice_policy.NOTICES["input"], "version": "voice-input-local-en-2"})
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")


def test_old_m4_consents_do_not_count_as_an_acknowledgment(world):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    audit_service.record(db, 1, "voice_consent_changed", "employee", ada.id, ada.id, {"given": True})
    db.commit()
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")


def test_the_notices_carry_the_directive_wording():
    text = " ".join(voice_policy.NOTICES["input"]["paragraphs"])
    assert "Speech recognition runs on your device in this mode." in text
    assert "Zoiko HR does not receive or store microphone audio in this mode." in text
    assert "Select Stop to finish, or Cancel to discard the current dictation." in text
    assert voice_policy.NOTICES["input"]["accept_label"] == "Enable microphone"
    assert voice_policy.NOTICES["input"]["decline_label"] == "Keep typing"
    assert "Anyone nearby may hear it." in voice_policy.NOTICES["playback"]["paragraphs"][0]
    assert voice_policy.NOTICES["input"]["version"] != voice_policy.NOTICES["playback"]["version"]


@pytest.mark.parametrize("intent,allowed", [
    ("policy_qa", True), ("policy_qa:leave_attendance", True), ("navigation_help", True), ("holidays", True),
    ("chitchat:greeting", True),
    ("policy_qa:benefits_compensation", False), ("leave_balance", False), ("attendance_status", False),
    ("my_profile", False), ("leave_status", False), ("employee_roster", False), ("next_actions", False),
    ("person_status", False), ("attachment_qa", False), ("restricted:compensation", False), ("book_leave", False),
    ("something_new", False), (None, False),
])
def test_read_aloud_only_for_answers_without_personal_or_pay_data(intent, allowed):
    assert voice_policy.read_aloud_allowed(intent) is allowed


def test_a_personal_answer_is_marked_not_to_be_read_aloud(world):
    db, ada, conv = world
    general = conversation_service.create_and_process_turn(db, conv, ada, "hi")
    personal = conversation_service.create_and_process_turn(db, conv, ada, "what is my leave balance")
    assert conversation_service.serialize_turn(db, general)["read_aloud_allowed"] is True
    assert conversation_service.serialize_turn(db, personal)["read_aloud_allowed"] is False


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


@pytest.mark.parametrize("control_type", [ct.value for ct in ControlType])
def test_every_switch_on_the_controls_page_can_be_changed(control_type):
    """The controls page lists every ControlType; the update must accept each one (the voice switches were refused)."""
    from app.modules.assistant.schemas import OperationalControlUpdate
    assert OperationalControlUpdate(control_type=control_type, is_enabled=True).control_type == control_type
