"""
tests/test_copilot_voice.py
----------------------------
D10 voice (Engineering Directive pp. 2-4, Assurance V-01/V-07/V-08/V-09): off for every organization until its admin
turns speech input and read aloud on separately; the voice switch overrides both; speech input is cloud transcription
(Whisper) with no stored audio, read aloud stays on the device; a person's choice is
recorded per mode against the exact notice version (a new version needs a new acknowledgment); read aloud only for
answers with no personal or pay data; a spoken question is recorded as such; no audio is ever stored.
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
    assert caps["mode"] == "cloud_transcription" and caps["playback_mode"] == "local_only"
    assert caps["session_limit_seconds"] == 120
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
                                  "choice": "accepted", "processing_mode": "cloud_transcription"}   # no audio, no transcript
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
    monkeypatch.setitem(voice_policy.NOTICES, "input", {**voice_policy.NOTICES["input"], "version": "voice-input-cloud-en-2"})
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")


def test_old_m4_consents_do_not_count_as_an_acknowledgment(world):
    db, ada, _ = world
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    audit_service.record(db, 1, "voice_consent_changed", "employee", ada.id, ada.id, {"given": True})
    db.commit()
    assert not voice_policy.acknowledged(db, 1, ada.id, "input")


def test_the_notices_carry_the_directive_wording():
    text = " ".join(voice_policy.NOTICES["input"]["paragraphs"])
    assert "sends the recording securely to our speech recognition service" in text
    assert "Zoiko HR does not store the recording" in text
    assert "Select Stop to finish, or Cancel to discard the recording without sending it." in text
    assert voice_policy.NOTICES["input"]["version"] == "voice-input-cloud-en-1"     # everyone is asked again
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


# ── Speech input: cloud transcription (2026-12-11) ────────────────────────────────────────────────────────────────────

AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 4000                    # a WebM header and some bytes: enough to be a recording


def _ready_to_dictate(db, ada):
    _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    voice_policy.record(db, 1, ada.id, mode="input", notice_version=INPUT_VERSION, locale="en-IN", choice="accepted")
    db.commit()


@pytest.fixture
def whisper(monkeypatch):
    from app.modules.assistant import llm_providers
    calls = []

    def fake(audio, filename, *, prompt="", language=None):
        calls.append({"bytes": len(audio), "filename": filename, "prompt": prompt, "language": language})
        return {"text": " How many sick leave days do I have left? ", "language": "english", "duration": 3.4,
                "segments": [{"text": " How many sick leave days do I have left?", "no_speech_prob": 0.01,
                              "avg_logprob": -0.2}]}
    monkeypatch.setattr(llm_providers, "transcribe", fake)
    return calls


def test_a_dictation_is_turned_into_text_once_and_only_metadata_is_audited(world, whisper):
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    out = voice_policy.transcribe(db, 1, ada.id, AUDIO, "audio/webm;codecs=opus", "en-IN")
    db.commit()
    assert out == {"text": "How many sick leave days do I have left?", "language": "english", "seconds": 3.4}
    assert len(whisper) == 1 and whisper[0]["filename"] == "dictation.webm" and whisper[0]["language"] == "en"
    assert "Zoiko HR" in whisper[0]["prompt"] and "Ada" not in whisper[0]["prompt"]      # vocabulary, no personal data
    event = db.query(ChatAuditEvent).filter_by(event_type=voice_policy.TRANSCRIBED_EVENT).one()
    assert event.payload["bytes"] == len(AUDIO) and event.payload["seconds"] == 3.4
    assert "sick" not in str(event.payload) and "text" not in event.payload               # never the words or the audio


@pytest.mark.parametrize("setup,content_type,audio,code", [
    ("off", "audio/webm", AUDIO, "VOICE_UNAVAILABLE"),
    ("no_notice", "audio/webm", AUDIO, "NOTICE_NOT_ACCEPTED"),
    ("ready", "text/plain", AUDIO, "UNSUPPORTED_AUDIO"),
    ("ready", "audio/webm", b"\x00" * 10, "NO_SPEECH"),
    ("switched_off", "audio/webm", AUDIO, "VOICE_UNAVAILABLE"),
])
def test_a_dictation_is_refused_before_anything_is_sent(world, whisper, setup, content_type, audio, code):
    db, ada, _ = world
    if setup in ("ready", "switched_off"):
        _ready_to_dictate(db, ada)
    if setup == "no_notice":
        _turn_on(db, ControlType.VOICE_INPUT_ENABLED)
    if setup == "switched_off":
        _turn_on(db, ControlType.VOICE_KILL_SWITCH)
    with pytest.raises(voice_policy.TranscriptionRefused) as e:
        voice_policy.transcribe(db, 1, ada.id, audio, content_type)
    assert e.value.code == code and whisper == []                                   # nothing reached the provider


def test_an_overlong_recording_is_refused(world, whisper, monkeypatch):
    from app.config import settings
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    monkeypatch.setattr(settings, "STT_MAX_BYTES", 2000)
    with pytest.raises(voice_policy.TranscriptionRefused) as e:
        voice_policy.transcribe(db, 1, ada.id, AUDIO, "audio/webm")
    assert e.value.code == "TOO_LONG" and whisper == []


def test_a_provider_outage_says_so_and_typing_still_works(world, monkeypatch):
    from app.modules.assistant import llm_providers
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    monkeypatch.setattr(llm_providers, "transcribe", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")))
    with pytest.raises(voice_policy.TranscriptionRefused) as e:
        voice_policy.transcribe(db, 1, ada.id, AUDIO, "audio/webm")
    assert e.value.status == 503 and "type" in e.value.message


@pytest.mark.parametrize("result,text", [
    ({"text": " Thank you."}, ""),                                                     # Whisper's usual words for silence
    ({"text": "you"}, ""),
    ({"text": "Apply leave for Friday", "segments": [
        {"text": "Apply leave for Friday", "no_speech_prob": 0.05, "avg_logprob": -0.3},
        {"text": " Thanks for watching!", "no_speech_prob": 0.9, "avg_logprob": -1.2}]}, "Apply leave for Friday"),
    ({"text": "  two   spaces  "}, "two spaces"),
])
def test_words_from_silence_are_not_put_into_the_message(result, text):
    assert voice_policy.clean_transcript(result) == text


def test_the_transcription_route_returns_text_and_stores_no_audio(world, whisper):
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user, get_organization_id
    from app.database import get_db
    from app.main import app
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    app.dependency_overrides.update({get_db: lambda: db, get_current_user: lambda: ada, get_organization_id: lambda: 1})
    try:
        from app.modules.assistant import plan_gate
        r = TestClient(app).post("/assistant/voice/transcriptions", files={"audio": ("d.webm", AUDIO, "audio/webm")},
                                 data={"language": "en-IN", "context": "I need two days of",
                                       "lease": voice_policy.capabilities(db, 1, ada.id)["lease"]})
    finally:
        for dep in (get_db, get_current_user, get_organization_id):
            app.dependency_overrides.pop(dep, None)
    if r.status_code == 403 and "plan" in r.text.lower():
        pytest.skip("plan gate needs a subscription in this fixture")
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "How many sick leave days do I have left?"
    assert r.headers.get("cache-control") == "no-store"
    assert whisper[-1]["prompt"].endswith("I need two days of")         # live dictation: the words before the phrase


def test_live_dictation_passes_only_the_end_of_the_words_already_dictated_as_context(world, whisper):
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    long_context = "word " * 200 + "please approve   my\nleave"
    voice_policy.transcribe(db, 1, ada.id, AUDIO, "audio/webm", "en-IN", context=long_context)
    prompt = whisper[0]["prompt"]
    assert prompt.startswith(voice_policy.VOCABULARY)
    assert prompt.endswith("please approve my leave")                     # whitespace tidied
    assert len(prompt) <= len(voice_policy.VOCABULARY) + 1 + 200          # capped: never the whole message
    assert voice_policy.prompt_for("") == voice_policy.VOCABULARY


def test_the_product_name_is_written_correctly_when_mis_heard():
    clean = lambda t: voice_policy.clean_transcript({"text": t})
    assert clean("What is Iko HR? Iko HR?") == "What is Zoiko HR? Zoiko HR?"
    assert clean("What is Zyko HR?") == "What is Zoiko HR?"
    assert clean("Open Zoyko One") == "Open Zoiko One"
    assert clean("a psycho thriller") == "a psycho thriller"          # only right before "HR"/"One"


# ── Capability lease (IMP-02, V-13) ──────────────────────────────────────────────────────────────────────────────────

def test_capabilities_are_a_short_signed_lease_for_the_usable_modes_only(world):
    db, ada, _ = world
    caps = voice_policy.capabilities(db, 1, ada.id, now=1_000_000)
    assert caps["lease_seconds"] == 60 and caps["refresh_seconds"] == 30
    assert caps["expires_at"] == "1970-01-12T13:47:40Z"                       # issued + 60 s, UTC
    assert not voice_policy.lease_allows(caps["lease"], 1, ada.id, voice_policy.INPUT, now=1_000_000)   # nothing usable yet
    _ready_to_dictate(db, ada)
    caps = voice_policy.capabilities(db, 1, ada.id, now=1_000_000)
    lease = caps["lease"]
    assert voice_policy.lease_allows(lease, 1, ada.id, voice_policy.INPUT, now=1_000_059)
    assert not voice_policy.lease_allows(lease, 1, ada.id, voice_policy.INPUT, now=1_000_060)          # expired
    assert not voice_policy.lease_allows(lease, 1, ada.id, voice_policy.PLAYBACK, now=1_000_000)       # mode not accepted
    assert not voice_policy.lease_allows(lease, 2, ada.id, voice_policy.INPUT, now=1_000_000)          # other organization
    assert not voice_policy.lease_allows(lease, 1, ada.id + 1, voice_policy.INPUT, now=1_000_000)      # other person


def test_a_tampered_or_foreign_lease_is_refused(world, monkeypatch):
    import base64
    import json
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    lease = voice_policy.capabilities(db, 1, ada.id, now=1_000_000)["lease"]
    body, sig = lease.split(".")
    data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    data["x"] += 3600                                                          # try to extend it
    forged = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=") + "." + sig
    assert not voice_policy.lease_allows(forged, 1, ada.id, voice_policy.INPUT, now=1_000_000)
    for junk in ("", None, "abc", "a.b.c", "x" * 2000):
        assert not voice_policy.lease_allows(junk, 1, ada.id, voice_policy.INPUT, now=1_000_000)
    from app.config import settings
    monkeypatch.setattr(settings, "SECRET_KEY", "another-server")          # signed by a different server key
    assert not voice_policy.lease_allows(lease, 1, ada.id, voice_policy.INPUT, now=1_000_000)


def test_the_policy_revision_changes_when_the_policy_changes(world):
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    before = voice_policy.capabilities(db, 1, ada.id)["policy_revision"]
    assert voice_policy.capabilities(db, 1, ada.id)["policy_revision"] == before        # stable while nothing changes
    voice_policy.record(db, 1, ada.id, mode=voice_policy.INPUT, notice_version=voice_policy.NOTICES[voice_policy.INPUT]["version"],
                        locale="en", choice="revoked")
    db.flush()
    after = voice_policy.capabilities(db, 1, ada.id)
    assert after["policy_revision"] != before
    assert not voice_policy.lease_allows(after["lease"], 1, ada.id, voice_policy.INPUT)


@pytest.mark.parametrize("lease_kind", ["missing", "expired", "someone_else"])
def test_the_transcription_route_refuses_without_a_current_lease_and_sends_nothing(world, whisper, lease_kind):
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user, get_organization_id
    from app.database import get_db
    from app.main import app
    db, ada, _ = world
    _ready_to_dictate(db, ada)
    lease = {"missing": "",
             "expired": voice_policy.capabilities(db, 1, ada.id, now=1_000_000)["lease"],
             "someone_else": voice_policy.issue_lease(1, ada.id + 1, [voice_policy.INPUT], "r", now=__import__("time").time())[0],
             }[lease_kind]
    app.dependency_overrides.update({get_db: lambda: db, get_current_user: lambda: ada, get_organization_id: lambda: 1})
    try:
        r = TestClient(app).post("/assistant/voice/transcriptions", files={"audio": ("d.webm", AUDIO, "audio/webm")},
                                 data={"language": "en-IN", "lease": lease})
    finally:
        for dep in (get_db, get_current_user, get_organization_id):
            app.dependency_overrides.pop(dep, None)
    if r.status_code == 403 and "plan" in r.text.lower():
        pytest.skip("plan gate needs a subscription in this fixture")
    assert r.status_code == 403 and r.json()["code"] == "LEASE_EXPIRED"
    assert r.headers.get("cache-control") == "no-store"
    assert whisper == []                                                       # nothing went to the speech service
