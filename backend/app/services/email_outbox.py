"""Durable outgoing mail: the `email_outbox` table.

Request code used to put each message on an in-process queue drained by a daemon thread, so a crash, restart or deploy lost
every email still waiting, and an SMTP outage was retried only a few seconds in-process. Now `send_approval_email` renders the
message (exactly as before) and writes the finished MIME text here in its own short transaction; it is sent from here.

Delivery
* Every process has the email worker thread (email_service). Enqueueing in a process wakes it, so a message usually leaves
  within seconds, like before.
* The background-job leader also runs `sweep()` every 30 seconds (billing scheduler): it sends what is due (retries, and rows
  left pending by a process that stopped), puts rows a crashed sender left in 'sending' back to pending, and deletes old rows.
* A row is claimed atomically before it is sent, so two processes or containers never send the same row: on PostgreSQL with
  UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED) RETURNING, elsewhere (SQLite tests) with a compare-and-set
  UPDATE ... WHERE id = :id AND status = 'pending' per row.
* A failed send is retried with backoff (1m, 5m, 15m, 1h, 3h, 6h, 12h) up to MAX_ATTEMPTS, then the row is 'failed'. A
  permanent refusal (a 5xx for the recipient, sender or content) fails at once: retrying it only gets the sending IP blocked.
  Authentication and TLS-trust failures are configuration problems and are retried, so mail goes out once the settings are fixed.
* Delivery is at-least-once: a process killed after the SMTP server accepted a message but before the row was marked sent
  leaves it 'sending'; after STUCK_AFTER it is sent again.

Privacy: the message body (which can carry a set-password link) is cleared as soon as it is sent, and sent / failed rows are
deleted RETENTION_DAYS after. The row keeps the organization as `org_id` without a foreign key: the outbox is platform mail
infrastructure read by a cross-organization sender, not tenant data, so it is deliberately outside tenant scoping.

All reads and writes use SQLAlchemy Core on their own connection (never the caller's session): a caller's later rollback does
not un-send a message, which is what the in-memory queue did too.
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import JSON, Column, DateTime, Index, Integer, String, Text, and_, delete, or_, select, update

from app.database import Base

logger = logging.getLogger("zoiko")

PENDING, SENDING, SENT, FAILED = "pending", "sending", "sent", "failed"

MAX_ATTEMPTS = int(os.getenv("HR_EMAIL_OUTBOX_MAX_ATTEMPTS", "8") or 8)
# wait after the 1st, 2nd, ... failed attempt (the last value repeats)
BACKOFF_SECONDS = (60, 300, 900, 3600, 3 * 3600, 6 * 3600, 12 * 3600)
STUCK_AFTER = timedelta(minutes=int(os.getenv("HR_EMAIL_OUTBOX_STUCK_MINUTES", "10") or 10))
RETENTION_DAYS = int(os.getenv("HR_EMAIL_OUTBOX_RETENTION_DAYS", "30") or 30)
_ERROR_MAX = 500

PROCESS_ID = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"


class EmailOutbox(Base):
    """One outgoing email, rendered and ready to send (the full MIME text, attachments included)."""
    __tablename__ = "email_outbox"

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, nullable=True, index=True)          # for the delivery log; no FK: see the module docstring
    to_address = Column(String(320), nullable=False)
    envelope_from = Column(String(320), nullable=False)
    subject = Column(String(500), nullable=True)
    template_name = Column(String(255), nullable=True)
    message = Column(Text, nullable=True)                        # MIME text; cleared once sent
    log_context = Column(JSON, nullable=True)                    # what the delivery log records (secrets left out)
    status = Column(String(16), nullable=False, default=PENDING)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(_ERROR_MAX), nullable=True)
    next_attempt_at = Column(DateTime, nullable=False)
    claimed_at = Column(DateTime, nullable=True)
    claimed_by = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False)
    sent_at = Column(DateTime, nullable=True)

    __table_args__ = (Index("ix_email_outbox_status_next_attempt_at", "status", "next_attempt_at"),)


T = EmailOutbox.__table__


def _now() -> datetime:
    """Naive UTC, computed here (not by the database) so every comparison uses one clock and one time zone."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _engine():
    from app.database import engine
    return engine


_SECRET_KEYS = re.compile(r"(password|token|secret|otp)", re.I)


def log_context_of(context: dict) -> dict:
    """The context as the delivery log stores it: strings, with secret-looking keys left out."""
    return {str(k): str(v) for k, v in (context or {}).items() if not _SECRET_KEYS.search(str(k))}


def _clip(error: Optional[str]) -> Optional[str]:
    if not error:
        return None
    return str(error).replace("\r", " ").replace("\n", " ")[:_ERROR_MAX]


# ── enqueue ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def enqueue(*, to_address: str, envelope_from: str, message: str, subject: Optional[str] = None,
            template_name: Optional[str] = None, org_id: Optional[int] = None, log_context: Optional[dict] = None) -> int:
    """Write one ready-to-send message in its own committed transaction. Returns the row id. Raises if the database can't."""
    now = _now()
    with _engine().begin() as conn:
        result = conn.execute(T.insert().values(
            org_id=org_id, to_address=to_address, envelope_from=envelope_from, subject=(subject or "")[:500] or None,
            template_name=(template_name or "")[:255] or None, message=message, log_context=log_context or {},
            status=PENDING, attempts=0, next_attempt_at=now, created_at=now,
        ))
        return int(result.inserted_primary_key[0])


# ── claim ────────────────────────────────────────────────────────────────────────────────────────────────────────────

_ROW_COLUMNS = (T.c.id, T.c.org_id, T.c.to_address, T.c.envelope_from, T.c.subject, T.c.template_name, T.c.message,
                T.c.log_context, T.c.attempts)


def claim(limit: int = 1, *, claimer: Optional[str] = None, now: Optional[datetime] = None) -> list[dict]:
    """Atomically take up to `limit` due pending rows for sending (status -> sending, attempts + 1). Rows another process
    has claimed (or is claiming right now) are never returned. Oldest first."""
    now = now or _now()
    claimer = claimer or PROCESS_ID
    due = and_(T.c.status == PENDING, T.c.next_attempt_at <= now)
    values = dict(status=SENDING, attempts=T.c.attempts + 1, claimed_at=now, claimed_by=claimer)
    eng = _engine()
    with eng.begin() as conn:
        if eng.dialect.name == "postgresql":
            ids = (select(T.c.id).where(due).order_by(T.c.id).limit(limit)
                   .with_for_update(skip_locked=True).scalar_subquery())
            rows = conn.execute(update(T).where(T.c.id.in_(ids)).values(**values).returning(*_ROW_COLUMNS)).mappings().all()
            return sorted((dict(r) for r in rows), key=lambda r: r["id"])
        # compare-and-set per row: only the claimer whose UPDATE still finds the row pending gets it
        candidates = conn.execute(select(T.c.id).where(due).order_by(T.c.id).limit(limit)).scalars().all()
        won = [i for i in candidates
               if conn.execute(update(T).where(T.c.id == i, T.c.status == PENDING).values(**values)).rowcount == 1]
        if not won:
            return []
        rows = conn.execute(select(*_ROW_COLUMNS).where(T.c.id.in_(won)).order_by(T.c.id)).mappings().all()
        return [dict(r) for r in rows]


# ── outcome ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def mark_sent(row_id: int, *, now: Optional[datetime] = None) -> None:
    with _engine().begin() as conn:
        conn.execute(update(T).where(T.c.id == row_id).values(
            status=SENT, sent_at=now or _now(), message=None, last_error=None, claimed_by=None))


def backoff_for(attempts: int) -> timedelta:
    """The wait after the `attempts`-th failed attempt."""
    return timedelta(seconds=BACKOFF_SECONDS[min(max(attempts, 1) - 1, len(BACKOFF_SECONDS) - 1)])


def mark_failed_attempt(row_id: int, attempts: int, error: str, *, permanent: bool = False, claimer: Optional[str] = None,
                        now: Optional[datetime] = None) -> str:
    """Record a failed attempt: back to pending with a backoff, or 'failed' when permanent or out of attempts. Only touches
    the row while this claimer still holds it. Returns the new status."""
    now = now or _now()
    final = permanent or attempts >= MAX_ATTEMPTS
    values = dict(last_error=_clip(error), claimed_by=None)
    if final:
        values.update(status=FAILED)
    else:
        values.update(status=PENDING, next_attempt_at=now + backoff_for(attempts))
    with _engine().begin() as conn:
        conn.execute(update(T).where(T.c.id == row_id, T.c.status == SENDING,
                                     T.c.claimed_by == (claimer or PROCESS_ID)).values(**values))
    return values["status"]


# ── maintenance ──────────────────────────────────────────────────────────────────────────────────────────────────────

def reclaim_stuck(*, now: Optional[datetime] = None) -> int:
    """Rows left in 'sending' longer than STUCK_AFTER (the sender died mid-send): back to pending, or failed when they
    have used every attempt. Returns how many rows changed."""
    now = now or _now()
    stuck = and_(T.c.status == SENDING, or_(T.c.claimed_at.is_(None), T.c.claimed_at < now - STUCK_AFTER))
    with _engine().begin() as conn:
        failed = conn.execute(update(T).where(stuck, T.c.attempts >= MAX_ATTEMPTS).values(
            status=FAILED, claimed_by=None, last_error="The sender stopped while sending; no attempts left.")).rowcount
        retried = conn.execute(update(T).where(stuck).values(status=PENDING, claimed_by=None, next_attempt_at=now)).rowcount
    if failed or retried:
        logger.warning("[email-outbox] %d stuck message(s) put back to send, %d failed (no attempts left)", retried, failed)
    return failed + retried


def purge_old(*, now: Optional[datetime] = None) -> int:
    """Delete sent and failed rows older than RETENTION_DAYS: the outbox is not an archive (the delivery log is)."""
    cutoff = (now or _now()) - timedelta(days=RETENTION_DAYS)
    with _engine().begin() as conn:
        return conn.execute(delete(T).where(or_(
            and_(T.c.status == SENT, T.c.sent_at < cutoff),
            and_(T.c.status == FAILED, T.c.created_at < cutoff),
        ))).rowcount


# ── sending ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def drain(send: Callable[[dict], tuple], *, on_final_failure: Optional[Callable[[dict, str], None]] = None,
          max_rows: Optional[int] = None, claimer: Optional[str] = None) -> int:
    """Send due rows one at a time until none are due (or max_rows were handled). `send(row)` returns (error, permanent):
    error "" / None means sent. `on_final_failure(row, error)` runs once a row has failed for good. Claiming one row at a
    time keeps what a dying process can strand to a single message. Returns how many rows were handled."""
    handled = 0
    while max_rows is None or handled < max_rows:
        rows = claim(1, claimer=claimer)
        if not rows:
            break
        row = rows[0]
        handled += 1
        try:
            error, permanent = send(row)
        except Exception as exc:                       # one bad message must never stop the rest
            logger.exception("[email-outbox] sending message %s raised", row["id"])
            error, permanent = f"{type(exc).__name__}: {exc}", False
        if not error:
            mark_sent(row["id"])
            continue
        status = mark_failed_attempt(row["id"], row["attempts"], error, permanent=permanent, claimer=claimer)
        if status == FAILED:
            logger.error("[email-outbox] message %s to %s failed after %d attempt(s): %s",
                         row["id"], row["to_address"], row["attempts"], _clip(error))
        else:
            logger.warning("[email-outbox] message %s attempt %d failed, retrying later: %s", row["id"], row["attempts"], _clip(error))
        if status == FAILED and on_final_failure is not None:
            try:
                on_final_failure(row, error)
            except Exception:
                logger.exception("[email-outbox] recording the failure of message %s failed", row["id"])
    return handled


def sweep() -> dict:
    """The leader's periodic pass: reclaim stuck rows, send what is due, delete old rows."""
    from app.services import email_service
    out = {"reclaimed": reclaim_stuck(), "sent_or_tried": email_service.drain_outbox(), "purged": purge_old()}
    if out["purged"]:
        logger.info("[email-outbox] deleted %d message(s) older than %d days", out["purged"], RETENTION_DAYS)
    return out


def sweep_job() -> None:
    """Scheduler entry point: never raises."""
    try:
        sweep()
    except Exception as exc:
        logger.warning("[email-outbox] sweep failed: %s", exc)
