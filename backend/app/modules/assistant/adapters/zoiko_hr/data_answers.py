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
from app.modules.hr.models import (AttendanceRecord, AttendanceStatus, Department, Employee, EmployeeStatus, Holiday,
                                   LeaveRequest, RequestStatus)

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


def attendance_status(db: Session, organization_id: int, asker_id: int, subject) -> DataAnswer:
    is_self = subject.id == asker_id
    records = attendance_service.get_all_attendance_records(db, organization_id=organization_id, employee_id=subject.id)
    if not records:
        who = "for you" if is_self else f"for {subject.full_name}"
        return DataAnswer(f"No attendance records were found {who} yet.", False)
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
    if _MANAGER_Q.search(question or ""):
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
        .order_by(Employee.full_name)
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


# ── HR reports (M7.2): organization-wide figures for HR and admins ──────────────────────────────────────────────────
# Who may ask is decided before these run (tool_registry: org-wide leave / attendance / joining data is HR and admin only).
# They never show a leave's type or reason: who is away and when is enough, the Leave screen has the rest.

REPORT_LIST_LIMIT = 25
_OPEN_LEAVE = (RequestStatus.PENDING, RequestStatus.IN_PROGRESS)


def _period(question: str, today: datetime.date, default: str = "today") -> tuple[datetime.date, datetime.date, str]:
    """The days a report question covers: today, tomorrow, this/next week or this/last month."""
    q = question.lower()
    monday = today - datetime.timedelta(days=today.weekday())
    first = today.replace(day=1)
    if re.search(r"\bnext\s+week\b", q):
        start = monday + datetime.timedelta(days=7)
        return start, start + datetime.timedelta(days=6), "next week"
    if re.search(r"\b(this|current)\s+week\b|\bweekly\b", q):
        return monday, monday + datetime.timedelta(days=6), "this week"
    if re.search(r"\bnext\s+month\b", q):
        nstart = (first + datetime.timedelta(days=32)).replace(day=1)
        nend = (nstart + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
        return nstart, nend, "next month"
    if re.search(r"\blast\s+month\b|\bprevious\s+month\b", q):
        end = first - datetime.timedelta(days=1)
        return end.replace(day=1), end, end.strftime("in %B %Y")
    if re.search(r"\b(this|current)\s+month\b|\bmonthly\b|\bmonth\b", q):
        nxt = (first + datetime.timedelta(days=32)).replace(day=1)
        return first, nxt - datetime.timedelta(days=1), "this month"
    if re.search(r"\btomorrow\b", q):
        t = today + datetime.timedelta(days=1)
        return t, t, "tomorrow"
    if default == "month":
        nxt = (first + datetime.timedelta(days=32)).replace(day=1)
        return first, nxt - datetime.timedelta(days=1), "this month"
    return today, today, "today"


def _span(a: datetime.date, b: datetime.date) -> str:
    return f"{a:%d %b}" if a == b else f"{a:%d %b} – {b:%d %b}"


def _names(db: Session, organization_id: int, ids) -> dict[int, Employee]:
    ids = set(ids)
    if not ids:
        return {}
    return {e.id: e for e in db.query(Employee).filter(Employee.organization_id == organization_id, Employee.id.in_(ids))}


def _within(query, column, only_ids):
    """A manager's team report: only their reports' rows. None = the whole organization (HR and admins)."""
    return query if only_ids is None else query.filter(column.in_(list(only_ids) or [-1]))


def _scope_words(only_ids) -> tuple[str, str]:
    """(" in your team", "your team") for a manager's report, ("", "your organization") for HR."""
    return (" in your team", "your team") if only_ids is not None else ("", "your organization")


def _bullets(lines: list[str]) -> str:
    more = len(lines) - REPORT_LIST_LIMIT
    return "\n".join(lines[:REPORT_LIST_LIMIT]) + (f"\n…and {more} more." if more > 0 else "")


def who_is_on_leave(db: Session, organization_id: int, question: str = "",
                    today: Optional[datetime.date] = None, only_ids=None) -> DataAnswer:
    """Approved leave overlapping the period asked about (today by default); requests still waiting are counted apart."""
    today = today or datetime.date.today()
    start, end, label = _period(question, today)
    in_team, _ = _scope_words(only_ids)
    rows = (_within(db.query(LeaveRequest), LeaveRequest.employee_id, only_ids)
            .filter(LeaveRequest.organization_id == organization_id, LeaveRequest.start_date <= end,
                    LeaveRequest.end_date >= start,
                    LeaveRequest.status.in_([RequestStatus.APPROVED, *_OPEN_LEAVE]))
            .order_by(LeaveRequest.start_date).all())
    people = _names(db, organization_id, (r.employee_id for r in rows))
    approved = [r for r in rows if r.status == RequestStatus.APPROVED and r.employee_id in people]
    waiting = sum(1 for r in rows if r.status in _OPEN_LEAVE)
    tail = (f"\n{waiting} more leave request{'' if waiting == 1 else 's'} for {label} {'is' if waiting == 1 else 'are'} "
            "still waiting for approval." if waiting else "")
    ref = f"leave_requests:organization_id={organization_id}"
    if not approved:
        return DataAnswer(f"No one{in_team} is on approved leave {label}." + tail, True, ref)
    lines = [f"- {people[r.employee_id].full_name} ({_span(r.start_date, r.end_date)})" for r in approved]
    count = len({r.employee_id for r in approved})
    return DataAnswer(f"On leave{in_team} {label} ({count} {'person' if count == 1 else 'people'}):\n" + _bullets(lines) + tail
                      + "\nDetails are under Leave.", True, ref)


_STATUS_WORDS = {AttendanceStatus.PRESENT: "present", AttendanceStatus.LATE: "late", AttendanceStatus.REMOTE: "remote",
                 AttendanceStatus.HALF_DAY: "half day", AttendanceStatus.ABSENT: "absent", AttendanceStatus.ON_LEAVE: "on leave",
                 AttendanceStatus.MISSED_PUNCH: "missed check-out", AttendanceStatus.HOLIDAY: "holiday",
                 AttendanceStatus.WEEKLY_OFF: "weekly off"}


def attendance_report(db: Session, organization_id: int, question: str = "",
                      today: Optional[datetime.date] = None, only_ids=None) -> DataAnswer:
    """Today: how many checked in, by status, and who has not checked in (not on approved leave). A month: the days
    recorded by status."""
    today = today or datetime.date.today()
    start, end, label = _period(question, today)
    ref = f"attendance_records:organization_id={organization_id}"
    in_team, _ = _scope_words(only_ids)
    base = _within(db.query(AttendanceRecord), AttendanceRecord.employee_id, only_ids).filter(AttendanceRecord.organization_id == organization_id,
                                             AttendanceRecord.is_deleted.isnot(True),
                                             AttendanceRecord.date >= start, AttendanceRecord.date <= min(end, today))
    if start != end:
        counts = dict(base.with_entities(AttendanceRecord.status, func.count(AttendanceRecord.id))
                      .group_by(AttendanceRecord.status).all())
        if not counts:
            return DataAnswer(f"No attendance has been recorded{in_team} {label} yet.", False)
        parts = [f"- {_STATUS_WORDS.get(k, getattr(k, 'value', k))}: {n}" for k, n in
                 sorted(counts.items(), key=lambda kv: -kv[1])]
        return DataAnswer(f"Attendance{in_team} {label} ({_span(start, min(end, today))}), days recorded by status:\n"
                          + "\n".join(parts) + "\nThe full report is under Attendance.", True, ref)
    if start > today:
        return DataAnswer("Attendance for a future day isn't recorded yet. Ask who is on leave tomorrow instead.", False)
    active = {e.id: e for e in _within(db.query(Employee), Employee.id, only_ids).filter(
        Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE)}
    records = [r for r in base.all() if r.employee_id in active]
    by_status: dict = {}
    for r in records:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    on_leave = {r.employee_id for r in _within(db.query(LeaveRequest.employee_id), LeaveRequest.employee_id, only_ids).filter(
        LeaveRequest.organization_id == organization_id, LeaveRequest.status == RequestStatus.APPROVED,
        LeaveRequest.start_date <= start, LeaveRequest.end_date >= start)}
    seen = {r.employee_id for r in records}
    missing = sorted((e for i, e in active.items() if i not in seen and i not in on_leave), key=lambda e: e.full_name)
    n = len(active)
    who = ("person" if n == 1 else "people") if only_ids is not None else f"active employee{'' if n == 1 else 's'}"
    head = f"Attendance{in_team} {label} ({start:%a %d %b}), {n} {who}:"
    lines = [f"- {_STATUS_WORDS.get(k, getattr(k, 'value', k))}: {n}" for k, n in sorted(by_status.items(), key=lambda kv: -kv[1])]
    leave_only = len(on_leave & set(active) - seen)
    if leave_only:
        lines.append(f"- on approved leave: {leave_only}")
    lines.append(f"- not checked in yet: {len(missing)}")
    body = head + "\n" + "\n".join(lines)
    if missing:
        body += "\n\nNot checked in yet:\n" + _bullets([f"- {e.full_name}" for e in missing])
    return DataAnswer(body + "\nThe full register is under Attendance.", True, ref)


def pending_leave_approvals(db: Session, organization_id: int, today: Optional[datetime.date] = None,
                            only_ids=None) -> DataAnswer:
    """Leave requests still waiting for a decision, oldest first."""
    today = today or datetime.date.today()
    in_team, _ = _scope_words(only_ids)
    rows = (_within(db.query(LeaveRequest), LeaveRequest.employee_id, only_ids)
            .filter(LeaveRequest.organization_id == organization_id, LeaveRequest.status.in_(list(_OPEN_LEAVE)))
            .order_by(LeaveRequest.created_at, LeaveRequest.id).all())
    ref = f"leave_requests:organization_id={organization_id}"
    if not rows:
        return DataAnswer(f"There are no leave requests{in_team} waiting for approval.", True, ref)
    people = _names(db, organization_id, (r.employee_id for r in rows))
    started = sum(1 for r in rows if r.start_date <= today)
    lines = [f"- {people[r.employee_id].full_name if r.employee_id in people else 'An employee'}: "
             f"{_span(r.start_date, r.end_date)} ({r.days} day{'' if r.days == 1 else 's'})" for r in rows]
    warn = (f"\n{started} of them {'starts' if started == 1 else 'start'} today or already started." if started else "")
    return DataAnswer(f"{len(rows)} leave request{'' if len(rows) == 1 else 's'}{in_team} waiting for approval, oldest first:\n"
                      + _bullets(lines) + warn + "\nReview them under Leave.", True, ref)


_JOINING_STATUSES = (EmployeeStatus.ACTIVE, EmployeeStatus.PENDING, EmployeeStatus.ON_LEAVE)


def new_joiners(db: Session, organization_id: int, question: str = "",
                today: Optional[datetime.date] = None, only_ids=None) -> DataAnswer:
    """People joining in the period asked about (this month by default), including those starting later in it."""
    today = today or datetime.date.today()
    start, end, label = _period(question, today, default="month")
    in_team, _ = _scope_words(only_ids)
    rows = sorted(_within(db.query(Employee), Employee.id, only_ids).filter(Employee.organization_id == organization_id,
                                            Employee.date_of_joining >= start, Employee.date_of_joining <= end,
                                            Employee.status.in_(_JOINING_STATUSES))
                  .all(), key=lambda e: (e.date_of_joining, e.full_name))
    ref = f"employees:organization_id={organization_id}"
    if not rows:
        return DataAnswer(f"No one{in_team} joins {label} ({_span(start, end)}).", True, ref)
    lines = [f"- {e.full_name}" + (f" ({e.job_title})" if e.job_title else "") + f", {'joined' if e.date_of_joining < today else 'joining'} {e.date_of_joining:%d %b %Y}"
             for e in rows]
    return DataAnswer(f"New joiners{in_team} {label} ({len(rows)}):\n" + _bullets(lines), True, ref)


# ── more HR reports: celebrations, probation ending, documents expiring ─────────────────────────────────────────────
DEFAULT_HORIZON_DAYS = 30


def _horizon(question: str, today: datetime.date) -> tuple[datetime.date, datetime.date, str]:
    """A period named in the question, else the next 30 days."""
    q = question.lower()
    if re.search(r"\b(today|tomorrow|week|month|weekly|monthly)\b", q):
        start, end, label = _period(question, today)
        return max(start, today) if "last" not in q else start, end, label
    return today, today + datetime.timedelta(days=DEFAULT_HORIZON_DAYS), f"in the next {DEFAULT_HORIZON_DAYS} days"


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


def _when(d: datetime.date, today: datetime.date) -> str:
    days = (d - today).days
    return "today" if days == 0 else "tomorrow" if days == 1 else f"{d:%a %d %b}"


def celebrations(db: Session, organization_id: int, question: str = "", today: Optional[datetime.date] = None,
                 only_ids=None) -> DataAnswer:
    """Birthdays (day and month only: never the year or an age) and work anniversaries coming up."""
    today = today or datetime.date.today()
    start, end, label = _horizon(question, today)
    in_team, _ = _scope_words(only_ids)
    q = question.lower()
    want_birthdays = "anniversar" not in q or "birthday" in q
    want_anniversaries = "birthday" not in q or "anniversar" in q
    people = _within(db.query(Employee), Employee.id, only_ids).filter(
        Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE).all()
    birthdays, anniversaries = [], []
    for e in people:
        if want_birthdays and e.date_of_birth:
            d = _next_on(e.date_of_birth.month, e.date_of_birth.day, start)
            if d <= end:
                birthdays.append((d, f"- {e.full_name}: {_when(d, today)}"))
        if want_anniversaries and e.date_of_joining:
            d = _next_on(e.date_of_joining.month, e.date_of_joining.day, start)
            years = d.year - e.date_of_joining.year
            if d <= end and years >= 1:
                anniversaries.append((d, f"- {e.full_name}: {years} year{'' if years == 1 else 's'} on {_when(d, today)}"))
    parts = []
    if want_birthdays:
        parts.append(f"Birthdays{in_team} {label} ({len(birthdays)}):\n" + _bullets([t for _, t in sorted(birthdays)])
                     if birthdays else f"No birthdays{in_team} {label}.")
    if want_anniversaries:
        parts.append(f"Work anniversaries{in_team} {label} ({len(anniversaries)}):\n"
                     + _bullets([t for _, t in sorted(anniversaries)]) if anniversaries
                     else f"No work anniversaries{in_team} {label}.")
    return DataAnswer("\n\n".join(parts), True, f"employees:organization_id={organization_id}")


def probation_ending(db: Session, organization_id: int, question: str = "", today: Optional[datetime.date] = None,
                     only_ids=None) -> DataAnswer:
    """Probation periods still to be decided: ending in the period asked about (next 30 days by default), and any that
    already ended without a decision."""
    from app.modules.hr.models import EmployeeLifecycle as L
    today = today or datetime.date.today()
    _, end, label = _horizon(question, today)
    in_team, _ = _scope_words(only_ids)
    rows = (_within(db.query(L), L.employee_id, only_ids)
            .filter(L.organization_id == organization_id, L.event_type == "probation_end", L.status == "pending").all())
    rows = [(r.effective_date or r.event_date, r) for r in rows]
    rows = sorted([(d, r) for d, r in rows if d and d <= end], key=lambda x: x[0])
    people = _names(db, organization_id, (r.employee_id for _, r in rows))
    rows = [(d, r) for d, r in rows if r.employee_id in people and people[r.employee_id].status == EmployeeStatus.ACTIVE]
    ref = f"employee_lifecycle:organization_id={organization_id}"
    if not rows:
        return DataAnswer(f"No probation periods{in_team} end {label}, and none are waiting for a decision.", True, ref)
    overdue = [(d, r) for d, r in rows if d < today]
    upcoming = [(d, r) for d, r in rows if d >= today]
    parts = []
    if upcoming:
        parts.append(f"Probation ending{in_team} {label} ({len(upcoming)}):\n"
                     + _bullets([f"- {people[r.employee_id].full_name}: ends {_when(d, today)}" for d, r in upcoming]))
    if overdue:
        parts.append(f"Probation already ended, waiting for a decision ({len(overdue)}):\n"
                     + _bullets([f"- {people[r.employee_id].full_name}: ended {d:%d %b %Y}" for d, r in overdue]))
    return DataAnswer("\n\n".join(parts) + "\nConfirm, extend or close each one under Performance → Probation & PIPs.",
                      True, ref)


def expiring_documents(db: Session, organization_id: int, question: str = "",
                       today: Optional[datetime.date] = None) -> DataAnswer:
    """Documents, policies and certificates on the expiry register that still need a decision: expiring in the period
    asked about (next 30 days by default) or already expired."""
    from app.modules.doc_templates.models import DocumentExpiryItem as X
    today = today or datetime.date.today()
    _, end, label = _horizon(question, today)
    rows = (db.query(X).filter(X.organization_id == organization_id, X.status == "OPEN", X.expiry_date <= end)
            .order_by(X.expiry_date, X.id).all())
    ref = f"document_expiry_items:organization_id={organization_id}"
    if not rows:
        return DataAnswer(f"Nothing on the expiry register expires {label}, and nothing has expired without a decision.",
                          True, ref)
    people = _names(db, organization_id, (r.owner_employee_id for r in rows if r.owner_employee_id))

    def line(r):
        who = f" ({people[r.owner_employee_id].full_name})" if r.owner_employee_id in people else ""
        when = f"expired {r.expiry_date:%d %b %Y}" if r.expiry_date < today else f"expires {_when(r.expiry_date, today)}"
        return f"- {r.title}{who}: {when}. {r.action_required}"
    expired = sum(1 for r in rows if r.expiry_date < today)
    head = f"{len(rows)} item{'' if len(rows) == 1 else 's'} on the expiry register need a decision"
    head += f" ({expired} already expired)" if expired else ""
    return DataAnswer(head + ":\n" + _bullets([line(r) for r in rows]) + "\nRenew or waive them under Documents.", True, ref)
