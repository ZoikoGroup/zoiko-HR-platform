"""Only one process should run the background jobs.

Every uvicorn worker (and every container) starts the app, so without an election the APScheduler jobs - the daily
plan changes, delinquency walk, evaluation reminders, offboarding auto-close, the webhook/workflow worker - would
run once per process: duplicate emails, duplicate plan changes, duplicate webhook deliveries.

On PostgreSQL the process that takes a Postgres advisory lock becomes the leader and starts them; the others just
serve requests. This happens whatever the configured worker count says: the count used to decide whether to elect,
but it is not always set (the Docker image starts two workers by default without exporting WEB_CONCURRENCY), and
several one-worker containers look like a single worker each. The lock lives on one dedicated connection for the
life of the process and is released by the database if the process dies.

At startup the lock is retried for a few seconds only (a losing worker must not hold up serving requests). A process
that does not win keeps watching in the background (watch_for_leadership) and takes over when the lock comes free - an
old process still shutting down after a restart, or a leader that crashed - so the jobs never stay stopped.

HR_BACKGROUND_JOBS=on|off forces the answer (on: always lead without a lock, e.g. a dedicated jobs process; off:
never run jobs here). SQLite (tests, local scratch runs) has no advisory locks and is always the leader.
"""
import logging
import os
import threading
import time

logger = logging.getLogger("zoiko")

_LOCK_KEY = 7_426_031_911  # arbitrary, unique to this app
_held_connection = None

ELECTION_WAIT_SECONDS = 4  # short: a process that loses keeps watching (watch_for_leadership), so nobody waits long to serve
ELECTION_RETRY_SECONDS = 2
STANDBY_POLL_SECONDS = 15

_watch_stop = threading.Event()
_watch_thread = None


def _forced() -> str:
    forced = os.getenv("HR_BACKGROUND_JOBS", "auto").lower()
    if forced in ("off", "false", "0"):
        return "off"
    if forced in ("on", "true", "1"):
        return "on"
    return "auto"


def _try_lock_once(engine) -> bool:
    """One attempt at the advisory lock. Keeps the connection when it wins; raises when the database can't be asked."""
    global _held_connection
    conn = engine.connect()
    try:
        got = conn.exec_driver_sql("SELECT pg_try_advisory_lock(%s)", (_LOCK_KEY,)).scalar()
    except Exception:
        conn.close()
        raise
    if got:
        _held_connection = conn  # keep it open: closing it would release the lock
        return True
    conn.close()
    return False


def acquire_background_leadership(engine, wait_seconds: float = ELECTION_WAIT_SECONDS, sleep=time.sleep) -> bool:
    forced = _forced()
    if forced == "off":
        return False
    if forced == "on":
        return True
    if _held_connection is not None:
        return True
    if engine.dialect.name != "postgresql":
        return True

    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            if _try_lock_once(engine):
                return True
        except Exception as exc:  # fail closed: better no scheduler here for now than a duplicate everywhere
            logger.warning("[startup] Could not check background-job leadership (%s); jobs not started here yet.", exc)
            return False
        if time.monotonic() >= deadline:
            return False
        sleep(ELECTION_RETRY_SECONDS)


def watch_for_leadership(engine, on_elected, poll_seconds: float = STANDBY_POLL_SECONDS) -> bool:
    """For a process that lost the startup election: keep trying for the lock in a daemon thread and call
    on_elected() once, when it is won. Returns False (and starts nothing) when there is nothing to watch for."""
    global _watch_thread
    if _forced() != "auto" or engine.dialect.name != "postgresql" or _held_connection is not None:
        return False
    if _watch_thread is not None and _watch_thread.is_alive():
        return True
    _watch_stop.clear()

    def _run():
        while not _watch_stop.wait(poll_seconds):
            try:
                won = _try_lock_once(engine)
            except Exception as exc:
                logger.debug("[leader] standby could not check leadership: %s", exc)
                continue
            if won:
                logger.info("[leader] This process took over the background jobs.")
                try:
                    on_elected()
                except Exception as exc:
                    logger.exception("[leader] Starting the background jobs after a takeover failed: %s", exc)
                return

    _watch_thread = threading.Thread(target=_run, name="zhr-leader-standby", daemon=True)
    _watch_thread.start()
    return True


def stop_leadership_watch() -> None:
    _watch_stop.set()
