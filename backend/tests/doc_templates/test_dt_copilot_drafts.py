"""D9 handoff into the real document engine (Assurance D-14): an approved Copilot draft becomes a request in the engine's
own workflow through its full preflight, stops before issue (never ISSUED, never sent or signed), is linked back to the
draft, happens once, and stays disabled for a type with no implemented template."""
from app.config import settings
from app.modules.assistant import llm_client
from app.modules.assistant.drafting import service
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.doc_templates.models import GeneratedDocument
from tests.doc_templates.p2_support import activate


class _Run:
    model = "stub"


def _setup(world, monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", True)
    monkeypatch.setattr(llm_client, "generate_json", lambda messages, temperature=0.2: ({
        "narrative_slots": [{"slot_id": "welcome_message", "text": "We are glad to have you with us.", "source_refs": []},
                            {"slot_id": "first_day_notes", "text": "Please come to reception.", "source_refs": []}],
        "missing_fact_ids": [], "refusal_code": None}, _Run()))
    world.db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.DRAFTING_ENABLED, is_enabled=True))
    world.db.commit()


def _approved(world, type_id="welcome_letter"):
    db, u = world.db, world.u
    import datetime as _dt
    u["a_emp2"].date_of_joining = _dt.date.today() + _dt.timedelta(days=7)      # a welcome letter is for someone joining
    db.commit()
    d = service.create(db, u["a_hr"], type_id=type_id, subject_employee_id=u["a_emp2"].id, purpose="new joiner")
    assert d.state == "draft", d.failure_code
    d = service.submit(db, u["a_hr"], d.id, service.etag(d))
    rev = service.current_revision(db, d)
    return service.decide(db, u["a_hr2"], d.id, service.etag(d), decision="approved", revision_id=rev.id,
                          content_hash=rev.content_hash)


def test_handoff_creates_an_unissued_engine_document_once(world, monkeypatch):
    _setup(world, monkeypatch)
    activate(world.db, "HR-ONB-007")
    d = _approved(world)
    assert service.serialize(world.db, world.u["a_hr"], d)["handoff_disabled_reason"] is None
    d = service.handoff(world.db, world.u["a_admin"], d.id, service.etag(d))
    ref = d.handoff_reference
    doc = world.db.get(GeneratedDocument, ref["document_id"])
    assert ref["workflow"] == "doc_templates" and ref["canonical_id"] == "HR-ONB-007"
    assert doc.source_ref == f"assistant_draft:{d.id}" and doc.subject_id == world.u["a_emp2"].id
    assert doc.status in ("RENDERED_DRAFT", "PENDING_APPROVAL", "HUMAN_APPROVED") and doc.status != "ISSUED"
    assert doc.issued_at is None if hasattr(doc, "issued_at") else True
    assert ref["narrative_included"] is False             # no released variant uses the ai_draft fields yet
    again = service.handoff(world.db, world.u["a_admin"], d.id, None)
    assert again.handoff_reference == ref
    assert world.db.query(GeneratedDocument).filter_by(source_ref=f"assistant_draft:{d.id}").count() == 1


def test_handoff_stays_disabled_without_an_implemented_template(world, monkeypatch):
    _setup(world, monkeypatch)
    d = _approved(world)                                   # HR-ONB-007 not activated in this organization
    reason = service.serialize(world.db, world.u["a_hr"], d)["handoff_disabled_reason"]
    assert reason
    before = world.db.query(GeneratedDocument).count()
    try:
        service.handoff(world.db, world.u["a_admin"], d.id, service.etag(d))
        raise AssertionError("handoff should be refused")
    except service.DraftError as e:
        assert e.status == 409
    assert world.db.query(GeneratedDocument).count() == before
