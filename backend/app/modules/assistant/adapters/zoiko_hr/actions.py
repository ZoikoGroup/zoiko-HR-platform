"""
adapters/zoiko_hr/actions.py — Zoiko HR's actions for the workflow engine (assistant/action_service.py).

The engine is product-neutral: draft → validate → confirm → execute, every step deterministic, gated by the user's
confirmation and an idempotency key, with evidence and audit. What a particular action means for Zoiko HR lives here:
how its fields are read from the user's words, how it is validated, what record it writes, and what happens after.
Today: book_leave (moved unchanged from action_service). The M6 workflow agent adds its actions the same way.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.base import ActionRefused
from app.modules.hr.models import LeaveRequest, LeaveType


@dataclass(frozen=True)
class ActionSpec:
    workflow_type: str
    target_record_type: str                                   # the table the executor writes
    draft: Callable[[str], tuple[dict, list[str]]]           # (fields from the user's words, what is missing)
    validate: Callable                                        # (db, workflow, fields) -> [(check, ok, message)]
    execute: Callable                                         # (db, workflow, fields, employee_id) -> record id
    after: Optional[Callable] = None                          # (db, record_id, employee_id), after commit; never fails it


# ── book_leave ───────────────────────────────────────────────────────────────────────────────────────────────────────
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
# 2026-12-01 | 01-12-2026, 01/12/2026, 01.12.2026 (day first) | 1 Dec 2026, 1st December | Dec 1, December 1st 2026
_MONTH_WORD = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
               r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE_RE = re.compile(
    r"(?P<iso>\b\d{4}-\d{1,2}-\d{1,2}\b)"
    r"|(?P<dmy>\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b)"
    rf"|(?P<dmon>\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_WORD}\b\.?(?:,?\s+\d{{4}}\b)?)"
    rf"|(?P<mond>\b{_MONTH_WORD}\b\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}}\b)?)",
    re.IGNORECASE,
)
# "5th to 6th January", "10-12 feb", "between 5 and 6 Jan 2027" | "feb 10-12", "January 5th to 6th": one month for both days
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_JOIN = r"\s*(?:-|–|—|to|till|until|through|and|&)\s*"
_RANGE_DM_RE = re.compile(rf"\b{_DAY}{_JOIN}{_DAY}\s+(?:of\s+)?({_MONTH_WORD})\b\.?(?:,?\s+(\d{{4}})\b)?", re.IGNORECASE)
_RANGE_MD_RE = re.compile(rf"\b({_MONTH_WORD})\b\.?\s+{_DAY}{_JOIN}{_DAY}\b(?!\s*(?:{_MONTH_WORD})\b)(?:,?\s+(\d{{4}})\b)?", re.IGNORECASE)
_WEEKDAYS = {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_WEEKDAY_WORD = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
# "today", "tomorrow", "day after tomorrow", "monday", "next friday"
_RELATIVE_RE = re.compile(rf"\b(?P<after>day\s+after\s+tomorrow)\b|\b(?P<day>today|tomorrow|tmrw|tomm?orow)\b"
                          rf"|\b(?:(?:this|next|coming|on|from|to|till|until)\s+)*(?P<week>{_WEEKDAY_WORD})\b", re.IGNORECASE)
_NEXT_WEEK_RE = re.compile(r"\bnext\s+week\b", re.IGNORECASE)

# "... for a family trip" / "because I am unwell" / "due to a wedding" — the person's own reason, if they gave one
_REASON_RE = re.compile(r"\b(?:for|because(?: of)?|due to|as)\s+(?P<reason>(?!\d)(?!leave\b).{3,})$", re.IGNORECASE)

_CLARIFICATION_PROMPTS = {
    "leave_type": "what type of leave (e.g. annual, sick, casual)",
    "dates": "which dates (a start and end date)",
}

# Words people use for a leave type that are not the type's own name.
_LEAVE_TYPE_WORDS = {
    "vacation": "annual", "holiday": "annual", "pto": "annual", "ill": "sick", "unwell": "sick",
    "wfh": "work_from_home", "work from home": "work_from_home", "compensatory": "comp_off", "comp off": "comp_off",
}


def _extract_leave_type(text: str) -> str | None:
    """The leave type named first in the message ("wfh … my kid is unwell" is work from home, not sick)."""
    lowered = text.lower().replace("_", " ")
    names = {lt.value.replace("_", " "): lt.value for lt in LeaveType} | _LEAVE_TYPE_WORDS
    hits = [(m.start(), value) for word, value in names.items()
            for m in [re.search(rf"\b{re.escape(word)}\b", lowered)] if m]
    return min(hits)[1] if hits else None


def _to_date(m: re.Match, today: datetime.date) -> datetime.date | None:
    raw = m.group(0)
    try:
        if m.group("iso"):
            y, mo, d = (int(x) for x in raw.split("-"))
            return datetime.date(y, mo, d)
        if m.group("dmy"):
            d, mo, y = (int(x) for x in re.split(r"[-/.]", raw))
            return datetime.date(y, mo, d)
        words = re.findall(r"[a-z]+|\d+", raw.lower())
        nums = [int(w) for w in words if w.isdigit()]
        month = next((_MONTHS[w[:3]] for w in words if not w.isdigit() and w[:3] in _MONTHS), None)
        if month is None or not nums:
            return None
        day = nums[0]
        year = nums[1] if len(nums) > 1 else None
        if year is None:                                       # "1 Dec": the next 1 Dec, never one already gone
            year = today.year
            if datetime.date(year, month, day) < today:
                year += 1
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _one_month_range(text: str, today: datetime.date) -> tuple[datetime.date, datetime.date] | None:
    """Both days when the month is said once ("5th to 6th january"). Read apart, the first day was lost and the request
    was drafted for the wrong dates."""
    m = _RANGE_DM_RE.search(text)
    if m:
        first, last, month, year = m.group(1), m.group(2), m.group(3), m.group(4)
    else:
        m = _RANGE_MD_RE.search(text)
        if not m:
            return None
        month, first, last, year = m.group(1), m.group(2), m.group(3), m.group(4)
    try:
        number = _MONTHS[month.lower()[:3]]
        start = datetime.date(int(year) if year else today.year, number, int(first))
        end = start.replace(day=int(last))
        if not year and end < today:                           # the next one, never one already gone
            start, end = start.replace(year=start.year + 1), end.replace(year=end.year + 1)
    except ValueError:
        return None
    return (start, end) if start <= end else None


def _relative_dates(text: str, today: datetime.date) -> list[datetime.date]:
    """"tomorrow", "next monday to wednesday", "monday to friday next week": the coming day of that name; the one after
    it for the end of a range. The dates are always repeated back before anything is submitted."""
    monday = today - datetime.timedelta(days=today.weekday()) + datetime.timedelta(days=7)
    in_next_week = bool(_NEXT_WEEK_RE.search(text))
    out: list[datetime.date] = []
    for m in _RELATIVE_RE.finditer(text):
        if m.group("after"):
            day = today + datetime.timedelta(days=2)
        elif m.group("day"):
            day = today if m.group("day").lower() == "today" else today + datetime.timedelta(days=1)
        else:
            number = _WEEKDAYS[m.group("week").lower()[:3]]
            if in_next_week:
                day = monday + datetime.timedelta(days=number)
            else:
                base = out[-1] if out else today
                day = base + datetime.timedelta(days=(number - base.weekday()) % 7 or 7)
        out.append(day)
    return out


def _extract_dates(text: str, today: datetime.date | None = None) -> tuple[str | None, str | None]:
    today = today or datetime.date.today()
    pair = _one_month_range(text, today)
    if pair:
        return pair[0].isoformat(), pair[1].isoformat()
    found = [d for d in (_to_date(m, today) for m in _DATE_RE.finditer(text)) if d is not None]
    found = found or _relative_dates(text, today)
    if not found:
        return None, None
    start = found[0]
    end = found[1] if len(found) > 1 else start
    span = re.search(r"\b(\d{1,2})\s+days?\b", text, re.IGNORECASE)
    if len(found) == 1 and span and 1 <= int(span.group(1)) <= 60:          # "3 days from 4 Dec"
        end = start + datetime.timedelta(days=int(span.group(1)) - 1)
    if end < start and len(found) > 1 and end.replace(year=end.year + 1) >= start:
        end = end.replace(year=end.year + 1)                   # "28 Dec to 2 Jan": the end is next year
    return start.isoformat(), end.isoformat()


def _extract_reason(text: str) -> str | None:
    """Only the reason the person gave ("for a family trip"), never their whole message; nothing if they gave none."""
    cleaned = text
    for pattern in (_RANGE_DM_RE, _RANGE_MD_RE, _DATE_RE, _NEXT_WEEK_RE, _RELATIVE_RE):
        cleaned = pattern.sub(" ", cleaned)
    m = _REASON_RE.search(cleaned.strip())
    if not m:
        return None
    reason = re.sub(r"\s+", " ", m.group("reason")).strip(" .,")
    if re.search(r"\bleaves?\b|\bdays?\b", reason, re.IGNORECASE):          # "for 3 days", "as annual leave": not a reason
        return None
    return reason[:500] or None


_FOR_OTHERS = re.compile(r"\bon\s+behalf\s+of\b|\bfor\s+(?:someone|somebody|him|her|them|an?\s+(?:employee|colleague|team\s+member)|my\s+(?:team|colleague|employee|reportee))\b", re.I)


def leave_is_for_someone_else(db: Session, organization_id: int, asker_id: int, text: str) -> bool:
    """"Book a leave for Kiran": a form would book it for the asker. A name counts only if a colleague has it as their
    first name, so "for Diwali" or "for a trip" stays a normal booking."""
    from sqlalchemy import func
    from app.modules.hr.models import Employee
    if _FOR_OTHERS.search(text or ""):
        return True
    words = {w.lower() for w in re.findall(r"\bfor\s+([A-Za-z]{2,40})\b", text or "")}
    return bool(words) and db.query(Employee.id).filter(
        Employee.organization_id == organization_id, Employee.id != asker_id, func.lower(Employee.first_name).in_(words)).first() is not None


def draft_book_leave(text: str) -> tuple[dict, list[str]]:
    """Best-effort fields from the user's words; a material field that is not there is never guessed, it is asked for."""
    leave_type = _extract_leave_type(text)
    start_date, end_date = _extract_dates(text)
    missing = []
    if not leave_type:
        missing.append(_CLARIFICATION_PROMPTS["leave_type"])
    if not (start_date and end_date):
        missing.append(_CLARIFICATION_PROMPTS["dates"])
    return ({"leave_type": leave_type, "start_date": start_date, "end_date": end_date, "reason": _extract_reason(text)},
            missing)


def leave_summary(fields: dict) -> str:
    """"Casual leave, Tue 5 Jan 2027 to Wed 6 Jan 2027": the dates are always said back, so a misread one is seen."""
    start, end = (datetime.date.fromisoformat(fields[k]) for k in ("start_date", "end_date"))
    kind = _normalize_leave_type(fields["leave_type"]).replace("_", " ").capitalize()
    said = f"{start:%a} {start.day} {start:%b %Y}"
    if end != start:
        said += f" to {end:%a} {end.day} {end:%b %Y}"
    return f"{kind}{'' if kind == 'Work from home' else ' leave'}, {said}"


def missing_leave_details(fields: dict) -> list[str]:
    return ([] if fields.get("leave_type") else [_CLARIFICATION_PROMPTS["leave_type"]]) + \
           ([] if fields.get("start_date") and fields.get("end_date") else [_CLARIFICATION_PROMPTS["dates"]])


def _normalize_leave_type(raw: str) -> str:
    """Defense-in-depth only — the UI now offers a fixed dropdown of exact
    enum values, so this mainly guards any future caller that passes free
    text (e.g. 'Annual Leave' -> 'annual')."""
    normalized = raw.strip().lower()
    if normalized.endswith(" leave"):
        normalized = normalized[: -len(" leave")].strip()
    return normalized


def _balance_for(db: Session, employee_id: int, organization_id: int, leave_type: str, year: int):
    """The balance the request draws on: this type, the year the leave starts in (as Leaves → Apply Leave reads it,
    including a new year's balance that starts with this leave)."""
    from app.modules.hr import service as hr_service
    return hr_service._year_balance(db, employee_id, organization_id, leave_type, year)


def _application_problem(db: Session, workflow, fields: dict) -> str | None:
    """Why Leaves → Apply Leave would refuse this request (hr.service.check_leave_application), or None."""
    from app.core.exceptions import ZoikoException
    from app.modules.hr import service as hr_service
    from app.modules.hr.schemas import LeaveRequestCreate
    try:
        data = LeaveRequestCreate(employee_id=workflow.employee_id, leave_type=_normalize_leave_type(fields["leave_type"]),
                                  start_date=datetime.date.fromisoformat(fields["start_date"]),
                                  end_date=datetime.date.fromisoformat(fields["end_date"]), reason=fields.get("reason"))
        hr_service.check_leave_application(db, data, workflow.organization_id)
    except ZoikoException as exc:
        return getattr(exc, "message", None) or str(exc.detail)
    except (ValueError, KeyError):
        return "The leave type or dates are not valid."
    return None


def validate_book_leave(db: Session, workflow, fields: dict) -> list[tuple[str, bool, str]]:
    checks = []

    leave_type = fields.get("leave_type")
    valid_types = {lt.value for lt in LeaveType}
    if leave_type:
        leave_type = _normalize_leave_type(leave_type)
    checks.append(("leave_type_present", bool(leave_type), "Leave type is required."
                   if not leave_type else "OK"))
    if leave_type and leave_type not in valid_types:
        checks.append(("leave_type_valid", False,
                        f"'{leave_type}' is not a recognized leave type. Choose one of: {', '.join(sorted(valid_types))}."))

    start_date, end_date = fields.get("start_date"), fields.get("end_date")
    checks.append(("dates_present", bool(start_date and end_date),
                    "Both a start and end date are required." if not (start_date and end_date) else "OK"))

    if start_date and end_date:
        try:
            sd = datetime.date.fromisoformat(start_date)
            ed = datetime.date.fromisoformat(end_date)
            checks.append(("date_order_valid", sd <= ed, "Start date must be on or before the end date." if sd > ed else "OK"))
            checks.append(("not_in_past", sd >= datetime.date.today(),
                            "Leave cannot start in the past." if sd < datetime.date.today() else "OK"))
        except ValueError:
            checks.append(("dates_parseable", False, "Dates must be in YYYY-MM-DD format."))

    if leave_type and leave_type in valid_types and all(ok for _, ok, _ in checks):
        # Everything Leaves → Apply Leave checks, by the same function: the leave policy (offered, notice, longest
        # stretch, eligibility), a required reason, overlapping requests and the balance.
        problem = _application_problem(db, workflow, fields)
        checks.append(("leave_application", problem is None, problem or "OK"))

    return checks


def execute_book_leave(db: Session, workflow, fields: dict, employee_id: int) -> int:
    # Inserted directly rather than via attendance_service.create_leave_request:
    # that helper unconditionally passes created_by= to the LeaveRequest
    # constructor, but LeaveRequest has no created_by column, so it raises.
    # checked again at the moment of writing: another request may have been made since confirmation
    problem = _application_problem(db, workflow, fields)
    if problem:
        raise ActionRefused(problem)
    from app.modules.hr import leave_policy
    start_date = datetime.date.fromisoformat(fields["start_date"])
    end_date = datetime.date.fromisoformat(fields["end_date"])
    leave = LeaveRequest(
        employee_id=workflow.employee_id,
        organization_id=workflow.organization_id,
        leave_type=_normalize_leave_type(fields["leave_type"]),
        start_date=start_date,
        end_date=end_date,
        days=leave_policy.leave_days(db, workflow.organization_id, start_date, end_date),     # the policy's way of counting
        reason=fields.get("reason"),
    )
    from app.modules.hr import leave_documents
    leave_documents.protect_reason(leave)       # a sickness reason is special-category data: never stored in plain text
    db.add(leave)
    db.flush()
    bal = _balance_for(db, workflow.employee_id, workflow.organization_id, leave.leave_type, start_date.year)
    if bal is not None:
        if bal.id is None:
            db.add(bal)
        bal.pending_days = (bal.pending_days or 0) + leave.days          # reserved until decided, as Leaves → Apply Leave does
    return leave.id


def after_book_leave(db: Session, record_id: int, employee_id: int) -> None:
    from app.modules.hr import leave_documents
    booked = db.get(LeaveRequest, record_id)
    if booked is not None:
        from app.modules.hr import leave_notifications
        leave_notifications.leave_submitted(db, booked)            # the approver hears about it, as from Apply Leave
        leave_documents.after_created(db, booked, employee_id)     # isolated: never fails the booking


ACTIONS: dict[str, ActionSpec] = {
    "book_leave": ActionSpec("book_leave", "leave_requests", draft_book_leave, validate_book_leave, execute_book_leave,
                             after_book_leave),
}
