"""D9 drafting API (IMP-08): /assistant/drafts. JSON only, HR only, tenant from the session.

Errors are RFC 9457 problem details (type/title/status/code/detail/fields), never a stack trace, prompt or content.
Every response is no-store. Changes need If-Match with the ETag from the last read (428 without it, 412 if stale).
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.assistant import plan_gate
from app.modules.assistant.drafting import policy, service
from app.modules.assistant.drafting.service import DraftError

drafting_router = APIRouter(prefix="/assistant/drafts", tags=["Assistant drafting"], dependencies=plan_gate.DRAFTING)

_TITLES = {400: "Bad request", 403: "Not permitted", 404: "Not found", 409: "Conflict", 412: "Out of date",
           428: "Version required", 422: "Cannot prepare this draft", 429: "Too many drafts in progress",
           503: "Temporarily unavailable"}
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftCreate(_Strict):
    type_id: str = Field(max_length=40)
    subject_employee_id: Optional[int] = None
    purpose: Optional[str] = Field(default=None, max_length=500)
    instructions: Optional[str] = Field(default=None, max_length=2000)
    locale: str = Field(default="en", max_length=35, pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class DraftEdit(_Strict):
    slots: dict[str, str] = Field(default_factory=dict)
    facts: Optional[dict] = None


class DraftDecision(_Strict):
    decision: Literal["approved", "rejected"]
    revision_id: int
    content_hash: str = Field(min_length=64, max_length=64)
    reason_code: Optional[str] = Field(default=None, max_length=40)
    note: Optional[str] = Field(default=None, max_length=1000)


class ReviewSettings(_Strict):
    types: list[str] = Field(default_factory=list, max_length=20)
    reviewer_ids: list[int] = Field(default_factory=list, max_length=50)


class DraftCancel(_Strict):
    reason: Optional[str] = Field(default=None, max_length=40)


def _problem(e: DraftError) -> JSONResponse:
    body = {"type": f"https://zoikohr.com/problems/{e.code.lower().replace('_', '-')}",
            "title": _TITLES.get(e.status, "Error"), "status": e.status, "code": e.code}
    if e.fields:
        body["fields"] = e.fields
    if e.code == "DRAFT_EXISTS" and e.draft is not None:
        body["draft_id"] = e.draft.id                  # the open draft to go to instead (same organization, HR only)
    headers = dict(_NO_STORE)
    if e.status == 429:
        headers["Retry-After"] = "30"
    return JSONResponse(body, status_code=e.status, headers=headers, media_type="application/problem+json")


def _ok(db, user, d, status: int = 200, with_content: bool = True) -> JSONResponse:
    body = service.serialize(db, user, d, with_content=with_content)
    return JSONResponse(body, status_code=status, headers={**_NO_STORE, "ETag": service.etag(d)})


@drafting_router.get("/capabilities")
def capabilities(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return JSONResponse(policy.capabilities(db, user.organization_id, user), headers=_NO_STORE)


@drafting_router.get("/review-settings")
def get_review_settings(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """The optional Legal review step: which draft types need it and who the Legal reviewers are (HR and admins)."""
    from app.modules.assistant.adapters.zoiko_hr import draft_review_settings
    from app.modules.assistant.drafting import legal_review
    draft_review_settings.require_hr(user)
    return JSONResponse(legal_review.settings_view(db, user.organization_id), headers=_NO_STORE)


@drafting_router.put("/review-settings")
def put_review_settings(payload: ReviewSettings, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Organization admins only. Types must be Category A; reviewers must be active HR admins or admins."""
    from app.modules.assistant.drafting import legal_review
    return JSONResponse(legal_review.save_settings(db, user, types=payload.types, reviewer_ids_in=payload.reviewer_ids),
                        headers=_NO_STORE)


@drafting_router.get("")
def list_drafts(state: Optional[str] = None, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        rows = service.list_for(db, user, state=state)
    except DraftError as e:
        return _problem(e)
    return JSONResponse([service.serialize(db, user, d) for d in rows], headers=_NO_STORE)


@drafting_router.post("")
def create_draft(payload: DraftCreate, db: Session = Depends(get_db), user=Depends(get_current_user),
                 idempotency_key: Optional[str] = Header(default=None, max_length=100)):
    try:
        d = service.create(db, user, type_id=payload.type_id, subject_employee_id=payload.subject_employee_id,
                           purpose=payload.purpose, instructions=payload.instructions, locale=payload.locale,
                           idempotency_key=idempotency_key)
    except DraftError as e:
        return _problem(e)
    return _ok(db, user, d, status=201)


@drafting_router.get("/{draft_id}")
def get_draft(draft_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return _ok(db, user, service.get(db, user, draft_id))
    except DraftError as e:
        return _problem(e)


@drafting_router.get("/{draft_id}/revisions")
def get_revisions(draft_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return JSONResponse(service.revisions(db, user, draft_id), headers=_NO_STORE)
    except DraftError as e:
        return _problem(e)


@drafting_router.get("/{draft_id}/preview")
def preview(draft_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """The labelled preview as an isolated HTML page: no scripts, no external fetch, not cached."""
    try:
        out = service.serialize(db, user, service.get(db, user, draft_id), with_content=True)
    except DraftError as e:
        return _problem(e)
    page = ("<!doctype html><html><head><meta charset='utf-8'><title>AI-assisted draft</title></head><body>"
            f"{out.get('preview_html', '')}</body></html>")
    return HTMLResponse(page, headers={**_NO_STORE, "Content-Security-Policy":
                                       "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                                       "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"})


@drafting_router.patch("/{draft_id}")
def edit_draft(draft_id: int, payload: DraftEdit, db: Session = Depends(get_db), user=Depends(get_current_user),
               if_match: Optional[str] = Header(default=None)):
    try:
        return _ok(db, user, service.edit(db, user, draft_id, if_match, slots=payload.slots, facts=payload.facts))
    except DraftError as e:
        return _problem(e)


@drafting_router.post("/{draft_id}/submit")
def submit_draft(draft_id: int, db: Session = Depends(get_db), user=Depends(get_current_user),
                 if_match: Optional[str] = Header(default=None)):
    try:
        return _ok(db, user, service.submit(db, user, draft_id, if_match))
    except DraftError as e:
        return _problem(e)


@drafting_router.post("/{draft_id}/decisions")
def decide_draft(draft_id: int, payload: DraftDecision, db: Session = Depends(get_db),
                 user=Depends(get_current_user), if_match: Optional[str] = Header(default=None)):
    try:
        return _ok(db, user, service.decide(db, user, draft_id, if_match, decision=payload.decision,
                                            revision_id=payload.revision_id, content_hash=payload.content_hash,
                                            reason_code=payload.reason_code, note=payload.note))
    except DraftError as e:
        return _problem(e)


@drafting_router.post("/{draft_id}/cancel")
def cancel_draft(draft_id: int, payload: DraftCancel = DraftCancel(), db: Session = Depends(get_db),
                 user=Depends(get_current_user), if_match: Optional[str] = Header(default=None)):
    try:
        return _ok(db, user, service.cancel(db, user, draft_id, if_match, payload.reason))
    except DraftError as e:
        return _problem(e)


@drafting_router.post("/{draft_id}/handoff")
def handoff_draft(draft_id: int, db: Session = Depends(get_db), user=Depends(get_current_user),
                  if_match: Optional[str] = Header(default=None)):
    try:
        return _ok(db, user, service.handoff(db, user, draft_id, if_match))
    except DraftError as e:
        return _problem(e)
