"""
modules/assistant/voice_policy.py
----------------------------------
D10 voice (Engineering Directive ZHR-AI-DEC-009-010 pp. 2-4; Implementation spec ZHR-AI-IMP-002 IMP-02-04, IMP-08).

Voice is an optional way to type and to listen. It is never an action channel and never widens what the assistant
may answer or do.

- Off for every organization by default. The organization's admin turns speech input and read aloud on separately
  (Copilot controls). The voice switch - platform-wide or the organization's - turns both off, whatever else is set.
- On-device only (mode "local_only"). The browser must recognise speech and speak answers on the device; where it
  cannot, voice is unavailable and the person types. There is no remote speech mode: no fallback, no setting.
- Each mode has a versioned notice (the Directive's wording). A person's choice is recorded per mode with the notice
  version, locale and time (chat_audit_events, nothing else). A new notice version needs a new acknowledgment:
  earlier ones are never carried over.
- Read aloud is per answer, on request, and only for answers that hold no personal or pay data (read_aloud_allowed).
- Zoiko HR never receives, records or stores audio. Only the text the person chooses to send reaches the server.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.modules.assistant import audit_service
from app.modules.assistant.models import ChatAuditEvent, ChatOperationalControl, ControlType

MODE = "local_only"
SESSION_LIMIT_SECONDS = 60          # Directive p.3: proposed cap on one dictation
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
        "version": "voice-input-local-en-1",
        "locale": "en",
        "title": "Use voice with Copilot",
        "paragraphs": [
            "You can dictate a message instead of typing. Speech recognition runs on your device in this mode. Your "
            "words appear as editable text in the message box. Review them and select Send when you are ready.",
            "Zoiko HR does not receive or store microphone audio in this mode. Text you send is processed under your "
            "organization’s Copilot settings and our Privacy Notice. Do not dictate passwords, payment details, or "
            "confidential information you are not authorized to share.",
            "Your microphone starts only when you choose to speak. A microphone status indicator shows when capture is "
            "active. Select Stop to finish, or Cancel to discard the current dictation. You can keep typing without "
            "using voice.",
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
               "processing_mode": MODE}
    audit_service.record(db, organization_id, EVENT, "employee", employee_id, employee_id, payload)
    return payload


def capabilities(db: Session, organization_id: int, employee_id: int) -> dict:
    """What the client may offer, per mode, with the notice it must show first."""
    return {
        "mode": MODE,
        "session_limit_seconds": SESSION_LIMIT_SECONDS,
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


# ── Restricted playback (Directive p.3: "Block read-aloud of restricted fields in the initial release") ─────────────
# Allow list, so anything unclassified stays silent: general guidance with no personal record in it. Personal records
# (balances, attendance, profile, team and people lists, open work), anything restricted or refused by policy, answers
# from an uploaded document, and the pay and benefits policy domain are never read aloud.
_SPEAKABLE_INTENTS = frozenset({
    "chitchat:greeting", "chitchat:thanks", "chitchat:farewell", "chitchat:ack", "chitchat:capabilities",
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
