"""The candidate's answer to an interview invitation (HR Admin BUG-36).

The calendar's own Yes / Maybe / No buttons only send a reply to the mailbox the invitation came from: the candidate saw no
confirmation and Zoiko HR never knew. The candidate's e-mail now has its own three buttons. Each opens a page that saves the
answer, confirms it and lets the candidate change it; HR sees it on the interview.

The page saves the answer, not the link itself, so a mail scanner that opens every link of a message answers nothing.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.core.rate_limiter import limiter
from app.database import get_db
from app.modules.hr import recruitment_notify as notify
from app.modules.hr.models import InterviewStatus, RecruitmentInterview

public_router = APIRouter(prefix="/public/interview-response", tags=["Interview response (public)"])
VERBS = {"accepted": "accepted", "maybe": "might attend", "declined": "declined"}


class ResponseBody(BaseModel):
    answer: Literal["accepted", "maybe", "declined"]


def response_url(db: Session, interview) -> str:
    """The candidate's link; the same one for the life of the interview."""
    if not interview.rsvp_token:
        interview.rsvp_token = secrets.token_urlsafe(32)
        db.commit()
    return f"{(settings.FRONTEND_URL or '').rstrip('/')}/interview-response/{interview.rsvp_token}"


def _over(interview) -> bool:
    """The interview has started (its day has ended, when it has no time)."""
    day = datetime.combine(interview.interview_date, datetime.min.time())
    if not interview.start_time:
        return datetime.utcnow() >= day + timedelta(days=1, hours=12)      # the day has ended in every time zone
    hour, minute = (int(x) for x in interview.start_time.split(":")[:2])
    start = day.replace(hour=hour, minute=minute)
    return datetime.utcnow() >= (notify._utc(start, interview.timezone) or start + timedelta(hours=12))


def _closed(interview) -> str:
    if interview.status == InterviewStatus.CANCELLED:
        return "This interview was cancelled, so no answer is needed."
    if interview.status != InterviewStatus.SCHEDULED or _over(interview):
        return "This interview has already started or taken place, so the answer can no longer be changed."
    return ""


def _find(db: Session, token: str) -> RecruitmentInterview:
    row = db.query(RecruitmentInterview).filter(RecruitmentInterview.rsvp_token == token).first() if len(token) >= 20 else None
    if row is None:
        raise HTTPException(404, "This link is not valid. Open it again from your latest interview email.")
    return row


def _out(db: Session, iv) -> dict:
    return {"organization_name": notify._org_name(db, iv.organization_id), "position": iv.position,
            "date_display": notify._date_display(iv.interview_date), "time_display": notify._time_display(iv),
            "interview_type_label": notify.INTERVIEW_TYPE_LABELS.get(iv.interview_type, "Interview"),
            "answer": iv.rsvp_status, "closed": _closed(iv)}


@public_router.get("/{token}", summary="The interview a candidate is answering")
@limiter.limit("60/minute")
def get_response(request: Request, token: str, db: Session = Depends(get_db)):
    from app.core.privacy import context as privacy_ctx
    iv = _find(db, token)
    with privacy_ctx.tenant_context(iv.organization_id):
        return _out(db, iv)


@public_router.post("/{token}", summary="Save the candidate's answer")
@limiter.limit("30/minute")
def save_response(request: Request, token: str, body: ResponseBody, db: Session = Depends(get_db)):
    from app.core.privacy import context as privacy_ctx
    iv = _find(db, token)
    with privacy_ctx.tenant_context(iv.organization_id):
        closed = _closed(iv)
        if closed:
            raise HTTPException(409, closed)
        if iv.rsvp_status != body.answer:
            iv.rsvp_status, iv.rsvp_at = body.answer, datetime.utcnow()
            db.commit()
            db.refresh(iv)
            notify.notify_interview_in_app(db, iv, "response", answer=VERBS[body.answer])
        return _out(db, iv)
