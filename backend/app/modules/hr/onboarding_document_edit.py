"""Editing an onboarding document for the whole organisation (Onboarding Settings › Edit; HR Admin BUG-28).

The organisation's admin opens a document, changes its wording and saves: documents created from then on use it. Underneath it is
the organisation's own template version (doc_templates): saving makes a new version and releases it at once on the admin's
confirmation, which is recorded with their name. Documents already sent keep the version they were issued from. A document
built from an uploaded Word or PDF file keeps that file's design when the edit can be written into it.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from typing import Optional

from fastapi import HTTPException

from app.modules.doc_templates import package_blocks as PB
from app.modules.hr import onboarding_clause_text as CT
from app.modules.hr import onboarding_package as P
from app.modules.hr import onboarding_package_content as C
from app.modules.hr import onboarding_package_org as ORG

logger = logging.getLogger("zoiko.onboarding.document_edit")


def _row(db, organization_id: int, category: str):
    row = ORG.row_for(db, organization_id, category) if ORG.is_package_category(category) else None
    if row is None:
        raise HTTPException(404, "Unknown package document.")
    return row


def _live(db, row):
    return ORG.resolve_org_variant(db, row, None)


def _stored(db, row, live) -> list:
    """The document's content as it applies now, as template blocks."""
    if live is not None:
        return json.loads(json.dumps(live.content))
    if ORG.is_org_category(row.category):
        raise HTTPException(409, "This document's template is not released.")
    from app.modules.doc_templates import package_templates as PT
    starter = PT.starter_for(row.category)
    return json.loads(json.dumps(starter["blocks"])) if starter else PB.to_template(C.blocks_for(row.category))


def _blocked(db, actor, row, live) -> Optional[str]:
    from app.modules.doc_templates import access, preflight
    if access.role_of(actor) != "admin":
        return "Only an organisation admin can change the wording of a document."
    risk = ORG.meta(db, actor.organization_id, row.category, row)["risk"]
    if preflight.tenant_attestation_allowed(db, actor.organization_id, risk):
        return None
    return ORG.customise_block(db, actor.organization_id, row.category) or "Your plan does not include organisation-approved templates."


def view(db, actor, category: str) -> dict:
    from app.modules.doc_templates import blocks as B
    row = _row(db, actor.organization_id, category)
    live = _live(db, row)
    clauses = P.get_config(db, actor.organization_id).get("clauses") or {}
    content, left_out = CT.as_text(_stored(db, row, live), clauses)
    meta = ORG.meta(db, actor.organization_id, category, row)
    why = _blocked(db, actor, row, live)
    return {"category": category, "title": meta["title"], "template_id": meta["template_id"], "content": content,
            "editable": why is None, "blocked_reason": why, "version": live.version if live is not None else 0,
            "own_version": live is not None, "can_reset": live is not None and category in C.DOCS,
            "left_out": [C.CLAUSES[k][0] for k in left_out],
            "placeholders": {"fields": [{"key": k, "label": v[0], "source": v[1], "group": k.split(".")[0]}
                                        for k, v in C.FIELDS.items()] + P._custom_placeholder_fields(db, actor.organization_id),
                             "clauses": [], "list_sources": list(B.PACKAGE_LIST_SOURCES)}}


def _signature_kept(before: list, after: list) -> None:
    """The signature block is what the signing step looks for: it can be neither changed nor removed."""
    from app.modules.doc_templates import blocks as B
    if B.locked_blocks_in_place([b for b in before if b.get("type") == "signature_block"], after):
        raise HTTPException(422, {"code": "INVALID_DOCUMENT", "message": "The signature block cannot be changed, moved or removed."})


def _edited_design(db, live, before: list, after: list) -> Optional[tuple]:
    """(Word file with the edit written into it, its replacements, file name) when the document is printed on an uploaded
    design; None when it has none or the edit cannot be placed in it (the standard design is used then)."""
    from app.modules.doc_templates import storage
    from app.modules.hr import onboarding_docx_master as DM
    if live is None:
        return None
    found = DM.design_of(db, {"kind": "variant", "variant_id": live.id})
    if found is None:
        return None
    kind, master = found
    try:
        data = storage.get_store().get(master["key"])
        if kind == "pdf":
            from app.modules.hr import pdf_to_docx
            data = pdf_to_docx.word_of(data)
        replacements = master.get("replacements") or []
        edited = DM.apply_block_edits(data, before, after, replacements) if data else None
        return (edited, replacements, master.get("filename") or "") if edited else None
    except Exception:
        logger.exception("the edit of variant %s could not be written into its design", live.id)
        return None


def preview(db, actor, category: str, content) -> bytes:
    """The edited wording as a new hire would receive it (a sample hire; nothing is saved)."""
    from app.modules.hr import onboarding_docx_master as DM
    from app.modules.hr import onboarding_setup_check as SC
    row = _row(db, actor.organization_id, category)
    live = _live(db, row)
    content = P._clean_edit_content(content)
    before, _left = CT.as_text(_stored(db, row, live), P.get_config(db, actor.organization_id).get("clauses") or {})
    if content == before:
        return SC.test_preview_pdf(db, actor.organization_id, category, any_profile=True)

    def draw(ctx):
        design = _edited_design(db, live, before, content)
        if design is None:
            return None
        try:
            token_value, field_value = DM._design_values(ctx)
            made = DM._draw("docx", design[0], {"replacements": design[1]}, token_value, field_value, ctx.meta.get("title") or "Document",
                            logo=ctx.logo_png, org_name=str(token_value("company.legal_name") or ""))
            return made["pdf"] if made else None
        except Exception:
            logger.exception("the edited design of %s could not be drawn", category)
            return None
    return SC.test_preview_pdf(db, actor.organization_id, category, content=content, draw=draw, any_profile=True)


def _changed_meanwhile(live, version) -> None:
    current = live.version if live is not None else 0
    if version is not None and version != current:
        raise HTTPException(409, "Someone else changed this document while you were editing it. Close it and open it again to see "
                                 "the latest wording.")


def _refresh(db) -> None:
    from app.modules.hr import onboarding_setup_check as SC
    P._invalidate_cache(db)
    SC._status_cache.clear()


def save(db, actor, category: str, content, version: Optional[int] = None) -> dict:
    from app.modules.doc_templates import access
    from app.modules.doc_templates import content as TC
    from app.modules.doc_templates import package_templates as PT
    from app.modules.doc_templates.models import JurisdictionPack, TemplateVariant
    from app.modules.hr import onboarding_docx_master as DM
    access.require_org_admin(actor)
    ORG.ensure_rows(db, actor.organization_id)
    P._invalidate_cache(db)
    row = _row(db, actor.organization_id, category)
    live = _live(db, row)
    why = _blocked(db, actor, row, live)
    if why:
        raise HTTPException(403, why)
    _changed_meanwhile(live, version)
    content = P._clean_edit_content(content)
    before, _left = CT.as_text(_stored(db, row, live), P.get_config(db, actor.organization_id).get("clauses") or {})
    _signature_kept(before, content)
    if content == before:
        return {"saved": False, "version": live.version if live is not None else 0, "design_kept": None}
    had_design = live is not None and DM.design_of(db, {"kind": "variant", "variant_id": live.id}) is not None
    design = _edited_design(db, live, before, content) if had_design else None
    if category in C.DOCS:
        PT.load_starters(db, only=row.canonical_id)
    pack = db.get(JurisdictionPack, live.pack_id) if live is not None else ORG.tenant_pack(db, actor)
    db.commit()
    # an unreleased draft was never used for a new hire; the wording saved here replaces it (it stays in the version history)
    for w in db.query(TemplateVariant).filter(TemplateVariant.owner_organization_id == actor.organization_id,
                                              TemplateVariant.canonical_id == row.canonical_id,
                                              TemplateVariant.pack_id == pack.id, TemplateVariant.language == "en",
                                              TemplateVariant.status.in_(("IN_DRAFT", "LEGAL_REVIEW", "LEGAL_APPROVED"))).all():
        TC.withdraw_variant(db, actor, w, "RETIRED", "Replaced by the wording saved in Onboarding Settings.")
    v = TC.create_tenant_variant(db, actor, canonical_id=row.canonical_id, pack_id=pack.id, language="en",
                                 from_variant_id=live.id if live is not None else None)
    try:
        options = {k: x for k, x in (v.options or {}).items() if k not in (DM.OPTION, DM.PDF_OPTION)}
        v.options = {**options, TC.DIRECT_EDIT: True}          # before the content is checked: only the signature is fixed
        TC.update_variant(db, actor, v, {"content": content, "change_reason": "Edited in Onboarding Settings."})
        if design is not None:
            DM.attach(db, v, design[0], replacements=design[1], filename=design[2])
            db.commit()
        _release(db, actor, v, pack)
    except Exception:
        db.rollback()
        left = db.get(TemplateVariant, v.id)
        if left is not None and left.status in ("IN_DRAFT", "LEGAL_REVIEW", "LEGAL_APPROVED"):
            TC.withdraw_variant(db, actor, left, "RETIRED", "The edit could not be released.")
        raise
    if row.variant_id is not None:                     # a pinned version: the new one takes its place
        saved = db.query(ORG.OrgPackageDocument).filter(ORG.OrgPackageDocument.id == row.id).one()
        saved.variant_id = v.id
        db.commit()
    ORG.audit(db, actor, "onboarding_document_edited", {"category": category, "version": v.version, "variant_id": v.id})
    _refresh(db)
    return {"saved": True, "version": v.version, "design_kept": (design is not None) if had_design else None}


def _release(db, actor, v, pack) -> None:
    """Straight to use, on the admin's own confirmation (the save button says so); the record names them."""
    from app.modules.doc_templates import content as TC
    name = TC._name(actor)
    if pack.status == "DRAFT":
        TC.submit_pack(db, actor, pack)
    if pack.status == "LEGAL_REVIEW":
        TC.activate_pack(db, actor, pack, {"accepted": True, "name": name})
    TC.submit_variant(db, actor, v)
    TC.approve_legal(db, actor, v, {
        "attestation_accepted": True, "signed_name": name, "counsel_name": name,
        "counsel_firm": getattr(getattr(actor, "organization", None), "organization_name", None) or "Organisation",
        "reviewer_role": "Organization admin", "counsel_qualification": "Organisation admin attestation (TENANT_ATTESTED)",
        "review_date": date.today().isoformat()})
    TC.release_variant(db, actor, v)


def reset(db, actor, category: str, version: Optional[int] = None) -> dict:
    """The standard document again: the organisation's version is retired (documents already sent keep it)."""
    from app.modules.doc_templates import access
    from app.modules.doc_templates import content as TC
    from app.modules.doc_templates.models import TemplateVariant
    access.require_org_admin(actor)
    row = _row(db, actor.organization_id, category)
    if category not in C.DOCS:
        raise HTTPException(409, "This is your organisation's own document; it has no standard version.")
    _changed_meanwhile(_live(db, row), version)
    for v in db.query(TemplateVariant).filter(TemplateVariant.owner_organization_id == actor.organization_id,
                                              TemplateVariant.canonical_id == row.canonical_id,
                                              TemplateVariant.status == ORG.LIVE).all():
        TC.withdraw_variant(db, actor, v, "RETIRED", "The standard document is used again (Onboarding Settings).")
    if row.id is not None and row.variant_id is not None:
        db.query(ORG.OrgPackageDocument).filter(ORG.OrgPackageDocument.id == row.id).update({"variant_id": None})
        db.commit()
    ORG.audit(db, actor, "onboarding_document_reset", {"category": category})
    _refresh(db)
    return {"saved": True, "version": 0}
