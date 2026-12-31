"""Generated documents: generate → (approve) → issue → acknowledge / sign → retain, plus cancel, correct and legal hold.

Rules that hold everywhere in this file:
* Generating, approving or issuing a document never changes HR state (status, pay, access, role). Nothing here writes to
  employees, compensation, leave or access tables. tests/doc_templates/test_no_hr_side_effects.py proves it.
* An issued document is never re-rendered. A correction is a new document (`correct`), the old one becomes CORRECTED.
* Status only changes through state.transition().
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import HTTPException

logger = logging.getLogger("zoiko.doc_templates")

from app.modules.doc_templates import access, approvals, fields, hooks, notify, preflight, registry, renderer, resolver, state, storage
from app.modules.doc_templates.models import (DocumentNumberSequence, DocumentSignature, GeneratedDocument, JurisdictionPack,
                                              TemplateDefinition, TemplateVariant)

logger = logging.getLogger("zoiko.doc_templates")

DEFAULT_RESPONSE_DAYS = 14
DEFAULT_REMINDER_DAYS = [3, 1]


class PreflightDenied(HTTPException):
    def __init__(self, result: preflight.PreflightResult, receipt_id: Optional[int] = None):
        super().__init__(422, {"code": "PREFLIGHT_" + result.outcome, "message": "The document cannot be generated.",
                               "receipt_id": receipt_id, **result.as_dict()})
        self.result = result


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── numbering ────────────────────────────────────────────────────────────────────────────────────────────────────────

def next_document_number(db, organization) -> str:
    """{ORGCODE}-{YYYY}-{000001}. The counter row is locked and incremented in the caller's transaction, so a rolled-back
    generation gives the number back: the sequence has no gaps."""
    from sqlalchemy.exc import IntegrityError
    year = datetime.utcnow().year
    q = db.query(DocumentNumberSequence).filter(DocumentNumberSequence.organization_id == organization.id,
                                                DocumentNumberSequence.year == year)
    row = q.with_for_update().first()
    if row is None:
        try:
            with db.begin_nested():
                row = DocumentNumberSequence(organization_id=organization.id, year=year, last_value=0)
                db.add(row)
        except IntegrityError:
            row = q.with_for_update().first()
    code = (organization.organization_code or f"ORG{organization.id}").upper()
    # document numbers are unique across the platform: if the counter is behind a number already used (a restored or
    # imported document, a counter reset by hand, two organizations sharing a code), skip ahead rather than fail the
    # whole generation on the unique constraint
    while True:
        row.last_value += 1
        number = f"{code}-{year}-{row.last_value:06d}"
        if not db.query(GeneratedDocument.id).filter(GeneratedDocument.document_number == number).first():
            return number


# ── rendering ────────────────────────────────────────────────────────────────────────────────────────────────────────

def verify_url(number: str) -> str:
    return notify.app_url(f"/verify/{number}")


def _settings_logo(organization) -> Optional[bytes]:
    """The company logo uploaded in Onboarding settings (the same one the onboarding package prints), or None."""
    from sqlalchemy.orm import object_session
    db = object_session(organization) if organization is not None else None
    if db is None or getattr(organization, "id", None) is None:
        return None
    try:
        from app.modules.hr import onboarding_package
        return onboarding_package.logo_bytes(db, organization.id)
    except Exception:
        logger.warning("onboarding settings logo could not be read for org %s", getattr(organization, "id", None))
        return None


def _profile_legal_name(organization) -> str:
    from sqlalchemy.orm import object_session
    db = object_session(organization) if organization is not None else None
    if db is None or getattr(organization, "id", None) is None:
        return ""
    try:
        from app.modules.hr import company_profile
        return (company_profile.get_profile(db, organization.id).get("legal_name") or "").strip()
    except Exception:
        logger.warning("company profile legal name could not be read for org %s", getattr(organization, "id", None))
        return ""


def _profile_signatory(organization) -> dict:
    """The authorised signatory named in the Company Profile (printed on the employer's side of a signature block)."""
    from sqlalchemy.orm import object_session
    db = object_session(organization) if organization is not None else None
    if db is None or getattr(organization, "id", None) is None:
        return {}
    try:
        from app.modules.hr import company_profile
        p = company_profile.get_profile(db, organization.id)
        out = {"signatory_name": (p.get("signatory_name") or "").strip(), "signatory_title": (p.get("signatory_title") or "").strip()}
    except Exception:
        logger.warning("company profile signatory could not be read for org %s", getattr(organization, "id", None))
        return {}
    try:                     # E2E: the signature uploaded in Onboarding Settings, printed where the employer has already signed
        from app.modules.hr import onboarding_package
        out["signature_bytes"] = onboarding_package.signature_bytes(db, organization.id)
    except Exception:
        out["signature_bytes"] = None
    return out


def letterhead(entity, organization) -> dict:
    """Letterhead of a generated document. Logo: the one uploaded in Onboarding settings, else the employer entity's own."""
    logo_bytes = _settings_logo(organization)
    org_legal = _profile_legal_name(organization) or getattr(organization, "organization_name", "") or getattr(organization, "display_name", "") or "Company Name"
    if entity is None:          # no employer entity: the Company Profile's full legal name, as the onboarding documents print it
        return {"legal_name": org_legal,
                "logo_bytes": logo_bytes, **_profile_signatory(organization)}
    from app.core import business_ids
    reg = None
    if entity.registration_number:
        lbl = business_ids.id_type(entity.country, entity.registration_type).get("label") or entity.registration_type or "Registration"
        reg = f"{lbl}: {entity.registration_number}"
    logo = None
    if entity.logo_file and not logo_bytes:
        from app.modules.hr.file_storage import resolve_stored_file
        logo = resolve_stored_file(entity.logo_file)
    legal = entity.legal_name or org_legal
    if _profile_legal_name(organization) and legal.strip().casefold() in {
            str(getattr(organization, k, None) or "").strip().casefold() for k in ("organization_name", "display_name")}:
        legal = org_legal                                # a stand-in named after the account (fields._own_entity)
    return {**_profile_signatory(organization), "legal_name": legal, "trading_name": entity.trading_name,
            "address": fields.REGISTRY["employer.registered_address"].source(fields.FieldContext(db=None, organization=organization,
                                                                                                 entity=entity)),
            "registration": reg, "logo_path": logo, "logo_bytes": logo_bytes}


def _signer_names(ctx: fields.FieldContext) -> dict:
    """The name printed under each person's signature line. The executed copy keeps the issued pages unchanged, so the
    candidate's (or employee's) name has to be on them from the start or that block stays empty after signing."""
    names = {}
    for party, key in (("candidate", "candidate.full_name"), ("employee", "worker.full_name")):
        try:
            name = (ctx.formatted(key) or "").strip()
        except Exception:
            name = ""
        if name:
            names[party] = name
    return names


def build_input(ctx: fields.FieldContext, *, blocks: list, clauses: dict, required_clause_keys: list, number: str, title: str,
                sensitivity: str, letterhead_info: dict, author: str, signatures: Optional[dict] = None) -> renderer.RenderInput:
    refs = set(fields.REGISTRY)

    def value_of(key):
        return ctx.formatted(key) if key in refs else ""

    raw = {}
    from app.modules.doc_templates.blocks import references
    for key in references(blocks)["fields"]:
        if key in refs:
            raw[key] = ctx.raw(key)

    def clause_text(key):
        c = clauses.get(key)
        return c.text if c is not None else ("" if key not in required_clause_keys else None)

    def rows_of(key):
        v = ctx.raw(key)
        return v if isinstance(v, list) else []

    def items_of(key):
        v = ctx.raw(key)
        return [x for x in v if x not in (None, "")] if isinstance(v, list) else []

    return renderer.RenderInput(
        blocks=blocks, value_of=value_of, raw_values=raw, clause_text=clause_text, required_clause_keys=required_clause_keys,
        rows_of=rows_of, items_of=items_of, form_values=dict(ctx.form_values or {}), checklist_state=dict(ctx.checklist_state or {}),
        signatures=signatures or {}, signer_names=_signer_names(ctx), document_number=number, title=title,
        verify_url=verify_url(number) if number else "", confidential=sensitivity in ("C3", "C4"), language=ctx.language,
        letterhead=letterhead_info, author=author,
        visual_profile="offer_letter" if ctx.canonical_id in renderer.OFFER_LETTER_IDS else "standard",
        brand=offer_brand(ctx, letterhead_info) if ctx.canonical_id in renderer.OFFER_LETTER_IDS else None)


def _organisation_offer_letter(db, organization_id, canonical_id, source_ref=None) -> Optional[dict]:
    """The organisation's own offer letter for this letter type ({name, checksum, blocks}), or None."""
    if canonical_id not in renderer.OFFER_LETTER_IDS:
        return None
    try:
        from app.modules.hr import offer_letter_template as T
        offer = T.offer_of(db, organization_id, source_ref)
        blocks = T.blocks_for(db, organization_id, canonical_id, offer)
        if blocks is None:
            return None
        active = T.template_for(db, organization_id, offer) or {}
        return {"blocks": blocks, "name": active.get("name"), "checksum": active.get("checksum"), "render": T.RENDER_VERSION,
                "signature": T.signature_mark(db, organization_id, offer)}
    except Exception:
        logger.warning("organisation offer letter of org %s could not be used", organization_id, exc_info=True)
        return None


def offer_brand(ctx: fields.FieldContext, letterhead_info: dict):
    """The branded letterhead an offer letter is printed on: the employer's name, registration and logo from the letterhead,
    the colours and contact details from the organisation's Company Profile."""
    from pathlib import Path

    from sqlalchemy.orm import object_session

    from app.modules.doc_templates import letterhead_design
    info = letterhead_info or {}
    logo = info.get("logo_bytes")
    if not logo and info.get("logo_path"):
        try:
            logo = Path(info["logo_path"]).read_bytes()
        except Exception:
            logo = None
    org = getattr(ctx, "organization", None)
    db = getattr(ctx, "db", None) or (object_session(org) if org is not None else None)
    try:
        return letterhead_design.brand_for_organization(
            db, getattr(org, "id", None), name=info.get("legal_name") or "", logo=logo,
            registration=info.get("registration") or "", address=info.get("address") or "")
    except Exception:
        logger.warning("offer letter: letterhead of org %s could not be built", getattr(org, "id", None), exc_info=True)
        return letterhead_design.Brand(name=info.get("legal_name") or "", logo=logo)


def _store_render(db, doc: GeneratedDocument, inp: renderer.RenderInput) -> None:
    own = None
    if doc.canonical_id in renderer.OFFER_LETTER_IDS:
        # the organisation's own letter kept as designed (picture, PDF or Word): its page is kept, only the details change
        from app.modules.hr import offer_letter_template as own_letter
        try:
            own = own_letter.render_active(db, doc.organization_id, doc.canonical_id, inp.value_of, title=doc.title,
                                           offer=own_letter.offer_of(db, doc.organization_id, doc.source_ref))
        except Exception:
            logger.error("document %s: the organisation's letter design could not be used", doc.document_number, exc_info=True)
            own = None
        if own is None and doc.canonical_id in own_letter.LETTER_IDS \
                and own_letter.keeps_design(own_letter.active_template(db, doc.organization_id)):
            # never a letter on another background: a design-keeping template that cannot be drawn stops the letter
            raise HTTPException(409, {"code": "OFFER_LETTER_DESIGN_UNAVAILABLE", "message": "Your own offer letter design (Recruitment › Settings) could not be applied to this letter, so it was not made on a different design. Upload the sample again (a PDF keeps the design best) and try again."})
    if own is not None:
        pdf, html_text = own
        html_bytes = html_text.encode("utf-8")
    else:
        elements = renderer.layout(inp)
        html_bytes = renderer.render_html(inp, elements).encode("utf-8")
        pdf = renderer.render_pdf(inp, elements)
    encrypt = doc.sensitivity in ("C3", "C4")
    store = storage.get_store()
    digest = sha256(pdf)
    doc.pdf_sha256 = digest
    doc.pdf_path = store.put(doc.organization_id, f"{doc.document_number}-{digest[:12]}.pdf", pdf, encrypt=encrypt)
    doc.rendered_html_path = store.put(doc.organization_id, f"{doc.document_number}-{digest[:12]}.html", html_bytes, encrypt=encrypt)
    doc.files_encrypted = encrypt


# ── generate ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def generate(db, actor, *, canonical_id: str, subject_type: str, subject_id: Optional[int], source_ref: Optional[str] = None,
             language: str = "en", effective_date: Optional[date] = None, entity_id: Optional[int] = None,
             signatory_id: Optional[int] = None, extra: Optional[dict] = None, distribution_id: Optional[int] = None,
             corrects: Optional[GeneratedDocument] = None, system_trigger: Optional[str] = None,
             prior_approvals: Optional[list] = None, approver_roles: Optional[list] = None,
             min_policy: Optional[str] = None, min_sensitivity: Optional[str] = None,
             idempotency_key: Optional[str] = None, waive_approval: Optional[str] = None) -> GeneratedDocument:
    """prior_approvals: approvals already given in the source module for the same decision (e.g. the recruitment offer
    approval chain), as [{"approver_id", "decided_at", "comment", "source"}]. Each is applied to the next pending step only if
    it passes the same separation-of-duties checks as a decision made here; otherwise the step stays pending."""
    org = actor.organization
    if canonical_id in renderer.OFFER_LETTER_IDS:      # offer letters come only from the organisation's uploaded letter
        from app.modules.hr import offer_letter_template as own_letter
        own_letter.require_own(db, actor.organization_id, canonical_id)
    if idempotency_key:
        # a retried request (same key) gets the document the first request created, never a second one
        same = (db.query(GeneratedDocument).filter(GeneratedDocument.organization_id == actor.organization_id,
                                                   GeneratedDocument.idempotency_key == idempotency_key[:80]).first())
        if same is not None:
            if same.canonical_id != canonical_id or same.subject_id != subject_id:
                raise HTTPException(409, {"code": "IDEMPOTENCY_KEY_REUSED", "message": "This idempotency key was used for a different document."})
            return same
    result = preflight.run_preflight(db, organization_id=actor.organization_id, actor=actor, canonical_id=canonical_id,
                                     subject_type=subject_type, subject_id=subject_id, source_ref=source_ref, language=language,
                                     effective_date=effective_date, entity_id=entity_id, signatory_id=signatory_id, extra=extra,
                                     organization=org, system_trigger=system_trigger, min_policy=min_policy,
                                     waive_approval=waive_approval)
    if not result.allowed:
        receipt = preflight.persist_receipt(db, result, organization_id=actor.organization_id, requested_by=actor.id)
        db.commit()
        raise PreflightDenied(result, receipt.id)

    d: TemplateDefinition = result.definition
    v: TemplateVariant = result.variant
    number = next_document_number(db, org)
    # a module may make one document more sensitive than its template (a promotion letter with a pay section is C3)
    sensitivity = max(d.sensitivity, min_sensitivity or d.sensitivity, key=lambda x: registry.SENSITIVITIES.index(x)
                      if x in registry.SENSITIVITIES else 0)
    doc = GeneratedDocument(
        document_number=number, organization_id=actor.organization_id, canonical_id=d.canonical_id, family_id=d.family_id,
        title=d.title, kind=d.kind, legal_risk=d.legal_risk, sensitivity=sensitivity, output_mode=d.output_mode,
        execution_mode=d.execution_mode, audience=d.audience, approval_policy=result.policy, variant_id=v.id,
        variant_version=v.version, variant_checksum=v.checksum, pack_id=result.pack.id, release_mode=v.release_mode,
        subject_type=subject_type, subject_id=subject_id, source_ref=source_ref, language=v.language,
        recipient_name=result.recipient.get("name"), recipient_email=result.recipient.get("email"),
        recipient_employee_id=result.recipient.get("employee_id"), entity_id=result.entity.id, requested_by=actor.id,
        distribution_id=distribution_id, corrects_document_id=corrects.id if corrects else None,
        idempotency_key=idempotency_key[:80] if idempotency_key else None,
    )
    state.initial(doc)
    db.add(doc)
    db.flush()
    state.add_event(db, doc, "requested", actor_id=actor.id, detail={"canonical_id": d.canonical_id})

    receipt = preflight.persist_receipt(db, result, organization_id=actor.organization_id, requested_by=actor.id,
                                        document_id=doc.id)
    doc.decision_receipt_id = receipt.id
    state.transition(db, doc, "CONTEXT_VALIDATED", actor_id=actor.id, detail={"receipt_id": receipt.id})

    ctx = result.ctx
    opts = v.options or {}
    today = (effective_date or date.today())
    response_days = int(opts.get("response_days") or DEFAULT_RESPONSE_DAYS)
    ctx.document = {"number": number, "date": today, "title": d.title, "verify_url": verify_url(number),
                    "response_deadline": _answer_by(result.ctx.source, today + timedelta(days=response_days))}
    keys = set((v.field_contract or {}).get("required") or []) | set((v.field_contract or {}).get("optional") or [])
    for c in result.clauses.values():
        keys |= resolver.field_keys(c.text)
    snap = json.dumps(fields.snapshot(ctx, [k for k in keys if fields.is_known(k)]), sort_keys=True, default=str)
    if sensitivity in ("C3", "C4"):
        doc.field_snapshot, doc.snapshot_encrypted = storage.encrypt_text(snap), True
    else:
        doc.field_snapshot = snap

    blocks, required_clauses = v.content, list((v.clause_rules or {}).get("mandatory") or [])
    own = _organisation_offer_letter(db, actor.organization_id, d.canonical_id, source_ref)
    if own is not None:              # the organisation's own offer letter (Recruitment › Settings) replaces the wording
        blocks, required_clauses = own["blocks"], []
    inp = build_input(ctx, blocks=blocks, clauses=result.clauses,
                      required_clause_keys=required_clauses, number=number, title=d.title,
                      sensitivity=sensitivity, letterhead_info=letterhead(result.entity, org),
                      author=result.entity.legal_name or "", signatures=_presigned(d, result))
    _store_render(db, doc, inp)
    state.transition(db, doc, "RENDERED_DRAFT", actor_id=actor.id, event_type="rendered", detail={"sha256": doc.pdf_sha256})
    if own is not None:
        state.add_event(db, doc, "organisation_template", actor_id=actor.id,
                        detail={"name": own.get("name"), "checksum": own.get("checksum"), "render": own.get("render"),
                                "signature": own.get("signature")})
    if result.inputs.get("approval_waived"):
        state.add_event(db, doc, "approval_waived", actor_id=actor.id, detail=result.inputs["approval_waived"])

    if doc.execution_mode != "NONE":
        doc.due_by = datetime.combine(today + timedelta(days=response_days), datetime.min.time())
        expires_days = opts.get("expires_days")
        doc.expires_at = (datetime.combine(today + timedelta(days=int(expires_days)), datetime.min.time())
                          if expires_days else doc.due_by + timedelta(days=7))
        doc.reminder_days = opts.get("reminder_days") or DEFAULT_REMINDER_DAYS
    doc.retention_until = _retention_until(result.pack, d, today, organization_id=actor.organization_id, db=db)

    if result.chain and approver_roles:
        # a module may make the approver stricter for this one document (e.g. only an admin may approve withdrawing an
        # accepted offer); it can never make it looser
        result.chain = [{**s, "required_roles": [r for r in s["required_roles"] if r in approver_roles] or list(approver_roles)}
                        if s["step_kind"] == "APPROVER" else s for s in result.chain]
    if result.chain:
        approvals.create_steps(db, doc, result.chain)
        state.transition(db, doc, "PENDING_APPROVAL", actor_id=actor.id, detail={"policy": result.policy})
        db.flush()
        for prior in prior_approvals or []:
            if not approvals.apply_prior(db, doc, prior):
                break
        if approvals.current_step(db, doc) is None:
            state.transition(db, doc, "HUMAN_APPROVED", actor_id=actor.id, detail={"approved_in": "source module"})
    if corrects is not None:
        corrects.corrected_by_document_id = doc.id
    db.commit()
    db.refresh(doc)
    notify.event(db, "document.generated", doc)
    hooks.dispatch(db, "generated", doc)
    return doc


def _presigned(definition, result) -> dict:
    """Where the employer does not counter-sign (the candidate or employee is the only signer), the employer block names the
    authorised signatory issuing the document. A SIGN_BOTH document keeps a blank line until the employer really signs."""
    if result.signatory is None or definition.execution_mode == "SIGN_BOTH":
        return {}
    name = fields._full_name(fields._signatory_employee(result.ctx)) or ""
    return {"employer": f"{name}, {result.signatory.signatory_title} - authorised signatory for {result.entity.legal_name}"}


def retention_years(db, organization_id: Optional[int], pack: Optional[JurisdictionPack], rule_key: str):
    """The organization's own duration for this rule first, then the pack's counsel-approved rule. None: not configured."""
    from app.modules.doc_templates.models import DocTemplateSettings
    if db is not None and organization_id is not None:
        row = db.query(DocTemplateSettings).filter(DocTemplateSettings.organization_id == organization_id).first()
        years = ((row.retention_durations or {}) if row else {}).get(rule_key)
        if isinstance(years, (int, float)) and years > 0:
            return years
    years = (pack.retention_rules or {}).get(rule_key) if pack else None
    return years if isinstance(years, (int, float)) and years > 0 else None


def _retention_until(pack: JurisdictionPack, d: TemplateDefinition, on: date, *, organization_id=None, db=None) -> Optional[date]:
    years = retention_years(db, organization_id, pack, d.retention_rule_key)
    if not isinstance(years, (int, float)) or years <= 0:
        return None                                          # no approved rule: keep, never flag automatically
    return date(on.year + int(years), on.month, min(on.day, 28))


# ── approve / reject ─────────────────────────────────────────────────────────────────────────────────────────────────

def approve(db, doc: GeneratedDocument, actor, comment: Optional[str]) -> GeneratedDocument:
    if doc.release_mode == "STARTER_PREVIEW":
        raise HTTPException(409, "An unreviewed starter preview cannot be approved. Release a jurisdiction-specific template first.")
    step, complete = approvals.decide(db, doc, actor, approve=True, comment=comment)
    state.add_event(db, doc, "approved", actor_id=actor.id, detail={"step": step.step_order, "kind": step.step_kind})
    if complete:
        state.transition(db, doc, "HUMAN_APPROVED", actor_id=actor.id)
    db.commit()
    return doc


def reject(db, doc: GeneratedDocument, actor, comment: Optional[str]) -> GeneratedDocument:
    if not (comment or "").strip():
        raise HTTPException(422, "Give a reason for rejecting the document.")
    step, _ = approvals.decide(db, doc, actor, approve=False, comment=comment)
    state.transition(db, doc, "REJECTED", actor_id=actor.id, detail={"step": step.step_order})
    db.commit()
    return doc


# ── issue ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _variant_still_usable(db, doc: GeneratedDocument) -> None:
    v = db.get(TemplateVariant, doc.variant_id) if doc.variant_id else None
    pack = db.get(JurisdictionPack, doc.pack_id) if doc.pack_id else None
    today = date.today()
    if v is None or v.status != "ACTIVE" or (v.effective_to and v.effective_to < today):
        raise HTTPException(409, {"code": "VARIANT_NO_LONGER_ACTIVE",
                                  "message": "The template variant behind this draft was suspended, retired or expired. "
                                             "Cancel this draft and generate the document again."})
    if pack is None or pack.status != "ACTIVE" or (pack.effective_to and pack.effective_to < today):
        raise HTTPException(409, {"code": "PACK_NO_LONGER_ACTIVE",
                                  "message": "The jurisdiction pack behind this draft is no longer active. Generate the document again."})


def issue(db, doc: GeneratedDocument, actor, *, system_trigger: Optional[str] = None,
          require_delivery: bool = False) -> GeneratedDocument:
    """system_trigger: issued automatically by a module (an L1 record or letter whose trigger was a human action already
    authorised there, e.g. an interview record when an interviewer submits feedback). Everything else still applies."""
    if not system_trigger:
        access.require_hr(actor)
    if doc.legal_hold:
        raise HTTPException(409, "The document is on legal hold.")
    if doc.release_mode == "STARTER_PREVIEW":
        raise HTTPException(409, {"code": "STARTER_PREVIEW_NOT_ISSUABLE",
                                 "message": "This is an unreviewed starter draft. Release a jurisdiction-specific template before issuing it."})
    if doc.canonical_id in renderer.OFFER_LETTER_IDS and doc.pdf_path:
        from app.modules.hr import offer_letter_overlay
        if offer_letter_overlay.has_missing_marks(file_bytes(doc, "original")):
            raise HTTPException(409, {"code": "OFFER_INFORMATION_MISSING",
                                      "message": "This offer letter still has highlighted details that are not filled in. "
                                                 "Fill them in on the offer (Offer documents), then send it."})
    offer_starter = doc.release_mode == "OFFER_STARTER"
    if offer_starter and (doc.subject_type != "candidate" or doc.audience != "CANDIDATE"
                          or doc.execution_mode != "SIGN_CANDIDATE"
                          or not (doc.source_ref or "").startswith("recruitment_offer:")):
        raise HTTPException(409, "This automatic starter can only issue from its recruitment offer.")
    if doc.status == "RENDERED_DRAFT":
        if doc.approval_policy != "L1":
            raise HTTPException(409, "This document needs approval before it can be issued.")
        if not offer_starter:
            _variant_still_usable(db, doc)
        doc.approved_by = [actor.id]
        state.transition(db, doc, "HUMAN_APPROVED", actor_id=actor.id, detail={"policy": "L1", "issuer_approval": True})
    elif doc.status == "HUMAN_APPROVED":
        if not offer_starter:
            _variant_still_usable(db, doc)
    else:
        raise HTTPException(409, f"A document in status {doc.status} cannot be issued.")

    v = db.get(TemplateVariant, doc.variant_id)
    if doc.execution_mode == "SIGN_BOTH" and (v.options or {}).get("employer_signs_first"):
        if not _signed(db, doc, "employer"):
            raise HTTPException(409, "The authorised signatory must sign before this document is issued.")

    doc.issued_by = actor.id
    doc.issued_at = datetime.utcnow()
    state.transition(db, doc, "ISSUED", actor_id=actor.id)
    delivered = _deliver(db, doc, actor, wait_for_email=require_delivery)
    if require_delivery and delivered is False:
        from app.modules.doc_templates import signing
        signing.revoke_candidate_tokens(db, doc)
        doc.issued_by = None
        doc.issued_at = None
        doc.delivered_via = None
        doc.delivered_at = None
        doc.cancel_reason = "Candidate email delivery failed before the offer could be sent."
        state.transition(db, doc, "CANCELLED", actor_id=actor.id, event_type="delivery_failed",
                         detail={"channel": "candidate_link"})
        db.commit()
        reason = notify.delivery_problem(getattr(doc, "_delivery_errors", None))
        raise HTTPException(502, {"code": "OFFER_EMAIL_DELIVERY_FAILED",
                                  "message": "The offer letter was not sent because the email could not be delivered. " + reason})
    db.commit()
    notify.event(db, "document.issued", doc)
    hooks.dispatch(db, "issued", doc)
    return doc


def _signed(db, doc: GeneratedDocument, party: str) -> bool:
    return db.query(DocumentSignature).filter(DocumentSignature.document_id == doc.id, DocumentSignature.signer_party == party,
                                              DocumentSignature.decision == "SIGNED").first() is not None


def _deliver(db, doc: GeneratedDocument, actor, *, wait_for_email: bool = False) -> Optional[bool]:
    from app.modules.doc_templates import signing
    if doc.audience == "HR_INTERNAL":
        return True
    if doc.audience == "CANDIDATE":
        from app.modules.hr.models import RecruitmentCandidate
        candidate = db.get(RecruitmentCandidate, doc.subject_id)
        if candidate is None or not candidate.email:
            return False
        doc.recipient_email = candidate.email
        doc.recipient_name = fields._full_name(candidate)
        raw, expires = signing.issue_candidate_token(db, doc)
        db.flush()
        from app.modules.hr import company_profile
        org_name = company_profile.organization_name(db, doc.organization_id, default="Your employer")
        if doc.execution_mode == "SIGN_CANDIDATE":
            sent = notify.candidate_link(db, doc, candidate, raw, expires, org_name, wait=wait_for_email)
        else:
            v = db.get(TemplateVariant, doc.variant_id) if doc.variant_id else None
            attach = None
            if v is not None and (v.options or {}).get("email_attachment") and doc.sensitivity == "C2" and not doc.files_encrypted:
                attach = (f"{doc.document_number}.pdf", file_bytes(doc, "original"))
            notify.candidate_view_link(db, doc, candidate, raw, expires, org_name, attachment=attach)
            sent = True
        if not sent:
            return False
        doc.delivered_via, doc.delivered_at = "email", datetime.utcnow()
        state.add_event(db, doc, "emailed", actor_id=actor.id, detail={"channel": "candidate_link"})
        return True
    from app.modules.employee.models import Employee
    person = db.get(Employee, doc.recipient_employee_id)
    link_hr_document(db, doc, actor)
    doc.delivered_via, doc.delivered_at = "portal", datetime.utcnow()
    state.add_event(db, doc, "delivered", actor_id=actor.id, detail={"channel": "portal"})
    if person is not None:
        notify.action_required(db, doc, person, actor)
        state.add_event(db, doc, "emailed", actor_id=actor.id, detail={"channel": "notification"})
    return True


def link_hr_document(db, doc: GeneratedDocument, actor) -> None:
    """Show the issued document in the person's documents. Offers, contracts, letters and tax statements are filed as an
    approved file in the matching employee container (ZHR-DOCS-ARCH-001 §13.3, hr/documents/filing.py); policies keep the
    plain link below (the policy hub carries them)."""
    if doc.hr_document_id or doc.recipient_employee_id is None:
        return
    from app.modules.hr.documents import filing
    if filing.category_key_for(doc) is not None:
        try:
            with db.begin_nested():
                filing.file_generated(db, doc, actor)
        except Exception:
            logger.exception("filing generated document %s failed", doc.id)
        return
    if doc.files_encrypted:
        return
    from app.modules.hr.models import DocumentAssignment, HrDocument, HrDocumentCategory, HrDocumentStatus, AssignmentStatus
    store = storage.get_store()
    if not hasattr(store, "absolute_path"):
        return
    category = {"AGREEMENT": HrDocumentCategory.CONTRACT, "POLICY": HrDocumentCategory.POLICY}.get(doc.kind, HrDocumentCategory.EMPLOYEE)
    data_len = None
    try:
        data_len = len(store.get(doc.pdf_path))
    except Exception:
        pass
    hd = HrDocument(title=f"{doc.title} ({doc.document_number})", description=f"Generated document {doc.document_number}",
                    category=category, document_type=f"generated:{doc.canonical_id}", file_path=store.absolute_path(doc.pdf_path),
                    file_name=f"{doc.document_number}.pdf", file_size=data_len, mime_type="application/pdf",
                    status=HrDocumentStatus.APPROVED, employee_id=doc.recipient_employee_id, uploaded_by=actor.id,
                    organization_id=doc.organization_id, approved_by=actor.id, approved_at=datetime.utcnow())
    db.add(hd)
    db.flush()
    doc.hr_document_id = hd.id
    if doc.execution_mode != "NONE":
        db.add(DocumentAssignment(document_id=hd.id, employee_id=doc.recipient_employee_id, assigned_by=actor.id,
                                  status=AssignmentStatus.PENDING, notes=f"Generated document {doc.document_number}"))


# ── cancel / correct / legal hold ────────────────────────────────────────────────────────────────────────────────────

def supersede(db, doc: GeneratedDocument, actor, reason: str) -> GeneratedDocument:
    """An issued document replaced by a newer one (e.g. an offer amended): it stays as issued, marked SUPERSEDED, and any
    open signing link dies."""
    if doc.status != "ISSUED":
        raise HTTPException(409, f"A document in status {doc.status} cannot be superseded.")
    state.transition(db, doc, "SUPERSEDED", actor_id=getattr(actor, "id", None), detail={"reason_recorded": bool(reason)})
    from app.modules.doc_templates import signing
    signing.revoke_candidate_tokens(db, doc)
    db.commit()
    return doc


def _answer_by(source, usual: date) -> date:
    """The usual date to answer by, never after an offer's start date."""
    from app.modules.hr.models import RecruitmentOffer
    if not isinstance(source, RecruitmentOffer):
        return usual
    from app.modules.hr.recruitment_documents import answer_by
    return min(usual, answer_by(source) or usual)


def cancel(db, doc: GeneratedDocument, actor, reason: str, *, system_trigger: Optional[str] = None) -> GeneratedDocument:
    if not system_trigger:
        access.require_hr(actor)
    if not (reason or "").strip():
        raise HTTPException(422, "Give a reason for cancelling.")
    if doc.legal_hold:
        raise HTTPException(409, "The document is on legal hold.")
    doc.cancel_reason = reason.strip()[:2000]
    state.transition(db, doc, "CANCELLED", actor_id=getattr(actor, "id", None),
                     actor_type="employee" if actor is not None else "system")
    from app.modules.doc_templates import signing
    signing.revoke_candidate_tokens(db, doc)
    db.commit()
    hooks.dispatch(db, "cancelled", doc)
    return doc


def correct(db, doc: GeneratedDocument, actor, reason: str) -> GeneratedDocument:
    """Corrections create a new document; the issued one stays byte-for-byte as it was."""
    access.require_hr(actor)
    if not (reason or "").strip():
        raise HTTPException(422, "Give a reason for the correction.")
    if doc.legal_hold:
        raise HTTPException(409, "The document is on legal hold.")
    if doc.status not in ("ISSUED", "ACKNOWLEDGED", "EXECUTED", "DECLINED", "EXPIRED"):
        raise HTTPException(409, "Only an issued document can be corrected. Cancel a draft instead.")
    new = generate(db, actor, canonical_id=doc.canonical_id, subject_type=doc.subject_type, subject_id=doc.subject_id,
                   source_ref=doc.source_ref, language=doc.language, entity_id=doc.entity_id, corrects=doc)
    old = db.get(GeneratedDocument, doc.id)
    state.transition(db, old, "CORRECTED", actor_id=actor.id, detail={"corrected_by": new.id, "reason_recorded": True})
    old.corrected_by_document_id = new.id
    from app.modules.doc_templates import signing
    signing.revoke_candidate_tokens(db, old)
    db.commit()
    return new


def set_legal_hold(db, doc: GeneratedDocument, actor, reason: str) -> GeneratedDocument:
    access.require_hr(actor)
    if not (reason or "").strip():
        raise HTTPException(422, "Give a reason for the legal hold.")
    doc.legal_hold = True
    doc.legal_hold_reason = reason.strip()[:2000]
    state.transition(db, doc, "LEGAL_HOLD", actor_id=actor.id, event_type="legal_hold_set")
    db.commit()
    return doc


def release_hold(db, doc: GeneratedDocument, actor) -> GeneratedDocument:
    access.require_hr(actor)
    if doc.status != "LEGAL_HOLD":
        raise HTTPException(409, "The document is not on legal hold.")
    doc.legal_hold = False
    state.transition(db, doc, doc.status_before_hold, actor_id=actor.id, event_type="legal_hold_cleared")
    db.commit()
    return doc


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def file_bytes(doc: GeneratedDocument, which: str = "pdf") -> bytes:
    key = {"pdf": doc.executed_pdf_path or doc.pdf_path, "original": doc.pdf_path, "html": doc.rendered_html_path}[which]
    if not key:
        raise HTTPException(404, "File not found")
    try:
        return storage.get_store().get(key)
    except (FileNotFoundError, ValueError):
        raise HTTPException(410, "The stored file is missing. Restore it from backup.")


def preview_html(doc: GeneratedDocument) -> str:
    """What the screens show. A signed document shows its signed copy: the stored page was drawn before anyone signed, so
    the name, signature and date looked blank on an executed letter (HR Admin BUG-12)."""
    if doc.executed_pdf_path:
        try:
            from app.modules.hr import offer_letter_overlay as O
            return O.html_of(O._pdf_page_images(file_bytes(doc, "pdf")), doc.title or "Signed document", alt="Signed document page")
        except Exception:
            logger.warning("the signed copy of document %s could not be shown; the issued page is used", doc.id, exc_info=True)
    return file_bytes(doc, "html").decode("utf-8")


def serialize(doc: GeneratedDocument, *, viewer_is_hr: bool = True) -> dict:
    out = {
        "id": doc.id, "document_number": doc.document_number, "canonical_id": doc.canonical_id, "family_id": doc.family_id,
        "title": doc.title, "kind": doc.kind, "legal_risk": doc.legal_risk, "sensitivity": doc.sensitivity,
        "execution_mode": doc.execution_mode, "audience": doc.audience, "status": doc.status, "language": doc.language,
        "subject_type": doc.subject_type, "subject_id": doc.subject_id, "recipient_name": doc.recipient_name,
        "issued_at": doc.issued_at, "due_by": doc.due_by, "expires_at": doc.expires_at, "viewed_at": doc.viewed_at,
        "created_at": doc.created_at, "status_changed_at": doc.status_changed_at, "pdf_sha256": doc.pdf_sha256,
        "executed": bool(doc.executed_pdf_path), "executed_pdf_sha256": doc.executed_pdf_sha256,
    }
    if viewer_is_hr:
        out.update({
            "variant_id": doc.variant_id, "variant_version": doc.variant_version, "pack_id": doc.pack_id,
            "release_mode": doc.release_mode, "tenant_approved_template": doc.release_mode == "TENANT_ATTESTED",
            "approval_policy": doc.approval_policy, "source_ref": doc.source_ref, "requested_by": doc.requested_by,
            "approved_by": doc.approved_by or [], "issued_by": doc.issued_by, "legal_hold": doc.legal_hold,
            "decision_receipt_id": doc.decision_receipt_id, "corrected_by_document_id": doc.corrected_by_document_id,
            "corrects_document_id": doc.corrects_document_id, "distribution_id": doc.distribution_id,
            "retention_until": doc.retention_until, "hr_document_id": doc.hr_document_id, "delivered_via": doc.delivered_via,
        })
    return out
