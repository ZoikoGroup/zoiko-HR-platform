"""Failed attempts counted per account, not only per IP (audit 2026-12-17).

The IP rate limits (10 sign-ins / 15 code checks a minute) do nothing against a guesser spread over many addresses. Here
each account (by e-mail address, hashed) gets MAX_FAILURES wrong attempts per WINDOW; then it is locked for LOCK, and each
further lock doubles up to MAX_LOCK. A correct attempt clears the count. Unknown addresses are counted exactly like real
ones, so the answers never reveal which accounts exist. Stored in the database (auth_throttles) so every worker and
instance shares one count.

Kinds:  "login" - password sign-in;  "otp" - the 6-digit registration code (a lock also voids the outstanding code).
"""
import hashlib
from datetime import datetime, timedelta

MAX_FAILURES = 5
WINDOW = timedelta(minutes=15)
LOCK = timedelta(minutes=15)
MAX_LOCK = timedelta(hours=24)

LOCKED_CODE = "TOO_MANY_ATTEMPTS"


def _key(kind: str, email: str) -> str:
    norm = (email or "").strip().lower()
    return f"{kind}:{hashlib.sha256(norm.encode()).hexdigest()[:64]}"[:80]


def _row(db, key: str):
    from app.modules.employee.models import AuthThrottle
    return db.query(AuthThrottle).filter(AuthThrottle.key == key).first()


def _locked_message(until: datetime, now: datetime) -> str:
    minutes = max(int((until - now).total_seconds() // 60) + 1, 1)
    return (f"Too many unsuccessful attempts for this account. Try again in {minutes} minute"
            f"{'s' if minutes != 1 else ''}, or reset your password.")


def check(db, kind: str, email: str) -> None:
    """Refuse (429) while the account is locked."""
    from app.core.exceptions import ZoikoException
    row = _row(db, _key(kind, email))
    now = datetime.utcnow()
    if row is not None and row.locked_until and row.locked_until > now:
        raise ZoikoException(429, LOCKED_CODE, _locked_message(row.locked_until, now))


def record_failure(db, kind: str, email: str) -> bool:
    """Count one wrong attempt (committed at once, whatever the request does next). True when this one locked it."""
    from app.modules.employee.models import AuthThrottle
    key, now = _key(kind, email), datetime.utcnow()
    row = _row(db, key)
    if row is None:
        row = AuthThrottle(key=key, failures=0, window_started_at=now, updated_at=now)
        db.add(row)
    elif row.window_started_at + WINDOW <= now and not (row.locked_until and row.locked_until > now):
        # a fresh window. An account that has been locked before keeps its count, so the next lock is longer; after a
        # quiet day it starts from zero again.
        quiet = row.updated_at + MAX_LOCK <= now
        if quiet or (row.failures or 0) < MAX_FAILURES:
            row.failures = 0
        row.window_started_at = now
    row.failures = (row.failures or 0) + 1
    row.updated_at = now
    locked = False
    if row.failures >= MAX_FAILURES and (row.failures - MAX_FAILURES) % MAX_FAILURES == 0:
        level = (row.failures - MAX_FAILURES) // MAX_FAILURES
        row.locked_until = now + min(LOCK * (2 ** level), MAX_LOCK)
        locked = True
    db.commit()
    return locked


def record_success(db, kind: str, email: str) -> None:
    row = _row(db, _key(kind, email))
    if row is not None:
        db.delete(row)
        db.commit()
