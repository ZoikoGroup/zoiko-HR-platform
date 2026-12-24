"""D9 draft workflow (IMP-06, IMP-07, IMP-09, IMP-10; Assurance D-09 to D-14).

Every operation: tenant from the signed-in user, policy re-checked, HR role, object in the same organization (otherwise
"not found", never "forbidden", so ids cannot be probed), ETag (If-Match) on every change, state only via states.check().
Audit events carry metadata only (type, state, revision number, hashes, reason codes), never document text.

Generation runs in the request: REQUESTED -> GENERATING is committed before the model call, and the result is only
committed if the draft is still GENERATING and drafting is still allowed afterwards, so a cancel, expiry or switch-off
during generation wins over a late model answer.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Callable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.crypto import fernet_for
from app.modules.assistant import audit_service, guardrails, llm_client
from app.modules.assistant.drafting import content, facts as facts_mod, policy, registry
from app.modules.assistant.drafting.states import TERMINAL, DraftState as S, check
from app.modules.assistant.models import ChatDraft, ChatDraftDecision, ChatDraftRevision

_PURPOSE = b"zoiko-hr-copilot-draft-v1"
_LIVE_GENERATION = (S.REQUESTED.value, S.GENERATING.value)
# a draft of the same type for the same person that is still open: a second one is not made while it is
_OPEN = (S.REQUESTED.value, S.GENERATING.value, S.DRAFT.value, S.IN_REVIEW.value, S.APPROVED_FOR_HANDOFF.value)


def open_draft_for(db: Session, organization_id: int, type_id: str, subject_employee_id: int) -> ChatDraft | None:
    """The open draft of this type about this person (being written, in review, or approved and not yet handed off)."""
    rows = (db.query(ChatDraft).filter(ChatDraft.organization_id == organization_id, ChatDraft.type_id == type_id,
                                       ChatDraft.subject_employee_id == subject_employee_id,
                                       ChatDraft.state.in_(_OPEN))
            .order_by(ChatDraft.id.desc()).all())
    now = _now()
    for d in rows:
        if d.expires_at and d.expires_at < now:
            continue
        if d.state == S.APPROVED_FOR_HANDOFF.value and d.handoff_reference:
            continue
        return d
    return None
REJECT_REASONS = frozenset({"inaccurate", "out_of_scope", "tone", "missing_information", "not_needed", "other"})


class DraftError(Exception):
    """An expected refusal: HTTP status + machine code (RFC 9457 problem details in the router)."""
    def __init__(self, status: int, code: str, detail: str = "", fields: list[str] | None = None, draft=None):
        super().__init__(code)
        self.status, self.code, self.detail, self.fields, self.draft = status, code, detail, fields or [], draft


# ── handoff adapter (registered by the document engine; this package never imports it) ──────────────────────────

_HANDOFF: dict[str, Callable] = {}


def register_handoff(*, check: Callable, create: Callable) -> None:
    """check(db, actor, type_id, subject_id) -> None | reason code;
    create(db, actor, *, type_id, subject_id, manifest, idempotency_key, source_ref) -> receipt dict (never issues)."""
    _HANDOFF.update(check=check, create=create)


def handoff_status(db: Session, actor, d: ChatDraft) -> str | None:
    """None when handoff is possible for this draft's type, else the reason it is disabled."""
    if "check" not in _HANDOFF:
        return "HANDOFF_NOT_INTEGRATED"
    try:
        return _HANDOFF["check"](db, actor, d.type_id, d.subject_employee_id)
    except Exception:                                    # a failing integration disables handoff, never opens a path
        return "HANDOFF_UNAVAILABLE"


# ── helpers ──────────────────────────────────────────────────────────────────

def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _enc(text: str | None) -> str | None:
    return fernet_for(_PURPOSE).encrypt(text.encode("utf-8")).decode("ascii") if text else None


def _dec(token: str | None) -> str | None:
    return fernet_for(_PURPOSE).decrypt(token.encode("ascii")).decode("utf-8") if token else None


def etag(d: ChatDraft) -> str:
    return f'"d{d.id}-v{d.row_version}"'


def _audit(db, d: ChatDraft, event: str, actor_id: int | None, **extra) -> None:
    payload = {"type_id": d.type_id, "category": d.category, "state": d.state, "row_version": d.row_version, **extra}
    row = audit_service.record(db, d.organization_id, event, "chat_draft", d.id, actor_id, payload)
    # IMP-10: the same change as an outbox event, in the same transaction (metadata only; see assistant/outbox.py)
    from app.modules.assistant import outbox
    outbox.publish(db, d.organization_id, outbox.DRAFT_EVENTS[event], resource_ref=f"chat_draft:{d.id}", actor_id=actor_id,
                   resource_version=d.row_version, outcome=d.state, correlation_id=f"chat_draft:{d.id}",
                   policy_decision_id=f"chat_audit_events:{row.id}" if getattr(row, "id", None) else None,
                   attributes={"type_id": d.type_id, "category": d.category, **extra})


def _move(d: ChatDraft, target: S) -> None:
    d.state = check(d.state, target).value
    d.row_version = (d.row_version or 0) + 1


def _load(db: Session, user, draft_id: int, *, lock: bool = False) -> ChatDraft:
    policy_code = policy.denial(db, user.organization_id, user)
    if policy_code:
        raise DraftError(403, "POLICY_DENIED")
    q = db.query(ChatDraft).filter(ChatDraft.id == draft_id, ChatDraft.organization_id == user.organization_id)
    if lock:
        q = q.with_for_update()
    d = q.first()
    if d is None:
        raise DraftError(404, "NOT_FOUND")
    _expire_if_due(db, d)
    return d


def _require_etag(d: ChatDraft, if_match: str | None) -> None:
    if not if_match:
        raise DraftError(428, "PRECONDITION_REQUIRED")
    if if_match.strip() != etag(d):
        raise DraftError(412, "STALE_VERSION", draft=d)


def _expire_if_due(db: Session, d: ChatDraft) -> bool:
    if d.state in {s.value for s in TERMINAL} or not d.expires_at or d.expires_at > _now():
        return False
    _move(d, S.EXPIRED)
    _audit(db, d, "draft_expired", None)
    db.commit()
    return True


def expire_due(db: Session, organization_id: int | None = None) -> int:
    """Scheduler entry: expire every live draft past its expiry (best effort; reads also expire lazily)."""
    q = db.query(ChatDraft).filter(ChatDraft.expires_at.isnot(None), ChatDraft.expires_at <= _now(),
                                   ChatDraft.state.notin_([s.value for s in TERMINAL]))
    if organization_id is not None:
        q = q.filter(ChatDraft.organization_id == organization_id)
    n = 0
    for d in q.all():
        n += _expire_if_due(db, d)
    return n


def current_revision(db: Session, d: ChatDraft) -> ChatDraftRevision | None:
    return db.get(ChatDraftRevision, d.current_revision_id) if d.current_revision_id else None


def revision_manifest(rev: ChatDraftRevision) -> dict:
    """Decrypts and re-verifies the stored revision: tampered content never reaches review or handoff."""
    raw = _dec(rev.content_enc).encode("utf-8")
    if content.sha256(raw) != rev.content_hash:
        raise DraftError(409, "INTEGRITY_FAILED")
    m = json.loads(raw)
    if content.sha256(content.render(m).encode("utf-8")) != rev.artifact_hash:
        raise DraftError(409, "INTEGRITY_FAILED")
    return m


def _add_revision(db: Session, d: ChatDraft, m: dict, *, author_kind: str, author_id: int | None,
                  source_versions: dict, model: str | None = None, validation: dict | None = None) -> ChatDraftRevision:
    raw = content.canonical(m)
    seq = (db.query(func.max(ChatDraftRevision.seq)).filter(ChatDraftRevision.draft_id == d.id).scalar() or 0) + 1
    rev = ChatDraftRevision(
        organization_id=d.organization_id, draft_id=d.id, seq=seq, parent_revision_id=d.current_revision_id,
        author_kind=author_kind, author_id=author_id, content_enc=_enc(raw.decode("utf-8")),
        content_hash=content.sha256(raw), artifact_hash=content.sha256(content.render(m).encode("utf-8")),
        source_versions=source_versions, model=model, prompt_version=content.PROMPT_VERSION if model else None,
        validation=validation or {"passed": True},
    )
    db.add(rev)
    db.flush()
    d.current_revision_id = rev.id
    _supersede_decisions(db, d)
    return rev


def _supersede_decisions(db: Session, d: ChatDraft) -> None:
    for dec in db.query(ChatDraftDecision).filter(ChatDraftDecision.draft_id == d.id,
                                                  ChatDraftDecision.superseded_at.is_(None)).all():
        dec.superseded_at = _now()
        if dec.decision == "approved":
            _audit(db, d, "draft_approval_invalidated", None, decision_id=dec.id)


def _resolve_facts(db: Session, organization_id: int, dt_: registry.DraftType, subject_id: int | None):
    try:
        if dt_.needs_subject:
            if guardrails.is_employee_processing_restricted(db, subject_id):
                raise DraftError(422, "SUBJECT_RESTRICTED")
            return facts_mod.for_subject(db, organization_id, subject_id, dt_.required_facts)
        return facts_mod.for_organization(db, organization_id)
    except facts_mod.FactsBlocked as e:
        if e.code == "SUBJECT_NOT_FOUND":
            raise DraftError(404, "NOT_FOUND") from e
        raise DraftError(422, e.code, fields=e.missing) from e


def _excerpts(db: Session, organization_id: int, dt_: registry.DraftType, query: str, jurisdiction) -> list[dict]:
    if not dt_.needs_policy_sources:
        return []
    from app.modules.assistant import retrieval_service
    hits = retrieval_service.retrieve(db, organization_id, query or dt_.title, audience_role="hr_admin",
                                      jurisdiction=(jurisdiction or {}).get("country"), top_k=6)
    return [{"ref": f"S{i}", "title": h["source_title"], "text": h["text"][:1500],
             "version_id": h["source_version_id"], "fragment_id": h["fragment_id"]} for i, h in enumerate(hits, 1)]


def _source_versions(f, excerpts: list[dict], dt_: registry.DraftType) -> dict:
    return {"type": f"{dt_.type_id}@{dt_.version}", "facts": dict(sorted(f.sources.items())),
            "jurisdiction": f.jurisdiction, "policy_versions": sorted({e["version_id"] for e in excerpts})}


def _limits(db: Session, user) -> None:
    busy = db.query(ChatDraft).filter(ChatDraft.organization_id == user.organization_id,
                                      ChatDraft.state.in_(_LIVE_GENERATION))
    if busy.filter(ChatDraft.requester_id == user.id).count() >= settings.COPILOT_DRAFT_CONCURRENT_PER_USER \
            or busy.count() >= settings.COPILOT_DRAFT_CONCURRENT_PER_ORG:
        raise DraftError(429, "LIMIT_EXCEEDED")


# ── create + generate ────────────────────────────────────────────────────────

def create(db: Session, user, *, type_id: str, subject_employee_id: int | None = None, purpose: str | None = None,
           instructions: str | None = None, locale: str = "en", idempotency_key: str | None = None) -> ChatDraft:
    org = user.organization_id
    if policy.denial(db, org, user):
        raise DraftError(403, "POLICY_DENIED")
    decision = registry.classify(type_id, purpose, instructions)
    if not decision.allowed:                         # before any retrieval or model call; nothing of the request is kept
        audit_service.record(db, org, "draft_denied", "chat_draft", None, user.id,
                             {"type_id": (type_id or "")[:40], "code": decision.code, "category": decision.category})
        db.commit()
        raise DraftError(403, decision.code)
    dt_ = decision.draft_type
    if dt_.needs_subject and not subject_employee_id:
        raise DraftError(422, "VALIDATION_FAILED", fields=["subject_employee_id"])
    if not dt_.needs_subject:
        subject_employee_id = None
    request_hash = content.sha256(content.canonical({"type_id": type_id, "subject": subject_employee_id,
                                                     "purpose": purpose or "", "instructions": instructions or "",
                                                     "locale": locale}))
    if idempotency_key:
        prior = db.query(ChatDraft).filter(ChatDraft.organization_id == org, ChatDraft.requester_id == user.id,
                                           ChatDraft.idempotency_key == idempotency_key).first()
        if prior is not None:
            if prior.request_hash != request_hash:
                raise DraftError(409, "IDEMPOTENCY_CONFLICT")
            return prior
    if subject_employee_id:
        existing = open_draft_for(db, org, dt_.type_id, subject_employee_id)
        if existing is not None:
            raise DraftError(409, "DRAFT_EXISTS", fields=[existing.state], draft=existing)
    f = _resolve_facts(db, org, dt_, subject_employee_id)    # blocks on missing facts / jurisdiction before any model call
    if dt_.for_joiners:                                       # a welcome letter for someone joining, not a long-time employee
        why = facts_mod.not_joining(db, org, subject_employee_id)
        if why:
            raise DraftError(422, "SUBJECT_NOT_JOINING", fields=[why])
    _limits(db, user)

    d = ChatDraft(organization_id=org, type_id=dt_.type_id, type_version=dt_.version, category=dt_.category,
                  state=S.REQUESTED.value, requester_id=user.id, subject_employee_id=subject_employee_id,
                  purpose_enc=_enc(purpose), instructions_enc=_enc(instructions), locale=(locale or "en")[:35],
                  jurisdiction=f.jurisdiction, row_version=1, idempotency_key=idempotency_key,
                  request_hash=request_hash, expires_at=_now() + dt.timedelta(days=settings.COPILOT_DRAFT_EXPIRY_DAYS))
    db.add(d)
    db.flush()
    _audit(db, d, "draft_requested", user.id)
    _move(d, S.GENERATING)
    db.commit()
    return _generate(db, d, user, dt_, f, purpose, instructions)


def _generate(db: Session, d: ChatDraft, user, dt_: registry.DraftType, f, purpose, instructions) -> ChatDraft:
    failure, slots, cites, excerpts, model = None, {}, {}, [], None
    try:
        excerpts = _excerpts(db, d.organization_id, dt_, " ".join(x for x in (purpose, instructions) if x), f.jurisdiction)
        if dt_.needs_policy_sources and not excerpts:
            failure = "NO_APPROVED_SOURCES"
        else:
            out, run = llm_client.generate_json(content.build_messages(dt_, purpose, instructions, excerpts))
            model = getattr(run, "model", None)
            slots, cites = content.validate(dt_, out, excerpts, given=" ".join(x for x in (purpose, instructions) if x))
    except content.OutputRejected as e:
        failure = e.code
    except ValueError:
        failure = "SCHEMA_INVALID"
    except Exception:                                  # provider outage etc.: fail safe, keep text chat untouched
        failure = "DEPENDENCY_UNAVAILABLE"

    # the late-result guard: re-read under lock; a cancel/expiry/switch-off in the meantime wins
    db.rollback()
    d = db.query(ChatDraft).filter(ChatDraft.id == d.id).with_for_update().first()
    if d.state != S.GENERATING.value:
        return d
    if policy.denial(db, d.organization_id, user):
        failure = failure or "POLICY_REVOKED"
    if failure:
        d.failure_code = failure
        _move(d, S.FAILED)
        _audit(db, d, "draft_failed", None, code=failure, model=model)
        db.commit()
        return d
    sources = [{"ref": e["ref"], "title": e["title"], "version_id": e["version_id"]} for e in excerpts
               if any(e["ref"] in c for c in cites.values())]
    m = content.manifest(dt_, facts=f.values, slots=slots, citations=cites, sources=sources, locale=d.locale)
    rev = _add_revision(db, d, m, author_kind="model", author_id=None, model=model,
                        source_versions=_source_versions(f, excerpts, dt_))
    _move(d, S.DRAFT)
    _audit(db, d, "draft_generated", None, revision=rev.seq, content_hash=rev.content_hash,
           artifact_hash=rev.artifact_hash, model=model, prompt_version=content.PROMPT_VERSION)
    db.commit()
    return d


# ── review workflow ──────────────────────────────────────────────────────────

def edit(db: Session, user, draft_id: int, if_match: str | None, *, slots: dict, facts: dict | None = None) -> ChatDraft:
    d = _load(db, user, draft_id, lock=True)
    _require_etag(d, if_match)
    if facts:
        raise DraftError(422, "LOCKED_FIELD", fields=sorted(facts))          # facts come from the record, never typed
    dt_ = registry.TYPES[d.type_id]
    unknown = [k for k in (slots or {}) if k not in dt_.editable_slots]
    if unknown or not slots:
        raise DraftError(422, "LOCKED_FIELD" if unknown else "VALIDATION_FAILED", fields=unknown)
    if d.state not in (S.DRAFT.value, S.IN_REVIEW.value, S.APPROVED_FOR_HANDOFF.value):
        raise DraftError(409, "INVALID_STATE")
    rev = current_revision(db, d)
    m = revision_manifest(rev)
    for sid, text in slots.items():
        if not isinstance(text, str) or not text.strip() or len(text) > content.MAX_SLOT_CHARS:
            raise DraftError(422, "VALIDATION_FAILED", fields=[sid])
        try:
            content.check_text(dt_, sid, text, given=text)
        except content.OutputRejected as e:
            raise DraftError(422, e.code, fields=[sid]) from e
        m["slots"][sid] = text.strip()                 # citations stay: the reviewer sees them and checks the edit
    was = d.state
    new = _add_revision(db, d, m, author_kind="person", author_id=user.id, source_versions=rev.source_versions)
    _move(d, S.DRAFT)
    _audit(db, d, "draft_revision_created", user.id, revision=new.seq, content_hash=new.content_hash, reopened_from=was)
    db.commit()
    return d


def submit(db: Session, user, draft_id: int, if_match: str | None) -> ChatDraft:
    d = _load(db, user, draft_id, lock=True)
    _require_etag(d, if_match)
    if d.state != S.DRAFT.value:
        raise DraftError(409, "INVALID_STATE")
    rev = current_revision(db, d)
    revision_manifest(rev)
    _move(d, S.IN_REVIEW)
    _audit(db, d, "draft_review_submitted", user.id, revision=rev.seq, content_hash=rev.content_hash)
    db.commit()
    return d


def _refresh_if_sources_changed(db: Session, d: ChatDraft, rev: ChatDraftRevision, m: dict) -> bool:
    """Re-reads the verified facts; if any changed, adds a revision with the current facts and reopens the draft."""
    dt_ = registry.TYPES[d.type_id]
    try:
        f = _resolve_facts(db, d.organization_id, dt_, d.subject_employee_id)
    except DraftError:
        raise DraftError(409, "SOURCE_CHANGED")
    if f.values == m["facts"] and f.jurisdiction == d.jurisdiction:
        return False
    m["facts"] = dict(sorted(f.values.items()))
    new = _add_revision(db, d, m, author_kind="system", author_id=None,
                        source_versions={**(rev.source_versions or {}), "facts": dict(sorted(f.sources.items())),
                                         "jurisdiction": f.jurisdiction})
    d.jurisdiction = f.jurisdiction
    _move(d, S.DRAFT)
    _audit(db, d, "draft_revision_created", None, revision=new.seq, content_hash=new.content_hash, reason="SOURCE_CHANGED")
    db.commit()
    return True


def decide(db: Session, user, draft_id: int, if_match: str | None, *, decision: str, revision_id: int,
           content_hash: str, reason_code: str | None = None, note: str | None = None) -> ChatDraft:
    d = _load(db, user, draft_id, lock=True)
    _require_etag(d, if_match)
    if d.state != S.IN_REVIEW.value:
        raise DraftError(409, "INVALID_STATE")
    rev = current_revision(db, d)
    if user.id == d.requester_id or (rev.author_kind == "person" and rev.author_id == user.id):
        raise DraftError(403, "SEPARATION_OF_DUTIES")      # the requester (or the last editor) cannot review their own
    if revision_id != rev.id or content_hash != rev.content_hash:
        raise DraftError(409, "STALE_REVISION")
    m = revision_manifest(rev)
    from app.modules.assistant.drafting import legal_review
    review = legal_review.status(db, d)
    stage = legal_review.STAGE_REVIEW
    if decision == "approved":
        refusal = legal_review.may_approve(db, d, user, review)
        if refusal:
            raise DraftError(403 if refusal == "LEGAL_REVIEW_REQUIRED" else 409, refusal)
        if _refresh_if_sources_changed(db, d, rev, m):
            raise DraftError(409, "SOURCE_CHANGED", draft=d)
        stage = legal_review.stage_for(db, d, user, review)
    elif decision == "rejected":
        if reason_code not in REJECT_REASONS:
            raise DraftError(422, "VALIDATION_FAILED", fields=["reason_code"])
    else:
        raise DraftError(422, "VALIDATION_FAILED", fields=["decision"])
    db.add(ChatDraftDecision(organization_id=d.organization_id, draft_id=d.id, revision_id=rev.id, decision=decision,
                             reviewer_id=user.id, reviewer_role=policy.role_of(user), review_stage=stage,
                             content_hash=rev.content_hash, artifact_hash=rev.artifact_hash, reason_code=reason_code,
                             note_enc=_enc(note)))
    db.flush()
    if decision == "rejected":
        _move(d, S.REJECTED)
    elif legal_review.status(db, d)["complete"]:
        _move(d, S.APPROVED_FOR_HANDOFF)
    else:
        d.row_version = (d.row_version or 0) + 1           # stays in review, waiting for the next approval (new ETag)
    _audit(db, d, "draft_decision_recorded", user.id, decision=decision, revision=rev.seq,
           content_hash=rev.content_hash, artifact_hash=rev.artifact_hash, reason_code=reason_code, review_stage=stage)
    db.commit()
    return d


def cancel(db: Session, user, draft_id: int, if_match: str | None, reason: str | None = None) -> ChatDraft:
    d = _load(db, user, draft_id, lock=True)
    if d.state == S.CANCELED.value:
        return d                                        # idempotent
    _require_etag(d, if_match)
    if d.state in {s.value for s in TERMINAL}:
        raise DraftError(409, "INVALID_STATE")
    _move(d, S.CANCELED)
    _audit(db, d, "draft_canceled", user.id, reason_code=(reason or "")[:40] or None)
    db.commit()
    return d


def current_approval(db: Session, d: ChatDraft) -> ChatDraftDecision | None:
    return (db.query(ChatDraftDecision)
            .filter(ChatDraftDecision.draft_id == d.id, ChatDraftDecision.decision == "approved",
                    ChatDraftDecision.superseded_at.is_(None), ChatDraftDecision.revision_id == d.current_revision_id)
            .order_by(ChatDraftDecision.id.desc()).first())


def handoff(db: Session, user, draft_id: int, if_match: str | None) -> ChatDraft:
    d = _load(db, user, draft_id, lock=True)
    if d.handoff_reference:
        return d                                        # idempotent: one receipt per draft
    _require_etag(d, if_match)
    if d.state != S.APPROVED_FOR_HANDOFF.value:
        raise DraftError(409, "INVALID_STATE")
    from app.modules.assistant.drafting import legal_review
    if not legal_review.status(db, d)["complete"]:        # re-checked at handoff: Legal review added since approval
        raise DraftError(409, "LEGAL_REVIEW_REQUIRED")
    reason = handoff_status(db, user, d)
    if reason:
        raise DraftError(409, reason)
    rev = current_revision(db, d)
    approval = current_approval(db, d)
    if approval is None or approval.content_hash != rev.content_hash or approval.artifact_hash != rev.artifact_hash:
        raise DraftError(409, "APPROVAL_INVALID")
    m = revision_manifest(rev)
    if _refresh_if_sources_changed(db, d, rev, m):     # facts changed since approval: approval invalidated, review again
        raise DraftError(409, "SOURCE_CHANGED", draft=d)
    try:
        receipt = _HANDOFF["create"](db, user, type_id=d.type_id, subject_id=d.subject_employee_id, manifest=m,
                                     idempotency_key=f"d9:{d.id}:{rev.content_hash[:16]}",
                                     source_ref=f"assistant_draft:{d.id}")
    except DraftError:
        raise
    except Exception as e:
        db.rollback()
        raise DraftError(503, "DEPENDENCY_UNAVAILABLE") from e
    d = db.query(ChatDraft).filter(ChatDraft.id == draft_id).first()     # the engine may have committed
    d.handoff_reference = {**receipt, "revision": rev.seq, "content_hash": rev.content_hash}
    d.handoff_at, d.handoff_by = _now(), user.id
    d.row_version += 1
    _audit(db, d, "draft_handoff_created", user.id, revision=rev.seq, content_hash=rev.content_hash,
           workflow=receipt.get("workflow"), reference=receipt.get("document_id"))
    db.commit()
    return d


# ── reading ──────────────────────────────────────────────────────────────────

def get(db: Session, user, draft_id: int) -> ChatDraft:
    return _load(db, user, draft_id)


def list_for(db: Session, user, state: str | None = None, limit: int = 50) -> list[ChatDraft]:
    if policy.denial(db, user.organization_id, user):
        raise DraftError(403, "POLICY_DENIED")
    q = db.query(ChatDraft).filter(ChatDraft.organization_id == user.organization_id)
    if state:
        q = q.filter(ChatDraft.state == state)
    return q.order_by(ChatDraft.id.desc()).limit(min(max(limit, 1), 200)).all()


def _person_name(db: Session, organization_id: int, employee_id: int | None) -> str | None:
    if not employee_id:
        return None
    from app.modules.employee.models import Employee
    e = db.query(Employee.first_name, Employee.last_name).filter(Employee.id == employee_id,
                                                                 Employee.organization_id == organization_id).first()
    if e is None:
        return None
    return " ".join(x for x in (e.first_name, e.last_name) if x).strip() or None


def _legal_may_approve(db: Session, d: ChatDraft, user, review: dict) -> bool:
    from app.modules.assistant.drafting import legal_review
    return d.state != S.IN_REVIEW.value or legal_review.may_approve(db, d, user, review) is None


def serialize(db: Session, user, d: ChatDraft, *, with_content: bool = False) -> dict:
    from app.modules.assistant.drafting import legal_review
    rev = current_revision(db, d)
    review = legal_review.status(db, d)
    out = {
        "id": d.id, "type_id": d.type_id, "title": registry.TYPES[d.type_id].title, "category": d.category,
        "state": d.state, "etag": etag(d), "label": policy.LABEL, "label_detail": policy.LABEL_DETAIL,
        "requester_id": d.requester_id, "subject_employee_id": d.subject_employee_id, "locale": d.locale,
        "failure_code": d.failure_code, "expires_at": d.expires_at.isoformat() if d.expires_at else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "revision": {"id": rev.id, "seq": rev.seq, "author_kind": rev.author_kind, "content_hash": rev.content_hash,
                     "artifact_hash": rev.artifact_hash} if rev else None,
        "can_review": user.id != d.requester_id and d.state == S.IN_REVIEW.value
                      and not (rev and rev.author_kind == "person" and rev.author_id == user.id)
                      and _legal_may_approve(db, d, user, review),
        # the optional Legal review step: required?, approvals so far, and what is still needed ("legal" / "second")
        "review": review,
        "handoff": d.handoff_reference,
        # only asked once it matters (it runs the document engine's dry-run preflight)
        "handoff_disabled_reason": handoff_status(db, user, d)
        if d.state == S.APPROVED_FOR_HANDOFF.value and not d.handoff_reference else None,
        "editable_slots": list(registry.TYPES[d.type_id].editable_slots),
        "country": (d.jurisdiction or {}).get("country") if isinstance(d.jurisdiction, dict) else None,
        # who it is about and who asked, for the list on the AI Drafts page (HR of the same organization only)
        "subject_name": _person_name(db, d.organization_id, d.subject_employee_id),
        "requester_name": _person_name(db, d.organization_id, d.requester_id),
    }
    if with_content and rev:
        m = revision_manifest(rev)
        out["content"] = {"facts": m["facts"], "slots": m["slots"], "citations": m["citations"], "sources": m["sources"]}
        out["preview_html"] = content.render(m)
    return out


def revisions(db: Session, user, draft_id: int) -> list[dict]:
    """Every revision's manifest, oldest first: the reviewer compares the AI original with later edits (D-08/D-11)."""
    d = _load(db, user, draft_id)
    revs = db.query(ChatDraftRevision).filter(ChatDraftRevision.draft_id == d.id).order_by(ChatDraftRevision.seq).all()
    return [{"id": r.id, "seq": r.seq, "author_kind": r.author_kind, "author_id": r.author_id,
             "content_hash": r.content_hash, "created_at": r.created_at.isoformat() if r.created_at else None,
             "slots": revision_manifest(r)["slots"]} for r in revs]
