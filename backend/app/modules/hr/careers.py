"""Careers page (recruitment Phase 1): a public page per organization listing its published jobs, one page per job with an
apply form, and the HR settings behind them.

* /careers/<site>                 every published job of an open requisition (holding or closing it takes the job off)
* /careers/<site>/jobs/<job>      the job and its apply form (name, email, phone, CV, consent to the privacy notice)
* An application creates a candidate at "Applied" with the source "Careers page" (the CV reader fills in the rest), or, when
  the same email already applied for the same job, is added to that candidate. The applicant is emailed a confirmation and
  HR is notified. Spam: rate limiting, a hidden honeypot field and, when configured, Cloudflare Turnstile.
* LinkedIn: GET /public/careers/<site>/jobs/<job>/share is a tiny HTML page with the job's Open Graph tags (LinkedIn does not
  run the app's JavaScript, so it needs them to show a proper preview) that forwards people to the job page.

Public routes have no signed-in user: the organization is found from the site's short name, and everything after that runs
inside that organization's privacy context (like the onboarding portal's public routes).
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.client_ip import get_client_ip
from app.core.dependencies import get_current_admin, get_current_user
from app.core.rate_limiter import limiter
from app.database import get_db
from app.modules.hr import careers_form
from app.modules.hr.models import (
    CareersApplication, CareersPosting, CareersSite, Organization, RecruitmentCandidate, RecruitmentCandidateStatus,
    RecruitmentRequisition, RequisitionStatus,
)

logger = logging.getLogger("zoiko.careers")

router = APIRouter(prefix="/hr/recruitment/careers", tags=["Careers page (HR)"])
posting_router = APIRouter(prefix="/hr/recruitment/requisitions", tags=["Careers page (HR)"])
public_router = APIRouter(prefix="/public/careers", tags=["Careers page (public)"])

SOURCE = "Careers page"
WORK_MODES = {"onsite": "On-site", "hybrid": "Hybrid", "remote": "Remote"}
PERIODS = {"year": "a year", "month": "a month", "hour": "an hour"}
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,48}[a-z0-9])$")
FEATURE_KEY = "hr.recruitment.core"


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def slugify(text: str, limit: int = 50) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return s[:limit].strip("-") or "jobs"


def _status(value) -> str:
    return str(getattr(value, "value", value) or "").lower()


def _org_name(org: Optional[Organization]) -> str:
    return (getattr(org, "organization_name", None) or getattr(org, "name", None) or "Our company") if org else "Our company"


def frontend_base() -> str:
    return (getattr(settings, "FRONTEND_URL", "") or "").rstrip("/")


def api_base() -> str:
    return (getattr(settings, "API_BASE_URL", "") or "").rstrip("/")


def site_url(site: CareersSite) -> str:
    return f"{frontend_base()}/careers/{site.slug}"


def job_url(site: CareersSite, posting: CareersPosting) -> str:
    return f"{site_url(site)}/jobs/{posting.slug}"


def share_url(site: CareersSite, posting: CareersPosting) -> str:
    """The address to share on LinkedIn (and other sites that read Open Graph tags): the API's preview page."""
    return f"{api_base()}/public/careers/{site.slug}/jobs/{posting.slug}/share"


def _unique_site_slug(db: Session, wanted: str, exclude_org: Optional[int] = None) -> str:
    base = slugify(wanted)
    if len(base) < 3:
        base = f"{base}-jobs"
    slug, n = base, 2
    while True:
        q = db.query(CareersSite.id).filter(CareersSite.slug == slug)
        if exclude_org:
            q = q.filter(CareersSite.organization_id != exclude_org)
        if not q.first():
            return slug
        slug = f"{base[:46]}-{n}"
        n += 1


def get_site(db: Session, organization_id: int) -> Optional[CareersSite]:
    return db.query(CareersSite).filter(CareersSite.organization_id == organization_id).first()


def ensure_site(db: Session, organization_id: int) -> CareersSite:
    site = get_site(db, organization_id)
    if site is None:
        org = db.get(Organization, organization_id)
        site = CareersSite(organization_id=organization_id, slug=_unique_site_slug(db, _org_name(org)), enabled=True)
        db.add(site)
        db.flush()
    return site


def is_live(posting: Optional[CareersPosting], req: Optional[RecruitmentRequisition]) -> bool:
    return bool(posting and posting.published and req is not None and _status(req.status) == RequisitionStatus.OPEN.value)


def _money(value) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "Enter the pay range as numbers, for example 600000.")
    if d < 0:
        raise HTTPException(422, "The pay range cannot be negative.")
    return d


def pay_range_text(p: CareersPosting) -> Optional[str]:
    if p.range_min is None and p.range_max is None:
        return None
    cur = (p.range_currency or "").upper()

    def fmt(v, with_currency=True):
        v = Decimal(v)
        num = f"{v:,.0f}" if v == v.to_integral() else f"{v:,.2f}"
        return f"{cur} {num}".strip() if with_currency else num
    period = PERIODS.get(p.range_period or "", "")
    if p.range_min is not None and p.range_max is not None and p.range_min != p.range_max:
        text = f"{fmt(p.range_min)} – {fmt(p.range_max, False)}"
    elif p.range_min is not None and p.range_max is None:
        text = f"From {fmt(p.range_min)}"
    elif p.range_min is None:
        text = f"Up to {fmt(p.range_max)}"
    else:
        text = fmt(p.range_min)
    return f"{text} {period}".strip()


def _logo_path(db: Session, organization_id: int) -> Optional[str]:
    """The organization's uploaded logo (the one its emails use), as a path on this API; None when there is none."""
    try:
        from app.modules.hr import onboarding_package
        from app.services import email_service
        key = onboarding_package.get_config(db, organization_id).get("logo_key")
        if key:
            return f"/public/onboarding/email-logo/{int(organization_id)}/{email_service.org_logo_token(key)}.png"
    except Exception:
        logger.warning("careers: logo of organization %s could not be read", organization_id, exc_info=True)
    return None


def _brand(db: Session, organization_id: int) -> dict:
    try:
        from app.modules.hr import onboarding_package
        cfg = onboarding_package.get_config(db, organization_id)
        return {"primary": cfg.get("brand_primary") or "#0B3D91", "accent": cfg.get("brand_accent") or "#00A3E0"}
    except Exception:
        return {"primary": "#0B3D91", "accent": "#00A3E0"}


def _entitled(db: Session, organization_id: int) -> bool:
    try:
        from app.core import entitlements as ent
        return ent.check_entitlement(db, organization_id, FEATURE_KEY).get("state") == ent.ENTITLED_AVAILABLE
    except Exception:
        logger.warning("careers: plan check failed for organization %s", organization_id, exc_info=True)
        return False


def posting_view(site: Optional[CareersSite], posting: Optional[CareersPosting], req: RecruitmentRequisition,
                 org: Optional[Organization] = None, *, counts: Optional[dict] = None) -> dict:
    """What HR sees for one requisition's careers posting (defaults from the requisition when it has none yet)."""
    status = _status(req.status)
    out = {
        "requisition_id": req.id, "title": req.title, "department": req.department, "requisition_status": status,
        "published": bool(posting and posting.published), "live": is_live(posting, req),
        "can_publish": status == RequisitionStatus.OPEN.value,
        "description": (posting.description if posting and posting.description else req.description) or "",
        "location": (posting.location if posting and posting.location else req.location) or "",
        "work_mode": posting.work_mode if posting else None,
        "range_min": float(posting.range_min) if posting and posting.range_min is not None else None,
        "range_max": float(posting.range_max) if posting and posting.range_max is not None else None,
        "range_currency": (posting.range_currency if posting and posting.range_currency else (req.currency or getattr(org, "currency", None))) or None,
        "range_period": (posting.range_period if posting else None) or "year",
        "views": posting.views if posting else 0,
        "published_at": posting.published_at.isoformat() if posting and posting.published_at else None,
        "applications": (counts or {}).get("total", 0), "new_applications": (counts or {}).get("recent", 0),
        "job_url": job_url(site, posting) if site and posting else None,
        "share_url": share_url(site, posting) if site and posting else None,
        "off_reason": None,
    }
    if posting and posting.published and not out["live"]:
        out["off_reason"] = ("The requisition is on hold, so the job is hidden. Resume the requisition to show it again."
                             if status == RequisitionStatus.ON_HOLD.value else
                             "The requisition is closed, so the job is no longer on the careers page.")
    return out


def site_view(db: Session, site: Optional[CareersSite], organization_id: int) -> dict:
    org = db.get(Organization, organization_id)
    suggested = site.slug if site else _unique_site_slug(db, _org_name(org), exclude_org=organization_id)
    return {
        "exists": site is not None, "slug": suggested, "enabled": bool(site.enabled) if site else True,
        "headline": (site.headline if site else None) or "", "intro": (site.intro if site else None) or "",
        "privacy_url": (site.privacy_url if site else None) or "",
        "public_url": f"{frontend_base()}/careers/{suggested}",
        "organization_name": _org_name(org), "logo_path": _logo_path(db, organization_id),
        "captcha": bool(settings.TURNSTILE_SITE_KEY and settings.TURNSTILE_SECRET_KEY),
    }


# ── HR: the careers page settings and the list of postings ───────────────────────────────────────────────────────────────
@router.get("", summary="The careers page: its settings, published jobs and open requisitions not yet published")
def careers_overview(db: Session = Depends(get_db), user=Depends(get_current_admin)):
    org_id = user.organization_id
    site = get_site(db, org_id)
    org = db.get(Organization, org_id)
    reqs = (db.query(RecruitmentRequisition).filter(RecruitmentRequisition.organization_id == org_id)
            .order_by(RecruitmentRequisition.created_at.desc()).all())
    postings = {p.requisition_id: p for p in db.query(CareersPosting).filter(CareersPosting.organization_id == org_id).all()}
    since = datetime.utcnow() - timedelta(days=7)
    totals = dict(db.query(CareersApplication.requisition_id, func.count(CareersApplication.id))
                  .filter(CareersApplication.organization_id == org_id).group_by(CareersApplication.requisition_id).all())
    recent = dict(db.query(CareersApplication.requisition_id, func.count(CareersApplication.id))
                  .filter(CareersApplication.organization_id == org_id, CareersApplication.created_at >= since)
                  .group_by(CareersApplication.requisition_id).all())
    jobs, unpublished = [], []
    for r in reqs:
        p = postings.get(r.id)
        if p is not None:
            jobs.append(posting_view(site, p, r, org, counts={"total": totals.get(r.id, 0), "recent": recent.get(r.id, 0)}))
        elif _status(r.status) == RequisitionStatus.OPEN.value:
            unpublished.append({"requisition_id": r.id, "title": r.title, "department": r.department, "location": r.location})
    return {"site": site_view(db, site, org_id), "jobs": jobs, "open_unpublished": unpublished,
            "applications_total": sum(totals.values()), "applications_recent": sum(recent.values())}


@router.put("/site", summary="Save the careers page settings (short web name, on/off, headline, intro, privacy notice link)")
def save_site(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(get_current_admin)):
    org_id = user.organization_id
    site = ensure_site(db, org_id)
    if "slug" in data and data["slug"] is not None:
        slug = str(data["slug"]).strip().lower()
        if not SLUG_RE.match(slug):
            raise HTTPException(422, {"field": "slug", "message": "Use 3–50 lowercase letters, numbers and hyphens, "
                                                                   "starting and ending with a letter or number."})
        taken = db.query(CareersSite.id).filter(CareersSite.slug == slug, CareersSite.organization_id != org_id).first()
        if taken:
            raise HTTPException(409, {"field": "slug", "message": f"“{slug}” is already used by another company. Choose another."})
        site.slug = slug
    if "enabled" in data and data["enabled"] is not None:
        site.enabled = bool(data["enabled"])
    if "headline" in data:
        site.headline = (str(data["headline"] or "").strip()[:200]) or None
    if "intro" in data:
        intro = str(data["intro"] or "").strip()
        if len(intro) > 3000:
            raise HTTPException(422, {"field": "intro", "message": "Keep the introduction under 3,000 characters."})
        site.intro = intro or None
    if "privacy_url" in data:
        url = str(data["privacy_url"] or "").strip()
        if url and not re.match(r"^https?://[^\s/$.?#][^\s]*$", url, re.I):
            raise HTTPException(422, {"field": "privacy_url", "message": "Enter a full web address, starting with https://."})
        site.privacy_url = url[:500] or None
    db.commit()
    return careers_overview(db, user)


def _form_view(db: Session, org_id: int) -> dict:
    site = get_site(db, org_id)
    jobs = (db.query(RecruitmentRequisition.id, RecruitmentRequisition.title, RecruitmentRequisition.status)
            .filter(RecruitmentRequisition.organization_id == org_id).order_by(RecruitmentRequisition.created_at.desc()).all())
    return {"form": careers_form.stored_form(site), "types": careers_form.TYPES,
            "standard_fields": {k: {"label": v[0], "modes": list(v[2])} for k, v in careers_form.STANDARD.items()},
            "jobs": [{"requisition_id": j.id, "title": j.title, "status": _status(j.status)} for j in jobs]}


@router.get("/application-form", summary="The apply form: which standard fields are asked and the organization's own questions")
def get_application_form(db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return _form_view(db, user.organization_id)


@router.put("/application-form", summary="Save the apply form")
def save_application_form(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(get_current_admin)):
    org_id = user.organization_id
    valid = {rid for (rid,) in db.query(RecruitmentRequisition.id).filter(RecruitmentRequisition.organization_id == org_id).all()}
    form = careers_form.normalize(data.get("form", data), valid)
    site = ensure_site(db, org_id)
    site.application_form = form
    db.commit()
    logger.info("careers: application form of organization %s saved by user %s (%d questions)", org_id, user.id, len(form["questions"]))
    return _form_view(db, org_id)


@router.get("/candidates/{candidate_id}/applications", summary="A candidate's careers page applications, with their answers")
def candidate_applications(candidate_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.modules.hr.recruitment_router import get_recruitment_reader
    get_recruitment_reader(user)
    org_id = user.organization_id
    cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == candidate_id,
                                                 RecruitmentCandidate.organization_id == org_id).first()
    if cand is None:
        raise HTTPException(404, "Candidate not found.")
    rows = (db.query(CareersApplication, RecruitmentRequisition.title)
            .outerjoin(RecruitmentRequisition, RecruitmentRequisition.id == CareersApplication.requisition_id)
            .filter(CareersApplication.organization_id == org_id, CareersApplication.candidate_id == cand.id)
            .order_by(CareersApplication.created_at.desc()).all())
    return [{"id": a.id, "job_title": title, "applied_at": a.created_at.isoformat() if a.created_at else None,
             "repeat": bool(a.repeat), "source": a.source, "resume_file_name": a.resume_file_name,
             "answers": a.answers or []} for a, title in rows]


@posting_router.get("/{req_id}/careers-posting", summary="A requisition's careers page posting (or what it would start with)")
def get_posting(req_id: int, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    req = _requisition(db, req_id, user.organization_id)
    posting = db.query(CareersPosting).filter(CareersPosting.requisition_id == req.id).first()
    return posting_view(get_site(db, user.organization_id), posting, req, db.get(Organization, user.organization_id),
                        counts=_application_counts(db, user.organization_id, req.id))


def _application_counts(db: Session, org_id: int, req_id: int) -> dict:
    q = db.query(func.count(CareersApplication.id)).filter(CareersApplication.organization_id == org_id,
                                                           CareersApplication.requisition_id == req_id)
    since = datetime.utcnow() - timedelta(days=7)
    return {"total": q.scalar() or 0, "recent": q.filter(CareersApplication.created_at >= since).scalar() or 0}


@posting_router.put("/{req_id}/careers-posting", summary="Publish, update or unpublish a requisition on the careers page")
def save_posting(req_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(get_current_admin)):
    org_id = user.organization_id
    req = _requisition(db, req_id, org_id)
    posting = db.query(CareersPosting).filter(CareersPosting.requisition_id == req.id).first()
    publish = bool(data.get("published", posting.published if posting else True))
    if publish and _status(req.status) != RequisitionStatus.OPEN.value:
        raise HTTPException(400, "Only an open requisition can be published. Approve it (or resume it) first.")
    description = str(data.get("description") if data.get("description") is not None else (posting.description if posting else req.description) or "").strip()
    if publish and len(description) < 30:
        raise HTTPException(422, {"field": "description", "message": "Describe the job for applicants (at least 30 characters)."})
    work_mode = data.get("work_mode") or None
    if work_mode is not None and work_mode not in WORK_MODES:
        raise HTTPException(422, {"field": "work_mode", "message": "Choose On-site, Hybrid or Remote."})
    lo, hi = _money(data.get("range_min")), _money(data.get("range_max"))
    if lo is not None and hi is not None and lo > hi:
        raise HTTPException(422, {"field": "range_max", "message": "The top of the pay range is below the bottom."})
    currency = (str(data.get("range_currency") or "").strip().upper() or None)
    if (lo is not None or hi is not None) and not (currency and re.fullmatch(r"[A-Z]{3}", currency)):
        raise HTTPException(422, {"field": "range_currency", "message": "Choose the currency of the pay range."})
    period = data.get("range_period") or "year"
    if period not in PERIODS:
        raise HTTPException(422, {"field": "range_period", "message": "Choose per year, per month or per hour."})
    site = ensure_site(db, org_id) if publish else get_site(db, org_id)
    if posting is None:
        posting = CareersPosting(organization_id=org_id, requisition_id=req.id, slug=f"{slugify(req.title, 60)}-{req.id}", views=0)
        db.add(posting)
    posting.description = description or None
    posting.location = (str(data.get("location") or "").strip()[:150]) or None
    posting.work_mode = work_mode
    posting.range_min, posting.range_max = lo, hi
    posting.range_currency = currency if (lo is not None or hi is not None) else None
    posting.range_period = period
    if publish and not posting.published:
        posting.published_at = datetime.utcnow()
    posting.published = publish
    db.commit()
    db.refresh(posting)
    logger.info("careers: requisition %s %s by user %s", req.id, "published" if publish else "unpublished", user.id)
    return posting_view(site, posting, req, db.get(Organization, org_id), counts=_application_counts(db, org_id, req.id))


def _requisition(db: Session, req_id: int, org_id: int) -> RecruitmentRequisition:
    req = (db.query(RecruitmentRequisition)
           .filter(RecruitmentRequisition.id == req_id, RecruitmentRequisition.organization_id == org_id).first())
    if req is None:
        raise HTTPException(404, "Requisition not found.")
    return req


# ── public ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _public_site(db: Session, slug: str) -> CareersSite:
    site = db.query(CareersSite).filter(CareersSite.slug == str(slug or "").lower()).first()
    if site is None or not site.enabled or not _entitled(db, site.organization_id):
        raise HTTPException(404, "This careers page does not exist or is not public.")
    return site


def _live_jobs(db: Session, site: CareersSite):
    return (db.query(CareersPosting, RecruitmentRequisition)
            .join(RecruitmentRequisition, RecruitmentRequisition.id == CareersPosting.requisition_id)
            .filter(CareersPosting.organization_id == site.organization_id, CareersPosting.published.is_(True),
                    RecruitmentRequisition.organization_id == site.organization_id,
                    RecruitmentRequisition.status == RequisitionStatus.OPEN)
            .order_by(CareersPosting.published_at.desc()).all())


def _public_job(db: Session, site: CareersSite, job_slug: str):
    for posting, req in _live_jobs(db, site):
        if posting.slug == job_slug:
            return posting, req
    raise HTTPException(404, "This job is no longer open.")


def _job_card(site: CareersSite, p: CareersPosting, r: RecruitmentRequisition) -> dict:
    return {"slug": p.slug, "title": r.title, "department": r.department, "location": p.location or r.location or "",
            "work_mode": p.work_mode, "work_mode_label": WORK_MODES.get(p.work_mode or ""),
            "employment_type": (r.employment_type or "").replace("_", " ") or None, "pay_range": pay_range_text(p),
            "posted_at": p.published_at.date().isoformat() if p.published_at else None, "url": job_url(site, p)}


def _site_public(db: Session, site: CareersSite) -> dict:
    org = db.get(Organization, site.organization_id)
    return {"slug": site.slug, "organization_name": _org_name(org), "headline": site.headline or f"Careers at {_org_name(org)}",
            "intro": site.intro or "", "privacy_url": site.privacy_url or "", "logo_path": _logo_path(db, site.organization_id),
            "brand": _brand(db, site.organization_id), "website": getattr(org, "website", None) or "",
            "url": site_url(site)}


@public_router.get("/{slug}", summary="A company's careers page: its open jobs")
@limiter.limit("60/minute")
def public_site(request: Request, slug: str, db: Session = Depends(get_db)):
    from app.core.privacy import context as privacy_ctx
    site = _public_site(db, slug)
    with privacy_ctx.tenant_context(site.organization_id):
        return {**_site_public(db, site), "jobs": [_job_card(site, p, r) for p, r in _live_jobs(db, site)]}


@public_router.get("/{slug}/jobs/{job_slug}", summary="One job on a careers page, with what the apply form needs")
@limiter.limit("60/minute")
def public_job(request: Request, slug: str, job_slug: str, db: Session = Depends(get_db)):
    from app.core.privacy import context as privacy_ctx
    site = _public_site(db, slug)
    with privacy_ctx.tenant_context(site.organization_id):
        posting, req = _public_job(db, site, job_slug)
        posting.views = (posting.views or 0) + 1
        db.commit()
        return {"site": _site_public(db, site), "job": {
            **_job_card(site, posting, req), "description": posting.description or req.description or "",
            "requirements": req.requirements or "", "share_url": share_url(site, posting),
            "form": careers_form.public_form(site, req.id)},
            "captcha_site_key": settings.TURNSTILE_SITE_KEY if settings.TURNSTILE_SECRET_KEY else ""}


@public_router.get("/{slug}/jobs/{job_slug}/share", response_class=HTMLResponse, include_in_schema=False)
def public_job_share(request: Request, slug: str, job_slug: str, db: Session = Depends(get_db)):
    """The job's preview for LinkedIn and other sites that read Open Graph tags, forwarding people to the job page."""
    from app.core.privacy import context as privacy_ctx
    site = _public_site(db, slug)
    with privacy_ctx.tenant_context(site.organization_id):
        posting, req = _public_job(db, site, job_slug)
        org_name = _org_name(db.get(Organization, site.organization_id))
        logo = _logo_path(db, site.organization_id)
        target = job_url(site, posting) + "?source=linkedin"
        summary = re.sub(r"\s+", " ", posting.description or req.description or "").strip()
        place = " · ".join(x for x in (posting.location or req.location, WORK_MODES.get(posting.work_mode or "")) if x)
    e = lambda s: html.escape(str(s or ""), quote=True)
    title = f"{req.title} at {org_name}"
    desc = (f"{place}. " if place else "") + (summary[:240] + ("…" if len(summary) > 240 else ""))
    image = f"{api_base()}{logo}" if logo else ""
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta property="og:type" content="website"><meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{e(target)}">
<meta property="og:site_name" content="{e(org_name)} careers">{f'<meta property="og:image" content="{e(image)}">' if image else ''}
<meta name="twitter:card" content="summary"><link rel="canonical" href="{e(target)}">
<meta http-equiv="refresh" content="0; url={e(target)}">
</head><body><p><a href="{e(target)}">View the {e(req.title)} job at {e(org_name)}</a></p></body></html>""")


def _verify_captcha(token: str, ip: Optional[str]) -> bool:
    if not settings.TURNSTILE_SECRET_KEY:
        return True
    if not token:
        return False
    try:
        import httpx
        r = httpx.post("https://challenges.cloudflare.com/turnstile/v0/siteverify", timeout=8,
                       data={"secret": settings.TURNSTILE_SECRET_KEY, "response": token, **({"remoteip": ip} if ip else {})})
        return bool(r.json().get("success"))
    except Exception:
        logger.warning("careers: Turnstile could not be reached", exc_info=True)
        return False


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


@public_router.post("/{slug}/jobs/{job_slug}/apply", summary="Apply for a job from the careers page")
@limiter.limit("5/minute")
def public_apply(request: Request, slug: str, job_slug: str,
                 name: str = Form(""), email: str = Form(""), phone: str = Form(""), consent: str = Form(""),
                 captcha_token: str = Form(""), website: str = Form(""), source: str = Form(""),
                 cover_letter: str = Form(""), linkedin: str = Form(""), answers: str = Form(""),
                 resume: Optional[UploadFile] = File(None), db: Session = Depends(get_db)):
    from app.core.privacy import context as privacy_ctx
    site = _public_site(db, slug)
    ip, agent = get_client_ip(request), (request.headers.get("user-agent") or "")[:400] or None
    name, email, phone = " ".join(name.split())[:150], email.strip().lower()[:255], " ".join(phone.split())[:50]
    with privacy_ctx.tenant_context(site.organization_id):
        posting, req = _public_job(db, site, job_slug)      # 404 before anything else when the job is not live
        form = careers_form.public_form(site, req.id)
    std = form["standard"]
    if std["phone"] == "off":
        phone = ""
    errors = {}
    if len(name) < 2:
        errors["name"] = "Enter your full name."
    else:
        # HR Admin BUG-21: "29 Yaswanth" was accepted; a name follows the same rule as HR's own candidate form
        from app.core import field_rules
        bad = field_rules.problem("person_full_name", name, None, "Full name")
        if bad:
            errors["name"] = bad
    if not _EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address, like name@example.com."
    if not phone and std["phone"] == "required":
        errors["phone"] = "Enter your phone number."
    elif phone and not re.fullmatch(r"[+()\d][\d\s().-]{5,}", phone):
        errors["phone"] = "Enter a phone number with digits only (and +, spaces or dashes)."
    if str(consent).lower() not in ("true", "1", "yes", "on"):
        errors["consent"] = "Tick the box to agree to the privacy notice."
    data, filename = b"", ""
    from app.modules.hr.cv_parser import MAX_CV_BYTES
    resume_types = {".pdf", ".docx", ".doc", ".rtf", ".odt", ".txt"}
    if resume is None or not resume.filename:
        if std["resume"] == "required":
            errors["resume"] = "Attach your CV (PDF or Word)."
    else:
        filename = os.path.basename(resume.filename)[:255]
        data = resume.file.read(MAX_CV_BYTES + 1)
        if os.path.splitext(filename)[1].lower() not in resume_types:
            errors["resume"] = "Attach your CV as a PDF, Word (.docx or .doc), RTF, ODT or text file."
        elif not data:
            errors["resume"] = "The CV file is empty. Choose another file."
        elif len(data) > MAX_CV_BYTES:
            errors["resume"] = f"The CV is larger than {MAX_CV_BYTES // (1024 * 1024)} MB. Attach a smaller file."
    try:
        given = json.loads(answers) if answers.strip() else {}
    except ValueError:
        given = {}
    stored_answers, answer_errors = careers_form.check_answers(form, given, cover_letter=cover_letter, linkedin=linkedin)
    errors.update(answer_errors)
    if errors:
        raise HTTPException(422, {"message": "Some details need attention.", "errors": errors})
    if website.strip():                                   # the hidden honeypot field: only bots fill it in
        logger.info("careers: honeypot application dropped for site %s", site.slug)
        return {"ok": True, "message": "Thank you. Your application has been sent."}
    if not _verify_captcha(captcha_token, ip):
        raise HTTPException(400, {"message": "Please complete the check that you're not a robot, then send again.",
                                  "errors": {"captcha": "Complete the check."}})

    with privacy_ctx.tenant_context(site.organization_id):
        posting, req = _public_job(db, site, job_slug)
        org = db.get(Organization, site.organization_id)
        result = _record_application(db, site, posting, req, org, name=name, email=email, phone=phone, data=data,
                                     filename=filename, content_type=resume.content_type if data else None, ip=ip, agent=agent,
                                     answers=stored_answers,
                                     source=re.sub(r"[^\w .:/-]", "", source or "")[:100] or None)
        first = name.split(" ")[0]
        return {"ok": True, "repeat": result["repeat"],
                "message": f"Thank you, {first}. Your application for {req.title} has been sent. We've emailed you a confirmation."}


def _store_cv(organization_id: int, data: bytes, filename: str) -> str:
    from app.core.privacy.files import tenant_upload_path
    folder = os.environ.get("CANDIDATE_RESUME_UPLOAD_DIR") or os.path.join(os.environ.get("UPLOAD_BASE_DIR") or "/tmp/uploads",
                                                                           "candidate_resumes")
    path = tenant_upload_path(folder, organization_id, f"{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()}")
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def _record_application(db: Session, site, posting, req, org, *, name, email, phone, data, filename, content_type, ip, agent,
                        source, answers=None) -> dict:
    from app.modules.hr import file_storage
    parsed = {}
    if data:
        try:
            from app.modules.hr.cv_parser import parse_cv
            parsed = parse_cv(data, filename) or {}
        except Exception:
            logger.info("careers: CV of an applicant for requisition %s could not be read", req.id)
    org_id = site.organization_id
    existing = (db.query(RecruitmentCandidate)
                .filter(RecruitmentCandidate.organization_id == org_id, func.lower(RecruitmentCandidate.email) == email,
                        (RecruitmentCandidate.requisition_id == req.id) | (func.lower(RecruitmentCandidate.position) == req.title.lower()))
                .order_by(RecruitmentCandidate.created_at.desc()).first())
    path = _store_cv(org_id, data, filename) if data and (existing is None or not existing.resume_file_path) else None
    media = file_storage.effective_media_type(filename, content_type) if data else None
    if existing is not None:
        cand, repeat = existing, True
        if path:
            cand.resume_file_path, cand.resume_file_name, cand.resume_file_size, cand.resume_mime_type = path, filename, len(data), media
        if phone and not cand.phone:
            cand.phone = phone
    else:
        repeat = False
        experience = parsed.get("experience")
        cand = RecruitmentCandidate(
            organization_id=org_id, name=name, email=email, phone=phone or (parsed.get("phone") or None),
            position=req.title, source=SOURCE, status=RecruitmentCandidateStatus.APPLIED, requisition_id=req.id,
            location=(parsed.get("location") or "")[:150] or None,           # where the applicant is, from their CV
            experience=experience if isinstance(experience, int) else None,
            experience_months=parsed.get("experience_months") if isinstance(experience, int) else None,
            resume_file_path=path, resume_file_name=filename or None, resume_file_size=len(data) if data else None,
            resume_mime_type=media)
        db.add(cand)
    db.flush()
    db.add(CareersApplication(
        organization_id=org_id, posting_id=posting.id, requisition_id=req.id, candidate_id=cand.id, name=name, email=email,
        phone=phone or None, resume_file_name=filename or None, repeat=repeat, answers=answers or None, consent_at=datetime.utcnow(),
        privacy_url=site.privacy_url or f"{site_url(site)}/privacy", source=source, ip_address=ip, user_agent=agent))
    db.commit()
    db.refresh(cand)
    if not repeat:
        try:
            from app.modules.hr import recruitment_documents
            recruitment_documents.on_candidate_created(db, cand, None)          # HR-HIR-004 privacy notice, as for any candidate
        except Exception:
            db.rollback()
            logger.exception("careers: privacy notice for candidate %s failed", cand.id)
    _tell_applicant(db, org, req, cand, name)
    _tell_hr(db, org, req, cand, repeat)
    return {"candidate_id": cand.id, "repeat": repeat}


def _registered(db, org) -> str:
    """The company name as its letters and later e-mails print it (HR Admin BUG-10)."""
    from app.modules.hr import company_profile
    return company_profile.registered_name(db, org.id, default=_org_name(org)) if org is not None else _org_name(org)


def _tell_applicant(db, org, req, cand, name) -> None:
    try:
        from app.services.email_service import send_careers_application_received
        send_careers_application_received(cand.email, name, req.title, _registered(db, org), db=db, organization_id=org.id if org else None)
    except Exception:
        logger.exception("careers: confirmation email to candidate %s failed", cand.id)


def _tell_hr(db, org, req, cand, repeat: bool) -> None:
    title = f"{'Repeat application' if repeat else 'New application'}: {req.title}"
    message = (f"{cand.name} applied again for {req.title} from the careers page." if repeat else
               f"{cand.name} applied for {req.title} from the careers page. They are in Candidates at Applied.")
    try:
        from app.modules.super_admin.admin_notifications import notify_org_admins
        notify_org_admins(db, org_id=req.organization_id, title=title, message=message, notification_type="recruitment")
        db.commit()                                     # notify_org_admins only adds the notice: it is saved here
    except Exception:
        db.rollback()
        logger.exception("careers: in-app notice for candidate %s failed", cand.id)
    try:
        from app.modules.employee.models import Employee
        owner_id = req.hiring_manager_id or req.created_by
        owner = db.get(Employee, owner_id) if owner_id else None
        if owner is not None and owner.email and owner.is_active:
            from app.services.email_service import send_careers_new_application
            send_careers_new_application(owner.email, owner.first_name or "there", cand.name, cand.email, req.title, _org_name(org),
                                         f"{frontend_base()}/zoiko-hr/recruitment/candidates?source=careers", repeat=repeat,
                                         db=db, organization_id=req.organization_id)
    except Exception:
        logger.exception("careers: HR email for candidate %s failed", cand.id)
