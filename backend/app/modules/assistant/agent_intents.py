"""M6/M7 from the chat: "Prepare the onboarding for Jane" or "Coordinate the offboarding for Sam" builds a workflow
agent plan (assistant/agent) and shows it.

Nothing runs from here. The plan lists only the steps still needed; the HR person confirms it (and each step that
e-mails or notifies someone) in the plan panel, and only then does anything run. Who may use the agent is checked
first, so nobody else can use this to look up new hires' or leavers' names.

"Prepare the onboarding documents / checklist for Jane" stays an AI-assisted draft (draft_intents): this only matches
onboarding as a whole. Offboarding matches only someone else's exit ("for Sam", "Sam's exit"): an employee asking about
their own resignation never reaches the agent.

Organization-wide goals need no name: "Send reminders for overdue tasks", "Escalate overdue work" / "escalate delays",
"Chase pending approvals" / "remind the approvers". "Update the employee record for Jane" (or "Update Jane's record")
fills empty fields from onboarding after HR confirms; "update my profile" is the employee's own and never reaches it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

# "prepare / start / set up / complete / run / kick off (the) onboarding (process|preparation) for X"
_ONBOARDING_RE = re.compile(
    r"\b(prepare|start|set\s*up|setup|complete|run|kick\s*off|do|begin|get)\b[\w\s']{0,20}?\bonboarding\b"
    r"(?!\s+(documents?|docs|pack|paperwork|check\s?lists?|letters?|emails?|forms?))", re.I)
# "coordinate / wrap up / handle / prepare / run / complete / process (the) offboarding|exit (process) for X", "X's exit"
_VERB = r"(coordinate|prepare|start|set\s*up|setup|complete|run|kick\s*off|do|begin|handle|manage|process|wrap\s*up|finish|close\s*out)"
_OFFBOARDING_RE = re.compile(
    _VERB + r"\b[\w\s']{0,20}?\b(offboarding|exit)\b(\s+(process|steps|tasks|work))?"
    r"(?!\s+(documents?|docs|letters?|interviews?|emails?|forms?))", re.I)
_POSSESSIVE_RE = re.compile(r"\b(?P<name>[A-Z][\w-]+(?:\s+[A-Z][\w-]+)?)['’]s\s+(offboarding|exit)\b")
_OWN_RE = re.compile(r"\b(my|our)\s+(own\s+)?(offboarding|exit|resignation)\b", re.I)
_APPROVALS_RE = re.compile(r"\b(chase|nudge|remind|follow\s*up(\s+on)?|push)\b[\w\s']{0,25}?\b(approvals?|approvers?)\b", re.I)
_DELAYS_RE = re.compile(r"\b(escalate|escalation)\b[\w\s']{0,25}?\b(delays?|delayed|overdue|late|stuck|exceptions?)\b"
                        r"|\b(escalate|flag)\s+(the\s+|all\s+)?(delays?|exceptions?)\b", re.I)
_REMINDERS_RE = re.compile(r"\b(send|run|do|start|chase)\b[\w\s']{0,20}?\b(reminders?|overdue\s+(tasks?|work|reviews?))\b"
                           r"|\bremind\s+(everyone|people|the\s+(owners|assignees|team|reviewers))\b", re.I)
_REMIND_ME_RE = re.compile(r"\bremind\s+me\b|\bmy\s+reminders?\b", re.I)
_RECORD_RE = re.compile(r"\b(update|complete|fill\s*(in|out)?|fix)\b[\w\s']{0,25}?\b(employee\s+)?(records?|profile|details)\b", re.I)
_RECORD_POSSESSIVE_RE = re.compile(r"\b(?P<name>[A-Z][\w-]+(?:\s+[A-Z][\w-]+)?)['’]s\s+(employee\s+)?(records?|profile|details)\b")
_OWN_RECORD_RE = re.compile(r"\b(my|our)\s+(own\s+)?(employee\s+)?(records?|profile|details)\b", re.I)
_HOW_RE = re.compile(r"\b(how|where)\s+(do|can|would|should|to)\b|\bwhat\s+is\b", re.I)

GOAL_FOR = {"onboarding": "prepare_onboarding", "offboarding": "coordinate_offboarding", "reminders": "send_reminders",
            "delays": "escalate_delays", "approvals": "chase_approvals", "record": "update_employee_record"}
EXAMPLES = {"coordinate_offboarding": "\"Coordinate the offboarding for Sam Lee\"",
            "update_employee_record": "\"Update the employee record for Jane Smith\""}

REFUSALS = {
    "AGENT_NOT_RELEASED": "Running workflow steps from the Copilot is not available on this server yet.",
    "AGENT_NOT_ENABLED": "Your organization has not turned this on. An admin can allow it in Copilot → Operational "
                         "controls (\"Allow the Copilot to run confirmed workflow steps\").",
    "AGENT_SWITCHED_OFF": "Copilot actions are switched off for your organization right now.",
    "ROLE_NOT_PERMITTED": "Only HR administrators and organization admins can have the Copilot run workflow steps.",
}


def requested_goal(text: str) -> str | None:
    t = text or ""
    if _HOW_RE.search(t):
        return None
    if _ONBOARDING_RE.search(t):
        return GOAL_FOR["onboarding"]
    if _APPROVALS_RE.search(t):
        return GOAL_FOR["approvals"]
    if _DELAYS_RE.search(t):
        return GOAL_FOR["delays"]
    if _REMINDERS_RE.search(t) and not _REMIND_ME_RE.search(t):
        return GOAL_FOR["reminders"]
    if _RECORD_RE.search(t) and not _OWN_RECORD_RE.search(t) and (
            _RECORD_POSSESSIVE_RE.search(t) or re.search(r"\bfor\s+[A-Z]", t)):
        return GOAL_FOR["record"]
    if _OWN_RE.search(t):
        return None
    if _POSSESSIVE_RE.search(t) and re.search(_VERB, t, re.I):
        return GOAL_FOR["offboarding"]
    if _OFFBOARDING_RE.search(t) and re.search(r"\bfor\s+\w", t, re.I):
        return GOAL_FOR["offboarding"]
    return None


def _subject_name(text: str) -> str | None:
    from app.modules.assistant import draft_intents
    name = draft_intents._name_in(text)
    if name:
        return name
    m = _POSSESSIVE_RE.search(text or "") or _RECORD_POSSESSIVE_RE.search(text or "")
    if not m:
        return None
    words = m.group("name").split()
    if len(words) > 1 and re.fullmatch(_VERB, words[0], re.I):        # "Coordinate Sam's exit": the verb is not a name
        words = words[1:]
    return " ".join(words)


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
            lines.append(f"- {s['title']}: not needed. {s['detail']}")         # plain words: the chat shows no strikethrough
        elif s["state"] == "unavailable":
            lines.append(f"- {s['title']}: can't be done yet. {s['failure_message']}")
    who = plan.get("subject_label") or "this person"
    notes = plan.get("notes") or []
    if notes:
        lines.append("\n**For you to handle** (the Copilot does not do these):")
        lines += [f"- {n}" for n in notes]
    if not todo:
        head = (f"Nothing is left to prepare for **{who}**." if plan["state"] == "completed"
                else f"Nothing I can do for **{who}** right now:")
        return head + "\n" + "\n".join(lines)
    return (f"Here's the plan for **{who}**. Nothing has been done yet.\n" + "\n".join(lines) +
            "\n\nOpen the plan to choose the steps and confirm them. Steps that e-mail or notify someone ask you "
            "separately. The plan expires in 24 hours if it isn't confirmed.")


def prepare(db: Session, user, turn_id: int, text: str) -> Outcome:
    from app.modules.assistant.adapters.zoiko_hr import ADAPTER
    from app.modules.assistant.agent import policy, service

    goal_id = requested_goal(text)
    code = policy.denial(db, user.organization_id, user)            # first: nobody else learns any names
    if code:
        return Outcome(REFUSALS.get(code, REFUSALS["ROLE_NOT_PERMITTED"]), restricted=True)
    if goal_id in getattr(ADAPTER, "organization_goals", ()):
        subject_id = user.organization_id                          # the requester's own organization, never another
    else:
        name = _subject_name(text)
        if not name:
            example = EXAMPLES.get(goal_id, "\"Prepare the onboarding for Jane Smith\"")
            return Outcome(f"Who is it for? Ask again with the person's name, for example {example}.")
        subject_id, ask = ADAPTER.find_agent_subject(db, goal_id, user.organization_id, name)
        if subject_id is None:
            return Outcome(ask)
    try:
        plan = service.create(db, user, goal_id=goal_id, subject_id=subject_id, idempotency_key=f"chat-turn-{turn_id}-agent",
                              turn_id=turn_id)
    except service.AgentError as e:
        db.rollback()
        return Outcome(e.message or REFUSALS.get(e.code, "I couldn't prepare that plan."),
                       restricted=e.code in REFUSALS)
    return Outcome(_summary(service.serialize(db, user, plan)), plan_id=plan.id)


def next_actions(plan_id: int | None) -> list[dict]:
    """The plan panel button for the chat answer (opened in the chat; nothing runs until confirmed there)."""
    return [{"type": "agent_plan", "label": "Review and confirm the plan", "plan_id": plan_id}] if plan_id else []


# "What needs to be done next?" (M2) for someone who may use the agent: a button per follow-up task that fits what is
# outstanding. A button only asks the question in the chat, which builds a plan; nothing runs until it is confirmed.
_FOLLOW_UP_AREAS = frozenset({"onboarding", "offboarding", "probation"})
_ASK_REMIND = {"type": "ask", "label": "Send reminders", "question": "Send reminders for overdue tasks"}
_ASK_ESCALATE = {"type": "ask", "label": "Escalate delays", "question": "Escalate overdue items to managers"}
_ASK_CHASE = {"type": "ask", "label": "Chase approvals", "question": "Chase pending approvals"}


def work_buttons(db: Session, user, sections) -> list[dict]:
    from app.modules.assistant.agent import policy
    if policy.denial(db, getattr(user, "organization_id", None), user):
        return []
    follow_up = [i for s in sections if s.key in _FOLLOW_UP_AREAS for i in s.items]
    buttons = []
    if follow_up:
        buttons.append(_ASK_REMIND)
    if any(i.overdue for i in follow_up):
        buttons.append(_ASK_ESCALATE)
    if any(s.key == "approvals" and s.items for s in sections):
        buttons.append(_ASK_CHASE)
    return [dict(b) for b in buttons]

