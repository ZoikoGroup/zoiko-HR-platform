"""
copilot_core/list_queries.py — "Show me all employees whose probation reviews are due this week" (brief s.5, voice example).

Product-neutral: the question is recognised here (what is asked for, and over which dates), the rows come from the product
adapter's list_query(), and the answer is written here from those rows. No model call: the names, dates and counts are exactly
the records', and the answer works when the AI allowance is used up. Every kind of list is authorised for the asker inside
the adapter with the privacy policy; this module only reads the words.

Kinds:  probation   probation reviews due in a window (or overdue)
        on_leave    who is on approved leave in a window (names and dates only: never the leave type or reason)
        joiners     who joined in a window / who is joining in a window
        records     employees with incomplete records
        acks        policy acknowledgements overdue
        reviews     performance assessments overdue
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

MAX_ROWS = 15


@dataclass(frozen=True)
class Window:
    start: Optional[dt.date]            # None = open on the left ("overdue")
    end: Optional[dt.date]
    label: str                          # "this week (1–7 Dec 2026)"
    overdue: bool = False


@dataclass
class ListQuery:
    kind: str
    window: Optional[Window] = None
    future: bool = False                # "who is joining" (new hires still to join) vs "who joined"


@dataclass
class ListResult:
    allowed: bool = True
    message: str = ""                   # when not allowed / nothing to show
    title: str = ""
    rows: list[str] = field(default_factory=list)
    total: int = 0
    screen: Optional[str] = None
    note: str = ""


def _span(a: dt.date, b: dt.date) -> str:
    return f"{a.day}–{b.day} {b:%b %Y}" if (a.month, a.year) == (b.month, b.year) else f"{a.day} {a:%b} – {b.day} {b:%b %Y}"


def parse_window(text: str, today: dt.date, default: Optional[str] = None) -> Optional[Window]:
    t = (text or "").lower()
    monday = today - dt.timedelta(days=today.weekday())
    if re.search(r"\boverdue\b|\bpast due\b|\blate\b|\bmissed\b|\bbehind\b", t):
        return Window(None, today - dt.timedelta(days=1), "overdue", overdue=True)
    m = re.search(r"\b(?:in|within|over|for)?\s*the\s+(?:next|coming)\s+(\d{1,3})\s+(day|week|month)s?\b|\bnext\s+(\d{1,3})\s+(day|week|month)s?\b|"
                  r"\bwithin\s+(\d{1,3})\s+(day|week|month)s?\b|\bin\s+(\d{1,3})\s+(day|week|month)s?\b", t)
    if m:
        n, unit = next((int(m.group(i)), m.group(i + 1)) for i in (1, 3, 5, 7) if m.group(i))
        days = n * {"day": 1, "week": 7, "month": 30}[unit]
        return Window(today, today + dt.timedelta(days=days), f"in the next {n} {unit}{'s' if n != 1 else ''}")
    if re.search(r"\btoday\b|\bright now\b|\bat the moment\b", t):
        return Window(today, today, "today")
    if re.search(r"\btomorrow\b", t):
        d = today + dt.timedelta(days=1)
        return Window(d, d, "tomorrow")
    if re.search(r"\bnext week\b", t):
        s = monday + dt.timedelta(days=7)
        return Window(s, s + dt.timedelta(days=6), f"next week ({_span(s, s + dt.timedelta(days=6))})")
    if re.search(r"\blast week\b", t):
        s = monday - dt.timedelta(days=7)
        return Window(s, s + dt.timedelta(days=6), f"last week ({_span(s, s + dt.timedelta(days=6))})")
    if re.search(r"\bthis week\b|\bthe week\b", t):
        return Window(monday, monday + dt.timedelta(days=6), f"this week ({_span(monday, monday + dt.timedelta(days=6))})")
    if re.search(r"\bnext month\b", t):
        first = (today.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
        last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        return Window(first, last, f"next month ({first:%b %Y})")
    if re.search(r"\blast month\b", t):
        last = today.replace(day=1) - dt.timedelta(days=1)
        return Window(last.replace(day=1), last, f"last month ({last:%b %Y})")
    if re.search(r"\bthis month\b", t):
        first = today.replace(day=1)
        last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        return Window(first, last, f"this month ({first:%b %Y})")
    if default == "today":
        return Window(today, today, "today")
    return None


_ASK = r"(?:show|list|give|tell|find|get|display|pull\s+up|which|what|who|are\s+there|is\s+there|any|how\s+many)"
_PEOPLE = r"(?:employees?|people|staff|team\s*members?|persons?|reports?|colleagues?|anyone|everyone)"
_HOW_TO = re.compile(r"\b(how\s+(do|can|to|should)|where\s+(do|can|is|are)|why|explain|what\s+is\s+(a|an|the)\s+(probation|policy)|policy)\b", re.I)

_PROBATION = re.compile(rf"^\s*(?:please\s+)?{_ASK}\b.*\bprobation\s*(?:reviews?|periods?|check-?ins?|end(?:s|ing)?)?\b", re.I)
_ON_LEAVE = re.compile(rf"^\s*(?:please\s+)?(?:who(?:'s|s|\s+is|\s+are)?\s+(?:on|off|away\s+on|out\s+on)\s+(?:leave|holiday|vacation|pto)\b|"
                       rf"who(?:'s|s|\s+is|\s+are)?\s+(?:off|away|out)\b|"
                       rf"{_ASK}\s+(?:me\s+)?{_PEOPLE}\s+(?:who\s+)?(?:(?:are|is)\s+)?(?:currently\s+)?(?:on|off)\s+(?:leave|holiday|vacation)\b|"
                       rf"{_ASK}\s+(?:me\s+)?who(?:'s|\s+is|\s+are)?\s+(?:off|away|out)\b|"
                       rf"{_ASK}\s+(?:me\s+)?(?:who(?:'s|\s+is|\s+are)?\s+)?(?:on|off)\s+leave\b)", re.I)
_JOINERS = re.compile(rf"^\s*(?:please\s+)?(?:{_ASK}\b.*\b(?:new\s+(?:joiners?|hires?|starters?)|joiners|joined|joining|starters)\b|"
                      rf"who\s+(?:has|have|is|are|will\s+be)?\s*(?:joined|joining|starting|started)\b|new\s+(?:joiners?|hires?)\b)", re.I)
_RECORDS = re.compile(rf"\b(?:incomplete|missing|outdated|unfinished)\s+(?:employee\s+)?(?:records?|profiles?|details|information|data)\b|"
                      rf"\b{_PEOPLE}\b.*\b(?:without|missing|with\s+no|lacking|have\s+no|has\s+no)\s+(?:a\s+|an\s+)?(?:reporting\s+)?"
                      rf"(?:manager|department|work\s+country|emergency\s+contact|country)\b|"
                      rf"\bwho\b.*\b(?:is|are)\s+missing\s+(?:a\s+|an\s+)?(?:reporting\s+)?(?:manager|department|work\s+country|emergency\s+contact)\b|"
                      rf"\bincomplete\s+{_PEOPLE}\b", re.I)
_ACKS = re.compile(r"\b(?:who\s+(?:has\s*n[o']t|hasn't|have\s*n[o']t|haven't|did\s*n[o']t|didn't|still\s+needs?\s+to|yet\s+to)\s+(?:yet\s+)?(?:acknowledged?|signed|read|accepted)|"
                   r"(?:overdue|pending|outstanding|missing|late)\s+(?:policy\s+)?(?:acknowledg\w+|signatures?)|"
                   r"(?:acknowledg\w+|signatures?)\s+(?:that\s+are\s+)?(?:overdue|pending|outstanding|missing|late))\b", re.I)
_REVIEWS = re.compile(r"\b(?:(?:overdue|pending|outstanding|incomplete|late|missing)\s+(?:performance\s+)?(?:reviews?|appraisals?|assessments?|self-?assessments?)|"
                      r"(?:performance\s+)?(?:reviews?|appraisals?|assessments?|self-?assessments?)\s+(?:that\s+are\s+|which\s+are\s+|are\s+)?(?:overdue|pending|outstanding|incomplete|late|not\s+(?:done|submitted|complete\w*))|"
                      r"who\s+(?:has\s*n[o']t|hasn't|have\s*n[o']t|haven't|still\s+needs?\s+to)\s+(?:submitted|completed|done)\s+(?:their\s+|the\s+)?(?:performance\s+)?(?:review|appraisal|assessment|self-?assessment))\b", re.I)


def recognise(text: str, today: Optional[dt.date] = None) -> Optional[ListQuery]:
    """What list is asked for, or None. Only whole requests for a list; "how do I schedule a probation review?" is a how-to."""
    text = (text or "").strip()
    today = today or dt.date.today()
    if not text or _HOW_TO.search(text):
        return None
    if _ACKS.search(text):
        return ListQuery("acks")
    if _PROBATION.search(text):                                    # before reviews: "probation reviews are overdue" is a probation list
        return ListQuery("probation", parse_window(text, today, default=None))
    if _REVIEWS.search(text):
        return ListQuery("reviews")
    if _RECORDS.search(text):
        return ListQuery("records")
    if _ON_LEAVE.search(text):
        return ListQuery("on_leave", parse_window(text, today, default="today"))
    if _JOINERS.search(text):
        future = bool(re.search(r"\bjoining\b|\bwill\s+join\b|\bstarting\b|\bupcoming\b|\bwho\s+is\s+joining\b", text, re.I)) \
                 and not re.search(r"\bjoined\b|\blast\s+(week|month)\b", text, re.I)
        return ListQuery("joiners", parse_window(text, today, default=None) or Window(
            today.replace(day=1), (today.replace(day=1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1),
            f"this month ({today:%b %Y})"), future=future)
    return None


def render(result: ListResult, today: Optional[dt.date] = None) -> str:
    if not result.allowed or not result.rows:
        return result.message or "Nothing to show."
    today = today or dt.date.today()
    lines = [f"**{result.title}** — {result.total} found (as of {today.day} {today:%b %Y})", ""]
    lines += [f"- {r}" for r in result.rows[:MAX_ROWS]]
    if result.total > len(result.rows[:MAX_ROWS]):
        lines.append(f"- …and {result.total - len(result.rows[:MAX_ROWS])} more")
    if result.note:
        lines += ["", result.note]
    if result.screen:
        lines += ["", f"Open: {result.screen}"]
    return "\n".join(lines)
