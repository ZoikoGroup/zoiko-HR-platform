"""
adapters/zoiko_hr/data_answers.py — Zoiko HR's answers read straight from HR records (no model): leave balance,
attendance, leave requests, work profile, holidays, headcount, department directory, roster.

Moved unchanged from assistant/orchestration_service.py (the core/adapter split): the core decides WHICH answer a
question needs and whether the asker may have it (tool_registry); this module knows where Zoiko HR keeps the facts and
how to say them. Each function returns a DataAnswer; the core records it as the turn's answer.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.modules.hr import attendance_service
from app.modules.hr.models import Department, Employee, EmployeeStatus, Holiday, LeaveRequest

ROSTER_LIMIT = 100


@dataclass
class DataAnswer:
    text: str
    found: bool                        # False = nothing to report (shown as "no reliable answer")
    record_ref: Optional[str] = None   # the HR record the answer came from, for provenance


# words people use for a leave type -> the balance keys they mean ("sick days" -> sick)
_LEAVE_WORDS = {"sick": ("sick",), "casual": ("casual",), "earned": ("earned", "annual"), "annual": ("annual", "earned"),
                "privilege": ("earned", "annual"), "maternity": ("maternity",), "paternity": ("paternity",),
                "comp": ("comp_off",), "compensatory": ("comp_off",), "unpaid": ("unpaid",), "emergency": ("emergency",)}


def _asked_leave_types(question: str) -> set[str]:
    words = set(re.findall(r"[a-z]+", (question or "").lower()))
    return {k for w in words for k in _LEAVE_WORDS.get(w, ())}


def leave_balance(db: Session, organization_id: int, asker_id: int, subject, question: str = "") -> DataAnswer:
    """The leave balance; only the type asked about when the question names one ("How many sick days do I get?")."""
    is_self = subject.id == asker_id
    balances = attendance_service.get_leave_balance(db, employee_id=subject.id, organization_id=organization_id)
    if not balances:
        who = "You don't" if is_self else f"{subject.full_name} doesn't"
        return DataAnswer(f"{who} have any leave balance records set up yet — contact HR to get this initialized.", False)
    asked = _asked_leave_types(question)
    chosen = {k: b for k, b in balances.items() if k in asked} if asked else {}
    lines = [
        f"{leave_type.replace('_', ' ').title()}: {b['total_days'] - b['used_days'] - b['pending_days']} day(s) remaining "
        f"({b['used_days']} used, {b['pending_days']} pending, {b['total_days']} total for {b['year']})"
        + ("" if b["year"] == datetime.date.today().year else f" [{'next year' if b['year'] > datetime.date.today().year else 'an earlier year'}]")
        for leave_type, b in (chosen or balances).items()
    ]
    whose = "your" if is_self else f"{subject.full_name}'s"
    if chosen:
        names = " and ".join(k.replace("_", " ") for k in chosen)
        lead = f"Here is {whose} {names} leave:"
        tail = "\nFor the rules (how it builds up, carry forward), ask about the leave policy."
        return DataAnswer(f"{lead}\n" + "\n".join(lines) + tail, True, f"leave_balances:employee_id={subject.id}")
    lead = f"Here is {whose} current leave balance:"
    if asked:                                        # a type was named but it is not set up for this person
        lead = f"{'You have' if is_self else subject.full_name + ' has'} no balance for that leave type. " + lead
    return DataAnswer(f"{lead[0].upper()}{lead[1:]}\n" + "\n".join(lines), True, f"leave_balances:employee_id={subject.id}")


def _attendance_period(question: str, today: datetime.date):
    """(first day, last day, label) when the question names a period, else None (the latest record)."""
    q = (question or "").lower()
    monday = today - datetime.timedelta(days=today.weekday())
    first = today.replace(day=1)
    if re.search(r"\bthis\s+week\b", q):
        return monday, today, "this week"
    if re.search(r"\blast\s+week\b", q):
        return monday - datetime.timedelta(days=7), monday - datetime.timedelta(days=1), "last week"
    if re.search(r"\bthis\s+month\b", q):
        return first, today, "this month"
    if re.search(r"\blast\s+month\b", q):
        end = first - datetime.timedelta(days=1)
        return end.replace(day=1), end, "last month"
    if re.search(r"\byesterday\b", q):
        day = today - datetime.timedelta(days=1)
        return day, day, "yesterday"
    if re.search(r"\btoday\b", q):
        return today, today, "today"
    return None


def _as_date(value) -> datetime.date:
    return value if isinstance(value, datetime.date) else datetime.date.fromisoformat(str(value)[:10])


def _attendance_in(records, period, whose: str, ref: str) -> DataAnswer:
    start, end, label = period
    rows = sorted((r for r in records if start <= _as_date(r["date"]) <= end), key=lambda r: str(r["date"]))
    span = f"{start.day} {start:%b}" + (f" to {end.day} {end:%b %Y}" if end != start else f" {start:%Y}")
    if not rows:
        return DataAnswer(f"There are no attendance records for {whose} for {label} ({span}).", True, ref)
    counts: dict[str, int] = {}
    for r in rows:
        kind = str(r["status"]).replace("_", " ")
        counts[kind] = counts.get(kind, 0) + 1
    summary = ", ".join(f"{k}: {n} day{'s' if n != 1 else ''}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
    text = f"Attendance for {whose} {label} ({span}): {summary}."
    if len(rows) <= 7:
        text += "\n" + "\n".join(f"- {_as_date(r['date']):%a %d %b}: {str(r['status']).replace('_', ' ')}"
                                 + (f", in {r['check_in']}" if r["check_in"] else "") + (f", out {r['check_out']}" if r["check_out"] else "") for r in rows)
    return DataAnswer(text, True, ref)


def attendance_status(db: Session, organization_id: int, asker_id: int, subject, question: str = "") -> DataAnswer:
    is_self = subject.id == asker_id
    records = attendance_service.get_all_attendance_records(db, organization_id=organization_id, employee_id=subject.id)
    if not records:
        who = "for you" if is_self else f"for {subject.full_name}"
        return DataAnswer(f"No attendance records were found {who} yet.", False)
    period = _attendance_period(question, datetime.date.today())
    if period:
        return _attendance_in(records, period, "you" if is_self else subject.full_name, f"attendance_records:employee_id={subject.id}")
    latest = records[0]
    whose = "Your" if is_self else f"{subject.full_name}'s"
    answer = (
        f"{whose} most recent attendance record ({latest['date']}) is marked '{latest['status']}'. "
        f"Check-in: {latest['check_in'] or 'n/a'}, check-out: {latest['check_out'] or 'n/a'}."
    )
    return DataAnswer(answer, True, f"attendance_records:employee_id={subject.id}")


def leave_status(db: Session, organization_id: int, asker_id: int, subject) -> DataAnswer:
    is_self = subject.id == asker_id
    requests = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.organization_id == organization_id, LeaveRequest.employee_id == subject.id)
        .order_by(LeaveRequest.created_at.desc())
        .limit(5)
        .all()
    )
    if not requests:
        who = "You haven't" if is_self else f"{subject.full_name} hasn't"
        return DataAnswer(f"{who} made any leave requests yet. You can apply under Leaves → Apply Leave.", True)

    def _val(v):
        return str(getattr(v, "value", v) or "").replace("_", " ")

    lines = [
        f"- {_val(r.leave_type).title()} leave, {r.start_date:%d %b %Y}"
        + (f" – {r.end_date:%d %b %Y}" if r.end_date and r.end_date != r.start_date else "")
        + (f" ({r.days:g} day{'s' if r.days != 1 else ''})" if r.days else "")
        + f": **{_val(r.status).title()}**"
        for r in requests
    ]
    lead = "Your most recent leave requests:" if is_self else f"{subject.full_name}'s most recent leave requests:"
    return DataAnswer(f"{lead}\n" + "\n".join(lines), True, f"leave_requests:employee_id={subject.id}")


_BIRTHDAY_Q = re.compile(r"\b(?:birthday|birth\s*date|date\s+of\s+birth|dob|d\.o\.b|born)\b", re.I)
_MANAGER_Q = re.compile(r"\b(manager|supervisor|boss|team\s+lead|lead|report\s+to)\b", re.I)


def my_profile(db: Session, organization_id: int, asker_id: int, subject, question: str = "") -> DataAnswer:
    """Work details; a question about the manager gets the manager (or says plainly that none is set)."""
    is_self = subject.id == asker_id
    department = db.get(Department, subject.department_id) if subject.department_id else None
    manager = db.get(Employee, subject.reporting_manager_id) if subject.reporting_manager_id else None
    if _BIRTHDAY_Q.search(question or ""):
        return _own_birthday(subject, is_self)
    several = re.search(r"\b(?:join\w*|department|designation|title|role|code|id|email|employment)\b", question or "", re.I)
    if _MANAGER_Q.search(question or "") and not several:
        whose = "Your" if is_self else f"{subject.full_name}'s"
        if manager is not None:
            return DataAnswer(f"{whose} reporting manager is {manager.full_name}.", True, f"employees:id={subject.id}")
        return DataAnswer(f"{whose} record has no reporting manager set yet. HR can add it in the employee's profile "
                          "(Employees → edit → Reporting manager).", False)
    designation = getattr(subject, "designation", None)
    facts = [
        ("Job title", getattr(designation, "title", None) or subject.job_title),
        ("Department", getattr(department, "name", None)),
        ("Reporting manager", getattr(manager, "full_name", None)),
        ("Employee code", subject.employee_code),
        ("Date of joining", f"{subject.date_of_joining:%d %b %Y}" if subject.date_of_joining else None),
        ("Employment type", str(getattr(subject.employment_type, "value", subject.employment_type) or "").replace("_", " ").title() or None),
        ("Work email", subject.work_email),
    ]
    known = [f"- {label}: {value}" for label, value in facts if value]
    if not known:
        who = "Your" if is_self else f"{subject.full_name}'s"
        return DataAnswer(f"{who} work profile has no details filled in yet — HR can update it.", False)
    lead = "Here are your work details:" if is_self else f"Here are {subject.full_name}'s work details:"
    tail = "\nTo correct anything, see Profile → My Profile or contact HR." if is_self else ""
    return DataAnswer(f"{lead}\n" + "\n".join(known) + tail, True, f"employees:id={subject.id}")


def _own_birthday(subject, is_self: bool, today: Optional[datetime.date] = None) -> DataAnswer:
    """A date of birth goes only to the person themselves (never to their manager through the chat)."""
    if not is_self:
        return DataAnswer("For privacy, I only share a date of birth with the person themselves. HR can see it in the "
                          "employee's profile.", False)
    dob = subject.date_of_birth
    if not dob:
        return DataAnswer("Your date of birth isn't in Zoiko HR yet. You can add it under Profile → My Profile, or ask "
                          "HR to add it.", False)
    today = today or datetime.date.today()
    nxt = _next_on(dob.month, dob.day, today)
    days = (nxt - today).days
    when = ("today. Happy birthday!" if days == 0 else "tomorrow." if days == 1
            else f"on {nxt:%a %d %b} (in {days} days).")
    return DataAnswer(f"Your date of birth in Zoiko HR is {dob:%d %b %Y}. Your next birthday is {when}\n"
                      "To correct it, see Profile → My Profile or contact HR.", True, f"employees:id={subject.id}")


def holidays(db: Session, organization_id: int) -> DataAnswer:
    """The organization's upcoming holidays — org-wide reference data, like the directory."""
    rows = (
        db.query(Holiday)
        .filter(Holiday.organization_id == organization_id, Holiday.is_active.is_(True),
                Holiday.date >= datetime.date.today())
        .order_by(Holiday.date)
        .limit(10)
        .all()
    )
    if not rows:
        return DataAnswer("Your organization hasn't added any upcoming holidays in Zoiko HR yet — HR can add "
                          "them under Attendance → Holiday Calendar.", False)
    lines = [f"- {h.date:%a %d %b %Y}: {h.name}" for h in rows]
    return DataAnswer("Upcoming holidays:\n" + "\n".join(lines), True, f"holidays:organization_id={organization_id}")


def org_headcount(db: Session, organization_id: int) -> DataAnswer:
    """Organization-wide headcount is a real HR record lookup, not a knowledge-base question."""
    count = (
        db.query(Employee)
        .filter(Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE)
        .count()
    )
    answer = f"There {'is' if count == 1 else 'are'} currently {count} active employee{'' if count == 1 else 's'} in your organization."
    return DataAnswer(answer, True, f"employees:organization_id={organization_id}")


def department_directory(db: Session, organization_id: int, candidate: str) -> DataAnswer:
    """Who's in a given department — open company-directory data, same trust tier as headcount. Succeeds only when the
    candidate phrase matches a real department; otherwise lists the departments rather than guessing."""
    candidate = candidate.lower()
    departments = (
        db.query(Department)
        .filter(Department.organization_id == organization_id, Department.is_active.is_(True))
        .all()
    )
    if not candidate.strip():                       # "List the departments": all of them, with how many people each
        if not departments:
            return DataAnswer("No departments are set up in your organization yet. HR can add them under "
                              "Zoiko HR → Departments.", False)
        counts = dict(
            db.query(Employee.department_id, func.count(Employee.id))
            .filter(Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE)
            .group_by(Employee.department_id).all()
        )
        lines = [f"- {d.name} ({counts.get(d.id, 0)})" for d in sorted(departments, key=lambda d: d.name)]
        return DataAnswer(f"Departments in your organization ({len(departments)}):\n" + "\n".join(lines), True,
                          f"departments:organization_id={organization_id}")

    def _initials(name: str) -> str:
        return "".join(word[0] for word in name.split()).lower()

    matches = [
        d for d in departments
        if candidate == d.name.lower() or candidate in d.name.lower() or d.name.lower() in candidate
        or candidate == _initials(d.name)
    ]
    if len(matches) != 1:
        available = ", ".join(sorted(d.name for d in departments)) or "no departments are set up yet"
        message = (
            f"I couldn't find a single department matching '{candidate}'. Departments in your organization: {available}."
            if departments else
            "No departments are set up in your organization yet."
        )
        return DataAnswer(message, False)

    department = matches[0]
    members = (
        db.query(Employee)
        .options(joinedload(Employee.designation))          # read per member below
        .filter(Employee.organization_id == organization_id, Employee.department_id == department.id,
                Employee.status == EmployeeStatus.ACTIVE)
        .all()
    )
    if not members:
        return DataAnswer(f"The {department.name} department has no active employees listed.", False)
    lines = [f"- {m.full_name}" + (f" ({m.designation.title})" if m.designation else "") for m in members]
    answer = f"{department.name} department ({len(members)} {'person' if len(members) == 1 else 'people'}):\n" + "\n".join(lines)
    return DataAnswer(answer, True, f"departments:id={department.id}")


def my_team(db: Session, manager) -> DataAnswer:
    """The asker's direct reports (the reporting line). Nobody reporting to them is a normal answer, not an error."""
    from app.modules.assistant.adapters.zoiko_hr import platform as hr_platform
    members = [m for m in hr_platform.team_members(db, manager) if m.status == EmployeeStatus.ACTIVE]
    if not members:
        return DataAnswer("No one reports to you in Zoiko HR. If that's wrong, HR can set the reporting manager on "
                          "each employee's profile.", False)
    lines = [f"- {m.full_name}" + (f" ({m.job_title})" if m.job_title else "") for m in members]
    return DataAnswer(f"Your team ({len(members)} {'person' if len(members) == 1 else 'people'} reporting to you):\n"
                      + "\n".join(lines), True, f"employees:reporting_manager_id={manager.id}")


def employee_roster(db: Session, organization_id: int) -> DataAnswer:
    """Company-wide people list (names + role), same HR-record trust tier as headcount and the department directory."""
    base = db.query(Employee).filter(
        Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE
    )
    total = base.count()
    if not total:
        return DataAnswer("No active employees are listed in your organization yet.", False)
    members = (
        base.options(joinedload(Employee.designation))   # read per member below
        .order_by(Employee.first_name, Employee.last_name, Employee.id)   # full_name is a Python property, not a column
        .limit(ROSTER_LIMIT)
        .all()
    )
    lines = [f"- {m.full_name}" + (f" ({m.designation.title})" if m.designation else "") for m in members]
    head = f"There {'is' if total == 1 else 'are'} {total} active employee{'' if total == 1 else 's'}"
    answer = head + (":\n" if total <= ROSTER_LIMIT else f". Here are the first {ROSTER_LIMIT}:\n") + "\n".join(lines)
    return DataAnswer(answer, True, f"employees:organization_id={organization_id}")


def role_of(db: Session, employee_id: int) -> Optional[str]:
    """The employee's role ("employee", "manager", "hr_admin", "admin"), for which pages their menu has."""
    role = db.query(Employee.role).filter(Employee.id == employee_id).scalar()
    return getattr(role, "value", role)


def _next_on(month: int, day: int, after: datetime.date) -> datetime.date:
    """The next date (on or after `after`) falling on this day and month; 29 Feb is the 28th in other years."""
    for year in (after.year, after.year + 1):
        try:
            d = datetime.date(year, month, day)
        except ValueError:
            d = datetime.date(year, month, 28)
        if d >= after:
            return d
    return datetime.date(after.year + 1, month, min(day, 28))
