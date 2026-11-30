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

from app.modules.hr import attendance_service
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
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

_CLARIFICATION_PROMPTS = {
    "leave_type": "what type of leave (e.g. annual, sick, casual)",
    "dates": "which dates (a start and end date)",
}


def _extract_leave_type(text: str) -> str | None:
    lowered = text.lower()
    for lt in LeaveType:
        if lt.value in lowered:
            return lt.value
    return None


def _extract_dates(text: str) -> tuple[str | None, str | None]:
    matches = _ISO_DATE_RE.findall(text)
    if not matches:
        return None, None
    if len(matches) == 1:
        return matches[0], matches[0]
    return matches[0], matches[1]


def draft_book_leave(text: str) -> tuple[dict, list[str]]:
    """Best-effort fields from the user's words; a material field that is not there is never guessed, it is asked for."""
    leave_type = _extract_leave_type(text)
    start_date, end_date = _extract_dates(text)
    missing = []
    if not leave_type:
        missing.append(_CLARIFICATION_PROMPTS["leave_type"])
    if not (start_date and end_date):
        missing.append(_CLARIFICATION_PROMPTS["dates"])
    return {"leave_type": leave_type, "start_date": start_date, "end_date": end_date, "reason": text}, missing


def _normalize_leave_type(raw: str) -> str:
    """Defense-in-depth only — the UI now offers a fixed dropdown of exact
    enum values, so this mainly guards any future caller that passes free
    text (e.g. 'Annual Leave' -> 'annual')."""
    normalized = raw.strip().lower()
    if normalized.endswith(" leave"):
        normalized = normalized[: -len(" leave")].strip()
    return normalized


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
            requested_days = (ed - sd).days + 1
            balances = attendance_service.get_leave_balance(db, employee_id=workflow.employee_id, organization_id=workflow.organization_id)
            bal = balances.get(leave_type)
            if bal is None:
                checks.append(("balance_available", False, f"No '{leave_type}' balance record found for you."))
            else:
                remaining = bal["total_days"] - bal["used_days"] - bal["pending_days"]
                checks.append(("balance_sufficient", requested_days <= remaining,
                                "OK" if requested_days <= remaining else
                                f"You requested {requested_days} day(s) but only have {remaining} remaining."))
        except ValueError:
            pass

    return checks


def execute_book_leave(db: Session, workflow, fields: dict, employee_id: int) -> int:
    # Inserted directly rather than via attendance_service.create_leave_request:
    # that helper unconditionally passes created_by= to the LeaveRequest
    # constructor, but LeaveRequest has no created_by column, so it raises.
    start_date = datetime.date.fromisoformat(fields["start_date"])
    end_date = datetime.date.fromisoformat(fields["end_date"])
    leave = LeaveRequest(
        employee_id=workflow.employee_id,
        organization_id=workflow.organization_id,
        leave_type=_normalize_leave_type(fields["leave_type"]),
        start_date=start_date,
        end_date=end_date,
        days=(end_date - start_date).days + 1,
        reason=fields.get("reason"),
    )
    from app.modules.hr import leave_documents
    leave_documents.protect_reason(leave)       # a sickness reason is special-category data: never stored in plain text
    db.add(leave)
    db.flush()
    return leave.id


def after_book_leave(db: Session, record_id: int, employee_id: int) -> None:
    from app.modules.hr import leave_documents
    booked = db.get(LeaveRequest, record_id)
    if booked is not None:
        leave_documents.after_created(db, booked, employee_id)     # isolated: never fails the booking


ACTIONS: dict[str, ActionSpec] = {
    "book_leave": ActionSpec("book_leave", "leave_requests", draft_book_leave, validate_book_leave, execute_book_leave,
                             after_book_leave),
}
