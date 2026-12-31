"""Scheduled follow-ups: the workflow agent sends reminders (or escalates delays, chases approvals) by itself once a day
at the organization's chosen hour, as the admin who turned the schedule on, and only while that person may use the agent.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app.modules.assistant.agent import schedules, service
from app.modules.assistant.models import ChatAgentPlan, ChatAgentSchedule, ChatAuditEvent, ChatOperationalControl, ControlType
from app.modules.hr.models import Organization
from tests.doc_templates.test_dt_agent_followups import TODAY, _hire_with_tasks, _inbox, agent  # noqa: F401  (fixture)


def _weekday(after_days: int, weekend: bool = False):
    d = TODAY + timedelta(days=after_days)
    while (d.weekday() >= 5) != weekend:
        d += timedelta(days=1)
    return d


def _at(day, hour, minute=5):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)


def _job(world, now):
    return schedules.run_due_job(sessionmaker(bind=world.db.get_bind(), expire_on_commit=False), now=now)


def _row(world, goal="send_reminders"):
    world.db.expire_all()
    return world.db.query(ChatAgentSchedule).filter_by(organization_id=1, goal_id=goal).one()


def _on(world, who="a_hr", goal="send_reminders", hour=9, weekdays_only=True):
    out = schedules.update(world.db, world.u[who], goal, is_enabled=True, run_hour=hour, weekdays_only=weekdays_only)
    # the first run is the next scheduled one: start from a clean slate for the test
    row = _row(world, goal)
    row.last_run_on, row.last_outcome = None, None
    world.db.commit()
    return out


def test_every_schedulable_task_is_listed_and_off_until_turned_on(agent):
    listed = schedules.listing(agent.db, 1)
    assert [s["goal_id"] for s in listed["schedules"]] == ["daily_work_brief", "send_reminders", "escalate_delays", "chase_approvals"]
    assert [s["goal_id"] for s in listed["schedules"] if s["is_enabled"]] == ["daily_work_brief"]     # it only tells people about their own work
    assert listed["timezone"] == "UTC"


def test_only_someone_who_may_use_the_agent_can_turn_a_schedule_on(agent):
    with pytest.raises(schedules.ScheduleError) as e:
        schedules.update(agent.db, agent.u["a_emp"], "send_reminders", is_enabled=True, run_hour=9, weekdays_only=True)
    assert e.value.code == "ROLE_NOT_PERMITTED"
    with pytest.raises(schedules.ScheduleError) as e:
        schedules.update(agent.db, agent.u["a_hr"], "prepare_onboarding", is_enabled=True, run_hour=9, weekdays_only=True)
    assert e.value.code == "GOAL_NOT_SCHEDULABLE"
    agent.db.query(ChatOperationalControl).filter_by(organization_id=1, control_type=ControlType.AGENT_ENABLED).update({"is_enabled": False})
    agent.db.commit()
    with pytest.raises(schedules.ScheduleError) as e:
        schedules.update(agent.db, agent.u["a_hr"], "send_reminders", is_enabled=True, run_hour=9, weekdays_only=True)
    assert e.value.code == "AGENT_NOT_ENABLED"


def test_a_scheduled_run_sends_the_reminders_once_a_day_at_the_chosen_hour(agent):
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    out = _on(agent, hour=9)
    assert out["is_enabled"] and out["run_as"] == "Harper People"
    day = _weekday(1)

    assert _job(agent, _at(day, 8)) == 0                         # before the hour: nothing
    assert _inbox(agent, "a_manager") == []
    assert _job(agent, _at(day, 9)) == 1
    assert len(_inbox(agent, "a_manager")) == 1
    row = _row(agent)
    assert row.last_run_on == day and row.last_outcome == "Followed up 1 item(s)."
    plan = agent.db.get(ChatAgentPlan, row.last_plan_id)
    assert plan.goal_id == "send_reminders" and plan.state == service.COMPLETED and plan.requester_id == agent.u["a_hr"].id
    assert agent.db.query(ChatAuditEvent).filter(ChatAuditEvent.event_type == "agent_plan_scheduled").count() == 1

    assert _job(agent, _at(day, 15)) == 0                        # once a day
    assert len(_inbox(agent, "a_manager")) == 1
    next_day = _weekday(2) if _weekday(2) != day else _weekday(3)
    assert _job(agent, _at(next_day, 9)) == 1                    # the next working day it runs again ...
    assert _row(agent).last_run_on == next_day
    # ... and the goal's own limit still holds: the same item is not reminded twice within a day of the last reminder
    assert len(_inbox(agent, "a_manager")) == 1


def test_weekdays_only_skips_the_weekend_and_every_day_does_not(agent):
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    _on(agent, hour=9, weekdays_only=True)
    saturday = _weekday(1, weekend=True)
    assert _job(agent, _at(saturday, 10)) == 0
    schedules.update(agent.db, agent.u["a_hr"], "send_reminders", is_enabled=True, run_hour=9, weekdays_only=False)
    row = _row(agent)
    row.last_run_on = None
    agent.db.commit()
    assert _job(agent, _at(saturday, 10)) == 1


def test_the_hour_is_the_organizations_own_time(agent):
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    agent.db.query(Organization).filter_by(id=1).update({"timezone": "Asia/Kolkata"})     # UTC+5:30
    agent.db.commit()
    _on(agent, hour=9)
    day = _weekday(1)
    assert _job(agent, _at(day, 3, 0)) == 0                      # 08:30 in Kolkata
    assert _job(agent, _at(day, 3, 35)) == 1                     # 09:05 in Kolkata


def test_turning_it_on_after_todays_hour_waits_for_the_next_run(agent):
    now_hour = schedules.local_now(agent.db, 1).hour
    schedules.update(agent.db, agent.u["a_hr"], "send_reminders", is_enabled=True, run_hour=0, weekdays_only=False)
    row = _row(agent)
    assert row.last_run_on == schedules.local_now(agent.db, 1).date() and now_hour >= 0
    assert "next scheduled time" in row.last_outcome


def test_a_run_is_skipped_and_says_why_when_the_admin_may_no_longer_use_the_agent(agent):
    from app.modules.employee.models import UserRole
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    _on(agent, hour=9)
    agent.u["a_hr"].role = UserRole.EMPLOYEE
    agent.db.commit()
    day = _weekday(1)
    assert _job(agent, _at(day, 9)) == 1
    assert _inbox(agent, "a_manager") == []
    assert _row(agent).last_outcome.startswith("Not run: the admin who turned this on can no longer use")


def test_actions_switched_off_stop_scheduled_runs_too(agent):
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    _on(agent, hour=9)
    agent.db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.ACTION_KILL_SWITCH, is_enabled=True))
    agent.db.commit()
    _job(agent, _at(_weekday(1), 9))
    assert _inbox(agent, "a_manager") == []
    assert _row(agent).last_outcome == "Not run: Copilot actions are switched off."


def test_a_turned_off_schedule_never_runs(agent):
    _hire_with_tasks(agent, ("Laptop", "a_manager", 2))
    _on(agent, hour=9)
    schedules.update(agent.db, agent.u["a_hr"], "send_reminders", is_enabled=False, run_hour=9, weekdays_only=True)
    assert _job(agent, _at(_weekday(1), 10)) == 0
    assert _inbox(agent, "a_manager") == []


def test_the_job_is_registered_with_the_background_scheduler():
    class Scheduler:
        def __init__(self):
            self.ids = []

        def add_job(self, fn, *a, id=None, **kw):
            self.ids.append(id)
    s = Scheduler()
    from app.modules.doc_templates.jobs import register
    register(s)
    assert "copilot_agent_schedules" in s.ids


def test_the_settings_endpoints(agent):
    got = agent.get("a_hr", "/assistant/admin/controls/schedules")
    assert got.status_code == 200, got.text
    put = agent.put("a_hr", "/assistant/admin/controls/schedules/send_reminders",
                    json={"is_enabled": True, "run_hour": 10, "weekdays_only": True})
    assert put.status_code == 200, put.text
    assert put.json()["is_enabled"] and put.json()["run_hour"] == 10
    bad = agent.put("a_hr", "/assistant/admin/controls/schedules/send_reminders",
                    json={"is_enabled": True, "run_hour": 24, "weekdays_only": True})
    assert bad.status_code == 422
    assert agent.get("a_emp", "/assistant/admin/controls/schedules").status_code == 403
