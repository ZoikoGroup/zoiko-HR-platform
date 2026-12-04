"""D9 handoff: an approved Copilot draft becomes a request in this engine's own workflow (Directive p. 6, IMP-07, D-14).

Registered into `assistant.drafting.service` (the assistant never imports the engine; loaded from `golive`, like `mira`).

The handoff calls `service.generate`, which runs the full preflight (role, subject access, entitlement, jurisdiction pack,
active variant, clauses, approval chain) and stops before issue: RENDERED_DRAFT, or PENDING_APPROVAL with this engine's
own approval steps. Nothing here issues, sends or signs; that stays a separate human action in Generated documents.

The reviewed narrative is offered to the template as `ai_draft.<slot>` fields. A template shows it only if a variant that
Legal released references those fields; until then the engine renders its own approved text and the receipt says so.
"""
from __future__ import annotations

from app.core.privacy.classification import Level as L
from app.modules.assistant.drafting import service as drafting
from app.modules.assistant.drafting.service import DraftError
from app.modules.doc_templates import fields

# Copilot draft type -> the template that is the human workflow for it. Types without one keep handoff disabled.
TYPE_TEMPLATES = {
    "onboarding_checklist": "HR-ONB-004",
    "welcome_letter": "HR-ONB-007",
    "employment_verification": "HR-POST-001",
    "experience_letter": "HR-POST-002",
}

_SLOTS = ("closing_note", "welcome_message", "first_day_notes", "checklist_items")
for _slot in _SLOTS:
    fields.register(f"ai_draft.{_slot}", f"Reviewed AI-assisted text ({_slot.replace('_', ' ')})", "text",
                    L.PERSONAL_BASIC, fields._extra(f"ai_draft.{_slot}"), "Reviewed text")


def check(db, actor, type_id: str, subject_id: int | None) -> str | None:
    """Dry run of the engine's preflight; persists nothing."""
    cid = TYPE_TEMPLATES.get(type_id)
    if cid is None or subject_id is None:
        return "NO_TEMPLATE_FOR_TYPE"
    from app.modules.doc_templates import preflight
    sp = db.begin_nested()
    try:
        r = preflight.run_preflight(db, organization_id=actor.organization_id, actor=actor, canonical_id=cid,
                                    subject_type="employee", subject_id=subject_id, organization=actor.organization)
    finally:
        sp.rollback()
    return None if r.allowed else (r.reasons[0] if r.reasons else "PREFLIGHT_DENIED")


def create(db, actor, *, type_id: str, subject_id: int, manifest: dict, idempotency_key: str, source_ref: str) -> dict:
    from fastapi import HTTPException

    from app.modules.doc_templates import service
    from app.modules.doc_templates.models import TemplateVariant
    cid = TYPE_TEMPLATES[type_id]
    extra = {f"ai_draft.{k}": v for k, v in (manifest.get("slots") or {}).items() if k in _SLOTS}
    try:
        doc = service.generate(db, actor, canonical_id=cid, subject_type="employee", subject_id=subject_id,
                               source_ref=source_ref, extra=extra, idempotency_key=idempotency_key)
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, dict) else {}
        raise DraftError(409, "HANDOFF_REFUSED", detail=str(detail.get("code") or ""))
    v = db.get(TemplateVariant, doc.variant_id)
    contract = (v.field_contract or {}) if v else {}
    used = set(contract.get("required") or []) | set(contract.get("optional") or [])
    return {"workflow": "doc_templates", "document_id": doc.id, "document_number": doc.document_number,
            "canonical_id": cid, "status": doc.status,
            "narrative_included": any(k in used for k in extra)}


drafting.register_handoff(check=check, create=create)
