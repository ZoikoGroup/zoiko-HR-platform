"""Daily work notification: each person with open work gets one in-app notification a day, with counts and no names."""
from datetime import timedelta

from sqlalchemy.orm import sessionmaker

from app.modules.assistant.adapters.base import WorkItem, WorkSection
from app.modules.assistant.adapters.zoiko_hr import daily_brief, work_items
from app.modules.assistant.agent import schedules
from app.modules.assistant.models import ChatAgentSchedule
from app.modules.hr.models import GoalStatus, LeaveRequest, LeaveType, Organization, PerformanceGoal, RequestStatus
from app.modules.super_admin.models import Notification
from tests.doc_templates.test_dt_agent_followups import TODAY, _hire_with_tasks, agent  # noqa: F401  (fixture)
from tests.doc_templates.test_dt_agent_schedules import _at, _weekday


def _goal(world, who="a_emp", due=None, **kw):
    world.db.add(PerformanceGoal(employee_id=world.u[who].id, organization_id=1, title="Secret project", due_date=due or TODAY,
                                 status=kw.pop("status", GoalStatus.ON_TRACK)))
    world.db.commit()


def _run(world, now):
    return daily_brief.run_job(sessionmaker(bind=world.db.get_bind(), expire_on_commit=False), now=now)


def _sent(world):
    world.db.expire_all()
    return world.db.query(Notification).filter(Notification.title == "Your work today").all()


def test_a_person_with_work_is_told_once_a_day_without_names(agent):
    _goal(agent)
    day = _weekday(0)
    assert _run(agent, _at(day, 8)) == 0 and not _sent(agent)               # before the hour
    assert _run(agent, _at(day, 9)) >= 1
    first = _sent(agent)
    assert _run(agent, _at(day, 10)) == 0 and len(_sent(agent)) == len(first)   # once a day
    text = " ".join(n.message for n in first)
    assert "personal to-do" in text and "Secret project" not in text
    assert all(n.link == daily_brief.LINK for n in first)
    assert _run(agent, _at(_weekday((day - TODAY).days + 1), 9)) >= 1            # and again the next working day


def test_nobody_is_told_at_the_weekend_in_the_evening_or_when_switched_off(agent):
    _goal(agent)
    assert _run(agent, _at(_weekday(0, weekend=True), 9)) == 0
    assert _run(agent, _at(_weekday(0), 18)) == 0
    schedules.update(agent.db, agent.u["a_hr"], daily_brief.GOAL_ID, is_enabled=False, run_hour=9, weekdays_only=True)
    _run(agent, _at(_weekday(0), 9))                                    # other organizations keep theirs
    agent.db.expire_all()
    assert daily_brief.setting(agent.db, 1).last_run_on is None


def test_people_without_work_or_on_leave_are_not_told(agent):
    day = _weekday(0)
    _goal(agent, status=GoalStatus.COMPLETED)
    assert not work_items.mine(agent.db, agent.u["a_emp"], day).items
    _goal(agent, due=day)
    assert agent.u["a_emp"].id in daily_brief._people(agent.db, 1, day)
    agent.db.add(LeaveRequest(employee_id=agent.u["a_emp"].id, organization_id=1, leave_type=LeaveType.CASUAL, start_date=day,
                              end_date=day + timedelta(days=1), status=RequestStatus.APPROVED))
    agent.db.commit()
    assert agent.u["a_emp"].id not in daily_brief._people(agent.db, 1, day)


def test_an_organization_without_the_copilot_gets_nothing(agent, monkeypatch):
    _goal(agent)
    monkeypatch.setattr(daily_brief, "_organization_allows", lambda *a: False)
    assert _run(agent, _at(_weekday(0), 9)) == 0 and not _sent(agent)
    row = agent.db.query(ChatAgentSchedule).filter_by(organization_id=1, goal_id=daily_brief.GOAL_ID).one()
    assert "not available" in row.last_outcome


def test_the_follow_up_job_leaves_the_daily_notification_alone(agent):
    schedules.update(agent.db, agent.u["a_hr"], daily_brief.GOAL_ID, is_enabled=True, run_hour=9, weekdays_only=True)
    assert schedules.run_due_job(sessionmaker(bind=agent.db.get_bind(), expire_on_commit=False), now=_at(_weekday(0), 9)) == 0


def test_the_message_counts_and_flags_overdue():
    sections = [WorkSection("onboarding", "x", None, [WorkItem("**Jane** a", overdue=True), WorkItem("b")], 7),
                WorkSection("approvals", "x", None, [WorkItem("2 leave requests")], 1), WorkSection("mine", "x")]
    assert daily_brief.message(sections) == ("7 new hires need action (1 overdue), approvals waiting for you. "
                                             "Open Mira to see the list.")
    assert daily_brief.message([WorkSection("mine", "x")]) is None
