"""Signed-in sessions and ending them (ZHR-PRIV-001 B04: joiner-mover-leaver; audit 2026-12-17).

Every sign-in creates one AuthSession row. Its id travels in the access token and in the refresh token as `sid`:
  - every request checks the session is still live (core.dependencies.get_current_user), so logging out, or anything
    else that ends the session, stops the access token at once instead of when it expires;
  - the refresh token is single-use: each refresh returns a new one (a new `jti`) and only the latest is accepted. If an
    older one comes back after the grace period, the token was copied: the whole session is ended (reuse detection);
  - sessions end after REFRESH_IDLE_DAYS without a refresh and after SESSION_MAX_DAYS in all.

Tokens also carry `iat`, and a token issued before an account's `password_changed_at` is refused everywhere. Moving that
timestamp forward (revoke_all_sessions) still ends every session of the account at once; the rows are marked too.
"""
import secrets
from datetime import datetime, timedelta
from typing import Optional

# Two tabs of the same browser can refresh with the same token a moment apart: the one that comes second is answered
# from the session's current token instead of being taken for a stolen copy.
ROTATION_GRACE = timedelta(seconds=60)


class SessionEnded(Exception):
    """The session named by a token is over (logged out, expired, replaced, or its refresh token was reused)."""


def _new_id() -> str:
    return secrets.token_urlsafe(32)          # 43 characters


def _settings():
    from app.config import settings
    return settings


def refresh_idle() -> timedelta:
    return timedelta(days=max(int(getattr(_settings(), "REFRESH_IDLE_DAYS", 7)), 1))


def session_max_age() -> timedelta:
    return timedelta(days=max(int(getattr(_settings(), "SESSION_MAX_DAYS", 30)), 1))


def start_session(db, employee, *, max_age: Optional[timedelta] = None, request=None):
    """A new session for this account. Returns the row (not committed: the caller commits with the sign-in)."""
    from app.modules.employee.models import AuthSession
    now = datetime.utcnow()
    ip = ua = None
    if request is not None:
        try:
            from app.core.client_ip import get_client_ip
            ip = get_client_ip(request)
        except Exception:
            ip = getattr(getattr(request, "client", None), "host", None)
        ua = (request.headers.get("user-agent") or "")[:255] or None
    row = AuthSession(id=_new_id(), employee_id=employee.id, refresh_jti=_new_id(), created_at=now, last_used_at=now,
                      expires_at=now + (max_age or session_max_age()), ip_address=(ip or None) and str(ip)[:64],
                      user_agent=ua)
    db.add(row)
    db.flush()
    return row


def _load(db, sid: str, *, for_update: bool = False):
    from app.modules.employee.models import AuthSession
    q = db.query(AuthSession).filter(AuthSession.id == sid)
    if for_update and db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    return q.first()


def is_live(db, sid: Optional[str], employee_id: Optional[int] = None) -> bool:
    """True while the session can still be used. A token without a `sid` comes from before sessions existed (it
    expires on its own) and is not refused here."""
    if not sid:
        return True
    row = _load(db, sid)
    if row is None or row.revoked_at is not None or row.expires_at <= datetime.utcnow():
        return False
    return employee_id is None or row.employee_id == employee_id


def rotate(db, payload: dict, employee):
    """Use a refresh token once. Returns (session, refresh_jti to put in the next refresh token). A refresh token from
    before sessions existed starts a session. Raises SessionEnded when the token may not be used."""
    sid, jti = payload.get("sid"), payload.get("jti")
    now = datetime.utcnow()
    if not sid:
        return start_session(db, employee), None
    row = _load(db, sid, for_update=True)
    if row is None or row.employee_id != employee.id:
        raise SessionEnded("unknown session")
    if row.revoked_at is not None:
        raise SessionEnded("session ended")
    if row.expires_at <= now or (row.last_used_at and row.last_used_at + refresh_idle() <= now):
        _end(row, "expired", now)
        db.commit()
        raise SessionEnded("session expired")
    if jti and jti == row.refresh_jti:
        row.previous_refresh_jti, row.refresh_jti, row.rotated_at = row.refresh_jti, _new_id(), now
    elif jti and jti == row.previous_refresh_jti and row.rotated_at and now - row.rotated_at <= ROTATION_GRACE:
        pass                                   # a second tab, a moment later: hand it the current token
    else:
        # an old refresh token came back: someone holds a copy. End the session for everyone using it.
        _end(row, "refresh_reuse", now)
        db.commit()
        raise SessionEnded("refresh token reused")
    row.last_used_at = now
    return row, row.refresh_jti


def _end(row, reason: str, now: Optional[datetime] = None) -> None:
    if row.revoked_at is None:
        row.revoked_at = now or datetime.utcnow()
        row.revoke_reason = reason[:40]


def end_session(db, sid: Optional[str], reason: str = "logout") -> bool:
    """End one session (logout). The caller commits. False when there was nothing to end."""
    if not sid:
        return False
    row = _load(db, sid)
    if row is None or row.revoked_at is not None:
        return False
    _end(row, reason)
    return True


def revoke_all_sessions(employee, *, now: datetime | None = None, reason: str = "all_sessions_ended") -> None:
    """Every access and refresh token issued before now is refused from now on, and every session row of the account
    is marked ended. The caller commits."""
    now = now or datetime.utcnow()
    employee.password_changed_at = now
    from sqlalchemy.orm import object_session
    db = object_session(employee)
    if db is None or employee.id is None:
        return
    from app.modules.employee.models import AuthSession
    for row in db.query(AuthSession).filter(AuthSession.employee_id == employee.id, AuthSession.revoked_at.is_(None)):
        _end(row, reason, now)


def purge_old_sessions(db, *, older_than: timedelta = timedelta(days=45)) -> int:
    """Delete sessions that ended or expired long ago (a maintenance job). Returns how many."""
    from app.modules.employee.models import AuthSession
    cutoff = datetime.utcnow() - older_than
    n = (db.query(AuthSession)
         .filter((AuthSession.expires_at < cutoff) | (AuthSession.revoked_at < cutoff))
         .delete(synchronize_session=False))
    db.commit()
    return n
