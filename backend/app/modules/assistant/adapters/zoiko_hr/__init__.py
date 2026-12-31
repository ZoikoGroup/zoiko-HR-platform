"""The Zoiko HR adapter: what the copilot core needs to know about Zoiko HR (see adapters/base.py)."""
from __future__ import annotations

from app.modules.assistant.adapters.zoiko_hr import actions as _actions
from app.modules.assistant.adapters.zoiko_hr import agent_followups as _agent_followups
from app.modules.assistant.adapters.zoiko_hr import agent_offboarding as _agent_offboarding
from app.modules.assistant.adapters.zoiko_hr import agent_onboarding as _agent_onboarding
from app.modules.assistant.adapters.zoiko_hr import agent_records as _agent_records
from app.modules.assistant.adapters.zoiko_hr import person_status as _person_status
from app.modules.assistant.adapters.zoiko_hr import work_items as _work_items


class ZoikoHrAdapter:
    name = "zoiko_hr"
    actions = _actions.ACTIONS              # workflow_type -> ActionSpec, run by assistant/action_service.py
    # goal_id -> agent.registry.GoalSpec, run by assistant/agent/service.py
    agent_goals = {**_agent_onboarding.GOALS, **_agent_offboarding.GOALS, **_agent_followups.GOALS, **_agent_records.GOALS}
    # goals about the whole organization: the subject is the requester's own organization, no name is asked for
    organization_goals = _agent_followups.ORGANIZATION_GOALS

    def organization_timezone(self, db, organization_id) -> str:
        """The organization's time zone name (IANA, e.g. "Asia/Kolkata"); "UTC" when it has none."""
        from app.modules.hr.models import Organization
        row = db.query(Organization.timezone).filter(Organization.id == organization_id).first()
        return (row[0] if row and row[0] else "UTC")

    def work_items(self, db, user, page_route=None):
        return _work_items.collect(db, user, page_route)

    def person_status(self, db, user, name, question=""):
        return _person_status.lookup(db, user, name, question=question)

    def find_new_hire(self, db, organization_id, name):
        return _agent_onboarding.find(db, organization_id, name)

    def find_agent_subject(self, db, goal_id, organization_id, name):
        """(subject id, None) or (None, what to say) for an agent goal's subject named in the chat."""
        finder = {"prepare_onboarding": _agent_onboarding.find, "coordinate_offboarding": _agent_offboarding.find,
                  "update_employee_record": _agent_records.find}.get(goal_id, _agent_followups.find)
        return finder(db, organization_id, name)


ADAPTER = ZoikoHrAdapter()
