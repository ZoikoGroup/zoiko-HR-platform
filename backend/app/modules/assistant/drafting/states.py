"""D9 draft states and the only transitions the server allows (IMP-07, Assurance D-09).

The model never chooses a state: every change goes through `transition()`, which refuses anything not listed here.
"""
from __future__ import annotations

import enum


class DraftState(str, enum.Enum):
    REQUESTED = "requested"
    GENERATING = "generating"
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED_FOR_HANDOFF = "approved_for_handoff"
    REJECTED = "rejected"
    FAILED = "failed"
    CANCELED = "canceled"
    EXPIRED = "expired"


TERMINAL = frozenset({DraftState.REJECTED, DraftState.FAILED, DraftState.CANCELED, DraftState.EXPIRED})

# Cancel and expiry are allowed from every state that is not terminal; handoff leaves APPROVED_FOR_HANDOFF unchanged
# (the receipt is recorded alongside), so it is not a state of its own.
_ALLOWED: dict[DraftState, frozenset[DraftState]] = {
    DraftState.REQUESTED: frozenset({DraftState.GENERATING}),
    DraftState.GENERATING: frozenset({DraftState.DRAFT, DraftState.FAILED}),
    DraftState.DRAFT: frozenset({DraftState.IN_REVIEW, DraftState.DRAFT}),          # DRAFT -> DRAFT: an edit, new revision
    DraftState.IN_REVIEW: frozenset({DraftState.DRAFT, DraftState.APPROVED_FOR_HANDOFF, DraftState.REJECTED}),
    DraftState.APPROVED_FOR_HANDOFF: frozenset({DraftState.DRAFT}),                 # an edit after approval reopens it
}
_ANY_LIVE = frozenset({DraftState.CANCELED, DraftState.EXPIRED})


class InvalidTransition(ValueError):
    def __init__(self, current: DraftState, target: DraftState):
        super().__init__(f"cannot move a draft from {current.value} to {target.value}")
        self.current, self.target = current, target


def allowed(current: DraftState, target: DraftState) -> bool:
    current, target = DraftState(current), DraftState(target)
    if current in TERMINAL:
        return False
    return target in _ALLOWED.get(current, frozenset()) or target in _ANY_LIVE


def check(current, target) -> DraftState:
    """Returns the target state, or raises InvalidTransition."""
    current, target = DraftState(current), DraftState(target)
    if not allowed(current, target):
        raise InvalidTransition(current, target)
    return target
