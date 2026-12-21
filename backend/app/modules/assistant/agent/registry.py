"""What a goal and its steps are, product-neutral. The product registers its goals through its adapter
(ADAPTER.agent_goals: goal_id -> GoalSpec); the engine (agent/service.py) never imports product modules.

A goal resolves its subject from the requester's own organization, takes a snapshot of the record (so a plan built from
an older state is never confirmed), and lists its steps. Each step says whether it is still needed (checked when the
plan is built and again just before it runs) and runs through the product's own service. Steps that e-mail or notify
someone are "outward" and need their own confirmation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

INTERNAL, OUTWARD = "internal", "outward"


class PlanBlocked(Exception):
    """The plan cannot be built for this subject (not found in the organization, missing setup...)."""

    def __init__(self, code: str, message: str = "", status: int = 422):
        super().__init__(code)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class StepCheck:
    needed: bool
    detail: str                                  # what the step will do, or why it is not needed (built by code)
    unavailable: Optional[str] = None            # needed but cannot run yet (missing setup...): the reason, for the person


@dataclass(frozen=True)
class StepSpec:
    step_id: str
    title: str
    kind: str                                    # INTERNAL | OUTWARD
    check: Callable                              # (db, actor, subject) -> StepCheck
    run: Callable                                # (db, actor, subject, idempotency_key) -> dict of references;
                                                 # raises adapters.base.ActionRefused when the product refuses it
    requires: tuple[str, ...] = ()               # steps that must be done (or not needed) first


@dataclass(frozen=True)
class GoalSpec:
    goal_id: str
    version: str
    title: str
    subject_type: str
    resolve: Callable                            # (db, actor, subject_id) -> subject; raises PlanBlocked
    label: Callable                              # (subject) -> "Jane Doe (NH-3)"
    snapshot: Callable                           # (db, actor, subject) -> JSON-able dict of what the plan depends on
    steps: tuple[StepSpec, ...]
    notes: Optional[Callable] = None             # (db, actor, subject) -> lines a person must handle (shown, never run)

    def step(self, step_id: str) -> Optional[StepSpec]:
        return next((s for s in self.steps if s.step_id == step_id), None)


_EXTRA: dict[str, GoalSpec] = {}                 # goals registered outside the adapter (tests)


def register(goal: GoalSpec) -> None:
    _EXTRA[goal.goal_id] = goal


def unregister(goal_id: str) -> None:
    _EXTRA.pop(goal_id, None)


def goals() -> dict[str, GoalSpec]:
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    return {**getattr(ADAPTER, "agent_goals", {}), **_EXTRA}


def goal(goal_id: str) -> Optional[GoalSpec]:
    return goals().get(goal_id or "")
