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

from app.modules.hr.models import LeaveBalance, LeaveRequest, LeaveType


@dataclass(frozen=True)
class ActionSpec:
    workflow_type: str
    target_record_type: str                                   # the table the executor writes
    draft: Callable[[str], tuple[dict, list[str]]]           # (fields from the user's words, what is missing)
    validate: Callable                                        # (db, workflow, fields) -> [(check, ok, message)]
    execute: Callable                                         # (db, workflow, fields, employee_id) -> record id
    after: Optional[Callable] = None                          # (db, record_id, employee_id), after commit; never fails it
    # What the person sees on the card. Defaults are the book_leave ones, so that action is unchanged.
    title: str = "Leave request draft"
    submit_label: str = "Submit leave request"
    confirm_label: str = "Confirm request"
    success_text: str = "Leave request submitted successfully."
    editable: bool = True                                     # False: the fields are shown, not edited (the plan is what is approved)
    # Optional hooks for actions that act on someone else's record (the Workflow Agent's):
    draft_ctx: Optional[Callable] = None                      # (db, user, text) -> (fields, what is missing); replaces `draft`
    authorize: Optional[Callable] = None                      # (db, user) -> None, or what to tell a person who may not use it
    describe: Optional[Callable] = None                       # (db, workflow, fields) -> {"summary", "plan", "notes"} for the card
    ask: str = "I need a bit more before you can submit it"   # the clarifying question's lead-in
    drafted: str = "I've drafted a leave request based on your message. Review the details and confirm to submit it."
    started: str = "I've started a leave request"             # the answer when something is still missing
    # Second-person approval: (db, workflow, fields) -> why another person must approve first, or None. When it returns text, the
    # person who asked cannot execute until a different authorised person has approved the exact same plan.
    second_approval: Optional[Callable] = None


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


def _extract_dates(text: str, today: datetime.date | None = None) -> tuple[str | None, str | None]:
    today = today or datetime.date.today()
    found = [d for d in (_to_date(m, today) for m in _DATE_RE.finditer(text)) if d is not None]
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
    cleaned = _DATE_RE.sub(" ", text)
    m = _REASON_RE.search(cleaned.strip())
    if not m:
        return None
    reason = re.sub(r"\s+", " ", m.group("reason")).strip(" .,")
    return reason[:500] or None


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


def _normalize_leave_type(raw: str) -> str:
    """Defense-in-depth only — the UI now offers a fixed dropdown of exact
    enum values, so this mainly guards any future caller that passes free
    text (e.g. 'Annual Leave' -> 'annual')."""
    normalized = raw.strip().lower()
    if normalized.endswith(" leave"):
        normalized = normalized[: -len(" leave")].strip()
    return normalized


def _balance_for(db: Session, employee_id: int, organization_id: int, leave_type: str, year: int):
    """The balance the request draws on: this type, the year the leave starts in (as Leaves → Apply Leave reads it)."""
    return (
        db.query(LeaveBalance)
        .filter(LeaveBalance.employee_id == employee_id, LeaveBalance.organization_id == organization_id,
                LeaveBalance.leave_type == leave_type, LeaveBalance.year == year)
        .first()
    )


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

    if leave_type and leave_type in valid_types and start_date and end_date:
        try:
            sd = datetime.date.fromisoformat(start_date)
            ed = datetime.date.fromisoformat(end_date)
            from app.modules.hr import leave_policy
            # the organisation's leave policy: days counted its way, and the type's rules (offered, notice, eligibility…)
            requested_days = leave_policy.leave_days(db, workflow.organization_id, sd, ed)
            try:
                from app.modules.employee.models import Employee as _Emp
                me = db.query(_Emp).filter(_Emp.id == workflow.employee_id).first()
                leave_policy.check_application(db, workflow.organization_id, me, leave_type, sd, requested_days)
                checks.append(("leave_policy", True, "OK"))
            except Exception as exc:                          # the policy's own message, shown to the person
                checks.append(("leave_policy", False, getattr(exc, "message", None) or str(exc)))
            bal = _balance_for(db, workflow.employee_id, workflow.organization_id, leave_type, sd.year)
            if bal is not None:
                # Same rule as Leaves → Apply Leave: a balance that is set up must cover the days. With no balance set
                # up for this type, the request still goes to the approver, who decides (the app does not block it).
                remaining = bal.total_days - bal.used_days - bal.pending_days
                checks.append(("balance_sufficient", requested_days <= remaining,
                                "OK" if requested_days <= remaining else
                                f"You requested {requested_days} day(s) but only have {remaining:g} {leave_type} "
                                f"day(s) left for {sd.year}."))
        except ValueError:
            pass

    return checks


def execute_book_leave(db: Session, workflow, fields: dict, employee_id: int) -> int:
    # Inserted directly rather than via attendance_service.create_leave_request:
    # that helper unconditionally passes created_by= to the LeaveRequest
    # constructor, but LeaveRequest has no created_by column, so it raises.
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
        bal.pending_days += leave.days          # reserved until decided, as Leaves → Apply Leave does
    return leave.id


def after_book_leave(db: Session, record_id: int, employee_id: int) -> None:
    from app.modules.hr import leave_documents
    booked = db.get(LeaveRequest, record_id)
    if booked is not None:
        from app.modules.hr import leave_notifications
        leave_notifications.leave_submitted(db, booked)            # the approver hears about it, as from Apply Leave
        leave_documents.after_created(db, booked, employee_id)     # isolated: never fails the booking


from app.modules.assistant.adapters.zoiko_hr import documents_action as _docs   # noqa: E402
from app.modules.assistant.adapters.zoiko_hr import onboarding_action as _onb   # noqa: E402
from app.modules.assistant.adapters.zoiko_hr import employee_action as _emp     # noqa: E402
from app.modules.assistant.adapters.zoiko_hr import reminders_action as _rem    # noqa: E402

ACTIONS: dict[str, ActionSpec] = {
    "book_leave": ActionSpec("book_leave", "leave_requests", draft_book_leave, validate_book_leave, execute_book_leave,
                             after_book_leave),
    # Workflow Agent (AI-004): prepare a new hire's onboarding through the New Hires screen's own services
    "prepare_onboarding": ActionSpec(
        "prepare_onboarding", "onboarding_new_hires", lambda text: ({}, []), _onb.validate, _onb.execute, None,
        title="Prepare onboarding", submit_label="Prepare onboarding", confirm_label="Approve this plan",
        success_text="Onboarding prepared. Review the documents and checklist on New Hires.", editable=False,
        draft_ctx=_onb.draft, authorize=_onb.authorize, describe=_onb.describe,
        drafted="Here is what I will do for this new hire. Nothing happens until you approve the plan.",
        started="I couldn't set up the onboarding yet"),
    # Workflow Agent (AI-005, AI-006): the approved onboarding documents (Job Description, NDA, Affidavit, Daily KPI …) put in
    # the hire's prepared queue for HR to review and send; approved wording only, nothing sent, issued or signed
    "prepare_documents": ActionSpec(
        "prepare_documents", "onboarding_new_hires", lambda text: ({}, []), _docs.validate, _docs.execute, None,
        title="Prepare documents", submit_label="Prepare documents", confirm_label="Approve this plan",
        success_text="Documents prepared for your review. Nothing has been sent.", editable=False,
        draft_ctx=_docs.draft, authorize=_onb.authorize, describe=_docs.describe,
        drafted="Here is what I found for this new hire's documents. Nothing happens until you approve the plan.",
        started="I couldn't prepare the documents yet"),
    # Workflow Agent: one change to one employee record (job title, department, reporting manager, phone). Department and reporting
    # manager also need a second person's approval before they run.
    "update_employee_record": ActionSpec(
        "update_employee_record", "employees", lambda text: ({}, []), _emp.validate, _emp.execute, None,
        title="Change employee record", submit_label="Change record", confirm_label="Approve this change",
        success_text="The employee record has been updated.", editable=False,
        draft_ctx=_emp.draft, authorize=_emp.authorize, describe=_emp.describe, second_approval=_emp.second_approval,
        drafted="Here is the change I would make. Nothing changes until you approve it.",
        started="I couldn't set up that change yet"),
    # Workflow Agent: remind the owners of overdue onboarding and exit tasks (a notification, nothing else changes)
    "send_task_reminders": ActionSpec(
        "send_task_reminders", "notifications", lambda text: ({}, []), _rem.validate, _rem.execute, None,
        title="Send task reminders", submit_label="Send reminders", confirm_label="Approve and send",
        success_text="Reminders sent.", editable=False,
        draft_ctx=_rem.draft, authorize=_rem.authorize, describe=_rem.describe,
        drafted="Here is who I would remind. Nothing is sent until you approve.",
        started="I couldn't set up the reminders yet"),
}
