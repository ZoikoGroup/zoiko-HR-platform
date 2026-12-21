"""M6 workflow agent engine: build a plan from the record, confirm it, run it step by step, cancel it.

Nothing runs until the requester confirms. A plan is built by code (agent/registry goals), never by the model, and
holds only the steps still needed. Confirmation is bound to the plan's fingerprint and to the record as it was when
the plan was built: if the record changed, the plan is stale and a fresh one is needed. Steps that e-mail or notify
someone need their own confirmation as well.

Running: each step is checked again just before it runs (switches, still needed, its prerequisites) and runs through
the product's own service in its own transaction (those services commit by themselves). A refusal by the product
(ActionRefused) or an error ends that step only; the plan records honestly what was done. A done step is never run
again: a retry runs only what did not complete. The audit trail holds metadata only.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging

from sqlalchemy.orm import Session

from app.config import settings
from app.modules.assistant import audit_service
from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.agent import policy, registry
from app.modules.assistant.models import ChatAgentPlan, ChatAgentStep

logger = logging.getLogger(__name__)

PROPOSED, CONFIRMED, RUNNING = "proposed", "confirmed", "running"
COMPLETED, PARTIAL, FAILED, STOPPED = "completed", "partial", "failed", "stopped"
CANCELLED, EXPIRED, STALE = "cancelled", "expired", "stale"
BLOCKED = "blocked"                                        # nothing needed can run yet (each step says why)
RUNNABLE = (CONFIRMED, PARTIAL, FAILED, STOPPED)          # a retry runs only the steps that did not complete
CANCELLABLE = (PROPOSED, CONFIRMED, PARTIAL, FAILED, STOPPED)

# step states
S_PROPOSED, S_NOT_NEEDED, S_NOT_SELECTED, S_PENDING = "proposed", "not_needed", "not_selected", "pending"
S_UNAVAILABLE = "unavailable"                              # needed, but cannot run yet; not selectable
S_DONE, S_SKIPPED, S_REFUSED, S_FAILED, S_BLOCKED, S_NOT_RUN = "done", "skipped", "refused", "failed", "blocked", "not_run"
SATISFIED = (S_DONE, S_SKIPPED, S_NOT_NEEDED)              # a prerequisite in one of these is met
TO_RUN = (S_PENDING, S_REFUSED, S_FAILED, S_BLOCKED, S_NOT_RUN)


class AgentError(Exception):
    def __init__(self, status: int, code: str, message: str = "", fields: list[str] | None = None):
        super().__init__(code)
        self.status, self.code, self.message, self.fields = status, code, message, fields or []


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def _require(db: Session, actor) -> None:
    code = policy.denial(db, actor.organization_id, actor)
    if code:
        raise AgentError(403, code)


def _goal(goal_id: str) -> registry.GoalSpec:
    g = registry.goal(goal_id)
    if g is None:
        raise AgentError(422, "GOAL_NOT_REGISTERED")
    return g


def _resolve(db: Session, actor, g: registry.GoalSpec, subject_id: int):
    try:
        return g.resolve(db, actor, subject_id)
    except registry.PlanBlocked as e:
        raise AgentError(e.status, e.code, e.message) from e


def _audit(db: Session, plan: ChatAgentPlan, event: str, actor_id: int, **payload) -> None:
    audit_service.record(db, plan.organization_id, event, "chat_agent_plan", plan.id, actor_id,
                         {"goal_id": plan.goal_id, "subject_type": plan.subject_type, "subject_id": plan.subject_id,
                          "state": plan.state, **payload})


def steps_of(db: Session, plan: ChatAgentPlan) -> list[ChatAgentStep]:
    return db.query(ChatAgentStep).filter(ChatAgentStep.plan_id == plan.id).order_by(ChatAgentStep.seq).all()


def _fingerprint(plan: ChatAgentPlan, steps: list[ChatAgentStep]) -> str:
    return _sha({"goal": [plan.goal_id, plan.goal_version], "subject": [plan.subject_type, plan.subject_id],
                 "snapshot": plan.snapshot_hash, "steps": [[s.step_id, s.kind, s.state, s.detail] for s in steps]})


# ── build ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def create(db: Session, actor, *, goal_id: str, subject_id: int, idempotency_key: str | None = None,
           turn_id: int | None = None) -> ChatAgentPlan:
    _require(db, actor)
    g = _goal(goal_id)
    org = actor.organization_id
    if idempotency_key:
        same = db.query(ChatAgentPlan).filter(ChatAgentPlan.organization_id == org,
                                              ChatAgentPlan.requester_id == actor.id,
                                              ChatAgentPlan.idempotency_key == idempotency_key).first()
        if same is not None:
            if (same.goal_id, same.subject_id) != (goal_id, subject_id):
                raise AgentError(409, "IDEMPOTENCY_CONFLICT")
            return same
    subject = _resolve(db, actor, g, subject_id)

    # an older open plan for the same goal and subject is replaced: only the newest reflects the record
    for old in db.query(ChatAgentPlan).filter(ChatAgentPlan.organization_id == org, ChatAgentPlan.requester_id == actor.id,
                                              ChatAgentPlan.goal_id == goal_id, ChatAgentPlan.subject_id == subject_id,
                                              ChatAgentPlan.state.in_((PROPOSED, CONFIRMED))):
        old.state = STALE
        old.row_version += 1
    plan = ChatAgentPlan(organization_id=org, goal_id=g.goal_id, goal_version=g.version, subject_type=g.subject_type,
                         subject_id=subject_id, requester_id=actor.id, turn_id=turn_id, state=PROPOSED,
                         snapshot_hash=_sha(g.snapshot(db, actor, subject)), fingerprint="-", row_version=1,
                         idempotency_key=idempotency_key,
                         expires_at=_now() + dt.timedelta(hours=settings.COPILOT_AGENT_PLAN_EXPIRY_HOURS))
    db.add(plan)
    db.flush()
    steps = []
    for seq, spec in enumerate(g.steps, start=1):
        chk = spec.check(db, actor, subject)
        state = (S_NOT_NEEDED if not chk.needed else S_UNAVAILABLE if chk.unavailable else S_PROPOSED)
        steps.append(ChatAgentStep(organization_id=org, plan_id=plan.id, seq=seq, step_id=spec.step_id, kind=spec.kind,
                                   state=state, selected=False, detail=(chk.detail or "")[:300],
                                   failure_message=(chk.unavailable or "")[:500] or None))
    db.add_all(steps)
    db.flush()
    plan.fingerprint = _fingerprint(plan, steps)
    if not any(s.state == S_PROPOSED for s in steps):                  # nothing to run: say so, keep the record
        blocked = any(s.state == S_UNAVAILABLE for s in steps)
        plan.state, plan.finished_at = (BLOCKED if blocked else COMPLETED), _now()
        plan.stop_code = "NOTHING_RUNNABLE" if blocked else "NOTHING_TO_DO"
    _audit(db, plan, "agent_plan_created", actor.id, steps=[s.step_id for s in steps if s.state == S_PROPOSED])
    db.commit()
    return plan


def preview(db: Session, actor, goal_id: str, subject) -> list[tuple[registry.StepSpec, registry.StepCheck]] | None:
    """What a plan for this goal would hold now, read only (for "What is left for Jane?"); None when the requester may
    not use the agent or the goal is unknown. Nothing is stored or audited."""
    g = registry.goal(goal_id)
    if g is None or policy.denial(db, actor.organization_id, actor):
        return None
    return [(spec, spec.check(db, actor, subject)) for spec in g.steps]


def latest(db: Session, actor, goal_id: str, subject_id: int) -> ChatAgentPlan | None:
    """The requester's newest plan for this goal and subject (plans are the requester's own)."""
    return (db.query(ChatAgentPlan)
            .filter(ChatAgentPlan.organization_id == actor.organization_id, ChatAgentPlan.requester_id == actor.id,
                    ChatAgentPlan.goal_id == goal_id, ChatAgentPlan.subject_id == subject_id)
            .order_by(ChatAgentPlan.id.desc()).first())


def get(db: Session, actor, plan_id: int) -> ChatAgentPlan:
    """The requester's own plan in their organization; anyone else gets NOT_FOUND (nothing about it is revealed)."""
    plan = db.query(ChatAgentPlan).filter(ChatAgentPlan.id == plan_id,
                                          ChatAgentPlan.organization_id == actor.organization_id).first()
    if plan is None or plan.requester_id != actor.id:
        raise AgentError(404, "NOT_FOUND")
    if plan.state == PROPOSED and plan.expires_at and plan.expires_at < _now():
        plan.state = EXPIRED
        plan.row_version += 1
        _audit(db, plan, "agent_plan_expired", actor.id)
        db.commit()
    return plan


def recent(db: Session, actor, limit: int = 20) -> list[ChatAgentPlan]:
    return (db.query(ChatAgentPlan)
            .filter(ChatAgentPlan.organization_id == actor.organization_id, ChatAgentPlan.requester_id == actor.id)
            .order_by(ChatAgentPlan.id.desc()).limit(max(1, min(limit, 50))).all())


# ── confirm ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def confirm(db: Session, actor, plan_id: int, *, fingerprint: str, steps: list[str],
            outward_confirmed: list[str] | None = None) -> ChatAgentPlan:
    _require(db, actor)
    plan = get(db, actor, plan_id)
    if plan.state == EXPIRED:
        raise AgentError(409, "PLAN_EXPIRED")
    if plan.state != PROPOSED:
        raise AgentError(409, "INVALID_STATE")
    if fingerprint != plan.fingerprint:
        raise AgentError(409, "STALE_PLAN")
    g = _goal(plan.goal_id)
    subject = _resolve(db, actor, g, plan.subject_id)
    if _sha(g.snapshot(db, actor, subject)) != plan.snapshot_hash:     # the record changed since the plan was shown
        plan.state = STALE
        plan.row_version += 1
        _audit(db, plan, "agent_plan_stale", actor.id)
        db.commit()
        raise AgentError(409, "RECORD_CHANGED")

    rows = steps_of(db, plan)
    proposed = {s.step_id: s for s in rows if s.state == S_PROPOSED}
    chosen = list(dict.fromkeys(steps or []))
    unknown = [s for s in chosen if s not in proposed]
    if not chosen or unknown:
        raise AgentError(422, "VALIDATION_FAILED", fields=unknown or ["steps"])
    outward_ok = set(outward_confirmed or [])
    missing = [s for s in chosen if proposed[s].kind == registry.OUTWARD and s not in outward_ok]
    if missing:
        raise AgentError(422, "OUTWARD_NOT_CONFIRMED", fields=missing)
    state_of = {s.step_id: s.state for s in rows}
    blocked = [s for s in chosen for r in (g.step(s).requires if g.step(s) else ())
               if state_of.get(r) not in SATISFIED and r not in chosen]
    if blocked:
        raise AgentError(422, "STEP_REQUIRES", fields=sorted(set(blocked)))

    now = _now()
    for s in proposed.values():
        if s.step_id in chosen:
            s.state, s.selected = S_PENDING, True
            if s.kind == registry.OUTWARD:
                s.outward_confirmed_at = now
        else:
            s.state = S_NOT_SELECTED
    plan.state, plan.confirmed_at = CONFIRMED, now
    plan.row_version += 1
    _audit(db, plan, "agent_plan_confirmed", actor.id, steps=chosen,
           outward=[s for s in chosen if proposed[s].kind == registry.OUTWARD])
    db.commit()
    return plan


# ── run ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _finish_step(db: Session, step_id: int, **values) -> ChatAgentStep:
    step = db.query(ChatAgentStep).filter(ChatAgentStep.id == step_id).one()   # re-read: a product rollback expires it
    for k, v in values.items():
        setattr(step, k, v)
    step.finished_at = _now()
    return step


MAX_REFERENCES = 500          # ids kept per list: the organization-wide goals use them to remind about an item once a day


def _references(result) -> dict:
    """Only small references are kept from a step's result (ids, types, counts), never free text."""
    out = {}
    for k, v in (result or {}).items():
        if isinstance(v, bool) or isinstance(v, int) or (isinstance(v, str) and len(v) <= 80):
            out[str(k)[:40]] = v
        elif isinstance(v, list) and all(isinstance(x, int) for x in v):
            out[str(k)[:40]] = v[:MAX_REFERENCES]
    return out


def run(db: Session, actor, plan_id: int) -> ChatAgentPlan:
    _require(db, actor)
    plan = get(db, actor, plan_id)
    if plan.state not in RUNNABLE:
        raise AgentError(409, "INVALID_STATE")
    # one run at a time, even with two clicks or two tabs: compare-and-set on the state
    claimed = (db.query(ChatAgentPlan)
               .filter(ChatAgentPlan.id == plan.id, ChatAgentPlan.state == plan.state)
               .update({ChatAgentPlan.state: RUNNING, ChatAgentPlan.row_version: ChatAgentPlan.row_version + 1,
                        ChatAgentPlan.stop_code: None}, synchronize_session=False))
    db.commit()
    if not claimed:
        raise AgentError(409, "ALREADY_RUNNING")
    plan_pk, org, actor_id = plan.id, plan.organization_id, actor.id
    g = _goal(plan.goal_id)
    try:
        subject = g.resolve(db, actor, plan.subject_id)
    except registry.PlanBlocked as e:
        subject, stop = None, e.code
    else:
        stop = None

    for step_pk, spec_id in [(s.id, s.step_id) for s in steps_of(db, plan) if s.selected and s.state in TO_RUN]:
        spec = g.step(spec_id)
        stop = stop or policy.denial(db, org, actor)                 # switched off mid-run: nothing further runs
        if stop or spec is None:
            _finish_step(db, step_pk, state=S_NOT_RUN, failure_code=stop or "STEP_NOT_REGISTERED", failure_message=None)
            db.commit()
            continue
        states = {s.step_id: s.state for s in steps_of(db, plan)}
        unmet = [r for r in spec.requires if states.get(r) not in SATISFIED]
        if unmet:
            _finish_step(db, step_pk, state=S_BLOCKED, failure_code="REQUIRES_" + unmet[0].upper()[:31],
                         failure_message=None)
            db.commit()
            continue
        chk = spec.check(db, actor, subject)
        if chk.needed and chk.unavailable:                           # its setup went away since confirmation
            _finish_step(db, step_pk, state=S_REFUSED, failure_code="UNAVAILABLE",
                         failure_message=chk.unavailable[:500])
            db.commit()
            continue
        if not chk.needed:                                           # done meanwhile (in another screen)
            _finish_step(db, step_pk, state=S_SKIPPED, detail=(chk.detail or "")[:300], failure_code=None,
                         failure_message=None)
            db.commit()
            continue
        db.query(ChatAgentStep).filter(ChatAgentStep.id == step_pk).update({ChatAgentStep.started_at: _now()})
        db.commit()
        key = f"agent-plan-{plan_pk}-{spec_id}"
        try:
            result = spec.run(db, actor, subject, key)
        except ActionRefused as refused:
            db.rollback()
            step = _finish_step(db, step_pk, state=S_REFUSED, failure_code="REFUSED",
                                failure_message=str(refused)[:500])
        except Exception:                                            # never shown: the details go to the log only
            db.rollback()
            logger.exception("agent plan %s step %s failed", plan_pk, spec_id)
            step = _finish_step(db, step_pk, state=S_FAILED, failure_code="STEP_ERROR",
                                failure_message="This step could not be completed. Nothing was changed by it; try again.")
        else:
            step = _finish_step(db, step_pk, state=S_DONE, result=_references(result), failure_code=None,
                                failure_message=None)
        plan = db.query(ChatAgentPlan).filter(ChatAgentPlan.id == plan_pk).one()
        _audit(db, plan, "agent_step_" + step.state, actor_id, step_id=spec_id, failure_code=step.failure_code)
        db.commit()

    plan = db.query(ChatAgentPlan).filter(ChatAgentPlan.id == plan_pk).one()
    chosen = [s for s in steps_of(db, plan) if s.selected]
    ok = [s for s in chosen if s.state in (S_DONE, S_SKIPPED)]
    plan.stop_code = stop
    plan.state = (STOPPED if stop else COMPLETED if len(ok) == len(chosen) else PARTIAL if ok else FAILED)
    plan.finished_at = _now()
    plan.row_version += 1
    _audit(db, plan, "agent_plan_finished", actor_id, done=[s.step_id for s in ok],
           not_done=[s.step_id for s in chosen if s not in ok], stop_code=stop)
    db.commit()
    return plan


def cancel(db: Session, actor, plan_id: int) -> ChatAgentPlan:
    plan = get(db, actor, plan_id)
    if plan.state not in CANCELLABLE:
        raise AgentError(409, "INVALID_STATE")
    plan.state = CANCELLED
    plan.row_version += 1
    _audit(db, plan, "agent_plan_cancelled", actor.id)
    db.commit()
    return plan


# ── read ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def serialize(db: Session, actor, plan: ChatAgentPlan) -> dict:
    g = registry.goal(plan.goal_id)
    label, notes = None, []
    if g is not None:
        try:
            subject = g.resolve(db, actor, plan.subject_id)
            label = g.label(subject)
            notes = list(g.notes(db, actor, subject)) if g.notes else []
        except registry.PlanBlocked:
            label = None
    titles = {s.step_id: s.title for s in (g.steps if g else ())}
    requires = {s.step_id: list(s.requires) for s in (g.steps if g else ())}
    return {
        "id": plan.id, "goal_id": plan.goal_id, "goal_title": g.title if g else plan.goal_id,
        "subject_type": plan.subject_type, "subject_id": plan.subject_id, "subject_label": label,
        "notes": notes,
        "state": plan.state, "fingerprint": plan.fingerprint if plan.state == PROPOSED else None,
        "etag": f'"p{plan.id}-v{plan.row_version}"', "stop_code": plan.stop_code,
        "expires_at": plan.expires_at.isoformat() if plan.expires_at else None,
        "confirmed_at": plan.confirmed_at.isoformat() if plan.confirmed_at else None,
        "finished_at": plan.finished_at.isoformat() if plan.finished_at else None,
        "steps": [{"step_id": s.step_id, "title": titles.get(s.step_id, s.step_id), "kind": s.kind, "state": s.state,
                   "selected": s.selected, "detail": s.detail, "requires": requires.get(s.step_id, []),
                   "result": s.result, "failure_code": s.failure_code, "failure_message": s.failure_message}
                  for s in steps_of(db, plan)],
    }


def capabilities(db: Session, actor) -> dict:
    code = policy.denial(db, actor.organization_id, actor)
    return {"enabled": code is None, "reason": code,
            "goals": [{"goal_id": g.goal_id, "title": g.title, "subject_type": g.subject_type}
                      for g in registry.goals().values()] if code is None else []}
