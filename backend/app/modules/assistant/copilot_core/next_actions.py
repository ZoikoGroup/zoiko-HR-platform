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
    r"|what(\s+is|['’]?s)\s+on\s+my\s+(plate|list|desk|agenda)|what\s+(work|tasks?)\s+(do\s+i\s+have|(is|are)\s+(pending|due))"
    r"|(my\s+)?(to-?do|pending\s+(items|tasks|work|approvals))(\s+list)?"
    # not "first": "What should I do first?" is a new admin asking where to start setting up (the platform guide)
    r")(\s+(next|now|today|here|this\s+week|on\s+this\s+(page|screen)|for\s+me))*\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def is_next_actions_question(text: str) -> bool:
    return bool(_NEXT_ACTIONS_RE.search(text or ""))


# "What's left for Jane?", "What is pending for Jane HR?", "Status of Jane's onboarding", "How is Jane's onboarding
# going?", "Jane HR's onboarding progress", "What does Jane still need to do?", "Outstanding tasks for Ben Beta"
_NAME = r"(?P<name>[A-Za-z][A-Za-z .'\-]{1,40}?)"
_PROCESS = r"(?:\s+(?:onboarding|offboarding|exit|clearance|joining)(?:\s+(?:status|progress|case))?)?"
_PERSON_RES = [re.compile(p, re.IGNORECASE) for p in (
    rf"^\s*what(?:'s|\s+is|s)\s+(?:left|pending|outstanding|remaining|missing|still\s+open|open)\s+(?:for|on|with)\s+{_NAME}(?:'s)?{_PROCESS}\s*\??\s*$",
    rf"^\s*(?:outstanding|pending|open|remaining)\s+(?:items|tasks|documents|work)\s+for\s+{_NAME}(?:'s)?{_PROCESS}\s*\??\s*$",
    rf"^\s*(?:what(?:\'s|’s|\s+is|s)\s+the\s+)?(?:status|progress)\s+(?:of|for|on)\s+{_NAME}(?:'s)?{_PROCESS}\s*\??\s*$",
    rf"^\s*(?:how\s+is|how's|where\s+is|where\s+are\s+we\s+with)\s+{_NAME}'s\s+(?:onboarding|offboarding|exit|clearance|joining)\b.*$",
    rf"^\s*{_NAME}'s\s+(?:onboarding|offboarding|exit|clearance)(?:\s+(?:status|progress|case))?\s*\??\s*$",
    rf"^\s*what\s+does\s+{_NAME}\s+still\s+(?:need|have)\s+to\s+do\s*\??\s*$",
    rf"^\s*(?:what\s+is|what['’]?s)?\s*{_NAME}['’]s\s+(?:current\s+)?(?:onboarding\s+|offboarding\s+|exit\s+)?(?:status|progress)\s*\??\s*$",
    rf"^\s*(?:is|has)\s+{_NAME}(?:['’]s)?\s+(?:onboarding|offboarding|exit|clearance)\s+(?:been\s+)?(?:complete[d]?|done|finished|over)\s*\??\s*$",
    rf"^\s*(?:which|what)\s+(?:documents|items|tasks)\s+(?:are\s+)?(?:pending|missing|left|outstanding|open)\s+(?:for|from|with)\s+{_NAME}\s*\??\s*$",
    # facts about one person: "when did Omar join", "who is Omar's manager", "Omar's joining date"
    rf"^\s*when\s+(?:did|does|will|is)\s+{_NAME}\s+(?:join(?:ing)?|start(?:ing)?)(?:\s+(?:the\s+company|us|work))?\s*\??\s*$",
    rf"^\s*(?:who\s+is\s+|who['’]s\s+|what\s+is\s+|what['’]?s\s+)?{_NAME}['’]s\s+(?:(?:reporting\s+|line\s+)?manager|department|job\s+title|designation|role|"
    rf"joining\s+date|date\s+of\s+joining|start\s+date|probation(?:\s+(?:status|period|end\s+date))?|employment\s+type|work\s+details)\s*\??\s*$",
    rf"^\s*who\s+does\s+{_NAME}\s+report\s+to\s*\??\s*$",
    rf"^\s*(?:is\s+)?{_NAME}\s+(?:still\s+)?on\s+probation\s*\??\s*$",
    rf"^\s*is\s+{_NAME}\s+ready\s+to\s+(?:join|start|leave)\s*\??\s*$",
)]
_NOT_A_NAME = frozenset("me my i you your this that the it us we our today tomorrow he she they who someone everyone everybody anyone someone team "
                        "them him her my team the team leave policy onboarding offboarding approval approvals this week "
                        "next week the company".split()) | {"my team", "the team", "this week", "next week", "the company"}


# a "name" that starts like a noun phrase, or holds an HR word, is a thing, not a person: "my leave request",
# "the leave policy", "a payslip" — those questions keep their own routes
_THING_START = re.compile(r"^(my|the|a|an|this|that|your|our|their|his|her|its|all|every|each|any)\b", re.IGNORECASE)
_THING_WORD = re.compile(r"\b(leave|request|requests|policy|policies|payslip|salary|claim|claims|expense|expenses|document|documents|"
                         r"approval|approvals|ticket|application|attendance|holiday|holidays|benefit|benefits|appraisal|review|"
                         r"task|tasks|form|forms|contract|offer|plan|team|department|company|organisation|organization|week|month)\b",
                         re.IGNORECASE)


# words no person's name holds: "Where do I confirm someone" (…'s probation) is a question, not a name
_NOT_IN_A_NAME = frozenset("i me my we you someone somebody anyone everyone who whose where how what when which why do does did can could should would is are was "
                           "the a an this that his her their confirm change update set find see open check extend end new current".split())


def person_name_in(text: str) -> Optional[str]:
    """The person a "what's left for <name>" question is about, or None."""
    for pattern in _PERSON_RES:
        m = pattern.search(text or "")
        if m:
            name = re.sub(r"\s+", " ", m.group("name")).strip(" .'-")
            if (len(name) >= 2 and name.lower() not in _NOT_A_NAME and not _THING_START.search(name)
                    and not _THING_WORD.search(name) and len(name.split()) <= 5
                    and not _NOT_IN_A_NAME.intersection(name.lower().split())):
                return name
    return None


def render_person(status) -> str:
    """One person's onboarding or exit, item by item (the adapter's PersonStatus)."""
    if not status.found:
        return status.message
    lines = [f"**{status.heading}**" + (f" — {status.screen}" if status.screen else ""), ""]
    for title, entries in status.groups:
        lines.append(f"**{title}**")
        lines.extend(f"- {e}" for e in entries)
        lines.append("")
    return "\n".join(lines).rstrip()


# how an area is named in "Nothing outstanding in: …"
_AREA = {"onboarding": "onboarding", "offboarding": "offboarding", "approvals": "approvals",
         "probation": "probation reviews", "mine": "your documents to sign or acknowledge",
         "assigned": "tasks assigned to you", "setup": "onboarding setup", "copilot": "Copilot work"}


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
