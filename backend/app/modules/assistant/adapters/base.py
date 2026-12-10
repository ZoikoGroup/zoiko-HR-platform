"""
modules/assistant/adapters/base.py
-----------------------------------
The product adapter interface (architecture plan, Section 2; M2 starts the core/adapter split).

The copilot core is product-neutral: routing, safety, evaluation, analytics, limits. Everything specific to one product
sits behind an adapter with five parts:

    manifest      the product's screens and menu (Zoiko HR: platform_nav.json)
    authorize     may this person use this tool on this record (Zoiko HR: core/privacy/policy)
    entitlements  what the organization's plan includes
    data_tools    read tools over live records — here, "what needs to be done next" (M2)
    domain_rules  the product's refusal and policy-domain rules

Zoiko HR is the first adapter (adapters/zoiko_hr):

    platform_nav.json        manifest (the screen map, generated from the app)
    platform.py              entitlements, knowledge rules (policy audiences), people (reporting lines, ticket admins)
    data_answers.py          answers read straight from HR records (leave balance, attendance, holidays, roster…)
    work_items.py            "what needs to be done next" (onboarding, offboarding, approvals, probation, assigned…)
    person_status.py         "what's left for <person>" (one new hire or leaver, item by item)
    actions.py               the workflow engine's actions (book_leave, prepare_onboarding), run by assistant/action_service.py
    onboarding_action.py     the Workflow Agent's first action: prepare a new hire's onboarding (plan, approve, run)

Authorisation stays with core/privacy/policy and the assistant's tool registry. Outside adapters/, the assistant module
imports no product module (tests/test_copilot_next_actions.py fails the build if it does); the signed-in person's
account (app.modules.employee) is platform identity and is allowed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol


class ActionRefused(Exception):
    """An action's executor re-ran the product's own checks just before writing and they refused it (for example a
    clashing request created after confirmation). Nothing was written; the message is for the person."""


@dataclass
class WorkItem:
    """One thing that needs doing, in words a person reads. Never carries sensitive fields (no leave reasons, pay, health)."""
    text: str                                  # "**Jane HR** joins 3 Dec: 2 documents not approved"
    due: Optional[str] = None                  # ISO date it is due / happens, for ordering
    overdue: bool = False


@dataclass
class WorkSection:
    """A group of work items from one area, with where to do it."""
    key: str                                   # onboarding | offboarding | approvals | probation | mine
    title: str                                 # "Onboarding: 2 new hires need action"
    screen: Optional[str] = None               # the menu path to open, only if it is in the asker's menu
    items: list[WorkItem] = field(default_factory=list)
    total: int = 0                             # items in all, when more exist than are listed


class CopilotAdapter(Protocol):
    name: str

    def work_items(self, db, user, page_route: Optional[str]) -> list[WorkSection]:
        """Everything currently waiting on this person, each section authorised for them, scoped to their tenant."""


DataTool = Callable[..., object]
