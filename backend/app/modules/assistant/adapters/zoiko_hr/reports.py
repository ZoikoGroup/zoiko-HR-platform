"""
adapters/zoiko_hr/reports.py — M7.2 HR reports in the chat (docs/privacy/m7_offboarding_reports_plan.md, Part B).

Read only. HR admins and organization admins ask for figures the product already computes on its report screens:
headcount by department, who joins this month / next month, who is leaving this month and exits this quarter, leave
taken this month by type, attendance this week. The rules of the approved plan, for every report:
- Same rights as the screen: only HR admins and organization admins, only when the report's screen is in their menu
  and in the organization's plan. Otherwise the fixed "HR and admins only" answer, which says nothing about the data.
- Counts and short lists only: at most 10 names, then the screen (the answer carries a button to it).
- No pay or compensation, no exit reasons or exit-interview answers, never a leave's reason.
- Small groups are not split: in a breakdown, a group of fewer than 5 people is merged into "Other" or not shown.
- Figures come from code (these queries), never from the model.
"""
from __future__ import annotations

import datetime
import re
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.data_answers import DataAnswer
from app.modules.hr.models import (AttendanceRecord, AttendanceStatus, Department, Employee, EmployeeStatus, LeaveRequest,
                                   RequestStatus)

NAME_LIMIT = 10          # plan: at most 10 names, then the screen
SMALL_GROUP = 5          # plan decision 3: groups of fewer than 5 people are never shown on their own
REPORT_ROLES = ("hr_admin", "admin")

# intent -> the report screen it answers for (the plan's "screen linked in the answer"). The asker must be able to open it.
SCREENS = {
    "hr_headcount_by_department": "/zoiko-hr/departments/reports",
    "hr_joiners": "/zoiko-hr/onboarding/new-hires",
    "hr_exits": "/zoiko-hr/offboarding/cases",
    "hr_leave_taken": "/zoiko-hr/leave/reports",
    "hr_attendance_week": "/zoiko-hr/attendance/analytics",
}
INTENTS = tuple(SCREENS)
REFUSAL = "Reports like this are for HR admins and organization admins."


def may_ask(db: Session, user, intent: str, plan_blocked) -> bool:
    """Same rights as the screen: an HR admin or organization admin whose menu and plan include the report screen.
    `plan_blocked(features) -> dict` is the core's plan check (non-empty = the plan does not include it)."""
    from app.modules.assistant import platform_guide
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    if role not in REPORT_ROLES or intent not in SCREENS:
        return False
    screen = next((s for s in platform_guide.screens() if s["href"] == SCREENS[intent]), None)
    if screen is None or not platform_guide.visible_to(screen, role):
        return False
    return not plan_blocked({screen.get("plan_feature")} - {None})


def answer(db: Session, organization_id: int, intent: str, question: str = "",
           today: Optional[datetime.date] = None) -> DataAnswer:
    today = today or datetime.date.today()
    return {"hr_headcount_by_department": lambda: headcount_by_department(db, organization_id),
            "hr_joiners": lambda: joiners(db, organization_id, question, today),
            "hr_exits": lambda: exits(db, organization_id, question, today),
            "hr_leave_taken": lambda: _this_month_only(leave_taken(db, organization_id, today), question),
            "hr_attendance_week": lambda: attendance_week(db, organization_id, today)}[intent]()


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _month(today: datetime.date, ahead: int = 0) -> tuple[datetime.date, datetime.date]:
    first = today.replace(day=1)
    for _ in range(ahead):
        first = (first + datetime.timedelta(days=32)).replace(day=1)
    nxt = (first + datetime.timedelta(days=32)).replace(day=1)
    return first, nxt - datetime.timedelta(days=1)


def _quarter(today: datetime.date) -> tuple[datetime.date, datetime.date, str]:
    q = (today.month - 1) // 3
    start = datetime.date(today.year, q * 3 + 1, 1)
    end = (datetime.date(today.year + (q == 3), (q * 3 + 3) % 12 + 1, 1)) - datetime.timedelta(days=1)
    return start, end, f"Q{q + 1} {today.year}"


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


TABLE_AFTER = 3          # plan §3: a simple table only where the answer has more than three rows


def _cell(value) -> str:
    return str(value).replace("|", "/").replace("\n", " ").strip()


def _rows(lines: list[str], headers: tuple[str, ...], rows: list[tuple], total: Optional[int] = None) -> str:
    """Up to TABLE_AFTER rows: the bullet lines; more: a simple pipe table the chat draws as a table. At most NAME_LIMIT
    rows either way, then "…and N more on the screen"."""
    total = len(rows) if total is None else total
    if len(rows) > TABLE_AFTER:
        shown = "\n".join(["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
                          + ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows[:NAME_LIMIT]])
    else:
        shown = "\n".join(lines[:NAME_LIMIT])
    more = total - min(total, NAME_LIMIT)
    return shown + (f"\n…and {more} more on the screen." if more > 0 else "")


def merge_small_groups(groups: dict[str, int]) -> tuple[list[tuple[str, int]], int]:
    """(groups of SMALL_GROUP or more, largest first; people in the smaller groups merged together)."""
    big = sorted(((k, n) for k, n in groups.items() if n >= SMALL_GROUP), key=lambda kv: (-kv[1], kv[0]))
    return big, sum(n for n in groups.values() if n < SMALL_GROUP)


def _breakdown(groups: dict[str, int], other_label: str) -> tuple[list[str], list[tuple]]:
    """(bullet lines, table rows) for a breakdown, small groups merged."""
    big, rest = merge_small_groups(groups)
    lines, rows = [f"- {k}: {n} people" for k, n in big], [(k, n) for k, n in big]
    if rest:
        n = rest if rest >= SMALL_GROUP else f"fewer than {SMALL_GROUP}"
        lines.append(f"- {other_label}: {n} people" if rest >= SMALL_GROUP else f"- {other_label}: fewer than {SMALL_GROUP}")
        rows.append((other_label, n))
    return lines, rows


def _breakdown_lines(groups: dict[str, int], other_label: str) -> list[str]:
    return _breakdown(groups, other_label)[0]


# ── the five reports ─────────────────────────────────────────────────────────────────────────────────────────────────
def headcount_by_department(db: Session, organization_id: int) -> DataAnswer:
    rows = (db.query(Department.name, func.count(Employee.id))
            .select_from(Employee).outerjoin(Department, Department.id == Employee.department_id)
            .filter(Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE)
            .group_by(Department.name).all())
    total = sum(n for _, n in rows)
    if not total:
        return DataAnswer("There are no active employees in your organization yet.", False)
    groups = {(name or "No department"): n for name, n in rows}
    lines, rows = _breakdown(groups, f"Smaller departments (under {SMALL_GROUP} each)")
    return DataAnswer(f"Headcount by department ({total} active employees):\n" + _rows(lines, ("Department", "People"), rows),
                      True, f"employees:organization_id={organization_id}")


_OTHER_PERIOD = re.compile(r"\b(?:last|previous|past|next)\s+(?:\w+\s+)?(?:months?|quarters?|years?|weeks?)\b|\bthis\s+(?:year|quarter|week)\b|\bytd\b|\bso\s+far\s+this\s+year\b"
                           r"|\b(?:in|for|during)\s+(?:20\d\d|january|february|march|april|may|june|july|august|september|october|november|december)\b", re.I)


def _this_month_only(answer: DataAnswer, question: str) -> DataAnswer:
    """The report covers this month (the approved plan). Asked for another period, say so before the figures."""
    if _OTHER_PERIOD.search(question or ""):
        answer.text = ("I can only report this month's leave here, not the period you asked for. For other periods, open "
                       "**Zoiko HR → Leave → Reports**.\n\n" + answer.text)
    return answer


def joiners(db: Session, organization_id: int, question: str, today: datetime.date) -> DataAnswer:
    """The joining report: new hires (not cancelled) joining this month, or next month when asked."""
    from app.modules.hr.models import OnboardingNewHire as H
    ref = f"onboarding_new_hires:organization_id={organization_id}"
    if re.search(r"\b(?:last|previous)\s+(?:month|year|quarter)\b", question or "", re.I):
        return DataAnswer("The joining report covers this month and next month. Earlier joiners are under "
                          "Onboarding → New Hires.", True, ref)
    nxt = bool(re.search(r"\bnext\s+month\b", question or "", re.I))
    start, end = _month(today, 1 if nxt else 0)
    label = "next month" if nxt else "this month"
    rows = (db.query(H).filter(H.organization_id == organization_id, H.status != "cancelled", H.is_deleted.isnot(True),
                               H.joining_date >= start, H.joining_date <= end)
            .order_by(H.joining_date, H.candidate_name).all())
    if not rows:
        return DataAnswer(f"No one is joining {label} ({start:%B %Y}).", True, ref)
    lines = [f"- {h.candidate_name} ({h.position}), {h.joining_date:%d %b}" for h in rows]
    table = [(h.candidate_name, h.position, f"{h.joining_date:%d %b}") for h in rows]
    return DataAnswer(f"Joining {label} ({len(rows)}):\n" + _rows(lines, ("Name", "Position", "Joins"), table), True, ref)


def exits(db: Session, organization_id: int, question: str, today: datetime.date) -> DataAnswer:
    """Who is leaving this month (approved or done, by last working day) and exits this quarter. Never why."""
    from app.modules.hr.offboarding.models import OffboardingCase as C
    ref = f"offboarding_cases:organization_id={organization_id}"
    if re.search(r"\b(why|reasons?|causes?|exit\s+interviews?)\b", question or "", re.I):
        if re.search(r"\bwho\b", question or "", re.I):                     # "who is leaving and why": the names, and what isn't shown
            listed = exits(db, organization_id, "who is leaving this month", today)
            listed.text += "\nExit reasons are not reported in the Copilot. HR can see each case under Offboarding → Exit Cases."
            return listed
        return DataAnswer("Exit reasons and exit interview answers are not reported in the Copilot. HR can see each case "
                          "under Offboarding → Exit Cases.", True, ref)
    leaving = ("approved", "exited", "closed")
    m_start, m_end = _month(today)
    q_start, q_end, q_label = _quarter(today)
    month = (db.query(C).filter(C.organization_id == organization_id, C.status.in_(leaving),
                                C.last_working_day >= m_start, C.last_working_day <= m_end)
             .order_by(C.last_working_day).all())
    latest = {c.employee_id: c for c in month}                     # one line per person, even with two cases
    month = sorted(latest.values(), key=lambda c: c.last_working_day)
    quarter = (db.query(func.count(func.distinct(C.employee_id))).filter(C.organization_id == organization_id, C.status.in_(leaving),
                                                  C.last_working_day >= q_start, C.last_working_day <= q_end).scalar() or 0)
    people = {e.id: e for e in db.query(Employee).filter(Employee.organization_id == organization_id,
                                                         Employee.id.in_([c.employee_id for c in month] or [-1]))}
    head = f"Exits in {q_label}: {quarter}."
    if not month:
        return DataAnswer(f"No one is leaving this month ({m_start:%B %Y}). {head}", True, ref)
    names = [people[c.employee_id].full_name if c.employee_id in people else "An employee" for c in month]
    lines = [f"- {n}, last working day {c.last_working_day:%d %b}" for n, c in zip(names, month)]
    table = [(n, f"{c.last_working_day:%d %b}") for n, c in zip(names, month)]
    return DataAnswer(f"Leaving this month ({len(month)}):\n" + _rows(lines, ("Name", "Last working day"), table)
                      + f"\n{head}", True, ref)


_TYPE_WORDS = {"sick": "Sick", "casual": "Casual", "annual": "Annual", "earned": "Earned", "maternity": "Maternity",
               "paternity": "Paternity", "comp_off": "Comp off", "unpaid": "Unpaid", "work_from_home": "Work from home"}


def leave_taken(db: Session, organization_id: int, today: datetime.date) -> DataAnswer:
    """Approved leave this month by type: days inside the month, and how many people. A type taken by fewer than 5
    people is merged into "Other types", so nobody's sick leave can be picked out."""
    start, end = _month(today)
    rows = db.query(LeaveRequest).filter(LeaveRequest.organization_id == organization_id,
                                         LeaveRequest.status == RequestStatus.APPROVED,
                                         LeaveRequest.start_date <= end, LeaveRequest.end_date >= start).all()
    ref = f"leave_requests:organization_id={organization_id}"
    if not rows:
        return DataAnswer(f"No approved leave falls in {start:%B %Y} yet.", True, ref)
    people: dict[str, set] = {}
    days: dict[str, int] = {}
    for r in rows:
        kind = getattr(r.leave_type, "value", r.leave_type)
        label = _TYPE_WORDS.get(kind, str(kind).replace("_", " ").title())
        people.setdefault(label, set()).add(r.employee_id)
        days[label] = days.get(label, 0) + (min(r.end_date, end) - max(r.start_date, start)).days + 1
    sizes = {k: len(v) for k, v in people.items()}
    big, rest = merge_small_groups(sizes)
    lines = [f"- {k}: {days[k]} days, {_people(n)}" for k, n in big]
    table = [(k, days[k], n) for k, n in big]
    if rest:
        rest_days = sum(days[k] for k, n in sizes.items() if n < SMALL_GROUP)
        if rest >= SMALL_GROUP:
            lines.append(f"- Other types: {rest_days} days, {_people(rest)}")
            table.append(("Other types", rest_days, rest))
        else:
            lines.append(f"- Other types: fewer than {SMALL_GROUP} people")
            table.append(("Other types", "-", f"fewer than {SMALL_GROUP}"))
    total_people = len({e for v in people.values() for e in v})
    return DataAnswer(f"Leave taken in {start:%B %Y} (approved, calendar days in the month), {_people(total_people)}:\n"
                      + _rows(lines, ("Leave type", "Days", "People"), table), True, ref)


def attendance_week(db: Session, organization_id: int, today: datetime.date) -> DataAnswer:
    """This week so far (Monday to today): days on time, late and absent, and how many people each. A figure that
    involves fewer than 5 people is shown as "fewer than 5"."""
    monday = today - datetime.timedelta(days=today.weekday())
    rows = (db.query(AttendanceRecord.employee_id, AttendanceRecord.status)
            .filter(AttendanceRecord.organization_id == organization_id, AttendanceRecord.is_deleted.isnot(True),
                    AttendanceRecord.date >= monday, AttendanceRecord.date <= today).all())
    ref = f"attendance_records:organization_id={organization_id}"
    span = f"{monday:%a %d %b}" + (f" – {today:%a %d %b}" if today != monday else "")
    if not rows:
        return DataAnswer(f"No attendance has been recorded this week ({span}) yet.", True, ref)
    kinds = {"On time": (AttendanceStatus.PRESENT, AttendanceStatus.REMOTE), "Late": (AttendanceStatus.LATE,),
             "Absent": (AttendanceStatus.ABSENT,)}
    lines = []
    for label, statuses in kinds.items():
        hits = [(e, s) for e, s in rows if s in statuses]
        who = len({e for e, _ in hits})
        if who >= SMALL_GROUP:
            lines.append(f"- {label}: {len(hits)} days, {_people(who)}")
        elif who:
            lines.append(f"- {label}: fewer than {SMALL_GROUP} people")
        else:
            lines.append(f"- {label}: none")
    return DataAnswer(f"Attendance this week ({span}):\n" + "\n".join(lines), True, ref)
