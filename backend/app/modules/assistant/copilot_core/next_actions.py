"""
copilot_core/next_actions.py — "What needs to be done next?" (M2: AI-002, AI-003). Product-neutral: the question is
recognised here, the work comes from the product adapter's work_items(), and the answer is written here from those
records — no model call, so the counts and names are exactly the records', and it works when the AI allowance is used up.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from app.modules.assistant.adapters.base import WorkSection

# "What needs to be done next?", "What should I do now?", "What's pending?", "Anything waiting for me?", "What needs my
# attention?", "What's next?", "Show my to-do list". Kept to whole questions about the asker's work: "What do I need to do
# to apply for leave?" is a how-to question and stays one.
_NEXT_ACTIONS_RE = re.compile(
    r"^\s*(so\s+|ok\s+|okay\s+)?("
    r"what\s+(do\s+i\s+need\s+to\s+do|should\s+i\s+do|needs\s+(to\s+be\s+done|doing|(my\s+)?attention|action)|"
    r"(do\s+i\s+have|have\s+i\s+got)\s+(pending|to\s+do|outstanding))"
    r"|what(\s+is|'s|s)\s+(next|pending|outstanding|overdue|waiting(\s+for\s+me)?|due(\s+(today|this\s+week))?)"
    r"|(is\s+there\s+)?anything\s+(pending|waiting|outstanding|overdue|due|for\s+me\s+to\s+do)"
    r"|(show|list|give)\s+(me\s+)?(my\s+)?(to-?do|pending\s+(items|tasks|work|approvals)|outstanding\s+(items|tasks|work))(\s+list)?"
    r"|(my\s+)?(to-?do|pending\s+(items|tasks|work|approvals))(\s+list)?"
    # not "first": "What should I do first?" is a new admin asking where to start setting up (the platform guide)
    r")(\s+(next|now|today|here|this\s+week|on\s+this\s+(page|screen)|for\s+me))*\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def is_next_actions_question(text: str) -> bool:
    return bool(_NEXT_ACTIONS_RE.search(text or ""))


# how an area is named in "Nothing outstanding in: …"
_AREA = {"onboarding": "onboarding", "offboarding": "offboarding", "approvals": "approvals",
         "probation": "probation reviews", "mine": "your documents to sign or acknowledge"}


def _areas(sections) -> str:
    return ", ".join(_AREA.get(s.key, s.key) for s in sections)


def render(sections: list[WorkSection], today: Optional[dt.date] = None) -> str:
    """The answer: what needs doing, area by area, with where to do it. Plain text the chat renders (bold, bullets)."""
    today = today or dt.date.today()
    stamp = f"{today.day} {today:%b %Y}"
    busy = [s for s in sections if s.items]
    calm = [s for s in sections if not s.items]
    if not sections:
        return "I couldn't find any area of your work I can check. For anything else, ask HR."
    if not busy:
        return f"Nothing needs your action right now (checked {_areas(calm)} on {stamp})."
    lines = [f"Here's what needs attention ({stamp}):", ""]
    for s in busy:
        lines.append(f"**{s.title}**" + (f" — {s.screen}" if s.screen else ""))
        for item in sorted(s.items, key=lambda i: (not i.overdue, i.due or "9999")):
            lines.append(f"- {item.text}" + (" (overdue)" if item.overdue and "overdue" not in item.text else ""))
        if s.total > len(s.items):
            lines.append(f"- …and {s.total - len(s.items)} more")
        lines.append("")
    if calm:
        lines.append(f"Nothing outstanding in: {_areas(calm)}.")
    return "\n".join(lines).rstrip()
