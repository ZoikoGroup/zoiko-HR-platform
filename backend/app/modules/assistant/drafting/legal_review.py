"""D9 / IMP-07 / D-10: the optional Legal review step ("required Legal/HR approval chain", "additional Legal review where
configured").

An organization admin chooses which draft types need Legal review and who the Legal reviewers are (HR admins or
organization admins of the same organization). For those types a draft is approved for handoff only after TWO approvals
of the same revision by two different people, at least one of them a Legal reviewer. Every existing rule still applies:
neither approver may be the requester or the last editor, any rejection ends the draft, and an edit supersedes every
approval. With no Legal reviewer named, such a draft cannot complete approval (fail closed).

Stored in organization_configs through the Zoiko HR adapter (adapters/zoiko_hr/draft_review_settings.py) (keys copilot.legal_review_types and copilot.legal_reviewers).
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

TYPES_KEY = "copilot.legal_review_types"
REVIEWERS_KEY = "copilot.legal_reviewers"
STAGE_REVIEW, STAGE_LEGAL = "review", "legal"
REVIEWER_ROLES = ("admin", "hr_admin")


def _split(raw) -> list[str]:
    return [p.strip() for p in str(raw or "").split(",") if p.strip()]


def _role(user) -> str:
    r = getattr(user, "role", None)
    return getattr(r, "value", r) or ""


def types_requiring(db: Session, organization_id: int) -> set[str]:
    from app.modules.assistant.adapters.zoiko_hr import draft_review_settings as store
    return set(_split(store.get(db, organization_id, TYPES_KEY)))


def required(db: Session, organization_id: int, type_id: str) -> bool:
    return type_id in types_requiring(db, organization_id)


def reviewer_ids(db: Session, organization_id: int) -> set[int]:
    """The named Legal reviewers who are still active HR admins or organization admins of this organization."""
    from app.modules.employee.models import Employee, EmployeeStatus
    from app.modules.assistant.adapters.zoiko_hr import draft_review_settings as store
    ids = {int(x) for x in _split(store.get(db, organization_id, REVIEWERS_KEY)) if x.isdigit()}
    if not ids:
        return set()
    rows = (db.query(Employee).filter(Employee.organization_id == organization_id, Employee.id.in_(ids),
                                      Employee.status == EmployeeStatus.ACTIVE).all())
    return {e.id for e in rows if _role(e) in REVIEWER_ROLES}


def approvals(db: Session, d) -> list:
    """The current (not superseded) approvals of the draft's current revision, oldest first."""
    from app.modules.assistant.models import ChatDraftDecision
    return (db.query(ChatDraftDecision)
            .filter(ChatDraftDecision.draft_id == d.id, ChatDraftDecision.decision == "approved",
                    ChatDraftDecision.superseded_at.is_(None), ChatDraftDecision.revision_id == d.current_revision_id)
            .order_by(ChatDraftDecision.id).all())


def status(db: Session, d) -> dict:
    """Where the review stands: required?, who approved at which stage, complete?, and what is still needed
    (None, "legal": a Legal reviewer's approval, or "second": a second person's approval)."""
    req = required(db, d.organization_id, d.type_id)
    got = approvals(db, d)
    people = {a.reviewer_id for a in got}
    has_legal = any((a.review_stage or STAGE_REVIEW) == STAGE_LEGAL for a in got)
    if not req:
        complete, needs = bool(got), None
    else:
        complete = len(people) >= 2 and has_legal
        needs = None if complete else ("legal" if not has_legal else "second") if got else None
    return {"required": req, "complete": complete, "needs": needs,
            "approvals": [{"reviewer_id": a.reviewer_id, "stage": a.review_stage or STAGE_REVIEW} for a in got]}


def may_approve(db: Session, d, user, st: Optional[dict] = None) -> Optional[str]:
    """None if this person's approval can count now, else a reason code. (The requester / last-editor rule is checked by
    the caller first.)"""
    st = st or status(db, d)
    if any(a["reviewer_id"] == user.id for a in st["approvals"]):
        return "ALREADY_APPROVED"                     # two approvals must come from two different people
    if st["required"] and st["needs"] == "legal" and user.id not in reviewer_ids(db, d.organization_id):
        return "LEGAL_REVIEW_REQUIRED"
    return None


def stage_for(db: Session, d, user, st: Optional[dict] = None) -> str:
    """The stage this approval fills: Legal when Legal review is required, not yet given and the person is a Legal
    reviewer; otherwise the ordinary review."""
    st = st or status(db, d)
    if st["required"] and not any(a["stage"] == STAGE_LEGAL for a in st["approvals"]) \
            and user.id in reviewer_ids(db, d.organization_id):
        return STAGE_LEGAL
    return STAGE_REVIEW


# ── settings (organization admin) ────────────────────────────────────────────────────────────────────────────────────

def settings_view(db: Session, organization_id: int) -> dict:
    from app.modules.assistant.drafting import registry
    from app.modules.employee.models import Employee, EmployeeStatus
    ids = reviewer_ids(db, organization_id)
    people = db.query(Employee).filter(Employee.organization_id == organization_id, Employee.id.in_(ids)).all() if ids else []
    staff = (db.query(Employee).filter(Employee.organization_id == organization_id,
                                       Employee.status == EmployeeStatus.ACTIVE).all())
    candidates = [{"id": e.id, "name": " ".join(x for x in (e.first_name, e.last_name) if x).strip() or None}
                  for e in sorted(staff, key=lambda e: e.id) if _role(e) in REVIEWER_ROLES]
    return {
        "candidates": candidates,                     # who may be named: active HR admins and organization admins
        "types": sorted(types_requiring(db, organization_id)),
        "reviewers": [{"id": e.id, "name": " ".join(x for x in (e.first_name, e.last_name) if x).strip() or None}
                      for e in sorted(people, key=lambda e: e.id)],
        "available_types": [{"type_id": t.type_id, "title": t.title} for t in registry.TYPES.values()
                            if t.category == registry.CATEGORY_A],
    }


def save_settings(db: Session, actor, *, types: list[str], reviewer_ids_in: list[int]) -> dict:
    """Organization admins only. Unknown or non-Category-A types and reviewers who are not active HR admins or
    organization admins of this organization are refused (422), never silently dropped."""
    from fastapi import HTTPException

    from app.modules.assistant.adapters.zoiko_hr import draft_review_settings as store
    from app.modules.assistant.drafting import registry
    from app.modules.employee.models import Employee, EmployeeStatus
    store.require_org_admin(actor)
    bad = [t for t in types if t not in registry.TYPES or registry.TYPES[t].category != registry.CATEGORY_A]
    if bad:
        raise HTTPException(422, f"Not a draft type that can be prepared: {', '.join(sorted(bad))}.")
    wanted = sorted({int(i) for i in reviewer_ids_in})
    if wanted:
        rows = (db.query(Employee).filter(Employee.organization_id == actor.organization_id, Employee.id.in_(wanted),
                                          Employee.status == EmployeeStatus.ACTIVE).all())
        ok = {e.id for e in rows if _role(e) in REVIEWER_ROLES}
        missing = [i for i in wanted if i not in ok]
        if missing:
            raise HTTPException(422, "Legal reviewers must be active HR admins or organization admins of this organization.")
    store.save(db, actor, {"legal_review_types": ",".join(sorted(set(types))),
                                   "legal_reviewers": ",".join(str(i) for i in wanted)})
    from app.modules.assistant import audit_service
    audit_service.record(db, actor.organization_id, "draft_review_settings_changed", "organization", actor.organization_id,
                         actor.id, {"types": sorted(set(types)), "reviewer_count": len(wanted)})
    db.commit()
    return settings_view(db, actor.organization_id)
