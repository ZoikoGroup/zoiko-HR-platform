"""
tests/test_copilot_drafting_jobs.py
-----------------------------------
D9: the background job expires drafts past their expiry in every organization, without anyone opening them, and
leaves everything else alone. It is registered with the leader's scheduler alongside the other module jobs.
"""
import datetime as dt

from sqlalchemy.orm import sessionmaker

from app.modules.assistant.drafting import jobs
from app.modules.assistant.models import ChatAuditEvent, ChatDraft
from tests.test_copilot_drafting_workflow import model, world  # noqa: F401  (fixtures)


def _draft(db, p, who, state, minutes):
    d = ChatDraft(organization_id=p[who].organization_id, type_id="hr_communication", type_version="1", category="A",
                  state=state, requester_id=p[who].id, locale="en", row_version=1,
                  expires_at=dt.datetime.utcnow() + dt.timedelta(minutes=minutes))
    db.add(d)
    db.commit()
    return d


def test_overdue_live_drafts_expire_in_every_organization_and_nothing_else_changes(world):  # noqa: F811
    db, p = world
    overdue = [_draft(db, p, "hr", "draft", -5), _draft(db, p, "hr", "in_review", -60), _draft(db, p, "other_hr", "draft", -1)]
    still_live = _draft(db, p, "hr", "draft", +60)
    already_done = _draft(db, p, "hr", "rejected", -60)

    assert jobs.expire_drafts_job(sessionmaker(bind=db.get_bind(), expire_on_commit=False)) == 3
    db.expire_all()
    assert [db.get(ChatDraft, d.id).state for d in overdue] == ["expired"] * 3
    assert db.get(ChatDraft, still_live.id).state == "draft"
    assert db.get(ChatDraft, already_done.id).state == "rejected"
    assert db.query(ChatAuditEvent).filter(ChatAuditEvent.event_type == "draft_expired").count() == 3


def test_a_second_run_finds_nothing_to_do(world):  # noqa: F811
    db, p = world
    _draft(db, p, "hr", "draft", -5)
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    assert jobs.expire_drafts_job(factory) == 1
    assert jobs.expire_drafts_job(factory) == 0


def test_the_job_is_registered_with_the_background_scheduler():
    class Scheduler:
        def __init__(self):
            self.ids = []

        def add_job(self, fn, *a, id=None, **kw):
            self.ids.append(id)
    s = Scheduler()
    from app.modules.doc_templates.jobs import register
    register(s)
    assert "copilot_drafts_expiry" in s.ids
