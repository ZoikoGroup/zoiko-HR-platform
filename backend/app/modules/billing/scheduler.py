"""
modules/billing/scheduler.py
-----------------------------
APScheduler integration for periodic plan-change execution.

Import and call setup_scheduler(app) from main.py to register a recurring
job that executes due plan changes. Falls back gracefully if APScheduler
is not installed.

Per Section 13/J3: downgrades take effect at renewal anchor date.
This scheduler checks for due plan changes every minute so immediate
changes are applied promptly while period-end changes run when due.
"""

from app.core.privacy import context as privacy_ctx
import logging
from datetime import datetime, timezone

logger = logging.getLogger("zoiko.billing.scheduler")

_SCHEDULER_AVAILABLE = False
try:
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    _SCHEDULER_AVAILABLE = True
except ImportError:
    pass

_scheduler = None


def _execute_plan_changes_job():
    """Job function: execute all due plan changes."""
    try:
        from app.database import SessionLocal
        from app.modules.billing.plan_change_service import execute_due_changes

        db = SessionLocal()
        try:
            result = execute_due_changes(db)
            logger.info(
                "[scheduler] Plan changes: %d due, %d executed, %d blocked, %d failed",
                result["total_due"], result["executed"], result["blocked"], result["failed"],
            )
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Plan change execution job failed: %s", e)


def _execute_delinquency_walk_job():
    """Job function: advance the delinquency timeline (day 10/20/45) for every
    open case and dispatch stage-change notices (Section 10 G1-G5)."""
    try:
        from app.database import SessionLocal
        from app.modules.billing.delinquency_service import run_delinquency_walk

        db = SessionLocal()
        try:
            result = run_delinquency_walk(db)
            logger.info(
                "[scheduler] Delinquency walk: %d open, %d advanced, %d notified",
                result["open_cases"], result["advanced"], result["notified"],
            )
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Delinquency walk job failed: %s", e)


def _execute_evaluation_expiry_job():
    """Job function: end any ACTIVE evaluation whose evaluation_ends_at has
    passed (Section 9 — "Ends automatically; no charge"). Never calls Stripe
    or any payment provider."""
    try:
        from app.database import SessionLocal
        from app.modules.billing.service import expire_overdue_evaluations

        db = SessionLocal()
        try:
            expired = expire_overdue_evaluations(db)
            logger.info("[scheduler] Evaluation expiry: %d evaluation(s) expired", len(expired))
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Evaluation expiry job failed: %s", e)


def _execute_discount_sync_job():
    """Job function: put each organization's current discounts on its Stripe subscription, so a discount that
    starts or ends today reaches the next invoice."""
    try:
        from app.database import SessionLocal
        from app.modules.billing import discount_service

        db = SessionLocal()
        try:
            result = discount_service.sync_all(db)
            logger.info("[scheduler] Discount sync: %s", result)
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Discount sync job failed: %s", e)


def _execute_evaluation_reminder_job():
    """Job function: send 7-day/2-day reminder emails exactly once per
    evaluation (Section 8.1). Runs after evaluation-expiry (02:10) so an
    evaluation expiring today has already been closed out before this job
    would otherwise consider it for a reminder."""
    try:
        from app.database import SessionLocal
        from app.modules.billing.service import send_evaluation_reminders

        db = SessionLocal()
        try:
            result = send_evaluation_reminders(db)
            logger.info(
                "[scheduler] Evaluation reminders: %d 7-day, %d halfway, %d 2-day sent",
                result["sent_7d"], result["sent_halfway"], result["sent_2d"],
            )
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Evaluation reminder job failed: %s", e)


def _execute_exception_expiry_job():
    """Job function: expire any ACTIVE commercial entitlement exception whose
    expires_at has passed (ZHR-COM-ENT-001 §19.1). Each expiry invalidates the
    org's entitlement cache and writes an EXCEPTION_EXPIRED audit row so a
    time-bound override never silently outlives its window."""
    try:
        from app.database import SessionLocal
        from app.modules.billing.exception_service import expire_overdue_exceptions

        db = SessionLocal()
        try:
            expired = expire_overdue_exceptions(db)
            logger.info(
                "[scheduler] Exception expiry: %d exception(s) expired", len(expired),
            )
        finally:
            db.close()
    except Exception as e:
        logger.error("[scheduler] Exception expiry job failed: %s", e)


def setup_scheduler(app=None) -> bool:
    """Register the plan-change scheduler with the FastAPI app lifecycle.

    If APScheduler is not installed, logs a warning and returns False.
    Due plan changes are checked every minute.

    Usage in main.py:
        from app.modules.billing.scheduler import setup_scheduler
        setup_scheduler(app)
    """
    if not _SCHEDULER_AVAILABLE:
        logger.warning(
            "[scheduler] APScheduler not installed — plan change execution "
            "must be run manually via scripts/execute_plan_changes.py"
        )
        return False

    if app:
        # Backwards-compatible registration for apps that do not use lifespan.
        # Modern apps (main.py) call start_scheduler()/stop_scheduler() directly
        # inside the FastAPI lifespan block instead.
        @app.on_event("startup")
        def _app_start():
            start_scheduler()

        @app.on_event("shutdown")
        def _app_stop():
            stop_scheduler()
    else:
        start_scheduler()

    return True


def _ensure_scheduler():
    """Lazily build the BackgroundScheduler and register periodic jobs."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler()

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_plan_changes_job, reason="scheduled job: visits every organization"),
        CronTrigger(minute="*"),
        id="plan_change_execution",
        name="Execute due plan changes",
        replace_existing=True,
        misfire_grace_time=300,
    )

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_delinquency_walk_job, reason="scheduled job: visits every organization"),
        CronTrigger(hour=2, minute=5),
        id="delinquency_walk",
        name="Advance delinquency timeline and dispatch notices",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_discount_sync_job, reason="scheduled job: visits every organization"),
        CronTrigger(hour=2, minute=25),
        id="discount_sync",
        name="Apply organization discounts to Stripe subscriptions",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_evaluation_expiry_job, reason="scheduled job: visits every organization"),
        CronTrigger(hour=2, minute=10),
        id="evaluation_expiry_walk",
        name="Expire evaluations past evaluation_ends_at",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # Part B: the auth path no longer ends overdue ACTIVE evaluations on read
    # (evaluation_access_block_reason). Every interval run reconciles ACTIVE
    # evaluations whose evaluation_ends_at passed, flipping subscriptions to
    # EVALUATION_EXPIRED. An overdue evaluation blocks sign-in anyway (the cached
    # org-access decision still denies), so this job only tightens bookkeeping;
    # the 02:10 daily cron remains as a backstop most likely to run exactly once.
    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_evaluation_expiry_job, reason="scheduled job: visits every organization"),
        "interval",
        seconds=600,
        id="evaluation_expiry_interval",
        name="Expire overdue evaluations (10-minute reconciliation)",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=300,
    )

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_evaluation_reminder_job, reason="scheduled job: visits every organization"),
        CronTrigger(hour=2, minute=15),
        id="evaluation_reminder_walk",
        name="Send evaluation 7-day/2-day reminder emails",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    _scheduler.add_job(
        privacy_ctx.scheduled(_execute_exception_expiry_job, reason="scheduled job: visits every organization"),
        CronTrigger(hour=2, minute=20),
        id="exception_expiry_walk",
        name="Expire time-bound commercial exception entitlements",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    # Onboarding: remind new hires about documents they still owe (every Settings.reminder_days days).
    from app.modules.hr.onboarding_flow import reminder_job as _onboarding_reminders
    _scheduler.add_job(
        privacy_ctx.scheduled(_onboarding_reminders, reason="scheduled job: visits every organization"),
        CronTrigger(hour=8, minute=0),
        id="onboarding_document_reminders",
        name="Remind new hires about outstanding onboarding documents",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    # Onboarding package documents due N days before a start date, and documents held earlier (checked again every morning).
    from app.modules.hr.onboarding_doc_automation import daily_job as _onboarding_doc_automation
    _scheduler.add_job(
        privacy_ctx.scheduled(_onboarding_doc_automation, reason="scheduled job: visits every organization"),
        CronTrigger(hour=7, minute=30),
        id="onboarding_document_automation",
        name="Prepare or send onboarding documents that are due",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    # Sign-in sessions (app/core/privacy/sessions.py) that ended or expired more than 45 days ago, and stale lockout counters.
    _scheduler.add_job(
        privacy_ctx.scheduled(_purge_auth_rows, reason="scheduled job: deletes ended sign-in sessions of every organization"),
        "cron",
        hour=3,
        minute=40,
        id="auth_sessions_purge",
        name="Delete old ended sign-in sessions and lockout counters",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=6 * 3600,
    )
    # Outgoing mail (app/services/email_outbox.py): retries, rows a stopped process left behind (first run at start-up),
    # senders that died mid-send, and deleting rows past retention. Claiming is atomic, so it never double-sends with the
    # email worker threads of the other processes.
    from app.services.email_outbox import sweep_job as _email_outbox_sweep
    _scheduler.add_job(
        privacy_ctx.scheduled(_email_outbox_sweep, reason="scheduled job: sends every organization's queued email"),
        "interval",
        seconds=30,
        id="email_outbox_sweep",
        name="Send due emails from the outbox, retry failures, purge old rows",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=60,
        next_run_time=datetime.now(timezone.utc),
    )
    # Generated documents: reminders, expiry, HR-DOC-016 expiry items and digest, retention flags, policies for new joiners.
    from app.modules.doc_templates.jobs import register as _register_doc_template_jobs
    _register_doc_template_jobs(_scheduler)
    return _scheduler


def _purge_auth_rows() -> None:
    """Never raises: a maintenance job must not take the scheduler down."""
    from datetime import timedelta as _td
    from app.database import SessionLocal
    from app.core.privacy import sessions as _sessions
    from app.modules.employee.models import AuthThrottle
    db = SessionLocal()
    try:
        removed = _sessions.purge_old_sessions(db)
        stale = datetime.utcnow() - _td(days=2)
        counters = db.query(AuthThrottle).filter(AuthThrottle.updated_at < stale,
                                                 (AuthThrottle.locked_until.is_(None)) | (AuthThrottle.locked_until < stale)
                                                 ).delete(synchronize_session=False)
        db.commit()
        if removed or counters:
            logger.info("[auth] purged %d old session(s), %d stale lockout counter(s)", removed, counters)
    except Exception as exc:
        db.rollback()
        logger.warning("[auth] purging old sessions failed: %s", exc)
    finally:
        db.close()


def start_scheduler() -> bool:
    """Start the background scheduler (registers plan-change + delinquency jobs
    on first start). Safe to call once from the FastAPI lifespan."""
    if not _SCHEDULER_AVAILABLE:
        logger.warning("[scheduler] APScheduler not installed — background jobs disabled")
        return False
    global _scheduler
    _scheduler = _ensure_scheduler()
    if not _scheduler.running:
        _scheduler.start()
    logger.info("[scheduler] Background scheduler started — plan changes every minute, delinquency walk 02:05, evaluation expiry 02:10, evaluation reminders 02:15 UTC")
    return True


def stop_scheduler() -> bool:
    """Stop the background scheduler. Safe to call from the FastAPI lifespan."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("[scheduler] Background scheduler stopped")
        return True
    return False


def get_scheduler():
    """Return the scheduler instance (or None if not initialized)."""
    return _scheduler


def is_scheduler_available() -> bool:
    return _SCHEDULER_AVAILABLE
