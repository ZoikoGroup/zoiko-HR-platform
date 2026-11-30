"""
modules/hr/performance_cycles.py
--------------------------------
Performance → Reviews & Appraisals, and the employee's My Performance.

* Review cycles: HR launches a cycle (annual, mid-year, quarterly …) for everyone, some departments or chosen people. Each
  person gets an appraisal (reviewer = their reporting manager) that moves through the existing appraisal flow in
  performance_documents: self-assessment → manager assessment → calibration (when the organisation requires it) → final.
  The cycle shows where everyone is; people are notified at each step.
* My Performance (/hr/me/performance/…): everything about the signed-in person — goals (update progress, add their own),
  appraisals with the stage they are at and what they have to do, probation reviews, improvement plans (comment while it
  runs), feedback received and earlier reviews.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin, get_current_user
from app.database import get_db
from app.modules.hr import performance_access as PA

KINDS = ("annual", "mid_year", "quarterly", "other")
STAGES = ("self_review", "manager_review", "calibration", "finalise", "completed")
STAGE_LABELS = {"self_review": "Self-assessment", "manager_review": "Manager assessment", "calibration": "Calibration",
                "finalise": "Ready to finalise", "completed": "Completed"}
PIP_VISIBLE = ("ACTIVE", "EXTENDED", "COMPLETED_SUCCESSFUL", "COMPLETED_UNSUCCESSFUL")


def _name(e) -> str:
    if e is None:
        return ""
    return (f"{e.first_name or ''} {e.last_name or ''}".strip()) or e.email or f"#{e.id}"


def calibration_required(db, org_id: int) -> bool:
    from app.modules.hr import work_settings
    try:
        return bool(work_settings.get(db, org_id, "performance.calibration_required"))
    except Exception:
        return False


def stage_of(a, calibration: bool = False) -> str:
    if a.finalised_at:
        return "completed"
    if a.manager_submitted_at:
        return "calibration" if calibration and not a.calibrated_at else "finalise"
    if a.self_submitted_at:
        return "manager_review"
    return "self_review"


def _notify(db, org_id, ids, event, title=None, link=None):
    from app.modules.hr.hr_notifications import notify_employee
    ids = sorted({i for i in (ids or []) if i})
    if ids:
        notify_employee(db, org_id, ids, event, title=title, link=link)


# ── review cycles ────────────────────────────────────────────────────────────────────────────────────────────────────

class Audience(BaseModel):
    type: str = "all"                                   # all | departments | employees
    ids: list[int] = []


class CycleIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=50)
    kind: str = "annual"
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    self_review_due: Optional[date] = None
    manager_review_due: Optional[date] = None
    audience: Audience = Audience()


def _audience_people(db, org_id: int, aud: Audience) -> list:
    from app.modules.employee.models import Employee
    from app.modules.employee.ownership import WORKING_STATUSES
    q = db.query(Employee).filter(Employee.organization_id == org_id, Employee.status.in_(list(WORKING_STATUSES)))
    if aud.type == "departments":
        if not aud.ids:
            raise HTTPException(400, "Choose at least one department.")
        q = q.filter(Employee.department_id.in_(aud.ids))
    elif aud.type == "employees":
        if not aud.ids:
            raise HTTPException(400, "Choose at least one person.")
        q = q.filter(Employee.id.in_(aud.ids))
    elif aud.type != "all":
        raise HTTPException(400, "Choose who the cycle is for.")
    return q.order_by(Employee.first_name, Employee.last_name).all()


def launch_cycle(db, actor, body: CycleIn) -> dict:
    from app.modules.hr.models import Appraisal, AppraisalStatus, PerformanceCycle
    org = actor.organization_id
    name = " ".join(body.name.split())
    if body.kind not in KINDS:
        raise HTTPException(400, "Choose the kind of cycle.")
    if body.period_start and body.period_end and body.period_end < body.period_start:
        raise HTTPException(400, "The period cannot end before it starts.")
    if body.self_review_due and body.manager_review_due and body.manager_review_due < body.self_review_due:
        raise HTTPException(400, "Manager assessments cannot be due before self-assessments.")
    if db.query(PerformanceCycle.id).filter(PerformanceCycle.organization_id == org,
                                            func.lower(PerformanceCycle.name) == name.lower()).first():
        raise HTTPException(409, f"A cycle named “{name}” already exists.")
    people = _audience_people(db, org, body.audience)
    if not people:
        raise HTTPException(400, "Nobody working in your organisation matches this audience.")
    cycle = PerformanceCycle(organization_id=org, name=name, kind=body.kind, period_start=body.period_start,
                             period_end=body.period_end, self_review_due=body.self_review_due,
                             manager_review_due=body.manager_review_due, status="active", created_by=actor.id)
    db.add(cycle)
    db.flush()
    taken = {e for (e,) in db.query(Appraisal.employee_id).filter(Appraisal.organization_id == org,
                                                                  func.lower(Appraisal.cycle) == name.lower())}
    created, skipped, reviewers = [], [], set()
    for e in people:
        if e.id in taken:
            skipped.append(e.id)
            continue
        reviewer = e.reporting_manager_id if e.reporting_manager_id and e.reporting_manager_id != e.id else None
        db.add(Appraisal(organization_id=org, employee_id=e.id, reviewer_id=reviewer, hr_reviewer_id=actor.id,
                         admin_reviewer_id=actor.id, cycle=name, cycle_id=cycle.id, status=AppraisalStatus.DRAFT))
        created.append(e.id)
        if reviewer:
            reviewers.add(reviewer)
    db.commit()
    _notify(db, org, created, "performance.self_review_open", title=name, link="/employee/performance")
    _notify(db, org, reviewers, "performance.reviews_to_do", title=name, link="/zoiko-hr/performance/reviews")
    return {"cycle": cycle_out(db, cycle, actor), "created": len(created), "skipped": len(skipped)}


def _cycle_appraisals(db, cycle, actor):
    from app.modules.hr.models import Appraisal
    q = db.query(Appraisal).filter(Appraisal.organization_id == cycle.organization_id, Appraisal.cycle_id == cycle.id)
    ids = PA.visible_ids(db, actor)
    rows = q.all()
    if ids is not None:
        rows = [a for a in rows if a.employee_id in ids or a.reviewer_id == actor.id]
    return rows


def cycle_out(db, cycle, actor, rows=None) -> dict:
    rows = rows if rows is not None else _cycle_appraisals(db, cycle, actor)
    calib = calibration_required(db, cycle.organization_id)
    counts = {s: 0 for s in STAGES}
    for a in rows:
        counts[stage_of(a, calib)] += 1
    total = len(rows)
    return {"id": cycle.id, "name": cycle.name, "kind": cycle.kind, "status": cycle.status,
            "period_start": cycle.period_start, "period_end": cycle.period_end,
            "self_review_due": cycle.self_review_due, "manager_review_due": cycle.manager_review_due,
            "created_at": cycle.created_at, "closed_at": cycle.closed_at, "total": total, "stages": counts,
            "completed_pct": round(counts["completed"] * 100 / total) if total else 0}


def appraisal_row(db, a, people: dict, calib: bool, actor) -> dict:
    emp, rev = people.get(a.employee_id), people.get(a.reviewer_id)
    stage = stage_of(a, calib)
    dept = getattr(getattr(emp, "department", None), "name", None) if emp else None
    me = actor.id
    can_assess = a.employee_id != me and (PA.can_manage(db, actor, a.employee_id) or a.reviewer_id == me)
    # The employee sees the manager's assessment and the outcome only when the review is final — same rule as My Performance.
    hidden = a.employee_id == me and not PA.is_hr(actor) and stage != "completed"
    return {
        "id": a.id, "employee_id": a.employee_id, "employee_name": _name(emp), "department": dept,
        "reviewer_id": a.reviewer_id, "reviewer_name": _name(rev) if rev else None, "cycle": a.cycle, "cycle_id": a.cycle_id,
        "stage": stage, "stage_label": STAGE_LABELS[stage],
        "self_submitted_at": a.self_submitted_at, "manager_submitted_at": a.manager_submitted_at,
        "calibrated_at": a.calibrated_at, "finalised_at": a.finalised_at,
        "self_assessment": a.self_assessment, "manager_assessment": None if hidden else a.manager_assessment,
        "overall_rating_label": None if hidden else a.overall_rating_label, "manager_summary": None if hidden else a.manager_summary,
        "development_priorities": [] if hidden else a.development_priorities or [], "employee_comments": a.employee_comments,
        "final_score": None if hidden else a.final_score, "salary_hike": None if hidden else a.salary_hike,
        "recommendation": None if hidden else a.recommendation,
        "can_assess": bool(can_assess and stage in ("self_review", "manager_review")),
        "can_calibrate": bool(stage == "calibration" and me not in ((a.manager_assessment or {}).get("by"), a.employee_id)
                              and (PA.is_hr(actor) or a.employee_id in PA.chain_ids(db, actor))),
        "can_finalise": bool(stage == "finalise" and a.employee_id != me and (PA.can_manage(db, actor, a.employee_id) or a.reviewer_id == me)),
    }


def _people(db, ids):
    from app.modules.employee.models import Employee
    ids = {i for i in ids if i}
    return {e.id: e for e in db.query(Employee).filter(Employee.id.in_(ids or [0]))}


router = APIRouter(prefix="/hr/performance-cycles", tags=["Performance cycles"])


def _cycle(db, actor, cycle_id: int):
    from app.modules.hr.models import PerformanceCycle
    c = db.query(PerformanceCycle).filter(PerformanceCycle.id == cycle_id,
                                          PerformanceCycle.organization_id == actor.organization_id).first()
    if c is None:
        raise HTTPException(404, "Review cycle not found.")
    return c


@router.get("")
def list_cycles(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """HR: every cycle. A manager: the cycles their team is in. Others: cycles they are in, with only their own outcome once final."""
    from app.modules.hr.models import PerformanceCycle
    cycles = (db.query(PerformanceCycle).filter(PerformanceCycle.organization_id == user.organization_id)
              .order_by(PerformanceCycle.status.asc(), PerformanceCycle.created_at.desc()).all())
    out = []
    for c in cycles:
        item = cycle_out(db, c, user)
        if PA.is_hr(user) or item["total"]:
            out.append(item)
    return {"items": out, "can_launch": PA.is_hr(user)}


@router.post("", status_code=201)
def create_cycle(body: CycleIn, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return launch_cycle(db, user, body)


@router.get("/{cycle_id}")
def get_cycle(cycle_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    c = _cycle(db, user, cycle_id)
    rows = _cycle_appraisals(db, c, user)
    if not PA.is_hr(user) and not rows:
        raise HTTPException(404, "Review cycle not found.")
    calib = calibration_required(db, user.organization_id)
    people = _people(db, [a.employee_id for a in rows] + [a.reviewer_id for a in rows])
    items = sorted((appraisal_row(db, a, people, calib, user) for a in rows), key=lambda r: (STAGES.index(r["stage"]), r["employee_name"].lower()))
    return {**cycle_out(db, c, user, rows), "appraisals": items, "calibration_required": calib}


@router.post("/{cycle_id}/close")
def close_cycle(cycle_id: int, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    c = _cycle(db, user, cycle_id)
    c.status, c.closed_at = "closed", datetime.utcnow()
    db.commit()
    return cycle_out(db, c, user)


@router.post("/{cycle_id}/remind")
def remind(cycle_id: int, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    """Remind whoever has a step to do: employees with a self-assessment to write, reviewers with assessments to give."""
    c = _cycle(db, user, cycle_id)
    if c.status != "active":
        raise HTTPException(409, "This cycle is closed.")
    rows = _cycle_appraisals(db, c, user)
    calib = calibration_required(db, user.organization_id)
    selfs = [a.employee_id for a in rows if stage_of(a, calib) == "self_review"]
    managers = [a.reviewer_id for a in rows if stage_of(a, calib) == "manager_review"]
    _notify(db, user.organization_id, selfs, "performance.self_review_open", title=c.name, link="/employee/performance")
    _notify(db, user.organization_id, managers, "performance.reviews_to_do", title=c.name, link="/zoiko-hr/performance/reviews")
    return {"reminded_employees": len(set(selfs)), "reminded_reviewers": len({m for m in managers if m})}


# ── My Performance ───────────────────────────────────────────────────────────────────────────────────────────────────

me_router = APIRouter(prefix="/hr/me/performance", tags=["My performance"])


def _goal_out(g) -> dict:
    return {"id": g.id, "title": g.title, "description": g.description, "goal_type": g.goal_type, "quarter": g.quarter,
            "year": g.year, "progress": g.progress or 0, "status": getattr(g.status, "value", g.status), "due_date": g.due_date,
            "updated_at": g.updated_at}


@me_router.get("/overview")
def my_overview(db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.modules.hr.models import (Appraisal, PerformanceFeedback, PerformanceGoal, PerformanceImprovementPlan,
                                       PerformanceReview, ProbationReview)
    org, me = user.organization_id, user.id
    calib = calibration_required(db, org)
    goals = db.query(PerformanceGoal).filter(PerformanceGoal.organization_id == org, PerformanceGoal.employee_id == me) \
        .order_by(PerformanceGoal.due_date.is_(None), PerformanceGoal.due_date, PerformanceGoal.id).all()
    apps = db.query(Appraisal).filter(Appraisal.organization_id == org, Appraisal.employee_id == me).order_by(Appraisal.id.desc()).all()
    people = _people(db, [a.reviewer_id for a in apps])
    appraisals = []
    for a in apps:
        stage = stage_of(a, calib)
        final = stage == "completed"
        appraisals.append({
            "id": a.id, "cycle": a.cycle, "stage": stage, "stage_label": STAGE_LABELS[stage],
            "reviewer_name": _name(people.get(a.reviewer_id)) if a.reviewer_id else None,
            "self_assessment": a.self_assessment, "self_submitted_at": a.self_submitted_at,
            "employee_comments": a.employee_comments, "finalised_at": a.finalised_at,
            "action": "self_review" if stage == "self_review" else None,
            # the manager's assessment and the outcome are shared with the employee when the appraisal is final
            "overall_rating_label": a.overall_rating_label if final else None,
            "manager_summary": a.manager_summary if final else None,
            "development_priorities": (a.development_priorities or []) if final else [],
            "goals_assessment": (a.goals_assessment or []) if final else [],
            "final_score": a.final_score if final else None, "salary_hike": a.salary_hike if final else None,
            "recommendation": a.recommendation if final else None, "document_id": a.document_id if final else None,
        })
    probation = db.query(ProbationReview).filter(ProbationReview.organization_id == org, ProbationReview.employee_id == me,
                                                 ProbationReview.status.in_(("SUBMITTED", "ISSUED"))).order_by(ProbationReview.id.desc()).all()
    pips = db.query(PerformanceImprovementPlan).filter(PerformanceImprovementPlan.organization_id == org,
                                                       PerformanceImprovementPlan.employee_id == me,
                                                       PerformanceImprovementPlan.status.in_(PIP_VISIBLE)).order_by(PerformanceImprovementPlan.id.desc()).all()
    feedback = db.query(PerformanceFeedback).filter(PerformanceFeedback.organization_id == org, PerformanceFeedback.employee_id == me) \
        .order_by(PerformanceFeedback.submitted_at.desc()).limit(50).all()
    fb_people = _people(db, [f.reviewer_id for f in feedback])
    reviews = db.query(PerformanceReview).filter(PerformanceReview.organization_id == org, PerformanceReview.employee_id == me) \
        .order_by(PerformanceReview.id.desc()).limit(20).all()
    open_goals = [g for g in goals if getattr(g.status, "value", g.status) != "completed"]
    return {
        "summary": {
            "goals": len(goals), "goals_completed": len(goals) - len(open_goals),
            "avg_progress": round(sum((g.progress or 0) for g in open_goals) / len(open_goals)) if open_goals else None,
            "to_do": sum(1 for a in appraisals if a["action"]) + sum(1 for r in probation if r.status == "SUBMITTED")
                     + sum(1 for p in pips if p.status in ("ACTIVE", "EXTENDED") and not p.employee_comments),
            "latest_rating": next((a["overall_rating_label"] for a in appraisals if a["overall_rating_label"]), None),
        },
        "goals": [_goal_out(g) for g in goals],
        "appraisals": appraisals,
        "probation_reviews": [{"id": r.id, "review_number": r.review_number, "held_on": r.held_on, "status": r.status,
                               "strengths": r.strengths, "concerns": r.concerns, "support_agreed": r.support_agreed,
                               "recommendation": r.recommendation, "objectives_progress": r.objectives_progress or [],
                               "employee_comments": r.employee_comments, "can_comment": r.status == "SUBMITTED"} for r in probation],
        "pips": [{"id": p.id, "status": p.status, "start_date": p.start_date, "end_date": p.end_date, "objectives": p.objectives or [],
                  "support": p.support or [], "review_dates": p.review_dates or [], "outcomes_log": p.outcomes_log or [],
                  "employee_comments": p.employee_comments, "outcome": p.outcome,
                  "can_comment": p.status in ("ACTIVE", "EXTENDED")} for p in pips],
        "feedback": [{"id": f.id, "type": f.feedback_type, "rating": f.rating, "comments": f.comments, "strengths": f.strengths,
                      "improvements": f.improvements, "submitted_at": f.submitted_at,
                      "from": _name(fb_people.get(f.reviewer_id)) if f.reviewer_id else None} for f in feedback],
        "reviews": [{"id": r.id, "cycle": r.cycle, "rating": r.rating, "comments": r.comments,
                     "status": getattr(r.status, "value", r.status), "reviewed_at": r.reviewed_at} for r in reviews],
    }


class GoalIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    description: Optional[str] = Field(None, max_length=4000)
    due_date: Optional[date] = None
    quarter: Optional[str] = Field(None, max_length=20)
    year: Optional[int] = Field(None, ge=2000, le=2100)


class ProgressIn(BaseModel):
    progress: int = Field(..., ge=0, le=100)
    status: Optional[str] = None


@me_router.post("/goals", status_code=201)
def add_my_goal(body: GoalIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """An employee adds a goal of their own; their manager is told."""
    from app.modules.hr.models import GoalStatus, PerformanceGoal
    g = PerformanceGoal(organization_id=user.organization_id, employee_id=user.id, title=body.title.strip(),
                        description=(body.description or "").strip() or None, due_date=body.due_date, quarter=body.quarter,
                        year=body.year, progress=0, status=GoalStatus.NOT_STARTED, goal_type="okr")
    db.add(g)
    db.commit()
    db.refresh(g)
    _notify(db, user.organization_id, [getattr(user, "reporting_manager_id", None)], "performance.goal_added",
            title=f"{_name(user)}: {g.title}", link="/zoiko-hr/performance/goals")
    return _goal_out(g)


@me_router.put("/goals/{goal_id}/progress")
def update_my_goal(goal_id: int, body: ProgressIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """The person updates the progress (and on track / at risk / done) of their own goal — nothing else of it."""
    from app.modules.hr.models import GoalStatus, PerformanceGoal
    g = db.query(PerformanceGoal).filter(PerformanceGoal.id == goal_id, PerformanceGoal.organization_id == user.organization_id,
                                         PerformanceGoal.employee_id == user.id).first()
    if g is None:
        raise HTTPException(404, "Goal not found.")
    g.progress = body.progress
    if body.status:
        try:
            g.status = GoalStatus(body.status)
        except ValueError:
            raise HTTPException(400, "Choose a valid status.")
    elif body.progress >= 100:
        g.status = GoalStatus.COMPLETED
    elif body.progress > 0 and getattr(g.status, "value", g.status) == "not_started":
        g.status = GoalStatus.ON_TRACK
    db.commit()
    db.refresh(g)
    return _goal_out(g)


class CommentIn(BaseModel):
    comments: str = Field(..., min_length=2, max_length=4000)


@me_router.post("/pips/{pip_id}/comments")
def comment_on_my_pip(pip_id: int, body: CommentIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """The employee's own response to their improvement plan, while it runs; the manager and HR owner are told."""
    from app.modules.hr.models import PerformanceImprovementPlan
    p = db.query(PerformanceImprovementPlan).filter(PerformanceImprovementPlan.id == pip_id,
                                                    PerformanceImprovementPlan.organization_id == user.organization_id,
                                                    PerformanceImprovementPlan.employee_id == user.id).first()
    if p is None or p.status not in PIP_VISIBLE:
        raise HTTPException(404, "Plan not found.")
    if p.status not in ("ACTIVE", "EXTENDED"):
        raise HTTPException(409, "This plan has ended; comments are closed.")
    p.employee_comments = body.comments.strip()
    db.commit()
    _notify(db, user.organization_id, [p.manager_id, p.hr_owner_id], "performance.pip_comment", title=_name(user),
            link="/zoiko-hr/performance/probation")
    return {"id": p.id, "employee_comments": p.employee_comments}
