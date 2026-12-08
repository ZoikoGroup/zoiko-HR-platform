"""
adapters/zoiko_hr/list_data.py — the rows behind "Show me all employees whose probation reviews are due this week" (brief s.5).

One function per kind of list (copilot_core/list_queries.py names them). Each one:
  - authorises the asker with the privacy policy first (HR and organization admins: their organization; a manager: their own
    direct reports, each checked; an employee: refused) and answers "not allowed" in words, never an empty list that would
    look like "nobody";
  - reads only the asker's organization;
  - returns names and dates only. Never a leave type or reason, a score, a rating, a comment, pay or health detail.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr import insights
from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _day, _entitled, _name, _people, _role, _screen
from app.modules.assistant.copilot_core.list_queries import ListQuery, ListResult, Window

PROBATION_DEFAULT_DAYS = 14


def _refuse(what: str) -> ListResult:
    return ListResult(allowed=False, message=f"I can show {what} to HR, organization admins and (for their own team) managers only. "
                                              "Ask your HR team, or ask me \"What needs to be done next?\" for your own items.")


def _scope(db: Session, user, resource: str):
    """('all', None) for HR/admins; ('team', ids) for a manager's checked reports; None when not allowed at all."""
    if _allowed(user, "list", resource):
        return "all", None
    if _role(user) == "manager":
        from app.modules.assistant import scope_service
        team = [e.id for e in scope_service.get_team_members(db, user)]
        ok = [i for i in team if _allowed(user, "read", resource, owner_id=i, team_ids=team)]
        if ok:
            return "team", ok
    return None


def _in_window(d: Optional[dt.date], w: Window) -> bool:
    return d is not None and (w.start is None or d >= w.start) and (w.end is None or d <= w.end)


def probation(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    from app.modules.hr.models import ProbationReview as P
    scope = _scope(db, user, "probation_reviews")
    if scope is None:
        return _refuse("probation reviews")
    w = q.window or Window(today, today + dt.timedelta(days=PROBATION_DEFAULT_DAYS),
                           f"in the next {PROBATION_DEFAULT_DAYS} days")
    rows = db.query(P).filter(P.organization_id == user.organization_id, P.status == "SCHEDULED", P.scheduled_date.isnot(None))
    if scope[0] == "team":
        rows = rows.filter(P.employee_id.in_(scope[1]))
    rows = rows.order_by(P.scheduled_date).all()
    hit = [r for r in rows if _in_window(r.scheduled_date, w)]
    earlier = 0 if w.overdue else sum(1 for r in rows if r.scheduled_date < today and r not in hit)
    people = _people(db, [r.employee_id for r in hit])
    out = [f"**{_name(people.get(r.employee_id))}**: review {r.review_number}, "
           + (f"was due {_day(r.scheduled_date)} (overdue)" if r.scheduled_date < today else f"due {_day(r.scheduled_date)}") for r in hit]
    note = f"{earlier} more {'is' if earlier == 1 else 'are'} overdue from before this period." if earlier else ""
    title = f"Probation reviews {'overdue' if w.overdue else 'due ' + w.label}"
    if not out:
        return ListResult(message=f"No probation reviews are {'overdue' if w.overdue else 'due ' + w.label}"
                                  + (f" in your team. {note}" if scope[0] == "team" else f". {note}").rstrip() + "", total=0)
    return ListResult(title=title, rows=out, total=len(out), screen=_screen("/zoiko-hr/performance/probation", _role(user)), note=note)


def on_leave(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    from app.modules.hr.models import LeaveRequest as L, RequestStatus
    scope = _scope(db, user, "leave_requests")
    if scope is None:
        return _refuse("who is on leave")
    w = q.window or Window(today, today, "today")
    start, end = w.start or today, w.end or today
    rows = db.query(L).filter(L.organization_id == user.organization_id, L.status == RequestStatus.APPROVED,
                              L.start_date <= end, L.end_date >= start)
    if scope[0] == "team":
        rows = rows.filter(L.employee_id.in_(scope[1]))
    rows = rows.order_by(L.start_date).all()
    people = _people(db, [r.employee_id for r in rows])
    out = [f"**{_name(people.get(r.employee_id))}**: {_day(r.start_date)}" + (f" – {_day(r.end_date)}" if r.end_date != r.start_date else "")
           for r in rows]                                   # dates only: the leave type and reason are never read
    if not out:
        return ListResult(message=f"Nobody {'in your team ' if scope[0] == 'team' else ''}is on approved leave {w.label}.")
    return ListResult(title=f"On approved leave {w.label}", rows=out, total=len(out),
                      screen=_screen("/zoiko-hr/leave/calendar", _role(user)))


def joiners(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    w = q.window
    if q.future:
        from app.modules.hr import onboarding_flow
        from app.modules.hr.models import OnboardingNewHire as H
        if not (_allowed(user, "list", "onboarding_new_hires") and _entitled(db, user.organization_id, "hr.lifecycle.onboarding")):
            return _refuse("who is joining")
        hires = (db.query(H).filter(H.organization_id == user.organization_id, H.is_deleted == False,  # noqa: E712
                                    H.status.in_(onboarding_flow.ACTIVE_STATUSES), H.joining_date.isnot(None))
                 .order_by(H.joining_date).all())
        hit = [h for h in hires if _in_window(h.joining_date, w)]
        if not hit:
            return ListResult(message=f"Nobody is due to join {w.label}.")
        return ListResult(title=f"Joining {w.label}", rows=[f"**{h.candidate_name}** — {h.position}, {_day(h.joining_date)}" for h in hit],
                          total=len(hit), screen=_screen("/zoiko-hr/onboarding", _role(user)))
    from app.modules.employee.models import Employee as E, EmployeeStatus
    if not _allowed(user, "list", "employees"):
        return _refuse("who joined")
    rows = (db.query(E).filter(E.organization_id == user.organization_id, E.is_active.is_(True), E.status == EmployeeStatus.ACTIVE,
                               E.date_of_joining >= (w.start or dt.date.min), E.date_of_joining <= (w.end or today))
            .order_by(E.date_of_joining).all())
    if not rows:
        return ListResult(message=f"Nobody joined {w.label}.")
    return ListResult(title=f"Joined {w.label}", rows=[f"**{_name(e)}** — {e.job_title or 'role not set'}, {_day(e.date_of_joining)}" for e in rows],
                      total=len(rows), screen=_screen("/zoiko-hr/employee-management/employees", _role(user)))


def records(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    got = insights.incomplete_records(db, user, today, limit=None)
    if got is None:
        return _refuse("incomplete employee records")
    shown, total = got
    if not total:
        return ListResult(message="Every active employee record has a department, reporting manager, work country and emergency contact.")
    return ListResult(title="Employees with incomplete records", total=total,
                      rows=[f"**{_name(e)}**: no {', no '.join(g)}" for e, g in shown],
                      screen=_screen("/zoiko-hr/employee-management/employees", _role(user)),
                      note="Work country decides which jurisdiction's wording their documents use, so it matters beyond tidiness.")


def acks(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    got = insights.overdue_acknowledgements(db, user, today, limit=None)
    if got is None:
        return _refuse("acknowledgements")
    shown, total = got
    if not total:
        return ListResult(message="No policy acknowledgements or signatures are overdue.")
    people = _people(db, [r[0] for r in shown])
    return ListResult(title="Overdue acknowledgements", total=total,
                      rows=[f"**{_name(people.get(i))}** — \"{t}\" (was due {_day(d)})" for i, t, d in shown])


def reviews(db: Session, user, q: ListQuery, today: dt.date) -> ListResult:
    got = insights.overdue_assessments(db, user, today, limit=None)
    if got is None:
        return _refuse("performance review status")
    shown, total = got
    if not total:
        return ListResult(message="No performance assessments are overdue" + (" for you." if _role(user) == "manager" else "."))
    people = _people(db, [a.employee_id for a, *_ in shown])
    return ListResult(title="Overdue performance assessments", total=total,
                      rows=[f"**{_name(people.get(a.employee_id))}** — {what}, {c.name} (was due {_day(due)})" for a, c, what, due in shown],
                      screen=_screen("/zoiko-hr/performance/reviews", _role(user)))


_KINDS = {"probation": probation, "on_leave": on_leave, "joiners": joiners, "records": records, "acks": acks, "reviews": reviews}


def run(db: Session, user, q: ListQuery, today: Optional[dt.date] = None) -> ListResult:
    return _KINDS[q.kind](db, user, q, today or dt.date.today())
