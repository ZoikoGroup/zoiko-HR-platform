"""Set up onboarding documents for a work country in one guided step: the commencement / welcome letter (HR-ONB-007) and
the onboarding checklist (HR-ONB-004).

These are what an approved Copilot welcome letter or checklist (D9) is handed to, and what onboarding generates. Until the
organization has them released for the employee's country, the handoff says "not released for this employee's country".
The template library's normal path asks for three different people; like "Set up offer letters", an organization admin can
instead attest the platform's UNCHANGED starter wording by typing their name. Both templates are risk L1 and carry no
jurisdiction clauses, so the starter alone is complete. The release records (HR-DOC-003 approval record, pack sign-off,
released rows) carry the attesting admin, the mode and the starter revision, exactly as for offer letters.

GET  /hr/onboarding/document-setup?country=IN   what is released, what can be released, who may attest
POST /hr/onboarding/document-setup               do it (organization admin, typed-name attestation)
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.doc_templates import access, content, preflight
from app.modules.hr import offer_letter_setup as OLS

router = APIRouter(prefix="/hr/onboarding", tags=["Onboarding document setup"])

ONBOARDING_TEMPLATES = ("HR-ONB-007", "HR-ONB-004")


def overview(db, actor, country: Optional[str]) -> dict:
    access.require_hr(actor)
    country = (country or OLS._country_of(actor.organization) or "").upper() or None
    entity = preflight.default_entity(db, actor.organization_id)
    pack = OLS._pack(db, actor.organization_id, country) if country else None
    return {
        "country": country,
        "can_attest": access.role_of(actor) == "admin",
        "attester_name": content._name(actor),
        "attestation_text": content.ATTESTATION_TEXT.format(country=country or "the work country"),
        "entity": {"id": entity.id, "legal_name": entity.legal_name} if entity else None,
        "attestation_allowed": preflight.tenant_attestation_allowed(db, actor.organization_id, "L1"),
        "pack": {"id": pack.id, "status": pack.status} if pack else None,
        "templates": OLS._template_plan(db, actor.organization_id, pack, ONBOARDING_TEMPLATES),
    }


class SetupBody(BaseModel):
    country: str = Field(..., min_length=2, max_length=2)
    attestation_accepted: bool
    signed_name: str = Field(..., min_length=2, max_length=200)


def run_setup(db, actor, body: SetupBody, ip: Optional[str] = None) -> dict:
    access.require_org_admin(actor)
    if not body.attestation_accepted:
        raise HTTPException(422, "Confirm the attestation to set up onboarding documents.")
    if not content.blocks_mod_same_name(body.signed_name, content._name(actor)):
        raise HTTPException(422, {"code": "NAME_MISMATCH", "message": "Type your full name exactly as it appears on your profile."})
    if preflight.default_entity(db, actor.organization_id) is None:
        raise HTTPException(409, {"code": "NO_EMPLOYER_ENTITY",
                                  "message": "Add your employing legal entity first (Organization Admin → Legal Entities, or "
                                             "Recruitment → Offer Management → Set up offer letters)."})
    country = body.country.upper()
    from app.modules.billing import country_policy
    country_policy.check_country(db, actor.organization_id, country, what="The onboarding documents country")
    released, skipped = [], []
    try:
        pack = OLS._activate_pack(db, actor, country, body.signed_name, notes="Created by the onboarding document setup.")
        for t in OLS._template_plan(db, actor.organization_id, pack, ONBOARDING_TEMPLATES):
            if t["state"] == "released":
                continue
            if t["state"] != "ready_from_starter":
                skipped.append(t)
                continue
            OLS._release_template(db, actor, pack, t["canonical_id"], body.signed_name, ip)
            released.append(t["canonical_id"])
        db.commit()
    except Exception:
        db.rollback()
        raise
    from app.modules.doc_templates import hooks
    for cid in released:
        try:
            hooks.send(db, "variant_released", actor, OLS._active_variant(db, actor.organization_id, pack.id, cid), None)
        except Exception:                       # a listener never undoes a committed release
            pass
    return {"released": released, "skipped": skipped, **overview(db, actor, country)}


@router.get("/document-setup")
def get_setup(country: Optional[str] = Query(None, min_length=2, max_length=2), db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    return overview(db, user, country)


@router.post("/document-setup")
def post_setup(body: SetupBody, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.core.client_ip import get_client_ip
    return run_setup(db, user, body, ip=get_client_ip(request))
