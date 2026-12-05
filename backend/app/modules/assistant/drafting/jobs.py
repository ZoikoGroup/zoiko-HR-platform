"""D9 drafts past their expiry become "expired" without waiting for someone to open them.

Reads already expire a draft lazily (service._expire_if_due), so correctness never depends on this job: it keeps the
record and the audit trail current, and makes an expired draft drop out of review queues on time. Registered from
doc_templates.jobs.register, so only the background leader runs it. Each organization is handled in its own tenant
context; one organization failing does not stop the others.
"""
from __future__ import annotations

import logging
from typing import Optional

from app.core.privacy import context as privacy_ctx

logger = logging.getLogger("zoiko.assistant.drafting.jobs")

INTERVAL_MINUTES = 60


def _due_organizations(db) -> list[int]:
    from app.modules.assistant.drafting.service import TERMINAL, _now
    from app.modules.assistant.models import ChatDraft
    rows = (db.query(ChatDraft.organization_id)
            .filter(ChatDraft.expires_at.isnot(None), ChatDraft.expires_at <= _now(),
                    ChatDraft.state.notin_([s.value for s in TERMINAL]))
            .distinct().all())
    return sorted(oid for (oid,) in rows if oid is not None)


def expire_drafts_job(session_factory=None) -> Optional[int]:
    """Expire every overdue live draft, organization by organization. Returns how many expired (None if the run failed)."""
    from app.modules.assistant.drafting import service
    if session_factory is None:
        from app.database import SessionLocal as session_factory
    db = session_factory()
    try:
        total = 0
        for org in _due_organizations(db):
            try:
                with privacy_ctx.tenant_context(org, None):
                    total += service.expire_due(db, org)
            except Exception:
                db.rollback()
                logger.exception("draft expiry failed for organization %s", org)
        if total:
            logger.info("[drafting] expired %d draft(s)", total)
        return total
    except Exception:
        db.rollback()
        logger.exception("draft expiry job failed")
        return None
    finally:
        db.close()


def register(scheduler) -> None:
    scheduler.add_job(privacy_ctx.scheduled(expire_drafts_job, reason="scheduled job: visits every organization"),
                      "interval", minutes=INTERVAL_MINUTES, id="copilot_drafts_expiry",
                      name="AI-assisted drafts: expire drafts past their expiry", replace_existing=True,
                      coalesce=True, max_instances=1, misfire_grace_time=600)
