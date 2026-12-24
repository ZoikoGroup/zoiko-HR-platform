"""
modules/assistant/voice_policy.py
----------------------------------
D10 voice (Engineering Directive ZHR-AI-DEC-009-010 pp. 2-4; Implementation spec ZHR-AI-IMP-002 IMP-02-04, IMP-08).

Voice is an optional way to type and to listen. It is never an action channel and never widens what the assistant
may answer or do.

- Off for every organization by default. The organization's admin turns speech input and read aloud on separately
  (Copilot controls). The voice switch - platform-wide or the organization's - turns both off, whatever else is set.
- Speech input is cloud transcription (product decision 2026-12-11, replacing on-device recognition, which was too
  inaccurate): the person's recording is sent once to the speech model of the Copilot's provider (Whisper on Groq),
  in memory only. Zoiko HR never stores the audio or writes it to a log; the text comes back into the message box for
  the person to check and send. Read aloud stays on the device.
- Each mode has a versioned notice. A person's choice is recorded per mode with the notice version, locale and time
  (chat_audit_events, nothing else). A new notice version needs a new acknowledgment: earlier ones are never carried
  over (so everyone who accepted the on-device notice is asked again before the first cloud dictation).
- Read aloud is per answer, on request, and only for answers that hold no personal or pay data (read_aloud_allowed).
- Each transcription is audited with metadata only: size, length, model, language, time taken. Never audio or text.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.modules.assistant import audit_service
from app.modules.assistant.models import ChatAuditEvent, ChatOperationalControl, ControlType

INPUT_PROCESSING = "cloud_transcription"   # speech input: Whisper on the Copilot's provider, audio kept nowhere
PLAYBACK_PROCESSING = "local_only"         # read aloud: an on-device voice only
SESSION_LIMIT_SECONDS = 120         # one dictation (HR_STT_MAX_SECONDS caps the server side too)
INPUT = "input"                     # speech to text (STT)
PLAYBACK = "playback"               # read aloud (TTS)
MODES = (INPUT, PLAYBACK)
EVENT = "voice_acknowledgment_recorded"
CHOICES = ("accepted", "declined", "revoked")

_ENABLE_CONTROL = {INPUT: ControlType.VOICE_INPUT_ENABLED, PLAYBACK: ControlType.VOICE_PLAYBACK_ENABLED}

# Directive p.2 wording, held here so every acknowledgment names the exact version the person saw. Changing a word
# here means a new version (and everyone is asked again). Pending Legal/Privacy validation of the processing path.
NOTICES = {
    INPUT: {
        "version": "voice-input-cloud-en-1",
        "locale": "en",
        "title": "Use voice with Copilot",
        "paragraphs": [
            "You can dictate a message instead of typing. When you select the microphone, your browser records what "
            "you say and sends the recording securely to our speech recognition service, which turns it into text. "
            "Your words appear as editable text in the message box. Review them and select Send when you are ready.",
            "Zoiko HR does not store the recording: it is used once to produce the text and then discarded. Text you "
            "send is processed under your organization’s Copilot settings and our Privacy Notice. Do not dictate "
            "passwords, payment details, or confidential information you are not authorized to share.",
            "Your microphone starts only when you choose to speak, for up to two minutes at a time. A recording "
            "indicator shows while the microphone is on. Select Stop to finish, or Cancel to discard the recording "
            "without sending it. You can keep typing without using voice.",
        ],
        "accept_label": "Enable microphone",
        "decline_label": "Keep typing",
    },
    PLAYBACK: {
        "version": "read-aloud-local-en-1",
        "locale": "en",
        "title": "Read answers aloud",
        "paragraphs": [
            "Select Read aloud to hear this answer. Anyone nearby may hear it. Use headphones for private information. "
            "You can pause or stop playback where supported. With local playback, the selected voice processes the "
            "text on your device. Remote playback is unavailable unless separately approved and disclosed.",
        ],
        "accept_label": "Read aloud",
        "decline_label": "Not now",
    },
}


class StaleNotice(ValueError):
    """The person acknowledged a notice version that is no longer the current one."""


class VoiceUnavailable(PermissionError):
    """The organization has not enabled this mode (or voice is switched off)."""


def _control_on(db: Session, organization_id: int | None, control_type: ControlType) -> bool:
    row = (
        db.query(ChatOperationalControl)
        .filter(ChatOperationalControl.control_type == control_type,
                ChatOperationalControl.organization_id == organization_id if organization_id is not None
                else ChatOperationalControl.organization_id.is_(None))
        .first()
    )
    return bool(row and row.is_enabled)


def is_switched_off(db: Session, organization_id: int) -> bool:
    """The voice switch, platform-wide or the organization's: blocks both modes, overriding any enablement."""
    return _control_on(db, None, ControlType.VOICE_KILL_SWITCH) or _control_on(db, organization_id, ControlType.VOICE_KILL_SWITCH)


def mode_enabled(db: Session, organization_id: int, mode: str, employee_id: int | None = None) -> bool:
    """May this mode be offered in this organization (and to this person)? Deny unless the organization turned it on."""
    if mode not in MODES or is_switched_off(db, organization_id):
        return False
    if not _control_on(db, organization_id, _ENABLE_CONTROL[mode]):          # opt-in, organization-level only
        return False
    if employee_id is not None:
        from app.modules.assistant import guardrails
        if guardrails.is_employee_processing_restricted(db, employee_id):
            return False
    return True


def _latest(db: Session, organization_id: int, employee_id: int, mode: str) -> ChatAuditEvent | None:
    rows = (
        db.query(ChatAuditEvent)
        .filter(ChatAuditEvent.organization_id == organization_id, ChatAuditEvent.actor_employee_id == employee_id,
                ChatAuditEvent.event_type == EVENT)
        .order_by(ChatAuditEvent.id.desc())
        .all()
    )
    return next((r for r in rows if (r.payload or {}).get("mode") == mode), None)


def acknowledged(db: Session, organization_id: int, employee_id: int, mode: str) -> bool:
    """Accepted the CURRENT notice for this mode, and not revoked or declined since."""
    latest = _latest(db, organization_id, employee_id, mode)
    payload = (latest.payload or {}) if latest else {}
    return payload.get("choice") == "accepted" and payload.get("notice_version") == NOTICES[mode]["version"]


def record(db: Session, organization_id: int, employee_id: int, *, mode: str, notice_version: str, locale: str,
           choice: str) -> dict:
    """Records the person's choice as audit evidence (the caller commits). Accepting needs the mode to be enabled and
    the current notice; declining or revoking is always possible. No audio or transcript is ever part of it."""
    if mode not in MODES or choice not in CHOICES:
        raise ValueError("unknown voice mode or choice")
    if choice == "accepted":
        if not mode_enabled(db, organization_id, mode, employee_id):
            raise VoiceUnavailable(mode)
        if notice_version != NOTICES[mode]["version"]:
            raise StaleNotice(notice_version)
    payload = {"mode": mode, "notice_version": notice_version, "locale": (locale or "")[:35], "choice": choice,
               "processing_mode": INPUT_PROCESSING if mode == INPUT else PLAYBACK_PROCESSING}
    row = audit_service.record(db, organization_id, EVENT, "employee", employee_id, employee_id, payload)
    # IMP-10: VoicePreferenceChanged in the same transaction (mode, choice and notice version only)
    from app.modules.assistant import outbox
    outbox.publish(db, organization_id, outbox.VOICE_PREFERENCE_CHANGED, resource_ref=f"voice_preference:{employee_id}",
                   actor_id=employee_id, outcome=choice, policy_decision_id=f"chat_audit_events:{row.id}",
                   attributes={"mode": mode, "choice": choice, "notice_version": notice_version})
    return payload


# ── Capability lease (IMP-02, V-13) ─────────────────────────────────────────────────────────────────────────────────
# The capabilities answer is a short signed lease: which modes this person may use, under which policy revision, until
# when. The client refreshes it every 30 s while voice is offered and stops voice itself when it lapses (for example when
# the connection drops). The transcription route refuses a request without a valid, current lease for speech input, on
# top of re-checking the live policy, so a stale page cannot keep dictating.
LEASE_SECONDS = 60
LEASE_REFRESH_SECONDS = 30


def _lease_key() -> bytes:
    import hashlib

    from app.config import settings
    return hashlib.sha256(b"zoiko-hr-copilot-voice-lease-v1|" + str(settings.SECRET_KEY).encode()).digest()


def policy_revision(modes: dict) -> str:
    """A short fingerprint of the effective voice policy for this person (modes on, notices accepted, notice versions)."""
    import hashlib
    import json
    core = {m: [bool(v["enabled"]), bool(v["acknowledged"]), v["notice"]["version"]] for m, v in sorted(modes.items())}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


def issue_lease(organization_id: int, employee_id: int, modes: list[str], revision: str, now: float) -> tuple[str, int]:
    import base64
    import hashlib
    import hmac
    import json
    expires = int(now) + LEASE_SECONDS
    body = base64.urlsafe_b64encode(json.dumps({"o": organization_id, "e": employee_id, "m": sorted(modes), "r": revision,
                                                "x": expires}, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(_lease_key(), body.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{body}.{sig}", expires


def lease_allows(token: str | None, organization_id: int, employee_id: int, mode: str, now: float | None = None) -> bool:
    """A lease signed by this server, for this person and organization, covering `mode`, and not yet expired."""
    import base64
    import hashlib
    import hmac
    import json
    import time
    if not token or token.count(".") != 1 or len(token) > 1000:
        return False
    body, sig = token.split(".")
    want = base64.urlsafe_b64encode(hmac.new(_lease_key(), body.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    if not hmac.compare_digest(want, sig):
        return False
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except Exception:
        return False
    return (data.get("o") == organization_id and data.get("e") == employee_id and mode in (data.get("m") or [])
            and int(data.get("x") or 0) > (time.time() if now is None else now))


def capabilities(db: Session, organization_id: int, employee_id: int, now: float | None = None) -> dict:
    """What the client may offer, per mode, with the notice it must show first, as a signed lease (see above)."""
    import datetime as _dt
    import time
    modes = {
        INPUT: {
            "enabled": mode_enabled(db, organization_id, INPUT, employee_id),
            "acknowledged": acknowledged(db, organization_id, employee_id, INPUT),
            "notice": NOTICES[INPUT],
        },
        PLAYBACK: {
            "enabled": mode_enabled(db, organization_id, PLAYBACK, employee_id),
            "acknowledged": acknowledged(db, organization_id, employee_id, PLAYBACK),
            "notice": NOTICES[PLAYBACK],
        },
    }
    revision = policy_revision(modes)
    usable = [m for m, v in modes.items() if v["enabled"] and v["acknowledged"]]
    lease, expires = issue_lease(organization_id, employee_id, usable, revision, time.time() if now is None else now)
    return {
        **_capabilities_head(),
        **modes,
        "policy_revision": revision,
        "lease": lease,
        "expires_at": _dt.datetime.fromtimestamp(expires, _dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "lease_seconds": LEASE_SECONDS,
        "refresh_seconds": LEASE_REFRESH_SECONDS,
    }


def _capabilities_head() -> dict:
    from app.config import settings
    return {
        "mode": INPUT_PROCESSING,
        "playback_mode": PLAYBACK_PROCESSING,
        "session_limit_seconds": min(SESSION_LIMIT_SECONDS, settings.STT_MAX_SECONDS),
    }


# ── Speech input: transcription ─────────────────────────────────────────────────────────────────────────────────────

TRANSCRIBED_EVENT = "voice_transcribed"
_AUDIO_TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3", "audio/wav": "wav",
                "audio/x-wav": "wav", "audio/m4a": "m4a", "audio/x-m4a": "m4a", "video/webm": "webm"}
# Words Whisper is known to produce from silence or noise: never put into someone's message on their own.
_NOISE_ONLY = {"", "you", "thank you", "thank you.", "thanks for watching", "thanks for watching!", "bye", "bye.",
               ".", "...", "so", "okay", "uh", "um"}
# Bias towards the words people use in Zoiko HR (spelling of the product and HR terms); no personal data.
VOCABULARY = ("Zoiko HR, Copilot, leave balance, sick leave, casual leave, earned leave, work from home, payslip, "
              "onboarding, offboarding, exit interview, notice period, probation, appraisal, attendance, timesheet, "
              "reimbursement, HR admin, manager, holiday list, AI Drafts, welcome letter, experience letter.")


class TranscriptionRefused(ValueError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


def audio_kind(content_type: str | None) -> str | None:
    """The file extension for an accepted recording type, or None (refused)."""
    return _AUDIO_TYPES.get((content_type or "").split(";")[0].strip().lower())


# "Zyko HR", "Zoyko HR", "Iko HR", "Psycho HR"...: the product's name as speech models mis-hear it. Only right before
# "HR"/"One", so ordinary words are never touched.
_MISHEARD_NAME_RE = re.compile(r"\b(?:Z[a-z]{1,4}k[oa]|Z[a-z]{0,3}ico|Iko|Eiko|Aiko|Psycho|Psyko|Saiko|Sayko)(?=\s*-?\s*(?:HR|One)\b)",
                               re.IGNORECASE)


def clean_transcript(result: dict) -> str:
    """The words actually spoken: segments Whisper itself marks as probably not speech are dropped, and a result that is
    only a known silence phrase becomes empty."""
    segments = result.get("segments") or []
    if segments:
        kept = [s.get("text", "") for s in segments
                if not ((s.get("no_speech_prob") or 0) > 0.6 and (s.get("avg_logprob") or 0) < -0.8)]
        text = "".join(kept)
    else:
        text = result.get("text") or ""
    text = " ".join(text.split())
    if text.lower().strip(" .!?,") in {w.strip(" .!?,") for w in _NOISE_ONLY}:
        return ""
    return _MISHEARD_NAME_RE.sub("Zoiko", text)


def prompt_for(context: str = "") -> str:
    """The vocabulary hint, plus the end of what this person already dictated in this message (live dictation sends
    one phrase at a time; the words before it keep spelling and punctuation consistent). Never anything else."""
    tail = " ".join((context or "").split())[-200:]
    return f"{VOCABULARY} {tail}".strip() if tail else VOCABULARY


def transcribe(db: Session, organization_id: int, employee_id: int, audio: bytes, content_type: str | None,
               language: str | None = None, context: str = "") -> dict:
    """Turn one dictation into text. Only when speech input is on for the organization and the person accepted the
    current notice. The audio stays in memory for this call and is never stored or logged; the audit row holds
    metadata only. The caller commits."""
    import time

    from app.config import settings
    from app.modules.assistant import llm_providers
    if not mode_enabled(db, organization_id, INPUT, employee_id):
        raise TranscriptionRefused(403, "VOICE_UNAVAILABLE", "Voice input is not available in your organization.")
    if not acknowledged(db, organization_id, employee_id, INPUT):
        raise TranscriptionRefused(409, "NOTICE_NOT_ACCEPTED", "Review the voice notice before dictating.")
    kind = audio_kind(content_type)
    if kind is None:
        raise TranscriptionRefused(415, "UNSUPPORTED_AUDIO", "This recording format is not supported.")
    if not audio or len(audio) < 1000:
        raise TranscriptionRefused(422, "NO_SPEECH", "I didn't hear anything. Try again, a little closer to the microphone.")
    if len(audio) > settings.STT_MAX_BYTES:
        raise TranscriptionRefused(413, "TOO_LONG", "That recording is too long. Keep each dictation under two minutes.")
    lang = (language or "").split("-")[0].lower()[:5] or None
    started = time.monotonic()
    try:
        result = llm_providers.transcribe(audio, f"dictation.{kind}", prompt=prompt_for(context),
                                          language=lang if lang and lang.isalpha() else None)
    except NotImplementedError as e:
        raise TranscriptionRefused(503, "STT_UNAVAILABLE", "Speech recognition is not available right now.") from e
    except Exception as e:                                    # provider outage, timeout: typing still works
        raise TranscriptionRefused(503, "STT_UNAVAILABLE",
                                   "Speech recognition is not available right now. Please try again or type.") from e
    text = clean_transcript(result)
    duration = float(result.get("duration") or 0)
    if duration > settings.STT_MAX_SECONDS + 5:
        raise TranscriptionRefused(413, "TOO_LONG", "That recording is too long. Keep each dictation under two minutes.")
    audit_service.record(db, organization_id, TRANSCRIBED_EVENT, "employee", employee_id, employee_id, {
        "bytes": len(audio), "seconds": round(duration, 1), "model": settings.STT_MODEL,
        "language": result.get("language"), "latency_ms": int((time.monotonic() - started) * 1000),
        "empty": not text, "processing_mode": INPUT_PROCESSING,
    })
    return {"text": text, "language": result.get("language"), "seconds": round(duration, 1)}


# ── Restricted playback (Directive p.3: "Block read-aloud of restricted fields in the initial release") ─────────────
# Allow list, so anything unclassified stays silent: general guidance with no personal record in it. Personal records
# (balances, attendance, profile, team and people lists, open work), anything restricted or refused by policy, answers
# from an uploaded document, and the pay and benefits policy domain are never read aloud.
_SPEAKABLE_INTENTS = frozenset({
    "chitchat:greeting", "chitchat:how_are_you", "chitchat:about", "chitchat:thanks", "chitchat:farewell", "chitchat:ack", "chitchat:capabilities",
    "handoff_request", "navigation_help", "navigation_guide", "document_refused", "template_explain", "holidays",
    "daily_cap", "policy_qa",
})
_SILENT_POLICY_DOMAINS = frozenset({"benefits_compensation"})


def read_aloud_allowed(intent: str | None) -> bool:
    if not intent:
        return False
    if intent in _SPEAKABLE_INTENTS:
        return True
    if intent.startswith("policy_qa:"):
        return intent.split(":", 1)[1] not in _SILENT_POLICY_DOMAINS
    return False
