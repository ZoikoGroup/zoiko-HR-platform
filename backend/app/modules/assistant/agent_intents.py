"""M6 from the chat: "Prepare the onboarding for Jane" builds a workflow agent plan (assistant/agent) and shows it.

Nothing runs from here. The plan lists only the steps still needed; the HR person confirms it (and each step that
e-mails or notifies someone) in the plan panel, and only then does anything run. Who may use the agent is checked
first, so nobody else can use this to look up new hires' names.

"Prepare the onboarding documents / checklist for Jane" stays an AI-assisted draft (draft_intents): this only matches
onboarding as a whole.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

# "prepare / start / set up / complete / run / kick off (the) onboarding (process|preparation) for X"
_ONBOARDING_RE = re.compile(
    r"\b(prepare|start|set\s*up|setup|complete|run|kick\s*off|do|begin|get)\b[\w\s']{0,20}?\bonboarding\b"
    r"(?!\s+(documents?|docs|pack|paperwork|check\s?lists?|letters?|emails?|forms?))", re.I)
_HOW_RE = re.compile(r"\b(how|where)\s+(do|can|would|should|to)\b|\bwhat\s+is\b", re.I)

GOAL_FOR = {"onboarding": "prepare_onboarding"}

REFUSALS = {
    "AGENT_NOT_RELEASED": "Running onboarding steps from the Copilot is not available on this server yet.",
    "AGENT_NOT_ENABLED": "Your organization has not turned this on. An admin can allow it in Copilot → Operational "
                         "controls (\"Allow the Copilot to run confirmed workflow steps\").",
    "AGENT_SWITCHED_OFF": "Copilot actions are switched off for your organization right now.",
    "ROLE_NOT_PERMITTED": "Only HR administrators and organization admins can have the Copilot run onboarding steps.",
}


def requested_goal(text: str) -> str | None:
    t = text or ""
    if _HOW_RE.search(t) or not _ONBOARDING_RE.search(t):
        return None
    return GOAL_FOR["onboarding"]


def is_agent_request(text: str) -> bool:
    return requested_goal(text) is not None


@dataclass
class Outcome:
    text: str
    restricted: bool = False
    plan_id: int | None = None


_STATE_WORDS = {"proposed": "", "not_needed": "already done", "unavailable": "can't be done yet"}


def _summary(plan: dict) -> str:
    todo = [s for s in plan["steps"] if s["state"] == "proposed"]
    lines = []
    for s in plan["steps"]:
        if s["state"] == "proposed":
            mark = " ✉️ *needs its own confirmation: it e-mails or notifies people*" if s["kind"] == "outward" else ""
            lines.append(f"- **{s['title']}**: {s['detail']}{mark}")
        elif s["state"] == "not_needed":
            lines.append(f"- ~~{s['title']}~~: {s['detail']}")
        elif s["state"] == "unavailable":
            lines.append(f"- {s['title']}: can't be done yet. {s['failure_message']}")
    who = plan.get("subject_label") or "this new hire"
    if not todo:
        head = (f"Nothing is left to prepare for **{who}**." if plan["state"] == "completed"
                else f"Nothing I can do for **{who}** right now:")
        return head + "\n" + "\n".join(lines)
    return (f"Here's the plan for **{who}**. Nothing has been done yet.\n" + "\n".join(lines) +
            "\n\nOpen the plan to choose the steps and confirm them. Steps that e-mail or notify someone ask you "
            "separately. The plan expires in 24 hours if it isn't confirmed.")


def prepare(db: Session, user, turn_id: int, text: str) -> Outcome:
    from app.modules.assistant import draft_intents
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    from app.modules.assistant.agent import policy, service

    goal_id = requested_goal(text)
    code = policy.denial(db, user.organization_id, user)            # first: nobody else learns any names
    if code:
        return Outcome(REFUSALS.get(code, REFUSALS["ROLE_NOT_PERMITTED"]), restricted=True)
    name = draft_intents._name_in(text)
    if not name:
        return Outcome("Who is it for? Ask again with the new hire's name, for example "
                       "\"Prepare the onboarding for Jane Smith\".")
    hire_id, ask = ADAPTER.find_new_hire(db, user.organization_id, name)
    if hire_id is None:
        return Outcome(ask)
    try:
        plan = service.create(db, user, goal_id=goal_id, subject_id=hire_id, idempotency_key=f"chat-turn-{turn_id}-agent",
                              turn_id=turn_id)
    except service.AgentError as e:
        db.rollback()
        return Outcome(e.message or REFUSALS.get(e.code, "I couldn't prepare that plan."),
                       restricted=e.code in REFUSALS)
    return Outcome(_summary(service.serialize(db, user, plan)), plan_id=plan.id)


def next_actions(plan_id: int | None) -> list[dict]:
    """The plan panel button for the chat answer (opened in the chat; nothing runs until confirmed there)."""
    return [{"type": "agent_plan", "label": "Review and confirm the plan", "plan_id": plan_id}] if plan_id else []
