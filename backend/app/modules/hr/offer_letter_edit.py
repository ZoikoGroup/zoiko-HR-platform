"""Recruitment › Offers › Offer documents: one offer's letter edited on the page, and signed with its own signature.

The company's letter (Recruitment › Settings) is never changed from here. The first edit gives the offer its own copy of the
Word file, kept in `RecruitmentOffer.letter_edit`; every detail of the offer in it stays linked, so a later change of the pay
or start date still reaches the letter. What HR types is printed exactly as typed. A signature and signatory chosen here are
printed on this offer's letter only, unless they are also saved to the Company Profile. A letter that was sent never changes.
"""
from __future__ import annotations

import io
import logging
import re
import secrets
from datetime import datetime
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.doc_templates import access, storage
from app.modules.hr import offer_letter_template as T
from app.modules.hr.models import OfferStatus, RecruitmentOffer

logger = logging.getLogger("zoiko.recruitment.offer_letter_edit")
router = APIRouter(prefix="/hr/recruitment/offers", tags=["Offer letter editing"])

CLOSED = (OfferStatus.ACCEPTED, OfferStatus.REJECTED, OfferStatus.WITHDRAWN, OfferStatus.EXPIRED)
SIGNATURE_MAX_BYTES = 5 * 1024 * 1024
SIGNATURE_MAX_PIXELS = 50_000_000


# ── who and when ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _open(db, actor, offer: RecruitmentOffer) -> dict:
    """The letter in use for an offer that can still be changed by this person (403 / 409 otherwise)."""
    access.require_hr(actor)
    if not T._can_edit(actor):
        raise HTTPException(403, "Only an organization admin or HR admin can change an offer letter.")
    if offer.issued_at:
        raise HTTPException(409, "This offer letter has already been sent: it cannot change any more. Use Amend issued offer.")
    if offer.status in CLOSED:
        raise HTTPException(409, f"A {offer.status.value} offer's letter cannot be changed.")
    t = T.template_for(db, actor.organization_id, offer)
    if not t:
        raise HTTPException(409, T.TEMPLATE_REQUIRED)
    return t


def summary(db, actor, offer: RecruitmentOffer) -> dict:
    """What the Offer documents window shows about this offer's own edits."""
    active = T.active_template(db, offer.organization_id)
    edit = T.edit_of(offer)
    document = edit.get("document") or {}
    may = bool(active and offer.candidate_id) and T._can_edit(actor) and not offer.issued_at and offer.status not in CLOSED
    return {"can_sign": may, "can_edit": may and T.keeps_design(active) and (active or {}).get("kind") != "image",
            "edited": bool(document), "edited_at": document.get("edited_at"), "edited_by_name": document.get("edited_by_name"),
            "company_letter_changed": bool(document) and bool(active) and document.get("base") != active.get("checksum"),
            "own_signature": bool(edit.get("signature_key")),
            "own_signatory": bool(edit.get("signatory_name") or edit.get("signatory_title"))}


def _remake(db, actor, offer: RecruitmentOffer) -> None:
    """The unsent letter is made again; what was saved is kept when it cannot be made yet (another detail is missing)."""
    from app.modules.hr import recruitment_documents as RD
    offer_id = offer.id
    try:
        RD.refresh_outdated_letter(db, actor, offer, force=True)
        db.commit()
    except HTTPException:
        db.rollback()
    except Exception:
        db.rollback()
        logger.exception("offer %s: the letter could not be made again after it was edited", offer_id)


def _new_wording_needs_approval(db, actor, offer: RecruitmentOffer) -> bool:
    """Where offers are approved by a second person, new wording is approved again, as changed terms are."""
    from app.modules.doc_templates import service as doc_service
    from app.modules.hr import recruitment_documents as RD
    from app.modules.hr.models import RecruitmentOfferApproval
    if offer.status != OfferStatus.APPROVED or RD.offer_letters_without_approval(db, actor.organization_id):
        return False
    letter = RD._letter(db, offer)
    if letter is not None and letter.status in RD.OFFER_IN_PROGRESS:
        doc_service.cancel(db, letter, actor, "The letter was edited; it needs a new approval.",
                           system_trigger="recruitment_offer.letter_edited")
    offer.document_id = None
    offer.status, offer.approved_by, offer.approved_at = OfferStatus.DRAFT, None, None
    for a in db.query(RecruitmentOfferApproval).filter(RecruitmentOfferApproval.offer_id == offer.id,
                                                       RecruitmentOfferApproval.approval_status == "approved"):
        a.approval_status = "superseded"
    return True


# ── the wording ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _word(t: dict) -> bytes:
    if t.get("kind") == "image":
        raise HTTPException(409, "Your offer letter is a picture, so its text cannot be edited. Upload it as a PDF or Word file "
                                 "in Recruitment Settings to edit letters.")
    data = T._original(t)
    if data is None:
        raise HTTPException(409, "The letter's file is not available. Upload your offer letter again in Recruitment Settings.")
    word = data if t.get("kind") == "docx" else T._converted(data)
    if not word:
        raise HTTPException(422, "This letter could not be opened for editing. Upload it as a Word (.docx) file in Recruitment Settings.")
    return word


def _filled_spot(offer: RecruitmentOffer, t: dict):
    """The spots of this letter whose words are known (typed on the offer, or fixed for every letter), and those words."""
    from app.modules.hr import offer_letter_spots as S
    typed = T.with_pattern(T.offer_values(offer), T.letter_spots(t), offer.work_pattern)

    def words(field: str) -> str:
        if field.startswith(S.TEXT):
            return field[len(S.TEXT):]
        return str(typed.get(field[len(S.ASK):]) or "") if field.startswith(S.ASK) else ""
    return words


def document(db, actor, offer: RecruitmentOffer) -> dict:
    """The letter for the page editor: its blocks, and what each linked detail says on this offer."""
    from app.modules.hr import docx_import, recruitment_documents as RD
    t = _open(db, actor, offer)
    word = _word(t)
    words = _filled_spot(offer, t)
    try:
        blocks = T._labelled(docx_import.convert(word)["blocks"], t, word, also=words)[0]
    except Exception:
        logger.exception("offer %s: its letter could not be read for the editor", offer.id)
        raise HTTPException(422, "The letter could not be read. Upload your offer letter again in Recruitment Settings.")
    value_of = RD.letter_value_of(db, actor, offer)
    fields = [{**f, "value": value_of(f["key"])} for f in T._field_options() if f["key"] not in (T.REMOVE, T.BLANK)]
    values = {f["key"]: f["value"] for f in fields}
    for text in T._texts(blocks):
        for m in T._TOKEN.finditer(text):
            values.setdefault(m.group(1), words(m.group(1)) or value_of(m.group(1)))
    return {"blocks": blocks, "version": T._version(t), "fields": fields, "values": values, **summary(db, actor, offer)}


def _keep(db, actor, offer: RecruitmentOffer, t: dict, word: bytes, how: str) -> dict:
    """`word` is this offer's letter from now on. The linked details that are still in it stay linked; new words are never
    guessed to be a detail (a date typed here is that date), only a "[…]" or {{detail}} put in is looked up."""
    from app.modules.doc_templates import content
    parts = T._word_parts(actor, word)
    after = " ".join(" ".join([*T._texts(parts["blocks"]), *T._company_lines("docx", word, parts["blocks"])]).split()).lower()
    norm = lambda m: " ".join(str(m.get("text") or "").split()).lower()   # noqa: E731
    kept = [m for m in t.get("mappings") or [] if norm(m) in after or ", " in str(m.get("text") or "")]
    have = {norm(m) for m in kept}
    new = [m for m in T._found_in(db, actor, word, parts["blocks"])
           if norm(m) not in have and T._PLACEHOLDER.fullmatch(str(m.get("text") or "").strip())]
    mappings = (kept + new)[:T.MAX_MAPPINGS]
    blocks = T.apply_mapping(parts["blocks"], T.completed_mappings(mappings, T._texts(parts["blocks"])))
    before = T.edit_of(offer)
    base = (before.get("document") or {}).get("base") or (T.active_template(db, actor.organization_id) or {}).get("checksum")
    spot_fields = t.get("spot_fields") or {}
    offer.letter_edit = {**before, "document": {
        **parts, "blocks": blocks, "mappings": mappings, "spot_fields": spot_fields, "word": how, "base": base,
        "checksum": T._checksum(blocks, mappings, spot_fields, parts["original_key"]),
        "edited_at": datetime.utcnow().isoformat(timespec="seconds"), "edited_by": actor.id, "edited_by_name": content._name(actor)}}
    return _saved_wording(db, actor, offer, "recruitment.offer_letter.edited", {"how": how})


def _saved_wording(db, actor, offer: RecruitmentOffer, action: str, detail: dict) -> dict:
    again = _new_wording_needs_approval(db, actor, offer)
    db.commit()
    T._audit(db, actor, action, {"offer_id": offer.id, **detail})
    if not again:
        _remake(db, actor, offer)
    offer = db.get(RecruitmentOffer, offer.id)
    return {**summary(db, actor, offer), "needs_approval": again}


def save_document(db, actor, offer: RecruitmentOffer, blocks, version: Optional[str]) -> dict:
    from app.modules.hr import docs_setup, docx_edit, docx_import
    t = _open(db, actor, offer)
    if version != T._version(t):
        raise HTTPException(409, "This letter was changed somewhere else. Close the editor and open it again.")
    word = _word(t)
    edited = docs_setup.clean_edited_blocks(blocks)
    try:
        before = docx_import.convert(word)["blocks"]
        behind = T._labelled(before, t, word, also=_filled_spot(offer, t))[1]
        out = docx_edit.apply(word, before, T._unlabelled(edited, behind))
    except Exception:
        logger.exception("offer %s: the edits could not be written into its letter", offer.id)
        out = None
    if not out:
        raise HTTPException(422, "One of these changes cannot be made here without losing the letter's design. Download the "
                                 "Word file, change it in Word and upload it again.")
    return _keep(db, actor, offer, t, out, "edited")


def replace_document(db, actor, offer: RecruitmentOffer, data: bytes, filename: str) -> dict:
    """This offer's letter edited in Word on a computer and uploaded again."""
    from app.modules.hr import docs_intake
    t = _open(db, actor, offer)
    docs_intake.check(data, filename or "letter.docx", max_bytes=T.MAX_BYTES, allowed=("docx",))
    return _keep(db, actor, offer, t, data, "replaced")


def reset_document(db, actor, offer: RecruitmentOffer) -> dict:
    """Back to the company's letter: this offer's edits are dropped (its signature and signatory stay)."""
    _open(db, actor, offer)
    edit = {k: v for k, v in T.edit_of(offer).items() if k != "document"}
    offer.letter_edit = edit or None
    return _saved_wording(db, actor, offer, "recruitment.offer_letter.reset", {})


# ── the signature ────────────────────────────────────────────────────────────────────────────────────────────────────
def tidy_signature(data: bytes) -> bytes:
    """Any picture of a signature (a photo or scan on paper, a screenshot, a transparent PNG) as a PNG that prints on a letter:
    upright, cut to the ink, the paper made see-through."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError
    from app.modules.hr.onboarding_package import SIGNATURE_MAX_PX
    if not data:
        raise HTTPException(422, "Choose a picture of the signature to upload.")
    if len(data) > SIGNATURE_MAX_BYTES:
        raise HTTPException(422, "The signature picture must be 5 MB or smaller.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > SIGNATURE_MAX_PIXELS:
            raise HTTPException(422, "The signature picture is too large. Use a smaller photo.")
        img = ImageOps.exif_transpose(img).convert("RGBA")
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422, "The file is not a picture that can be read. Upload a PNG, JPG or WebP picture of the signature.")
    img.thumbnail((1800, 1800))
    if img.getchannel("A").getextrema()[0] > 200:                 # no transparency of its own: take the paper away
        grey = img.convert("L")
        # the paper around each point, so a shadow across a photo is not taken for ink
        small = grey.resize((max(1, img.width // 12), max(1, img.height // 12)), Image.Resampling.BOX)
        paper = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)).resize(img.size, Image.Resampling.BILINEAR)
        if sorted(small.getdata())[len(small.getdata()) // 2] >= 110:       # on light paper (a dark picture is kept as it is)
            ink = ImageChops.subtract(paper, grey)
            img.putalpha(ink.point(lambda v: 0 if v < 28 else min(255, (v - 28) * 4)))
    box = img.getchannel("A").point(lambda v: 255 if v > 60 else 0).getbbox()
    if box is None or box[2] - box[0] < 8 or box[3] - box[1] < 4:
        raise HTTPException(422, "No signature could be seen in this picture. Sign in dark ink on plain white paper and try again.")
    img = img.crop((max(0, box[0] - 4), max(0, box[1] - 4), min(img.width, box[2] + 4), min(img.height, box[3] + 4)))
    img.thumbnail(SIGNATURE_MAX_PX)
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def signer(db, actor, offer: RecruitmentOffer) -> dict:
    """The signature card: who signs this letter and whether their signature is there."""
    from app.modules.hr import onboarding_package, recruitment_documents as RD
    access.require_hr(actor)
    t = T.template_for(db, actor.organization_id, offer)
    value_of = RD.letter_value_of(db, actor, offer)
    out = summary(db, actor, offer)
    return {**out, "signatory_name": value_of("employer.signatory_name"), "signatory_title": value_of("employer.signatory_title"),
            "has_signature": bool(T.signature_for(db, actor.organization_id, offer)),
            "company_signature": bool(onboarding_package.signature_bytes(db, actor.organization_id)),
            "has_place": T.has_signing_place(t)}


def _person(name: str, title: str) -> tuple:
    from app.modules.hr.onboarding_package import real_person_name
    name, title = (" ".join(str(v or "").split()) for v in (name, title))
    if len(name) > 200 or len(title) > 200:
        raise HTTPException(422, "The signatory's name and title must be 200 characters or fewer.")
    if name and real_person_name(name) is None:
        raise HTTPException(422, "Enter the authorised signatory's own name, not a label from the signature block.")
    return name, title


def save_signer(db, actor, offer: RecruitmentOffer, *, image: Optional[bytes], name: str, title: str, every_letter: bool) -> dict:
    """The signature (when one is given) and who signs. With `every_letter` they go to the Company Profile, which every
    document made from now on reads; otherwise they are this offer's only."""
    from app.modules.hr import company_profile, onboarding_package, recruitment_documents as RD
    _open(db, actor, offer)
    name, title = _person(name, title)
    png = tidy_signature(image) if image is not None else None
    edit = dict(T.edit_of(offer))
    if every_letter:
        png = png or T._original(edit, "signature_key")            # the one chosen for this offer becomes everyone's
        company_profile.save_profile(db, actor, {k: v for k, v in (("signatory_name", name), ("signatory_title", title)) if v})
        if png:
            onboarding_package.save_signature(db, actor, png)
            edit.pop("signature_key", None)
        edit.pop("signatory_name", None)
        edit.pop("signatory_title", None)
        # an authorised signatory's record comes before the profile on a letter: what was typed here still wins on this one
        offer.letter_edit = edit or None
        db.commit()                                                # reading the details below starts a clean transaction
        value_of = RD.letter_value_of(db, actor, offer)
        offer = db.get(RecruitmentOffer, offer.id)
        edit.update({k: v for k, v in (("signatory_name", name), ("signatory_title", title)) if v and value_of(f"employer.{k}") != v})
    else:
        if png:
            edit["signature_key"] = _store(actor, offer, png)
        value_of = RD.letter_value_of(db, actor, offer)
        offer = db.get(RecruitmentOffer, offer.id)
        for key, value in (("signatory_name", name), ("signatory_title", title)):
            if value != value_of(f"employer.{key}"):               # unchanged: keeps following the Company Profile
                edit[key] = value
            if not edit.get(key):
                edit.pop(key, None)
    offer.letter_edit = edit or None
    db.commit()
    T._audit(db, actor, "recruitment.offer_letter.signed", {"offer_id": offer.id, "signatory": name, "new_signature": bool(png),
                                                            "every_letter": every_letter})
    _remake(db, actor, offer)
    return signer(db, actor, db.get(RecruitmentOffer, offer.id))


def _store(actor, offer: RecruitmentOffer, png: bytes) -> str:
    try:
        return storage.get_store().put(actor.organization_id, f"offer-{offer.id}-signature-{secrets.token_hex(6)}.png", png, encrypt=True)
    except Exception:
        logger.warning("offer %s: its signature was not stored", offer.id, exc_info=True)
        raise HTTPException(503, "The signature could not be stored just now. Please try again.")


def reset_signer(db, actor, offer: RecruitmentOffer) -> dict:
    """Back to the Company Profile's signature and signatory for this letter."""
    _open(db, actor, offer)
    offer.letter_edit = {k: v for k, v in T.edit_of(offer).items() if k not in T.SIGNER_KEYS} or None
    db.commit()
    T._audit(db, actor, "recruitment.offer_letter.signer_reset", {"offer_id": offer.id})
    _remake(db, actor, offer)
    return signer(db, actor, db.get(RecruitmentOffer, offer.id))


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _offer(db, user, offer_id: int) -> RecruitmentOffer:
    from app.modules.hr import recruitment_documents as RD
    return RD._offer(db, user, offer_id)


@router.get("/{offer_id}/letter-edit", summary="This offer's letter for the page editor")
def get_document(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return document(db, user, _offer(db, user, offer_id))


@router.put("/{offer_id}/letter-edit", summary="Save the letter edited on the page, for this offer only")
def put_document(offer_id: int, body: T.DocumentBody, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return save_document(db, user, _offer(db, user, offer_id), body.blocks, body.version)


@router.delete("/{offer_id}/letter-edit", summary="Drop this offer's edits: the company's letter is used again")
def delete_document(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return reset_document(db, user, _offer(db, user, offer_id))


@router.get("/{offer_id}/letter-edit/word", summary="This offer's letter as a Word file")
def get_word(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    offer = _offer(db, user, offer_id)
    data = _word(_open(db, user, offer))
    name = re.sub(r'[\\/:*?"<>|\r\n]+', " ", f"Offer letter - {offer.candidate_name or offer.id}").strip()
    return Response(content=data, media_type=T.WORD_TYPE, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.docx", "Cache-Control": "no-store"})


@router.post("/{offer_id}/letter-edit/word", summary="Upload this offer's letter after editing it in Word")
def post_word(offer_id: int, file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(get_current_user)):
    return replace_document(db, user, _offer(db, user, offer_id), file.file.read(T.MAX_BYTES + 1), file.filename or "letter.docx")


@router.get("/{offer_id}/letter-signature", summary="Who signs this offer's letter for the company")
def get_signer(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return signer(db, user, _offer(db, user, offer_id))


@router.post("/{offer_id}/letter-signature", summary="Set the signature and signatory of this offer's letter")
def post_signer(offer_id: int, file: Optional[UploadFile] = File(None), signatory_name: str = Form(""), signatory_title: str = Form(""),
                every_letter: bool = Form(False), db: Session = Depends(get_db), user=Depends(get_current_user)):
    image = file.file.read(SIGNATURE_MAX_BYTES + 1) if file is not None else None
    return save_signer(db, user, _offer(db, user, offer_id), image=image, name=signatory_name, title=signatory_title,
                       every_letter=every_letter)


@router.delete("/{offer_id}/letter-signature", summary="Use the Company Profile's signature and signatory again")
def delete_signer(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return reset_signer(db, user, _offer(db, user, offer_id))


@router.get("/{offer_id}/letter-signature/image", summary="The signature printed on this offer's letter")
def get_signature_image(offer_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    access.require_hr(user)
    data = T.signature_for(db, user.organization_id, _offer(db, user, offer_id))
    if not data:
        raise HTTPException(404, "No signature has been uploaded.")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "no-store"})
