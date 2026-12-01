"""
modules/assistant/voice_consent.py
-----------------------------------
M4: a person's agreement to use voice with the assistant (AI-012, voice privacy and consent).

How voice works, and what the person agrees to: speech is turned into text by their own browser's speech service; the
text appears in the message box for them to check before it is sent. Zoiko HR never receives, records or stores audio.
Answers can be read aloud by the browser. The microphone is only on while they hold it on — never always-on.

The agreement is kept as audit evidence (chat_audit_events), no new table: agreed means the latest voice consent event
for the person says given. Withdrawing is recording a newer event, so the history stays.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.modules.assistant import audit_service
from app.modules.assistant.models import ChatAuditEvent

EVENT = "voice_consent_changed"


def has_consented(db: Session, organization_id: int, employee_id: int) -> bool:
    latest = (
        db.query(ChatAuditEvent)
        .filter(ChatAuditEvent.organization_id == organization_id, ChatAuditEvent.actor_employee_id == employee_id,
                ChatAuditEvent.event_type == EVENT)
        .order_by(ChatAuditEvent.id.desc())
        .first()
    )
    return bool(latest and (latest.payload or {}).get("given"))


def record(db: Session, organization_id: int, employee_id: int, given: bool) -> None:
    """Adds the evidence row to the current transaction; the caller commits."""
    audit_service.record(db, organization_id, EVENT, "employee", employee_id, employee_id, {"given": bool(given)})
