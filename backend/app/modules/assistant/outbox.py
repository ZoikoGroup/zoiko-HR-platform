"""IMP-10: the Copilot event outbox.

publish() adds one ChatOutboxEvent to the CALLER's transaction (it never commits): the event exists exactly when the
change it describes is committed, and disappears with it on rollback. read() serves one organization's events in order
after a cursor, for consumers that de-duplicate by event_id and can replay from any point.

Envelope (Doc 02 IMP-10): event_id, schema_version, tenant_id, resource_ref, actor_ref (or service_ref),
correlation_id, occurred_at (UTC), resource_version, policy_decision_id, outcome, plus allow-listed attributes.
Never document text, audio, transcripts, names or free text: attributes outside the allow list are dropped.
No consumer of these events issues, sends or signs anything.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.models import ChatOutboxEvent

SCHEMA_VERSION = "1"
SERVICE_ACTOR = "service:copilot"

# the logical events of Doc 02 IMP-10 (plus the terminal draft states, which the same consumers need)
DRAFT_EVENTS = {
    "draft_requested": "DraftRequested",
    "draft_generated": "DraftGenerated",
    "draft_failed": "DraftFailed",
    "draft_revision_created": "DraftRevisionCreated",
    "draft_review_submitted": "DraftReviewSubmitted",
    "draft_decision_recorded": "DraftDecisionRecorded",
    "draft_approval_invalidated": "DraftApprovalInvalidated",
    "draft_handoff_created": "DraftHandoffCreated",
    "draft_canceled": "DraftCanceled",
    "draft_expired": "DraftExpired",
}
VOICE_PREFERENCE_CHANGED = "VoicePreferenceChanged"
POLICY_REVOKED = "PolicyRevoked"
EVENT_TYPES = frozenset(DRAFT_EVENTS.values()) | {VOICE_PREFERENCE_CHANGED, POLICY_REVOKED}

# metadata a consumer may see; anything else passed in is dropped (no text, no names)
ALLOWED_ATTRIBUTES = frozenset({
    "type_id", "category", "revision", "content_hash", "decision", "reason_code", "code", "handoff_reference",
    "mode", "choice", "notice_version", "control_type", "scope", "review_stage",
})


def _clean(attributes: Optional[dict]) -> dict:
    out = {}
    for k, v in (attributes or {}).items():
        if k in ALLOWED_ATTRIBUTES and (v is None or isinstance(v, (str, int, float, bool))):
            out[k] = v[:80] if isinstance(v, str) else v
    return out


def publish(db: Session, organization_id: int, event_type: str, *, resource_ref: str, actor_id: Optional[int] = None,
            resource_version: Optional[int] = None, outcome: Optional[str] = None,
            policy_decision_id: Optional[str] = None, correlation_id: Optional[str] = None,
            attributes: Optional[dict] = None, now: Optional[dt.datetime] = None) -> ChatOutboxEvent:
    """Add one event to the caller's transaction (no commit). Unknown event types are a programming error."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown Copilot event {event_type}")
    row = ChatOutboxEvent(
        organization_id=organization_id,
        event_id=uuid.uuid4().hex,
        event_type=event_type,
        schema_version=SCHEMA_VERSION,
        resource_ref=resource_ref[:60],
        actor_ref=f"employee:{actor_id}" if actor_id else SERVICE_ACTOR,
        correlation_id=(correlation_id or "")[:64] or None,
        resource_version=resource_version,
        policy_decision_id=(policy_decision_id or "")[:64] or None,
        outcome=(outcome or "")[:40] or None,
        attributes=_clean(attributes),
        occurred_at=now or dt.datetime.utcnow(),
    )
    db.add(row)
    return row


def envelope(row: ChatOutboxEvent) -> dict:
    return {
        "cursor": row.id,
        "event_id": row.event_id,
        "event_type": row.event_type,
        "schema_version": row.schema_version,
        "tenant_id": row.organization_id,
        "resource_ref": row.resource_ref,
        "actor_ref": row.actor_ref,
        "correlation_id": row.correlation_id,
        "occurred_at": row.occurred_at.replace(microsecond=0).isoformat() + "Z" if row.occurred_at else None,
        "resource_version": row.resource_version,
        "policy_decision_id": row.policy_decision_id,
        "outcome": row.outcome,
        "attributes": row.attributes or {},
    }


def read(db: Session, organization_id: int, after: int = 0, limit: int = 100) -> dict:
    """This organization's events after `after` (exclusive), oldest first. `next` is the cursor to pass next time."""
    limit = max(1, min(int(limit or 100), 500))
    rows = (db.query(ChatOutboxEvent)
            .filter(ChatOutboxEvent.organization_id == organization_id, ChatOutboxEvent.id > max(0, int(after or 0)))
            .order_by(ChatOutboxEvent.id.asc()).limit(limit).all())
    items = [envelope(r) for r in rows]
    return {"items": items, "next": items[-1]["cursor"] if items else max(0, int(after or 0))}
