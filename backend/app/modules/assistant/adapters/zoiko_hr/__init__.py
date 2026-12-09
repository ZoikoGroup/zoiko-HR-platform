"""The Zoiko HR adapter: what the copilot core needs to know about Zoiko HR (see adapters/base.py)."""
from __future__ import annotations

from app.modules.assistant.adapters.zoiko_hr import actions as _actions
from app.modules.assistant.adapters.zoiko_hr import list_data as _list_data
from app.modules.assistant.adapters.zoiko_hr import person_status as _person_status
from app.modules.assistant.adapters.zoiko_hr import work_items as _work_items


class ZoikoHrAdapter:
    name = "zoiko_hr"
    actions = _actions.ACTIONS              # workflow_type -> ActionSpec, run by assistant/action_service.py

    def work_items(self, db, user, page_route=None):
        return _work_items.collect(db, user, page_route)

    def list_query(self, db, user, query):
        return _list_data.run(db, user, query)

    def person_status(self, db, user, name):
        return _person_status.lookup(db, user, name)


ADAPTER = ZoikoHrAdapter()
