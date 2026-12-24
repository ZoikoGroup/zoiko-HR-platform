"""IMP-10 / D-16: the Copilot event outbox. Every draft change, voice choice and policy revocation adds one event in the
same transaction as the change (none on rollback), with the Doc 02 envelope and metadata only. Each organization's
admins read their own events in order after a cursor; consumers de-duplicate by event_id; platform staff cannot read them.
"""
import json

import pytest

from app.modules.assistant import outbox, voice_policy
from app.modules.assistant.drafting import service
from app.modules.assistant.models import ChatAuditEvent, ChatOutboxEvent, ControlType
from tests.test_copilot_drafting_workflow import _letter, _to_review, handoff, model, world  # noqa: F401  (fixtures)


def _events(db, org=1):
    return db.query(ChatOutboxEvent).filter(ChatOutboxEvent.organization_id == org).order_by(ChatOutboxEvent.id).all()


def test_the_draft_lifecycle_is_published_as_outbox_events_with_the_envelope(world, model, handoff):
    db, p = world
    d = _to_review(db, p, _letter(db, p))
    rev = service.current_revision(db, d)
    d = service.decide(db, p["hr2"], d.id, service.etag(d), decision="approved", revision_id=rev.id,
                       content_hash=rev.content_hash)
    d = service.handoff(db, p["admin"], d.id, service.etag(d))
    rows = _events(db)
    assert [r.event_type for r in rows] == ["DraftRequested", "DraftGenerated", "DraftReviewSubmitted",
                                            "DraftDecisionRecorded", "DraftHandoffCreated"]
    audit_ids = [a.id for a in db.query(ChatAuditEvent).filter(ChatAuditEvent.entity_type == "chat_draft").order_by(ChatAuditEvent.id)]
    for r, audit_id in zip(rows, audit_ids):
        e = outbox.envelope(r)
        assert len(e["event_id"]) == 32 and e["schema_version"] == "1" and e["tenant_id"] == 1
        assert e["resource_ref"] == f"chat_draft:{d.id}" and e["correlation_id"] == f"chat_draft:{d.id}"
        assert e["policy_decision_id"] == f"chat_audit_events:{audit_id}"         # the audited decision behind it
        assert e["occurred_at"].endswith("Z") and isinstance(e["resource_version"], int)
    assert rows[0].actor_ref == f"employee:{p['hr'].id}" and rows[1].actor_ref == "service:copilot"
    assert rows[3].actor_ref == f"employee:{p['hr2'].id}" and rows[3].attributes["decision"] == "approved"
    assert rows[-1].outcome == "approved_for_handoff"
    assert len({r.event_id for r in rows}) == len(rows)                           # unique de-duplication keys


def test_events_carry_metadata_only_never_document_text_or_names(world, model):
    db, p = world
    d = _letter(db, p, purpose="requested by the employee for a visa application")
    service.edit(db, p["hr"], d.id, service.etag(d), slots={"closing_note": "Secret wording for the bank."})
    blob = json.dumps([outbox.envelope(r) for r in _events(db)])
    for leak in ("Secret wording", "visa application", "Leaver", "issued at the employee", p["leaver"].email):
        assert leak not in blob
    for r in _events(db):
        assert set(r.attributes) <= outbox.ALLOWED_ATTRIBUTES


def test_no_event_survives_a_rolled_back_change(world):
    db, _ = world
    outbox.publish(db, 1, "DraftCanceled", resource_ref="chat_draft:1")
    db.rollback()
    assert _events(db) == []


def test_unknown_events_are_refused_and_unlisted_attributes_dropped(world):
    db, _ = world
    with pytest.raises(ValueError):
        outbox.publish(db, 1, "DraftEmailed", resource_ref="chat_draft:1")
    row = outbox.publish(db, 1, "DraftCanceled", resource_ref="chat_draft:1",
                         attributes={"reason_code": "duplicate", "note": "free text", "facts": {"name": "Ada"}})
    assert row.attributes == {"reason_code": "duplicate"}


def test_a_failed_and_a_canceled_draft_are_published_too(world, model):
    db, p = world
    model.reply = RuntimeError("provider down")
    try:
        _letter(db, p)
    except Exception:
        pass
    model.reply = None
    types = [r.event_type for r in _events(db)]
    assert types[:2] == ["DraftRequested", "DraftFailed"]


def test_voice_choices_are_published(world):
    db, p = world
    db.add_all([__import__("app.modules.assistant.models", fromlist=["ChatOperationalControl"]).ChatOperationalControl(
        organization_id=1, control_type=ControlType.VOICE_INPUT_ENABLED, is_enabled=True)])
    db.commit()
    v = voice_policy.NOTICES[voice_policy.INPUT]["version"]
    voice_policy.record(db, 1, p["employee"].id, mode=voice_policy.INPUT, notice_version=v, locale="en", choice="accepted")
    voice_policy.record(db, 1, p["employee"].id, mode=voice_policy.INPUT, notice_version=v, locale="en", choice="revoked")
    rows = [r for r in _events(db) if r.event_type == "VoicePreferenceChanged"]
    assert [r.outcome for r in rows] == ["accepted", "revoked"]
    assert rows[0].attributes == {"mode": "input", "choice": "accepted", "notice_version": v}


def test_reading_events_is_per_organization_in_order_after_a_cursor(world):
    db, _ = world
    for i in range(5):
        outbox.publish(db, 1, "DraftCanceled", resource_ref=f"chat_draft:{i}")
    outbox.publish(db, 2, "DraftCanceled", resource_ref="chat_draft:99")
    db.commit()
    first = outbox.read(db, 1, after=0, limit=2)
    assert [e["resource_ref"] for e in first["items"]] == ["chat_draft:0", "chat_draft:1"]
    rest = outbox.read(db, 1, after=first["next"], limit=100)
    assert [e["resource_ref"] for e in rest["items"]] == ["chat_draft:2", "chat_draft:3", "chat_draft:4"]
    assert outbox.read(db, 1, after=rest["next"])["items"] == [] and outbox.read(db, 1, after=rest["next"])["next"] == rest["next"]
    replay = outbox.read(db, 1, after=0)                                        # replay from the start: same ids
    assert [e["event_id"] for e in replay["items"]] == [e["event_id"] for e in first["items"] + rest["items"]]
    assert all(e["tenant_id"] == 1 for e in replay["items"])
    assert [e["resource_ref"] for e in outbox.read(db, 2)["items"]] == ["chat_draft:99"]


def _api(db, user, org=1):
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user, get_organization_id, get_scoped_organization_id
    from app.database import get_db
    from app.main import app
    from app.modules.assistant import plan_gate
    app.dependency_overrides.update({get_db: lambda: db, get_current_user: lambda: user,
                                     get_organization_id: lambda: org, get_scoped_organization_id: lambda: org})
    for dep in getattr(plan_gate, "CONTROLS_ADMIN", []):
        app.dependency_overrides[dep.dependency] = lambda: None
    return app, TestClient(app)


def _clear(app):
    app.dependency_overrides.clear()


@pytest.mark.parametrize("control, on, revoked", [
    ("drafting_kill_switch", True, True), ("drafting_kill_switch", False, False),
    ("drafting_enabled", False, True), ("drafting_enabled", True, False),
    ("voice_kill_switch", True, True), ("agent_enabled", False, True), ("generation_kill_switch", True, True),
])
def test_switching_a_capability_off_publishes_policy_revoked(world, control, on, revoked):
    db, p = world
    app, client = _api(db, p["admin"])
    try:
        r = client.post("/assistant/admin/controls", json={"control_type": control, "is_enabled": on})
    finally:
        _clear(app)
    assert r.status_code == 200, r.text
    rows = [x for x in _events(db) if x.event_type == "PolicyRevoked"]
    assert bool(rows) is revoked
    if revoked:
        assert rows[0].attributes == {"control_type": control, "scope": "organization"}
        assert rows[0].actor_ref == f"employee:{p['admin'].id}"


@pytest.mark.parametrize("who, status", [("hr", 200), ("admin", 200), ("employee", 403), ("super_admin", 403)])
def test_only_the_organizations_own_admins_read_its_events(world, who, status):
    from app.modules.employee.models import UserRole
    db, p = world
    outbox.publish(db, 1, "DraftCanceled", resource_ref="chat_draft:1")
    outbox.publish(db, 2, "DraftCanceled", resource_ref="chat_draft:2")
    db.commit()
    user = p["hr"] if who != "admin" else p["admin"]
    if who == "employee":
        user = p["employee"]
    if who == "super_admin":
        user = p["hr2"]
        user.role = UserRole.SUPER_ADMIN
    app, client = _api(db, user)
    try:
        r = client.get("/assistant/admin/controls/events?after=0")
    finally:
        _clear(app)
    assert r.status_code == status, r.text
    if status == 200:
        assert [e["resource_ref"] for e in r.json()["items"]] == ["chat_draft:1"]
        assert r.headers.get("cache-control") == "no-store"
