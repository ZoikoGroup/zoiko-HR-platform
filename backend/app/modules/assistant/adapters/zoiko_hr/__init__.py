"""The Zoiko HR adapter: what the copilot core needs to know about Zoiko HR (see adapters/base.py)."""
from __future__ import annotations

from app.modules.assistant.adapters.zoiko_hr import work_items as _work_items


class ZoikoHrAdapter:
    name = "zoiko_hr"

    def work_items(self, db, user, page_route=None):
        return _work_items.collect(db, user, page_route)


ADAPTER = ZoikoHrAdapter()
