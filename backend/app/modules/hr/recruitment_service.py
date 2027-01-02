import logging
import re
from collections import defaultdict
from datetime import datetime, date
from typing import Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.hr import recruitment_notify as notify
from app.modules.hr.models import (
    RecruitmentCandidate, RecruitmentRequisition, RecruitmentInterview, RecruitmentOffer,
    RecruitmentDocument, RecruitmentApplication,
    RecruitmentInterviewFeedback, RecruitmentOfferApproval,
    RecruitmentCandidateStatus, RequisitionStatus, InterviewStatus, OfferStatus,
    OnboardingNewHire, OnboardingActivity,
)
from app.modules.hr.schemas import (
    RequisitionCreate, RequisitionUpdate,
    CandidateCreate, CandidateUpdate, CandidateStatusUpdate,
    InterviewCreate, InterviewUpdate, InterviewFeedback,
    OfferCreate, OfferUpdate, OfferStatusUpdate,
    DocumentCreate, DocumentResponse,
    ApplicationCreate, ApplicationResponse,
    InterviewFeedbackCreate,
    OfferApprovalCreate, OfferApprovalResponse,
)
from fastapi import HTTPException

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException


logger = logging.getLogger("zoiko.recruitment")

def get_recruitment_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    org = organization_id
    open_reqs = db.query(RecruitmentRequisition).filter(
        RecruitmentRequisition.status == RequisitionStatus.OPEN, RecruitmentRequisition.organization_id == org).all()
    open_requisitions = len(open_reqs)
    total_open_positions = sum(max((r.openings or 0) - (r.filled or 0), 0) for r in open_reqs)    # seats, not requisitions

    active_candidates = db.query(func.count(RecruitmentCandidate.id)).filter(
        RecruitmentCandidate.organization_id == org,
        RecruitmentCandidate.status.notin_([RecruitmentCandidateStatus.HIRED, RecruitmentCandidateStatus.REJECTED]),
    ).scalar() or 0

    scheduled_interviews = db.query(func.count(RecruitmentInterview.id)).filter(
        RecruitmentInterview.organization_id == org,
        RecruitmentInterview.status == InterviewStatus.SCHEDULED,
        RecruitmentInterview.interview_date >= date.today(),                                   # upcoming only
    ).scalar() or 0

    offers_extended = db.query(func.count(RecruitmentOffer.id)).filter(
        RecruitmentOffer.organization_id == org,
        RecruitmentOffer.status.in_([OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED]),
    ).scalar() or 0
    offers_accepted = db.query(func.count(RecruitmentOffer.id)).filter(
        RecruitmentOffer.organization_id == org, RecruitmentOffer.status == OfferStatus.ACCEPTED,
    ).scalar() or 0

    # Time to hire: from application to the moment they were hired, for candidates whose hire time is known.
    hired = db.query(RecruitmentCandidate.applied_at, RecruitmentCandidate.hired_at).filter(
        RecruitmentCandidate.organization_id == org,
        RecruitmentCandidate.status == RecruitmentCandidateStatus.HIRED,
        RecruitmentCandidate.hired_at.isnot(None), RecruitmentCandidate.applied_at.isnot(None),
    ).all()
    spans = [max((h - a).total_seconds() / 86400, 0) for a, h in hired]
    time_to_hire = round(sum(spans) / len(spans), 1) if spans else None

    hiring_funnel = (db.query(RecruitmentCandidate.status, func.count(RecruitmentCandidate.id))
                     .filter(RecruitmentCandidate.organization_id == org)
                     .group_by(RecruitmentCandidate.status).all())

    last_change = func.coalesce(RecruitmentCandidate.updated_at, RecruitmentCandidate.created_at)
    recent = (db.query(RecruitmentCandidate).filter(RecruitmentCandidate.organization_id == org)
              .order_by(last_change.desc(), RecruitmentCandidate.id.desc()).limit(10).all())

    return {
        "total_open_positions": total_open_positions,
        "open_requisitions": open_requisitions,
        "active_candidates": active_candidates,
        "scheduled_interviews": scheduled_interviews,
        "offers_extended": offers_extended,
        "offers_accepted": offers_accepted,
        "time_to_hire": time_to_hire,
        "hires_measured": len(spans),
        "hiring_funnel": [{"status": st.value, "count": cnt} for st, cnt in hiring_funnel],
        "recent_activity": [
            {
                "id": c.id,
                "name": c.name,
                "position": c.position,
                "status": c.status.value if c.status else None,
                "applied_at": c.applied_at,
                "updated_at": c.updated_at or c.created_at,
            }
            for c in recent
        ],
    }


DEPARTMENT_CHOICE_MESSAGE = "Choose a department from the list."


def _resolve_requisition_department(db: Session, values: dict, organization_id: Optional[int]) -> None:
    """The requisition's department is one of the organization's active departments: by id when the form sends one, else by
    name (case-insensitive, trimmed). The stored name is the department record's own name. 422 on the field otherwise."""
    from app.core.field_rules import raise_if_errors
    from app.modules.hr.models import Department
    if "department" not in values and "department_id" not in values:
        return
    q = db.query(Department).filter(Department.is_active.is_(True))
    if organization_id:
        q = q.filter(Department.organization_id == organization_id)
    dept = None
    if values.get("department_id"):
        dept = q.filter(Department.id == values["department_id"]).first()
    elif values.get("department"):
        name = " ".join(str(values["department"]).split()).lower()
        dept = q.filter(func.lower(func.trim(Department.name)) == name).first()
    if dept is None:
        raise_if_errors({"department": DEPARTMENT_CHOICE_MESSAGE})
    values["department"] = dept.name
    values["department_id"] = dept.id


PAY_AMOUNT_MESSAGE = "Enter an amount greater than 0."
PAST_START_MESSAGE = "The target start date cannot be in the past."


def _check_target_start_date(values: dict, current=None) -> None:
    """BUG-2: a new or changed target start date is today or later. One day of slack, so a browser behind UTC can still
    send its own "today". A date already stored (kept unchanged on edit) is not re-checked."""
    from datetime import date, timedelta
    from app.core.field_rules import raise_if_errors
    wanted = values.get("target_start_date")
    if wanted is None or (current is not None and wanted == current):
        return
    if wanted < date.today() - timedelta(days=1):
        raise_if_errors({"target_start_date": PAST_START_MESSAGE})


def create_requisition(db: Session, data: RequisitionCreate, organization_id: Optional[int] = None, actor=None) -> RecruitmentRequisition:
    safe = data.model_dump(exclude_unset=True)
    from app.modules.hr.recruitment_documents import json_safe
    json_safe(safe)
    _resolve_requisition_department(db, safe, organization_id)
    _check_target_start_date(safe)
    from app.modules.hr import employment_types
    employment_types.apply_choice(db, organization_id, safe)
    status_value = safe.pop("status", None) or "draft"
    req = RecruitmentRequisition(**safe)
    req.status = RequisitionStatus.PENDING if status_value == "pending" else RequisitionStatus.DRAFT
    req.filled = 0
    req.created_by = getattr(actor, "id", None)
    if organization_id:
        req.organization_id = organization_id
    db.add(req)
    db.commit()
    db.refresh(req)
    req.candidate_count = 0
    if req.status == RequisitionStatus.PENDING:
        notify.notify_requisition_submitted(db, req, actor)
    return req


def _attach_candidate_counts(db: Session, requisitions: list) -> None:
    """Set a live `.candidate_count` attribute on each requisition (not persisted)."""
    ids = [r.id for r in requisitions]
    for r in requisitions:
        r.candidate_count = 0
    if not ids:
        return
    counts = (
        db.query(RecruitmentCandidate.requisition_id, func.count(RecruitmentCandidate.id))
        .filter(RecruitmentCandidate.requisition_id.in_(ids))
        .group_by(RecruitmentCandidate.requisition_id)
        .all()
    )
    counts_by_id = {req_id: count for req_id, count in counts}
    for r in requisitions:
        r.candidate_count = counts_by_id.get(r.id, 0)


def get_requisitions(
    db: Session,
    organization_id: Optional[int] = None,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    status: Optional[RequisitionStatus] = None,
    department: Optional[str] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(RecruitmentRequisition)

    if organization_id:
        query = query.filter(RecruitmentRequisition.organization_id == organization_id)

    if search:
        term = f"%{search}%"
        query = query.filter(
            (RecruitmentRequisition.title.ilike(term)) |
            (RecruitmentRequisition.department.ilike(term))
        )

    if status:
        query = query.filter(RecruitmentRequisition.status == status)

    if department:
        query = query.filter(RecruitmentRequisition.department == department)

    total = query.count()
    items = query.order_by(RecruitmentRequisition.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()
    _attach_candidate_counts(db, items)

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page,
        "items": items,
    }


def get_requisition_by_id(db: Session, req_id: int, organization_id: Optional[int] = None) -> RecruitmentRequisition:
    filter_args = [RecruitmentRequisition.id == req_id]
    if organization_id:
        filter_args.append(RecruitmentRequisition.organization_id == organization_id)
    req = db.query(RecruitmentRequisition).filter(*filter_args).first()
    if not req:
        raise NotFoundException("RecruitmentRequisition", req_id)
    _attach_candidate_counts(db, [req])
    return req


def update_requisition(db: Session, req_id: int, data: RequisitionUpdate, organization_id: Optional[int] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    if req.status == RequisitionStatus.CLOSED:
        raise BadRequestException("A closed requisition can no longer be edited.")
    update_data = data.model_dump(exclude_unset=True)
    from app.modules.hr.recruitment_documents import json_safe
    json_safe(update_data)
    for required in ("title", "department", "openings", "priority"):
        if required in update_data and update_data[required] is None:
            update_data.pop(required)
    if update_data.get("department_id") is None:
        update_data.pop("department_id", None)
    _resolve_requisition_department(db, update_data, organization_id)
    _check_target_start_date(update_data, current=req.target_start_date)
    from app.modules.hr import employment_types
    employment_types.apply_choice(db, req.organization_id, update_data, req)
    if "openings" in update_data and update_data["openings"] < (req.filled or 0):
        raise BadRequestException(f"{req.filled} opening(s) are already filled; openings cannot be lower than that.")
    for field, value in update_data.items():
        setattr(req, field, value)
    if req.status == RequisitionStatus.OPEN and (req.filled or 0) >= (req.openings or 0):
        req.status = RequisitionStatus.CLOSED                          # every seat is filled
    db.commit()
    db.refresh(req)
    _attach_candidate_counts(db, [req])
    return req


def delete_requisition(db: Session, req_id: int, organization_id: Optional[int] = None) -> None:
    req = get_requisition_by_id(db, req_id, organization_id)
    if getattr(req, "candidate_count", 0):
        raise BadRequestException(
            f"{req.candidate_count} candidate(s) are linked to this requisition. Close it instead, or unlink them first.")
    from app.modules.hr.models import CareersApplication, CareersPosting
    db.query(CareersApplication).filter(CareersApplication.requisition_id == req.id) \
        .update({CareersApplication.requisition_id: None, CareersApplication.posting_id: None}, synchronize_session=False)
    db.query(CareersPosting).filter(CareersPosting.requisition_id == req.id).delete(synchronize_session=False)
    db.delete(req)
    db.commit()


def _move_requisition(db: Session, req: RecruitmentRequisition, allowed_from, to, message: str) -> RecruitmentRequisition:
    if req.status not in allowed_from:
        raise BadRequestException(message)
    req.status = to
    db.commit()
    db.refresh(req)
    _attach_candidate_counts(db, [req])
    return req


def submit_requisition(db: Session, req_id: int, organization_id: Optional[int] = None, actor=None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    req = _move_requisition(db, req, {RequisitionStatus.DRAFT}, RequisitionStatus.PENDING, "Only a draft can be submitted for approval.")
    notify.notify_requisition_submitted(db, req, actor)
    return req


def _other_deciders(db: Session, req: RecruitmentRequisition, actor) -> int:
    """How many active admins / HR admins of the organisation, other than `actor`, could decide this requisition."""
    from app.modules.employee.models import Employee, UserRole
    return (db.query(Employee.id)
            .filter(Employee.organization_id == req.organization_id, Employee.is_active.is_(True),
                    Employee.role.in_([UserRole("admin"), UserRole("hr_admin")]),
                    Employee.id != getattr(actor, "id", None))
            .count())


OWN_REQUISITION_REASON = "You raised this requisition, so another admin or HR admin must approve it."
ADMIN_ONLY_REASON = "Only an organization admin or HR admin can approve requisitions."


def annotate_approval(db: Session, reqs, actor):
    """Set `can_approve` / `approve_blocked_reason` on each requisition for `actor`, by the same rules approve uses: admins
    and HR admins approve; the person who raised a requisition does not, while someone else in the organisation can."""
    items = list(reqs or [])
    if not items or actor is None:
        return reqs
    role = getattr(getattr(actor, "role", None), "value", None) or str(getattr(actor, "role", "") or "")
    others = None
    for req in items:
        reason = None
        if role not in ("admin", "hr_admin"):
            reason = ADMIN_ONLY_REASON
        elif req.created_by and req.created_by == getattr(actor, "id", None):
            if others is None:
                others = _other_deciders(db, req, actor)
            if others:
                reason = OWN_REQUISITION_REASON
        req.can_approve = reason is None
        req.approve_blocked_reason = reason
    return reqs


def _decide_requisition(db: Session, req: RecruitmentRequisition, actor, comment: Optional[str],
                        approving: bool = False) -> None:
    """Who decided, when and why. Separation of duties: the person who raised a requisition does not approve it while
    anyone else in the organisation can (an organisation with a single admin is never locked out). The HR-HIR-001
    authorization record keeps its own rule as well."""
    if approving and actor is not None and req.created_by and req.created_by == getattr(actor, "id", None) \
            and _other_deciders(db, req, actor):
        raise HTTPException(403, {"code": "SEPARATION_OF_DUTIES",
                                  "message": OWN_REQUISITION_REASON})
    req.decided_by = getattr(actor, "id", None)
    req.decided_at = datetime.utcnow()
    req.decision_comment = (comment or "").strip()[:2000] or None


def approve_requisition(db: Session, req_id: int, organization_id: Optional[int] = None, actor=None,
                        comment: Optional[str] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    if req.status != RequisitionStatus.PENDING:
        raise BadRequestException("Only a requisition submitted for approval can be approved. Submit the draft first."
                                  if req.status == RequisitionStatus.DRAFT else
                                  "Only a requisition awaiting approval can be approved.")
    _decide_requisition(db, req, actor, comment, approving=True)
    req = _move_requisition(db, req, {RequisitionStatus.PENDING}, RequisitionStatus.OPEN,
                            "Only a requisition awaiting approval can be approved.")
    notify.notify_requisition_decision(db, req, True, actor)
    _requisition_record(db, req, actor)
    return req


def reject_requisition(db: Session, req_id: int, organization_id: Optional[int] = None, actor=None,
                       comment: Optional[str] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    if req.status not in (RequisitionStatus.DRAFT, RequisitionStatus.PENDING):
        raise BadRequestException("Only a requisition awaiting approval can be rejected. Close an open one instead.")
    if not (comment or "").strip():
        raise HTTPException(422, {"code": "REASON_REQUIRED",
                                  "message": "Give a reason for rejecting the requisition: it is sent to the person who raised it."})
    _decide_requisition(db, req, actor, comment)
    req = _move_requisition(db, req, {RequisitionStatus.DRAFT, RequisitionStatus.PENDING}, RequisitionStatus.CLOSED,
                            "Only a requisition awaiting approval can be rejected. Close an open one instead.")
    notify.notify_requisition_decision(db, req, False, actor)
    _requisition_record(db, req, actor)
    return req


def _requisition_record(db: Session, req, actor) -> None:
    """HR-HIR-001 authorization record (best effort: a missing template never blocks the decision itself)."""
    if actor is None:
        return
    try:
        from app.modules.hr import recruitment_documents
        recruitment_documents.on_requisition_decided(db, req, actor)
    except Exception:
        db.rollback()
        logger.warning("requisition authorization record failed for requisition id %s", req.id)
    db.refresh(req)
    _attach_candidate_counts(db, [req])


def hold_requisition(db: Session, req_id: int, organization_id: Optional[int] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    return _move_requisition(db, req, {RequisitionStatus.OPEN}, RequisitionStatus.ON_HOLD, "Only an open requisition can be put on hold.")


def resume_requisition(db: Session, req_id: int, organization_id: Optional[int] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    return _move_requisition(db, req, {RequisitionStatus.ON_HOLD}, RequisitionStatus.OPEN, "Only a requisition on hold can be resumed.")


def close_requisition(db: Session, req_id: int, organization_id: Optional[int] = None) -> RecruitmentRequisition:
    req = get_requisition_by_id(db, req_id, organization_id)
    return _move_requisition(db, req, {RequisitionStatus.OPEN, RequisitionStatus.ON_HOLD}, RequisitionStatus.CLOSED,
                             "Only an open or on-hold requisition can be closed.")


def interview_stage(interviews) -> Optional[str]:
    """Where a candidate's interviewing stands (BUG-12), from their interviews: "scheduled" while one is still to happen
    (scheduled / in progress), else from the latest held one: "cleared" / "rejected" once a result is recorded,
    "completed" when it is done but has no result yet; None when there is no interview (or only cancelled ones)."""
    live = [iv for iv in interviews if _val_status(iv.status) != "cancelled"]
    if not live:
        return None
    if any(_val_status(iv.status) in ("scheduled", "in_progress") for iv in live):
        return "scheduled"
    latest = max(live, key=lambda iv: (iv.interview_date, iv.id or 0))
    if latest.result in ("cleared", "rejected"):
        return latest.result
    return "completed" if _val_status(latest.status) == "completed" else None


def _val_status(v) -> str:
    return str(getattr(v, "value", v) or "scheduled")


def _attach_interview_stages(db: Session, candidates: list) -> None:
    """Set a live `.interview_stage` on each candidate (not persisted): see interview_stage()."""
    for c in candidates:
        c.interview_stage = None
    ids = [c.id for c in candidates if c.id]
    if not ids:
        return
    by_candidate = defaultdict(list)
    for iv in db.query(RecruitmentInterview).filter(RecruitmentInterview.candidate_id.in_(ids)).all():
        by_candidate[iv.candidate_id].append(iv)
    for c in candidates:
        c.interview_stage = interview_stage(by_candidate.get(c.id, []))


def _attach_requisition_titles(db: Session, candidates: list) -> None:
    """Set a live `.requisition_title` attribute on each candidate (not persisted), and its interview stage."""
    _attach_interview_stages(db, candidates)
    for c in candidates:
        c.requisition_title = None
    req_ids = {c.requisition_id for c in candidates if c.requisition_id}
    if not req_ids:
        return
    titles = dict(
        db.query(RecruitmentRequisition.id, RecruitmentRequisition.title)
        .filter(RecruitmentRequisition.id.in_(req_ids))
        .all()
    )
    for c in candidates:
        if c.requisition_id:
            c.requisition_title = titles.get(c.requisition_id)


def _check_candidate(db: Session, organization_id, email, position, requisition_id, exclude_id=None) -> None:
    """A candidate applies once per position, and a linked requisition must belong to this organization."""
    if requisition_id:
        q = db.query(RecruitmentRequisition.id).filter(RecruitmentRequisition.id == requisition_id)
        if organization_id:
            q = q.filter(RecruitmentRequisition.organization_id == organization_id)
        if not q.first():
            raise BadRequestException("The selected job requisition was not found.")
    if email and position:
        dup = db.query(RecruitmentCandidate.id).filter(
            func.lower(RecruitmentCandidate.email) == email.lower(), func.lower(RecruitmentCandidate.position) == position.lower(),
        )
        if organization_id:
            dup = dup.filter(RecruitmentCandidate.organization_id == organization_id)
        if exclude_id:
            dup = dup.filter(RecruitmentCandidate.id != exclude_id)
        if dup.first():
            raise BadRequestException(f"A candidate with the email {email} has already applied for {position}.")


# Where a candidate can move from each stage. Hired is final (onboarding has started); a rejected candidate can only be
# reopened as a fresh application.
CANDIDATE_TRANSITIONS = {
    RecruitmentCandidateStatus.APPLIED: {RecruitmentCandidateStatus.SCREENING, RecruitmentCandidateStatus.INTERVIEW,
                                         RecruitmentCandidateStatus.OFFER, RecruitmentCandidateStatus.REJECTED},
    RecruitmentCandidateStatus.SCREENING: {RecruitmentCandidateStatus.APPLIED, RecruitmentCandidateStatus.INTERVIEW,
                                           RecruitmentCandidateStatus.OFFER, RecruitmentCandidateStatus.REJECTED},
    RecruitmentCandidateStatus.INTERVIEW: {RecruitmentCandidateStatus.SCREENING, RecruitmentCandidateStatus.OFFER,
                                           RecruitmentCandidateStatus.REJECTED},
    RecruitmentCandidateStatus.OFFER: {RecruitmentCandidateStatus.INTERVIEW, RecruitmentCandidateStatus.HIRED,
                                       RecruitmentCandidateStatus.REJECTED},
    RecruitmentCandidateStatus.HIRED: set(),
    RecruitmentCandidateStatus.REJECTED: {RecruitmentCandidateStatus.APPLIED},
}


def check_candidate_transition(current, new) -> None:
    if new is None or new == current:
        return
    if new not in CANDIDATE_TRANSITIONS.get(current, set()):
        if current == RecruitmentCandidateStatus.HIRED:
            raise BadRequestException("This candidate is already hired, so their stage can no longer change.")
        if current == RecruitmentCandidateStatus.REJECTED:
            raise BadRequestException("A rejected candidate can only be reopened as Applied.")
        raise BadRequestException(f"A candidate in {_label(current)} cannot move to {_label(new)}.")


def _after_candidate_status_change(db: Session, candidate: RecruitmentCandidate, previous, organization_id, actor=None,
                                   note: Optional[str] = None) -> None:
    if candidate.status == previous:
        return
    if candidate.status == RecruitmentCandidateStatus.HIRED:
        _handle_candidate_hired(db, candidate, organization_id)
    if candidate.status == RecruitmentCandidateStatus.REJECTED:
        # HR-HIR-020 replaces the generic e-mail for rejections; if no released template exists the candidate is still told
        from app.modules.hr import recruitment_documents
        if recruitment_documents.on_candidate_rejected(db, candidate, previous, actor, note):
            return
    notify.notify_candidate_status(db, candidate, candidate.status.value)


_CANDIDATE_PLACE = ("city", "region", "country")


def _candidate_place(values: dict, current=None) -> None:
    """City, state / region and country are kept as entered; the location shown in lists (and used to guess the work
    country) is built from them: "Hyderabad, Telangana, India". A request with only a free-text location keeps it as typed."""
    if not any(k in values for k in _CANDIDATE_PLACE):
        return
    from app.core import business_ids, regions

    def cur(k):
        return values[k] if k in values else (getattr(current, k, None) if current is not None else None)

    country, region = cur("country"), cur("region")
    listed = business_ids.REGIONS.get(country) if country else None
    if region and listed and region not in listed:
        label = business_ids.format_for(country).get("region_label") or "state / region"
        raise BadRequestException(f"Choose a valid {label.lower()}.")
    parts = [cur("city"), region, regions.country_name(country) if country else None]
    text = ", ".join(p for p in parts if p)
    if text:
        values["location"] = text[:150]
    elif "location" not in values:
        values["location"] = None


def create_candidate(db: Session, data: CandidateCreate, organization_id: Optional[int] = None, actor=None) -> RecruitmentCandidate:
    _check_candidate(db, organization_id, data.email, data.position, data.requisition_id)
    safe = data.model_dump(exclude_unset=True)
    _candidate_place(safe)
    if safe.get("status") in (RecruitmentCandidateStatus.HIRED, RecruitmentCandidateStatus.REJECTED):
        raise BadRequestException("A new candidate starts in the pipeline; mark them hired through an accepted offer.")
    candidate = RecruitmentCandidate(**safe)
    if organization_id:
        candidate.organization_id = organization_id
    db.add(candidate)
    db.commit()
    db.refresh(candidate)
    if actor is not None:
        from app.modules.hr import recruitment_documents
        recruitment_documents.on_candidate_created(db, candidate, actor)        # HR-HIR-004 privacy notice
        db.refresh(candidate)
    _attach_requisition_titles(db, [candidate])
    return candidate


# HR Admin BUG-13: a candidate with an offer being prepared, approved or negotiated is at the Offer stage. The documents
# flow never moved them there (only the retired e-mail send did), so the dashboard said "1 offer in progress" while the
# pipeline's Offer stage said 0.
OFFER_IN_PROGRESS = (OfferStatus.DRAFT, OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED)
_BEFORE_OFFER = (RecruitmentCandidateStatus.APPLIED, RecruitmentCandidateStatus.SCREENING, RecruitmentCandidateStatus.INTERVIEW)


def promote_offer_candidates(db: Session, organization_id: Optional[int], candidate_id: Optional[int] = None) -> int:
    """Move every candidate still before the Offer stage who has an offer in progress to Offer. Idempotent; returns how
    many moved (and commits only when something did)."""
    offered = db.query(RecruitmentOffer.candidate_id).filter(RecruitmentOffer.candidate_id.isnot(None),
                                                            RecruitmentOffer.status.in_(OFFER_IN_PROGRESS))
    if organization_id:
        offered = offered.filter(RecruitmentOffer.organization_id == organization_id)
    if candidate_id:
        offered = offered.filter(RecruitmentOffer.candidate_id == candidate_id)
    q = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id.in_(offered.subquery().select()),
                                              RecruitmentCandidate.status.in_(_BEFORE_OFFER))
    if organization_id:
        q = q.filter(RecruitmentCandidate.organization_id == organization_id)
    moved = 0
    for cand in q.all():
        cand.status = RecruitmentCandidateStatus.OFFER
        moved += 1
    if moved:
        db.commit()
    return moved


def get_candidates(
    db: Session,
    organization_id: Optional[int] = None,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    status: Optional[RecruitmentCandidateStatus] = None,
    position: Optional[str] = None,
    requisition_id: Optional[int] = None,
    source: Optional[str] = None,
) -> dict:
    per_page = min(per_page, 100)
    promote_offer_candidates(db, organization_id)
    query = db.query(RecruitmentCandidate)
    if source:                                          # "careers" = applied from the careers page
        query = query.filter(func.lower(RecruitmentCandidate.source) == ("careers page" if source == "careers" else source.lower()))

    if organization_id:
        query = query.filter(RecruitmentCandidate.organization_id == organization_id)

    if search:
        term = f"%{search}%"
        query = query.filter(
            (RecruitmentCandidate.name.ilike(term)) |
            (RecruitmentCandidate.email.ilike(term)) |
            (RecruitmentCandidate.position.ilike(term))
        )

    if status:
        query = query.filter(RecruitmentCandidate.status == status)

    if position:
        query = query.filter(RecruitmentCandidate.position == position)

    if requisition_id:
        query = query.filter(RecruitmentCandidate.requisition_id == requisition_id)

    total = query.count()
    items = query.order_by(RecruitmentCandidate.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()
    _attach_requisition_titles(db, items)

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page,
        "items": items,
    }


def get_candidate_by_id(db: Session, candidate_id: int, organization_id: Optional[int] = None) -> RecruitmentCandidate:
    filter_args = [RecruitmentCandidate.id == candidate_id]
    if organization_id:
        filter_args.append(RecruitmentCandidate.organization_id == organization_id)
    candidate = db.query(RecruitmentCandidate).filter(*filter_args).first()
    if not candidate:
        raise NotFoundException("RecruitmentCandidate", candidate_id)
    _attach_requisition_titles(db, [candidate])
    return candidate


def _create_onboarding_record_for_hire(db: Session, candidate: RecruitmentCandidate, organization_id: Optional[int] = None) -> OnboardingNewHire:
    """When a candidate is marked HIRED, start their onboarding (unless they are already being onboarded): the record
    carries the accepted offer's start date and employment type and the requisition's department, and the
    organization's onboarding settings are applied (checklists, document requests, the pre-onboarding invite)."""
    active = ("offer_sent", "offer_accepted", "pre_joining", "in_progress")

    accepted_offer_query = db.query(RecruitmentOffer).filter(
        RecruitmentOffer.candidate_id == candidate.id,
        RecruitmentOffer.status == OfferStatus.ACCEPTED,
    )
    if organization_id is not None:
        accepted_offer_query = accepted_offer_query.filter(RecruitmentOffer.organization_id == organization_id)
    accepted_offer = accepted_offer_query.order_by(RecruitmentOffer.updated_at.desc(), RecruitmentOffer.id.desc()).first()

    department_id = None
    if candidate.requisition_id:
        from app.modules.hr.models import Department
        req_query = db.query(RecruitmentRequisition).filter(RecruitmentRequisition.id == candidate.requisition_id)
        if organization_id is not None:
            req_query = req_query.filter(RecruitmentRequisition.organization_id == organization_id)
        req = req_query.first()
        if req is not None and req.department:
            dept_query = db.query(Department).filter(func.lower(Department.name) == req.department.strip().lower())
            if organization_id is not None:
                dept_query = dept_query.filter(Department.organization_id == organization_id)
            dept = dept_query.first()
            department_id = dept.id if dept is not None else None

    offer_fields = {
        "position": accepted_offer.position if accepted_offer else None,
        "joining_date": accepted_offer.joining_date if accepted_offer else None,
        "employment_type": accepted_offer.employment_type if accepted_offer else None,
        "employment_type_key": getattr(accepted_offer, "employment_type_key", None) if accepted_offer else None,
        "work_country": accepted_offer.work_country if accepted_offer else None,
        "work_region": getattr(accepted_offer, "work_region", None) if accepted_offer else None,
        "manager_id": getattr(accepted_offer, "reporting_manager_id", None) if accepted_offer else None,
        "department_id": (getattr(accepted_offer, "department_id", None) or department_id) if accepted_offer else department_id,
    }

    def sync_existing(existing: OnboardingNewHire) -> OnboardingNewHire:
        changed = False
        for field, value in (("candidate_name", candidate.name), ("email", candidate.email), ("phone", candidate.phone)):
            if value and not getattr(existing, field, None):
                setattr(existing, field, value)
                changed = True
        # The accepted offer is authoritative for the terms it contains. Keep manually supplied onboarding
        # values when the offer omitted a field.
        for field, value in offer_fields.items():
            if value is not None and getattr(existing, field, None) != value:
                setattr(existing, field, value)
                changed = True
        if accepted_offer and existing.status == "offer_sent":
            existing.status = "offer_accepted"
            changed = True
        if changed:
            db.commit()
            db.refresh(existing)
        return existing

    if candidate.onboarding_new_hire_id:
        existing_by_id = db.query(OnboardingNewHire).filter(
            OnboardingNewHire.id == candidate.onboarding_new_hire_id,
            OnboardingNewHire.organization_id == organization_id,
            OnboardingNewHire.is_deleted == False,
            OnboardingNewHire.status.in_(active),
        ).first()
        if existing_by_id:
            return sync_existing(existing_by_id)

    existing_by_email = db.query(OnboardingNewHire).filter(
        func.lower(OnboardingNewHire.email) == (candidate.email or "").lower(),
        OnboardingNewHire.organization_id == organization_id,
        OnboardingNewHire.is_deleted == False,
        OnboardingNewHire.status.in_(active),          # a finished or cancelled onboarding is not reused for a re-hire
    ).first()
    if existing_by_email:
        candidate.onboarding_new_hire_id = existing_by_email.id
        db.commit()
        return sync_existing(existing_by_email)

    new_hire = OnboardingNewHire(
        candidate_name=candidate.name,
        email=candidate.email,
        phone=candidate.phone,
        position=offer_fields["position"] or candidate.position,
        joining_date=offer_fields["joining_date"],
        employment_type=offer_fields["employment_type"],
        employment_type_key=offer_fields["employment_type_key"],
        work_country=offer_fields["work_country"],       # jurisdiction for onboarding documents
        work_region=offer_fields["work_region"],
        manager_id=offer_fields["manager_id"],
        department_id=offer_fields["department_id"],
        status="offer_accepted",
    )
    if organization_id is not None:
        new_hire.organization_id = organization_id
    db.add(new_hire)
    db.commit()
    db.refresh(new_hire)

    candidate.onboarding_new_hire_id = new_hire.id
    db.commit()

    activity = OnboardingActivity(
        onboarding_new_hire_id=new_hire.id,
        action="Hired via Recruitment",
        description=f"{candidate.name} was marked Hired in Recruitment and added to Onboarding.",
        organization_id=organization_id,
    )
    db.add(activity)
    db.commit()
    from app.modules.hr import onboarding_flow
    onboarding_flow.start_onboarding(db, new_hire)
    return new_hire


def _increment_requisition_filled(db: Session, requisition_id: int) -> None:
    """Count one more filled opening against the requisition, auto-closing it once full."""
    req = db.query(RecruitmentRequisition).filter(RecruitmentRequisition.id == requisition_id).first()
    if not req:
        return
    req.filled = (req.filled or 0) + 1
    if req.status == RequisitionStatus.OPEN and req.filled >= req.openings:
        req.status = RequisitionStatus.CLOSED
    db.commit()


def _handle_candidate_hired(db: Session, candidate: RecruitmentCandidate, organization_id: Optional[int] = None) -> OnboardingNewHire:
    """Single entry point for 'a candidate just became HIRED' — starts onboarding and
    counts the hire against their linked requisition, exactly once per candidate."""
    is_first_hire = candidate.onboarding_new_hire_id is None
    if candidate.hired_at is None:
        candidate.hired_at = datetime.utcnow()
        db.commit()
    new_hire = _create_onboarding_record_for_hire(db, candidate, organization_id)
    if is_first_hire and candidate.requisition_id:
        _increment_requisition_filled(db, candidate.requisition_id)
    # the accepted candidate gets their (pending) employee account straight away, so HR sees them in User Management
    from app.modules.hr.service import create_pending_employee_for_hire
    create_pending_employee_for_hire(db, new_hire, new_hire.organization_id if new_hire is not None else organization_id)
    return new_hire


def update_candidate(db: Session, candidate_id: int, data: CandidateUpdate, organization_id: Optional[int] = None) -> RecruitmentCandidate:
    candidate = get_candidate_by_id(db, candidate_id, organization_id)
    previous_status = candidate.status
    update_data = data.model_dump(exclude_unset=True)
    for required in ("name", "email", "position", "status"):
        if update_data.get(required) is None:
            update_data.pop(required, None)
    new_req = update_data.get("requisition_id")
    if "requisition_id" in update_data and new_req == candidate.requisition_id:
        new_req = None      # unchanged, nothing to verify
    if {"email", "position"} & set(update_data) or new_req:
        _check_candidate(db, organization_id, update_data.get("email", candidate.email), update_data.get("position", candidate.position), new_req, exclude_id=candidate.id)
    check_candidate_transition(previous_status, update_data.get("status"))
    if "email" in update_data and str(update_data["email"]).lower() != str(candidate.email or "").lower():
        candidate.email_status = None                  # a new address has not bounced
    _candidate_place(update_data, candidate)
    for field, value in update_data.items():
        setattr(candidate, field, value)
    db.commit()
    db.refresh(candidate)
    _after_candidate_status_change(db, candidate, previous_status, organization_id)
    _attach_requisition_titles(db, [candidate])
    return candidate


def _remove_stored_files(db: Session, paths, organization_id: Optional[int]) -> int:
    """Delete uploaded files from disk once their records are gone (a data-deletion request covers the files too). A file
    another record still points at, or one filed under another organisation, is left alone. Never raises."""
    import os
    from app.core.privacy.files import belongs_to_tenant
    from app.modules.hr import file_storage
    removed = 0
    for raw in {p for p in paths if p}:
        try:
            still_used = (db.query(RecruitmentCandidate.id).filter(RecruitmentCandidate.resume_file_path == raw).first()
                          or db.query(RecruitmentDocument.id).filter(RecruitmentDocument.file_path == raw).first())
            if still_used or not belongs_to_tenant(raw, organization_id):
                continue
            path = file_storage.resolve_stored_file(raw)
            if path:
                os.remove(path)
                removed += 1
        except Exception:
            logger.warning("recruitment file %s could not be removed", raw, exc_info=True)
    return removed


def delete_candidate(db: Session, candidate_id: int, organization_id: Optional[int] = None) -> dict:
    """Delete the candidate and everything recruitment holds for them: interviews (and their feedback), offers (and their
    approvals), uploaded documents and applications, in one transaction. Refused only once the candidate has an onboarding
    record, because the new hire's documents are built from the accepted offer: delete the new hire in Onboarding first
    (a completed onboarding has an employee account and is never deleted). Generated offer-letter documents stay in the
    document register as the record of what was sent. Returns how many linked records were removed."""
    candidate = get_candidate_by_id(db, candidate_id, organization_id)
    if candidate.onboarding_new_hire_id:
        hire = db.get(OnboardingNewHire, candidate.onboarding_new_hire_id)
        if hire is not None and not getattr(hire, "is_deleted", False):
            if hire.status == "completed":
                raise BadRequestException(f"{candidate.name} has joined: their onboarding is complete and the employee account "
                                          "exists, so the candidate record is kept. Deactivate the employee instead.")
            raise BadRequestException(f"{candidate.name} is in onboarding. Delete their new hire record in Onboarding › New Hires "
                                      "first, then delete the candidate.")

    def scoped(model):
        q = db.query(model).filter(model.candidate_id == candidate.id)
        return q.filter(model.organization_id == candidate.organization_id) if hasattr(model, "organization_id") else q

    files = [candidate.resume_file_path] + [p for (p,) in scoped(RecruitmentDocument).with_entities(RecruitmentDocument.file_path).all()]
    interview_ids = [i for (i,) in scoped(RecruitmentInterview).with_entities(RecruitmentInterview.id).all()]
    offer_ids = [o for (o,) in scoped(RecruitmentOffer).with_entities(RecruitmentOffer.id).all()]
    removed = {"interviews": len(interview_ids), "offers": len(offer_ids)}
    try:
        if interview_ids:
            db.query(RecruitmentInterviewFeedback).filter(RecruitmentInterviewFeedback.interview_id.in_(interview_ids)) \
                .delete(synchronize_session=False)
            db.query(RecruitmentInterview).filter(RecruitmentInterview.id.in_(interview_ids)).delete(synchronize_session=False)
        if offer_ids:
            db.query(RecruitmentOfferApproval).filter(RecruitmentOfferApproval.offer_id.in_(offer_ids)) \
                .delete(synchronize_session=False)
            # an amended offer points at the one it replaced; clear those links before the offers go
            db.query(RecruitmentOffer).filter(RecruitmentOffer.amends_offer_id.in_(offer_ids)) \
                .update({RecruitmentOffer.amends_offer_id: None}, synchronize_session=False)
            db.query(RecruitmentOffer).filter(RecruitmentOffer.id.in_(offer_ids)).delete(synchronize_session=False)
        removed["documents"] = scoped(RecruitmentDocument).delete(synchronize_session=False)
        removed["applications"] = scoped(RecruitmentApplication).delete(synchronize_session=False)
        from app.modules.hr.models import CareersApplication       # what they sent from the careers page goes with them
        removed["careers_applications"] = scoped(CareersApplication).delete(synchronize_session=False)
        db.delete(candidate)
        db.commit()
    except Exception:
        db.rollback()
        raise
    removed["files"] = _remove_stored_files(db, files, organization_id or candidate.organization_id)   # the CV and uploads too
    logger.info("candidate %s deleted (org %s) with %s", candidate_id, candidate.organization_id, removed)
    return removed


def update_candidate_status(db: Session, candidate_id: int, data: CandidateStatusUpdate, organization_id: Optional[int] = None,
                            actor=None, note: Optional[str] = None) -> RecruitmentCandidate:
    candidate = get_candidate_by_id(db, candidate_id, organization_id)
    previous_status = candidate.status
    check_candidate_transition(previous_status, data.status)
    candidate.status = data.status
    db.commit()
    db.refresh(candidate)
    _after_candidate_status_change(db, candidate, previous_status, organization_id, actor=actor, note=note)
    _attach_requisition_titles(db, [candidate])
    return candidate


def _check_interview_links(db: Session, values: dict, organization_id: Optional[int]) -> None:
    """A linked candidate / interviewer must belong to this organization; a linked candidate fills the name and position."""
    from app.modules.employee.models import Employee
    if values.get("candidate_id"):
        cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == values["candidate_id"],
                                                     RecruitmentCandidate.organization_id == organization_id).first()
        if cand is None:
            raise BadRequestException("The selected candidate was not found.")
        # the candidate's own record names them (the form shows these read-only once a candidate is chosen)
        if not values.get("candidate_name"):
            values["candidate_name"] = cand.name
        if not values.get("position"):
            values["position"] = cand.position
    if values.get("interviewer_id"):
        emp = db.query(Employee).filter(Employee.id == values["interviewer_id"], Employee.organization_id == organization_id,
                                        Employee.is_active.is_(True)).first()
        if emp is None:
            raise BadRequestException("The selected interviewer was not found.")
        values["interviewer"] = f"{emp.first_name or ''} {emp.last_name or ''}".strip() or emp.email


PAST_INTERVIEW_MESSAGE = "An interview cannot be scheduled in the past. Choose a date and time that has not passed yet."


def _check_interview_not_past(db: Session, organization_id: Optional[int], interview_date, start_time, tz_name) -> None:
    """Rejects (422) a schedule that has already passed. The time is read in the interview's own time zone, else the
    organization's, else UTC (the attendance clock's resolution). Without a start time only the date is compared."""
    from app.core.exceptions import ZoikoException
    from app.modules.hr.attendance import clock
    from app.modules.hr.models import Organization
    if interview_date is None:
        return
    org = db.get(Organization, organization_id) if organization_id else None
    tz = clock.zone(tz_name) or clock.tz_for(None, org)
    local_now = clock.to_local(clock.utcnow(), tz)
    if start_time:
        hh, mm = (int(x) for x in str(start_time)[:5].split(":"))
        past = datetime(interview_date.year, interview_date.month, interview_date.day, hh, mm) <= local_now
    else:
        past = interview_date < local_now.date()
    if past:
        raise ZoikoException(422, "VALIDATION_ERROR", PAST_INTERVIEW_MESSAGE)


def _interview_when(interview) -> str:
    return f"{interview.interview_date:%a, %b %d, %Y}" + (f" {interview.start_time}" if interview.start_time else "")


def create_interview(db: Session, data: InterviewCreate, organization_id: Optional[int] = None) -> RecruitmentInterview:
    safe = data.model_dump(exclude_unset=True)
    send = safe.pop("notify", True)
    if not safe.get("timezone") and safe.get("start_time"):
        # a time without a zone means nothing to a candidate elsewhere: the organization's zone, as the form defaults to
        from app.modules.hr.models import Organization
        org = db.get(Organization, organization_id) if organization_id else None
        safe["timezone"] = (getattr(org, "timezone", None) or None) if org is not None else None
    _check_interview_not_past(db, organization_id, safe.get("interview_date"), safe.get("start_time"), safe.get("timezone"))
    _check_interview_links(db, safe, organization_id)
    interview = RecruitmentInterview(**safe)
    if organization_id:
        interview.organization_id = organization_id
    db.add(interview)
    db.commit()
    db.refresh(interview)
    if interview.candidate_id:                     # the candidate is now at the interview stage
        cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == interview.candidate_id).first()
        if cand is not None and cand.status in (RecruitmentCandidateStatus.APPLIED, RecruitmentCandidateStatus.SCREENING):
            cand.status = RecruitmentCandidateStatus.INTERVIEW
            db.commit()
    interview.emails_sent = notify.notify_interview(db, interview, "scheduled") if send else 0
    notify.notify_interview_in_app(db, interview, "scheduled")
    return interview


def get_interviews(
    db: Session,
    organization_id: Optional[int] = None,
    page: int = 1,
    per_page: int = 20,
    candidate_id: Optional[int] = None,
    status: Optional[InterviewStatus] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(RecruitmentInterview)

    if organization_id:
        query = query.filter(RecruitmentInterview.organization_id == organization_id)

    if candidate_id:
        query = query.filter(RecruitmentInterview.candidate_id == candidate_id)

    if status:
        query = query.filter(RecruitmentInterview.status == status)

    total = query.count()
    items = query.order_by(RecruitmentInterview.interview_date.desc()).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page,
        "items": items,
    }


def get_interview_by_id(db: Session, interview_id: int, organization_id: Optional[int] = None) -> RecruitmentInterview:
    filter_args = [RecruitmentInterview.id == interview_id]
    if organization_id:
        filter_args.append(RecruitmentInterview.organization_id == organization_id)
    interview = db.query(RecruitmentInterview).filter(*filter_args).first()
    if not interview:
        raise NotFoundException("RecruitmentInterview", interview_id)
    return interview


# Where an interview can go from each status. A finished interview stays finished and a cancelled one can only be
# put back on the calendar, so it can never flip between completed and cancelled.
INTERVIEW_TRANSITIONS = {
    InterviewStatus.SCHEDULED: {InterviewStatus.IN_PROGRESS, InterviewStatus.COMPLETED, InterviewStatus.CANCELLED},
    InterviewStatus.IN_PROGRESS: {InterviewStatus.COMPLETED, InterviewStatus.CANCELLED},
    InterviewStatus.COMPLETED: set(),
    InterviewStatus.CANCELLED: {InterviewStatus.SCHEDULED},
}


def _label(status) -> str:
    return str(getattr(status, "value", status)).replace("_", " ")


def check_interview_transition(current, new) -> None:
    if new is None or new == current:
        return
    if new not in INTERVIEW_TRANSITIONS.get(current, set()):
        if current == InterviewStatus.COMPLETED:
            raise BadRequestException("This interview is already completed, so its status can no longer be changed.")
        if current == InterviewStatus.CANCELLED:
            raise BadRequestException("A cancelled interview cannot be marked " + _label(new) + ". Reschedule it first.")
        raise BadRequestException(f"An interview that is {_label(current)} cannot be changed to {_label(new)}.")


def update_interview(db: Session, interview_id: int, data: InterviewUpdate, organization_id: Optional[int] = None) -> RecruitmentInterview:
    interview = get_interview_by_id(db, interview_id, organization_id)
    check_interview_transition(interview.status, data.status)
    update_data = data.model_dump(exclude_unset=True)
    send = update_data.pop("notify", True)
    for required in ("status", "candidate_name", "position", "interview_date", "interview_type"):
        if required in update_data and update_data[required] is None:
            update_data.pop(required)
    if interview.status == InterviewStatus.COMPLETED and {"interview_date", "start_time", "end_time"} & set(update_data):
        raise BadRequestException("A completed interview cannot be moved.")
    _check_interview_links(db, update_data, organization_id)
    before = (interview.interview_date, interview.start_time, interview.end_time, interview.timezone)
    previous_display = _interview_when(interview)
    previous_status, previous_candidate = interview.status, interview.candidate_id
    for field, value in update_data.items():
        setattr(interview, field, value)
    if interview.start_time and interview.end_time and interview.end_time <= interview.start_time:
        raise BadRequestException("The end time must be after the start time.")
    from app.modules.hr.schemas import IN_PERSON_LOCATION_MESSAGE, INTERVIEWER_MESSAGE
    if {"interview_type", "location"} & set(update_data) and interview.interview_type == "in_person" and not interview.location:
        raise BadRequestException(IN_PERSON_LOCATION_MESSAGE)
    if {"interviewer", "interviewer_id"} & set(update_data) and not interview.interviewer_id and not interview.interviewer:
        raise BadRequestException(INTERVIEWER_MESSAGE)
    moved = before != (interview.interview_date, interview.start_time, interview.end_time, interview.timezone)
    # only a new or changed schedule (or putting a cancelled interview back on the calendar) must be in the future;
    # editing other fields of an interview whose time has already passed is fine
    reinstated = previous_status == InterviewStatus.CANCELLED and interview.status == InterviewStatus.SCHEDULED
    if moved or reinstated:
        _check_interview_not_past(db, organization_id or interview.organization_id, interview.interview_date,
                                  interview.start_time, interview.timezone)
        interview.rsvp_status = interview.rsvp_at = None       # the answer was for the old time
    if "candidate_id" in update_data and update_data["candidate_id"] != previous_candidate:
        interview.rsvp_token = interview.rsvp_status = interview.rsvp_at = None
    db.commit()
    db.refresh(interview)
    sent = 0
    change = None
    if interview.status == InterviewStatus.CANCELLED and previous_status != InterviewStatus.CANCELLED:
        change = "cancelled"
    elif previous_status == InterviewStatus.CANCELLED and interview.status == InterviewStatus.SCHEDULED:
        change = "scheduled"
    elif moved and interview.status == InterviewStatus.SCHEDULED:
        change = "rescheduled"
    if change and send:
        sent = notify.notify_interview(db, interview, change, previous_display=previous_display if change == "rescheduled" else None)
    if change:
        notify.notify_interview_in_app(db, interview, change)
    interview.emails_sent = sent
    return interview


def delete_interview(db: Session, interview_id: int, organization_id: Optional[int] = None) -> None:
    interview = get_interview_by_id(db, interview_id, organization_id)
    # feedback rows reference the interview; remove them first or the delete breaks the foreign key
    db.query(RecruitmentInterviewFeedback).filter(RecruitmentInterviewFeedback.interview_id == interview.id) \
        .delete(synchronize_session=False)
    db.delete(interview)
    db.commit()


def update_interview_feedback(db: Session, interview_id: int, data: InterviewFeedback, organization_id: Optional[int] = None,
                              actor=None) -> RecruitmentInterview:
    interview = get_interview_by_id(db, interview_id, organization_id)
    if interview.status == InterviewStatus.CANCELLED:
        raise BadRequestException("Feedback cannot be added to a cancelled interview.")
    check_interview_transition(interview.status, data.status)
    update_data = data.model_dump(exclude_unset=True)
    result = update_data.pop("result", None)
    message = (update_data.pop("result_message", None) or "").strip() or None
    email_candidate = update_data.pop("notify_candidate", True)
    if update_data.get("status") is None:
        update_data.pop("status", None)
    if result is not None:
        completed = interview.status == InterviewStatus.COMPLETED or update_data.get("status") == InterviewStatus.COMPLETED
        if not completed:
            raise BadRequestException("Mark the interview completed before recording its result.")
        if interview.result and interview.result != result:
            raise BadRequestException("This interview's result was already recorded and the candidate was told. It cannot be changed.")
    for field, value in update_data.items():
        setattr(interview, field, value)
    first_result = result is not None and not interview.result
    if first_result:
        interview.result, interview.result_message = result, message
        interview.result_at, interview.result_by_id = datetime.utcnow(), getattr(actor, "id", None)
    db.commit()
    db.refresh(interview)
    if first_result:
        if result == "rejected":
            _reject_candidate_after_interview(db, interview)
        sent = notify.notify_interview_result(db, interview, result == "cleared", message, email_candidate, recorded_by=actor)
        interview.result_emailed = sent["candidate"]
        db.commit()
        db.refresh(interview)
        interview.emails_sent = int(sent["candidate"]) + sent["internal"]
    return interview


def _reject_candidate_after_interview(db: Session, interview) -> None:
    """A "rejected" result moves the linked candidate to Rejected. The interview result e-mail is their notification, so
    the generic rejection e-mail / letter is not sent as well."""
    if not interview.candidate_id:
        return
    cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == interview.candidate_id,
                                                 RecruitmentCandidate.organization_id == interview.organization_id).first()
    if cand is None or cand.status not in (RecruitmentCandidateStatus.APPLIED, RecruitmentCandidateStatus.SCREENING,
                                           RecruitmentCandidateStatus.INTERVIEW):
        return                                              # rejected already, or an offer is in progress: HR decides there
    try:
        check_candidate_transition(cand.status, RecruitmentCandidateStatus.REJECTED)
    except BadRequestException:
        return                                              # e.g. already hired: the pipeline is left alone
    cand.status = RecruitmentCandidateStatus.REJECTED
    db.commit()


# Statuses an offer can be put in by editing it. Accepted / rejected / withdrawn go through their own endpoints, which also
# start onboarding and check the transition.
_EDITABLE_OFFER_STATUSES = {OfferStatus.DRAFT, OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED}
_DEFAULT_PAY_PERIOD = {"salary": "annual", "stipend": "monthly", "fee": "one_time"}


def _apply_offer_pay_rules(db: Session, values: dict, organization_id: Optional[int], current: Optional[RecruitmentOffer] = None) -> dict:
    """Normalise how an offer is paid. Internships pay a stipend (never a salary); the currency follows the work country,
    then the candidate's location, then the organization's own currency."""
    from app.core import regions

    def cur(field):
        return values[field] if field in values else (getattr(current, field, None) if current is not None else None)

    for field in ("work_country", "entity_country"):
        if values.get(field):
            code = regions.country_code(values[field])
            if not code:
                raise BadRequestException(f"Unknown country code: {values[field]}.")
            values[field] = code

    employment_type = cur("employment_type")
    remuneration = cur("remuneration_type")
    if employment_type == "internship":
        if remuneration in ("salary", "fee") and "remuneration_type" in values:
            raise BadRequestException("An internship offers a stipend, not a salary or fee.")
        values["remuneration_type"] = remuneration = "stipend"
    elif employment_type == "freelance" and not remuneration:
        values["remuneration_type"] = remuneration = "fee"
    if not remuneration:
        values["remuneration_type"] = remuneration = "salary"
    if remuneration == "stipend" and employment_type not in (None, "internship"):
        raise BadRequestException("A stipend is paid for internships; set the employment type to Internship.")

    if not cur("pay_period"):
        values["pay_period"] = _DEFAULT_PAY_PERIOD[remuneration]
    if remuneration in ("salary", "stipend") and "salary" in values and values["salary"] is not None and values["salary"] <= 0:
        from app.core.field_rules import raise_if_errors
        raise_if_errors({"salary": PAY_AMOUNT_MESSAGE})

    # Country controls the legal template pack even when HR explicitly chooses a
    # cross-border currency. Resolve it independently from currency defaults.
    from app.modules.billing import country_policy
    for field, label in (("work_country", "The offer's work country"), ("entity_country", "The employing entity's country")):
        if values.get(field):
            country_policy.check_country(db, organization_id, values[field], what=label,
                                         previous=getattr(current, field, None) if current is not None else None)

    country = cur("work_country")
    if not country:
        cand_id = cur("candidate_id")
        cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == cand_id).first() if cand_id else None
        country = regions.country_code(cand.location) if cand is not None and cand.location else None
        # a default nobody chose must not be refused: the candidate's location only when the plan covers it
        if country and country_policy.country_refusal(db, organization_id, country):
            country = None
        if not country and organization_id:
            from app.modules.hr.models import Organization
            org = db.query(Organization).filter(Organization.id == organization_id).first()
            country = regions.country_code_strict(org.country) if org is not None else None
        if country:
            values["work_country"] = country

    if values.get("currency"):
        if not regions.is_currency(values["currency"]):
            raise BadRequestException(f"Unknown currency: {values['currency']}.")
        values["currency"] = values["currency"].upper()
    elif not cur("currency"):
        org_currency = None
        if organization_id:
            from app.modules.hr.models import Organization
            org = db.query(Organization).filter(Organization.id == organization_id).first()
            if org is not None:
                org_currency = org.currency if regions.is_currency(org.currency) else regions.currency_for(org.country)
        values["currency"] = regions.currency_for(country, org_currency) if country else (org_currency or regions.DEFAULT_CURRENCY)
    _check_entity(values, current)
    return values


def _check_entity(values: dict, current) -> None:
    """The contracting entity is identified and addressed the way its country does it (GSTIN in India, EIN in the US...)."""
    from app.core import business_ids

    def cur(field):
        return values[field] if field in values else (getattr(current, field, None) if current is not None else None)

    has_entity = any(cur(f) for f in ("entity_name", "entity_tax_id", "entity_address", "entity_city", "entity_postal_code"))
    if not has_entity:
        return
    country = cur("entity_country") or cur("work_country")
    if not country:
        raise BadRequestException("Choose the country the contracting entity is registered in.")
    values["entity_country"] = country
    if cur("entity_tax_id") is not None or "entity_id_type" in values:
        id_key = business_ids.id_type(country, cur("entity_id_type"))["key"]
        values["entity_id_type"] = id_key
        if cur("entity_tax_id"):
            problem = business_ids.validate_id(country, id_key, cur("entity_tax_id"))
            if problem:
                raise BadRequestException(problem)
            values["entity_tax_id"] = business_ids.clean(cur("entity_tax_id"))
    if cur("entity_postal_code"):
        problem = business_ids.validate_postal(country, cur("entity_postal_code"))
        if problem:
            raise BadRequestException(problem)
        values["entity_postal_code"] = str(cur("entity_postal_code")).strip().upper()
    regions = business_ids.REGIONS.get(country)
    if regions and cur("entity_region") and cur("entity_region") not in regions:
        raise BadRequestException(f"Choose a valid {business_ids.format_for(country)['region_label'] or 'region'}.")


def _check_offer_candidate(db: Session, candidate_id: Optional[int], organization_id: Optional[int]) -> None:
    if candidate_id and organization_id:
        exists = db.query(RecruitmentCandidate.id).filter(RecruitmentCandidate.id == candidate_id,
                                                          RecruitmentCandidate.organization_id == organization_id).first()
        if not exists:
            raise BadRequestException("The linked candidate was not found.")


def profile_weekly_hours(profile: dict):
    """Hours per week from an engagement profile's working days and start / end times (None when it does not say)."""
    from decimal import Decimal
    days = profile.get("working_days") or []
    start, end = profile.get("start_time"), profile.get("end_time")
    try:
        sh, sm = (int(x) for x in str(start).split(":")[:2])
        eh, em = (int(x) for x in str(end).split(":")[:2])
    except (TypeError, ValueError):
        return None
    minutes = (eh * 60 + em) - (sh * 60 + sm)
    if minutes <= 0 or not isinstance(days, (list, tuple)) or not days:
        return None
    hours = Decimal(minutes * len(days)) / Decimal(60)
    return hours if 0 < hours <= 80 else None


def _apply_employment_type(db: Session, values: dict, organization_id: Optional[int], current=None) -> None:
    """The organisation's own employment type (Company Profile) and the fixed one it counts as always agree."""
    from app.modules.hr import employment_types
    if organization_id:
        employment_types.apply_choice(db, organization_id, values, current)
    else:
        values.pop("employment_type_key", None)


def _apply_offer_type(db: Session, values: dict, organization_id: Optional[int]) -> None:
    """The offer type is an Onboarding engagement profile. It must exist in this organisation; terms the form left out
    (probation, remuneration type, employment type) are filled from it so the offer and the 10 onboarding documents agree."""
    if "engagement_profile_slug" not in values:
        return
    slug = str(values.get("engagement_profile_slug") or "").strip().lower() or None
    values["engagement_profile_slug"] = slug
    if slug is None or not organization_id:
        return
    from app.modules.hr import onboarding_profiles as PR
    profile = PR.engagement_for(db, organization_id, slug)
    if profile is None:
        raise BadRequestException("Choose an offer type from the list (Onboarding › Settings › Engagement profiles).")
    if values.get("probation_months") is None and profile.get("assessment_months") is not None:
        values["probation_months"] = int(profile["assessment_months"])
    if values.get("hours_per_week") is None:
        hours = profile_weekly_hours(profile)
        if hours:
            values["hours_per_week"] = hours
    if not values.get("remuneration_type") and profile.get("remuneration_type"):
        values["remuneration_type"] = profile["remuneration_type"]
    if not values.get("employment_type"):
        kind = PR.offer_employment_type(profile)
        if kind:
            values["employment_type"] = kind


def _as_day(v):
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _check_offer_dates(values: dict, offer=None) -> None:
    """BUG-15: a new or changed start date / response deadline is today or later (one day of slack for time zones; a
    date already saved may stay), and the deadline is not after the start date. 422 on the field."""
    from datetime import timedelta
    from app.core.field_rules import raise_if_errors
    floor = date.today() - timedelta(days=1)
    errors = {}
    start = _as_day(values["joining_date"]) if "joining_date" in values else _as_day(getattr(offer, "joining_date", None))
    deadline = (_as_day(values["response_deadline"]) if "response_deadline" in values
                else _as_day(getattr(offer, "response_deadline", None)))
    for key, day, message in (("joining_date", start, "The proposed start date cannot be in the past."),
                              ("response_deadline", deadline, "The response deadline cannot be in the past.")):
        if key in values and day is not None and day < floor and day != _as_day(getattr(offer, key, None)):
            errors[key] = message
    if "response_deadline" not in errors and start and deadline and deadline > start             and ("joining_date" in values or "response_deadline" in values):
        errors["response_deadline"] = "The response deadline must be on or before the proposed start date."
    raise_if_errors(errors)


def create_offer(db: Session, data: OfferCreate, organization_id: Optional[int] = None, actor=None) -> RecruitmentOffer:
    safe = data.model_dump(exclude_unset=True)
    from app.modules.hr import recruitment_documents
    recruitment_documents.json_safe(safe)
    recruitment_documents.check_offer_fields(db, safe, organization_id)
    _check_offer_dates(safe)
    if safe.get("status") is None:
        safe.pop("status", None)
    elif safe["status"] not in (OfferStatus.DRAFT, OfferStatus.PENDING):
        raise BadRequestException("A new offer starts as Draft or Pending.")
    _check_offer_candidate(db, safe.get("candidate_id"), organization_id)
    _apply_employment_type(db, safe, organization_id)
    _apply_offer_type(db, safe, organization_id)
    safe = _apply_offer_pay_rules(db, safe, organization_id)
    offer = RecruitmentOffer(**safe)
    offer.created_by = getattr(actor, "id", None)
    if organization_id:
        offer.organization_id = organization_id
    db.add(offer)
    db.commit()
    db.refresh(offer)
    if offer.candidate_id:
        promote_offer_candidates(db, offer.organization_id, offer.candidate_id)
        db.refresh(offer)
    return offer


def get_offers(
    db: Session,
    organization_id: Optional[int] = None,
    page: int = 1,
    per_page: int = 20,
    candidate_id: Optional[int] = None,
    status: Optional[OfferStatus] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(RecruitmentOffer)

    if organization_id:
        query = query.filter(RecruitmentOffer.organization_id == organization_id)

    if candidate_id:
        query = query.filter(RecruitmentOffer.candidate_id == candidate_id)

    if status:
        query = query.filter(RecruitmentOffer.status == status)

    total = query.count()
    items = query.order_by(RecruitmentOffer.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page,
        "items": items,
    }


def get_offer_by_id(db: Session, offer_id: int, organization_id: Optional[int] = None) -> RecruitmentOffer:
    filter_args = [RecruitmentOffer.id == offer_id]
    if organization_id:
        filter_args.append(RecruitmentOffer.organization_id == organization_id)
    offer = db.query(RecruitmentOffer).filter(*filter_args).first()
    if not offer:
        raise NotFoundException("RecruitmentOffer", offer_id)
    return offer


def update_offer(db: Session, offer_id: int, data: OfferUpdate, organization_id: Optional[int] = None, actor=None) -> RecruitmentOffer:
    offer = get_offer_by_id(db, offer_id, organization_id)
    update_data = data.model_dump(exclude_unset=True)
    for required in ("candidate_name", "position", "status", "remuneration_type"):
        if required in update_data and update_data[required] is None:
            update_data.pop(required)
    if offer.status in (OfferStatus.ACCEPTED, OfferStatus.REJECTED, OfferStatus.WITHDRAWN, OfferStatus.EXPIRED):
        raise BadRequestException(f"A {offer.status.value} offer can no longer be edited.")
    if offer.issued_at is not None:
        raise BadRequestException("This offer's letter was issued. Use Amend to change its terms.")
    if "status" in update_data and update_data["status"] not in _EDITABLE_OFFER_STATUSES:
        raise BadRequestException("Use Accept, Reject or Withdraw to close an offer.")
    if update_data.get("status") == OfferStatus.APPROVED and offer.status != OfferStatus.APPROVED:
        raise BadRequestException("Approve the offer with the Approve action (someone other than its author).")
    from app.modules.hr import recruitment_documents
    recruitment_documents.json_safe(update_data)
    recruitment_documents.check_offer_fields(db, update_data, organization_id, offer)
    _check_offer_dates(update_data, offer)
    terms_changed = bool(set(update_data) - {"notes", "status"})
    if "candidate_id" in update_data:
        _check_offer_candidate(db, update_data["candidate_id"], organization_id)
    if "work_country" in update_data and "currency" not in update_data:
        update_data["currency"] = None                      # a new work country brings its own currency unless one is given
    _apply_employment_type(db, update_data, organization_id, offer)
    _apply_offer_type(db, update_data, organization_id)
    update_data = _apply_offer_pay_rules(db, update_data, organization_id, offer)
    if terms_changed and offer.document_id:
        # An unissued letter is a snapshot of the old offer terms. Retire it before editing so the
        # newly approved offer can generate a fresh document instead of hitting the in-progress guard.
        from app.modules.doc_templates import service as doc_service
        from app.modules.doc_templates.models import GeneratedDocument
        previous_letter = db.get(GeneratedDocument, offer.document_id)
        if previous_letter and previous_letter.status in ("ISSUED", "ACKNOWLEDGED", "EXECUTED", "DECLINED", "EXPIRED"):
            raise BadRequestException("This offer letter has already been issued. Use Amend to change its terms.")
        if previous_letter and previous_letter.status in ("RENDERED_DRAFT", "PENDING_APPROVAL", "HUMAN_APPROVED"):
            doc_service.cancel(db, previous_letter, actor, "Offer terms changed; generate a new letter after re-approval.",
                               system_trigger="recruitment_offer.updated")
        offer.document_id = None
    if offer.status == OfferStatus.APPROVED and terms_changed:
        offer.status, offer.approved_by, offer.approved_at = OfferStatus.DRAFT, None, None   # changed terms need a new approval
    if terms_changed:
        prior_approvals = db.query(RecruitmentOfferApproval).filter(
            RecruitmentOfferApproval.offer_id == offer.id,
            RecruitmentOfferApproval.approval_status == "approved",
        ).all()
        for approval in prior_approvals:
            approval.approval_status = "superseded"
    for field, value in update_data.items():
        setattr(offer, field, value)
    db.commit()
    db.refresh(offer)
    return offer


def _cancel_unsent_letter(db: Session, offer: RecruitmentOffer, reason: str, trigger: str) -> None:
    """An offer that ends before it was sent takes its prepared letter with it (it could still be issued otherwise)."""
    if not offer.document_id:
        return
    from app.modules.doc_templates import service as doc_service
    from app.modules.doc_templates.models import GeneratedDocument
    letter = db.get(GeneratedDocument, offer.document_id)
    if letter is None:
        return
    if letter.status in ("ISSUED", "ACKNOWLEDGED", "EXECUTED"):
        raise BadRequestException("This offer's letter was already sent. Withdraw the offer with a withdrawal notice.")
    if letter.status in ("RENDERED_DRAFT", "PENDING_APPROVAL", "HUMAN_APPROVED"):
        doc_service.cancel(db, letter, None, reason, system_trigger=trigger)


def delete_offer(db: Session, offer_id: int, organization_id: Optional[int] = None) -> None:
    offer = get_offer_by_id(db, offer_id, organization_id)
    if offer.issued_at is not None or offer.status == OfferStatus.ACCEPTED:
        raise BadRequestException("This offer was sent to the candidate, so it is kept as a record. Withdraw it instead.")
    _cancel_unsent_letter(db, offer, "The offer was deleted before it was sent.", "recruitment_offer.deleted")
    offer.status = OfferStatus.WITHDRAWN                # no longer live: its candidate goes back to Interview
    release_candidate_after_offer(db, offer)

    # Offer approvals are a direct child of the offer. Deleting the parent without removing them violates the FK
    # constraint, and the relationship cascade keeps this safe for future deletes as well.
    approval_filter = [RecruitmentOfferApproval.offer_id == offer.id]
    if organization_id:
        approval_filter.append(RecruitmentOfferApproval.organization_id == organization_id)

    approvals = db.query(RecruitmentOfferApproval).filter(*approval_filter).all()
    for approval in approvals:
        db.delete(approval)

    db.delete(offer)
    db.commit()


def send_offer(db: Session, offer_id: int, organization_id: Optional[int] = None) -> RecruitmentOffer:
    """Retired: offers are issued as engine documents (POST /hr/recruitment/offers/{id}/letter, then /letter/issue)."""
    raise HTTPException(410, {"code": "OFFER_LETTER_THROUGH_DOCUMENTS",
                              "message": "Offer letters are now generated, approved and issued as documents. Use Generate letter."})


def _legacy_send_offer(db: Session, offer_id: int, organization_id: Optional[int] = None) -> RecruitmentOffer:
    """Kept for reference only: the pre-engine plain e-mail. Not routed."""
    offer = get_offer_by_id(db, offer_id, organization_id)
    if offer.status not in (OfferStatus.DRAFT, OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED):
        raise BadRequestException(f"A {offer.status.value} offer cannot be sent.")
    if offer.salary is None:
        raise BadRequestException("Add the remuneration amount before sending the offer.")
    if offer.status == OfferStatus.DRAFT:
        offer.status = OfferStatus.PENDING
    db.commit()
    db.refresh(offer)
    if offer.candidate_id:
        cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == offer.candidate_id).first()
        if cand is not None and cand.status in (RecruitmentCandidateStatus.APPLIED, RecruitmentCandidateStatus.SCREENING,
                                                RecruitmentCandidateStatus.INTERVIEW):
            cand.status = RecruitmentCandidateStatus.OFFER
            db.commit()
    offer.email_sent = notify.send_offer(db, offer)
    return offer


def accept_offer(db: Session, offer_id: int, organization_id: Optional[int] = None, _from_engine: bool = False) -> RecruitmentOffer:
    offer = get_offer_by_id(db, offer_id, organization_id)
    if offer.document_id and not _from_engine:
        raise BadRequestException("The candidate accepts this offer by signing the letter through their secure link.")
    if offer.status not in (OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED):
        raise BadRequestException("Send the offer before recording the candidate's answer.")
    if not _from_engine and offer.issued_at is None and not offer.approved_by:
        raise BadRequestException("Approve and send the offer before recording the candidate's answer.")
    offer.status = OfferStatus.ACCEPTED
    db.commit()
    db.refresh(offer)

    if offer.candidate_id:
        candidate = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == offer.candidate_id).first()
        if candidate:
            if candidate.status != RecruitmentCandidateStatus.HIRED:
                candidate.status = RecruitmentCandidateStatus.HIRED
                db.commit()
                db.refresh(candidate)
            from app.modules.hr import onboarding_flow
            with onboarding_flow.invite_deferred():       # the link goes out in the one offer-accepted e-mail below
                _handle_candidate_hired(db, candidate, candidate.organization_id)

    notify.notify_offer_outcome(db, offer, accepted=True)
    if not _from_engine:
        # an e-signed letter: recruitment_documents.on_offer_executed sends it once the acceptance record exists
        from app.modules.hr import onboarding_flow
        onboarding_flow.send_offer_accepted_welcome(db, offer)
    return offer


LIVE_OFFER_STATUSES = (OfferStatus.DRAFT, OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED,
                       OfferStatus.ACCEPTED)


def release_candidate_after_offer(db: Session, offer: RecruitmentOffer) -> bool:
    """An offer that ended without a hire (declined, expired, withdrawn or rejected) puts its candidate back in the
    pipeline at Interview, so HR can make a new offer or reject them, and the pipeline and hiring numbers stay true.
    Only a candidate still at Offer with no other live offer moves; a hired or rejected candidate is never touched.
    The caller commits. True when the candidate moved."""
    if not offer.candidate_id:
        return False
    cand = db.get(RecruitmentCandidate, offer.candidate_id)
    if cand is None or cand.organization_id != offer.organization_id or cand.status != RecruitmentCandidateStatus.OFFER:
        return False
    other = (db.query(RecruitmentOffer.id)
             .filter(RecruitmentOffer.candidate_id == cand.id, RecruitmentOffer.id != offer.id,
                     RecruitmentOffer.organization_id == offer.organization_id,
                     RecruitmentOffer.status.in_(LIVE_OFFER_STATUSES))
             .first())
    if other is not None:
        return False                                   # another offer (an amendment, a re-offer) is still live
    cand.status = RecruitmentCandidateStatus.INTERVIEW
    logger.info("candidate %s back at Interview: offer %s ended as %s", cand.id, offer.id,
                getattr(offer.status, "value", offer.status))
    return True


def reject_offer(db: Session, offer_id: int, organization_id: Optional[int] = None) -> RecruitmentOffer:
    offer = get_offer_by_id(db, offer_id, organization_id)
    if offer.document_id:
        raise BadRequestException("The candidate declines this offer through their secure link. To withdraw it, use Withdraw.")
    if offer.status not in (OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED):
        raise BadRequestException("Only a sent offer can be declined. Withdraw a draft instead.")
    offer.status = OfferStatus.REJECTED
    release_candidate_after_offer(db, offer)
    db.commit()
    db.refresh(offer)
    notify.notify_offer_outcome(db, offer, accepted=False)
    return offer


def withdraw_offer(db: Session, offer_id: int, organization_id: Optional[int] = None) -> RecruitmentOffer:
    offer = get_offer_by_id(db, offer_id, organization_id)
    if offer.issued_at is not None:
        raise BadRequestException("This offer's letter was issued. Withdraw it with a withdrawal notice (reason and approval required).")
    if offer.status not in (OfferStatus.DRAFT, OfferStatus.PENDING, OfferStatus.APPROVED, OfferStatus.COUNTERED):
        raise BadRequestException("Offer cannot be withdrawn in its current status")
    _cancel_unsent_letter(db, offer, "The offer was withdrawn before it was sent.", "recruitment_offer.withdrawn")
    offer.status = OfferStatus.WITHDRAWN
    release_candidate_after_offer(db, offer)
    db.commit()
    db.refresh(offer)
    return offer


# ════════════════════════════════════════════════════════════════════════════
# DOCUMENTS
# ════════════════════════════════════════════════════════════════════════════

def create_document(db: Session, data: DocumentCreate, file_path: str, organization_id: Optional[int] = None) -> RecruitmentDocument:
    doc = RecruitmentDocument(
        candidate_id=data.candidate_id,
        document_type=data.document_type,
        file_path=file_path,
        file_name=data.file_name,
        file_size=data.file_size,
    )
    if organization_id:
        doc.organization_id = organization_id
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def get_candidate_documents(db: Session, candidate_id: int, organization_id: Optional[int] = None) -> list[RecruitmentDocument]:
    filter_args = [RecruitmentDocument.candidate_id == candidate_id]
    if organization_id:
        filter_args.append(RecruitmentDocument.organization_id == organization_id)
    return db.query(RecruitmentDocument).filter(*filter_args).all()


def delete_document(db: Session, document_id: int, organization_id: Optional[int] = None) -> None:
    filter_args = [RecruitmentDocument.id == document_id]
    if organization_id:
        filter_args.append(RecruitmentDocument.organization_id == organization_id)
    doc = db.query(RecruitmentDocument).filter(*filter_args).first()
    if not doc:
        raise NotFoundException("RecruitmentDocument", document_id)
    path, org_id = doc.file_path, doc.organization_id
    db.delete(doc)
    db.commit()
    _remove_stored_files(db, [path], org_id)


# ════════════════════════════════════════════════════════════════════════════
# APPLICATIONS
# ════════════════════════════════════════════════════════════════════════════

def get_applications(db: Session, organization_id: Optional[int] = None,
                     candidate_id: Optional[int] = None,
                     requisition_id: Optional[int] = None,
                     page: Optional[int] = None, per_page: Optional[int] = None):
    """Applications of the organization: the plain list (unordered, as before; capped) without page/per_page, else a
    page dict ordered newest first."""
    from app.core.pagination import legacy_list, page_of, wants_page
    query = db.query(RecruitmentApplication)
    if organization_id:
        query = query.filter(RecruitmentApplication.organization_id == organization_id)
    if candidate_id:
        query = query.filter(RecruitmentApplication.candidate_id == candidate_id)
    if requisition_id:
        query = query.filter(RecruitmentApplication.requisition_id == requisition_id)
    if wants_page(page, per_page):
        return page_of(query.order_by(RecruitmentApplication.id.desc()), page, per_page)
    return legacy_list(query, "/hr/recruitment/applications")


# ════════════════════════════════════════════════════════════════════════════
# INTERVIEW FEEDBACK
# ════════════════════════════════════════════════════════════════════════════

def get_interview_feedback_list(db: Session, interview_id: int, organization_id: Optional[int] = None) -> list[RecruitmentInterviewFeedback]:
    filter_args = [RecruitmentInterviewFeedback.interview_id == interview_id]
    if organization_id:
        filter_args.append(RecruitmentInterviewFeedback.organization_id == organization_id)
    return db.query(RecruitmentInterviewFeedback).filter(*filter_args).all()


# ════════════════════════════════════════════════════════════════════════════
# OFFER APPROVALS
# ════════════════════════════════════════════════════════════════════════════

def get_offer_approvals(db: Session, offer_id: int, organization_id: Optional[int] = None) -> list[RecruitmentOfferApproval]:
    filter_args = [RecruitmentOfferApproval.offer_id == offer_id]
    if organization_id:
        filter_args.append(RecruitmentOfferApproval.organization_id == organization_id)
    return db.query(RecruitmentOfferApproval).filter(*filter_args).all()


# ════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ════════════════════════════════════════════════════════════════════════════

