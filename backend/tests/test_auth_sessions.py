"""Sessions (audit 2026-12-17): short access tokens, single-use refresh tokens with reuse detection, logout that ends the
session at once, per-account sign-in and code throttling, and the optional HttpOnly refresh cookie."""

from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.core.exceptions import ZoikoException, zoiko_exception_handler
from app.core.privacy import sessions, throttle
from app.core.rate_limiter import limiter
from app.core.security import decode_access_token, hash_password
from app.database import Base, get_db
from app.modules.employee import router as emp_router
from app.modules.employee import service as emp_service
from app.modules.employee.models import (AuthSession, AuthThrottle, Employee, EmployeeStatus, EmploymentType,
                                         SecurityActionPurpose, SecurityActionToken, UserRole)
from app.modules.hr.models import Organization, OrganizationStatus

PW = "Passw0rd1"


@pytest.fixture(autouse=True)
def _no_ip_rate_limit():
    limiter.enabled = False
    yield
    limiter.enabled = True


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr("app.modules.billing.service.evaluation_access_block_reason", lambda db, org_id: None)
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add(Organization(id=1, name="Acme", organization_name="Acme Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    amy = Employee(email="amy@example.com", hashed_password=hash_password(PW), employee_code="E1", role=UserRole.EMPLOYEE,
                   first_name="Amy", last_name="Ash", job_title="t", is_active=True, employment_type=EmploymentType.FULL_TIME,
                   status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=1)
    db.add(amy)
    db.commit()
    app = FastAPI()
    app.include_router(emp_router.auth_router)
    app.include_router(emp_router.employee_router)
    app.add_exception_handler(ZoikoException, zoiko_exception_handler)
    app.dependency_overrides[get_db] = lambda: db
    return {"db": db, "c": TestClient(app), "amy": amy, "app": app}


def _login(world, password=PW, email="amy@example.com"):
    return world["c"].post("/auth/login", json={"email": email, "password": password})


def _auth(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


# ── lifetimes ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_access_tokens_are_short_and_a_long_setting_is_capped():
    from app import config
    assert config.Settings.model_fields["ACCESS_TOKEN_EXPIRE_MINUTES"].default == 30
    assert config.Settings(_env_file=None, HR_ACCESS_TOKEN_EXPIRE_MINUTES=1440).ACCESS_TOKEN_EXPIRE_MINUTES == 60
    assert config.Settings(_env_file=None, HR_ACCESS_TOKEN_EXPIRE_MINUTES=15).ACCESS_TOKEN_EXPIRE_MINUTES == 15


def test_sign_in_starts_a_session_named_in_both_tokens(world):
    r = _login(world)
    assert r.status_code == 200, r.text
    access, refresh = decode_access_token(r.json()["access_token"]), decode_access_token(r.json()["refresh_token"])
    assert access["sid"] == refresh["sid"] and refresh["jti"]
    row = world["db"].get(AuthSession, access["sid"])
    assert row.employee_id == world["amy"].id and row.revoked_at is None
    assert access["exp"] - access["iat"] <= 60 * 60
    assert row.expires_at <= datetime.utcnow() + timedelta(days=settings.SESSION_MAX_DAYS, minutes=1)


# ── logout ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_logout_ends_the_access_and_the_refresh_token_at_once(world):
    c, t = world["c"], _login(world).json()
    assert c.get("/auth/me", headers=_auth(t)).status_code == 200
    assert c.post("/auth/logout", headers=_auth(t)).status_code == 200
    assert c.get("/auth/me", headers=_auth(t)).status_code == 401
    assert c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_logging_out_on_one_device_leaves_the_other_signed_in(world):
    c, laptop, phone = world["c"], _login(world).json(), _login(world).json()
    c.post("/auth/logout", headers=_auth(laptop))
    assert c.get("/auth/me", headers=_auth(phone)).status_code == 200


# ── rotation and reuse ───────────────────────────────────────────────────────────────────────────────────────────────

def test_each_refresh_returns_a_new_refresh_token(world):
    c, t = world["c"], _login(world).json()
    r = c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200, r.text
    nxt = r.json()
    assert nxt["refresh_token"] != t["refresh_token"]
    assert c.get("/auth/me", headers=_auth(nxt)).status_code == 200
    assert c.post("/auth/refresh", json={"refresh_token": nxt["refresh_token"]}).status_code == 200


def test_a_reused_refresh_token_ends_the_whole_session(world):
    c, t = world["c"], _login(world).json()
    nxt = c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).json()
    row = world["db"].get(AuthSession, decode_access_token(t["refresh_token"])["sid"])
    row.rotated_at = datetime.utcnow() - sessions.ROTATION_GRACE - timedelta(seconds=1)   # the grace period is over
    world["db"].commit()
    assert c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401   # a stolen copy
    world["db"].refresh(row)
    assert row.revoked_at is not None and row.revoke_reason == "refresh_reuse"
    # the legitimate holder is signed out too: the copy cannot be told apart from them
    assert c.get("/auth/me", headers=_auth(nxt)).status_code == 401
    assert c.post("/auth/refresh", json={"refresh_token": nxt["refresh_token"]}).status_code == 401


def test_two_tabs_refreshing_together_both_keep_working(world):
    c, t = world["c"], _login(world).json()
    first = c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    second = c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})      # same token, a moment later
    assert first.status_code == 200 and second.status_code == 200
    assert c.get("/auth/me", headers=_auth(second.json())).status_code == 200


def test_an_idle_session_expires(world):
    c, t = world["c"], _login(world).json()
    row = world["db"].get(AuthSession, decode_access_token(t["refresh_token"])["sid"])
    row.last_used_at = datetime.utcnow() - sessions.refresh_idle() - timedelta(minutes=1)
    world["db"].commit()
    assert c.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_a_refresh_token_from_before_sessions_starts_one(world):
    from app.core.security import create_access_token
    amy, c = world["amy"], world["c"]
    legacy = create_access_token({"sub": amy.email, "id": amy.id, "organization_id": 1, "aud": "zoiko-hr", "typ": "refresh"},
                                 expires_delta=timedelta(days=1))
    r = c.post("/auth/refresh", json={"refresh_token": legacy})
    assert r.status_code == 200, r.text
    assert decode_access_token(r.json()["refresh_token"])["sid"]


def test_deactivation_marks_every_session_ended(world):
    db, amy = world["db"], world["amy"]
    _login(world), _login(world)
    sessions.revoke_all_sessions(amy)
    db.commit()
    assert db.query(AuthSession).filter(AuthSession.employee_id == amy.id, AuthSession.revoked_at.is_(None)).count() == 0


# ── per-account throttling ───────────────────────────────────────────────────────────────────────────────────────────

def test_wrong_passwords_lock_the_account_whatever_the_ip(world):
    for _ in range(throttle.MAX_FAILURES):
        assert _login(world, "wrong-Passw0rd").status_code == 401
    locked = _login(world)                                      # even the right password, while locked
    assert locked.status_code == 429 and locked.json()["error"] == throttle.LOCKED_CODE
    row = world["db"].query(AuthThrottle).one()
    assert "amy" not in row.key                                 # the address is stored hashed
    row.locked_until = datetime.utcnow() - timedelta(seconds=1)
    world["db"].commit()
    assert _login(world).status_code == 200
    assert world["db"].query(AuthThrottle).count() == 0         # a correct sign-in clears the count


def test_an_unknown_address_is_answered_like_a_real_one(world):
    for _ in range(throttle.MAX_FAILURES):
        assert _login(world, "x", email="nobody@example.com").status_code == 401
    assert _login(world, "x", email="nobody@example.com").status_code == 429


def test_repeat_lockouts_get_longer(world):
    db = world["db"]
    for _ in range(throttle.MAX_FAILURES):
        throttle.record_failure(db, "login", "amy@example.com")
    first = db.query(AuthThrottle).one()
    first_lock = first.locked_until - first.updated_at
    first.locked_until = first.window_started_at = datetime.utcnow() - timedelta(hours=1)
    db.commit()
    for _ in range(throttle.MAX_FAILURES):
        throttle.record_failure(db, "login", "amy@example.com")
    again = db.query(AuthThrottle).one()
    assert again.locked_until - again.updated_at > first_lock


def test_wrong_registration_codes_void_the_code_and_lock(world):
    db = world["db"]
    real = "123456"
    db.add(SecurityActionToken(email="new@example.com", purpose=SecurityActionPurpose.ORG_REGISTRATION_OTP,
                               token_hash=emp_service._token_hash(f"new@example.com:{real}"),
                               expires_at=datetime.utcnow() + timedelta(minutes=10)))
    db.commit()
    for guess in range(throttle.MAX_FAILURES):
        assert emp_service.verify_registration_otp(db, "new@example.com", f"{guess:06d}") is False
    with pytest.raises(ZoikoException) as err:
        emp_service.verify_registration_otp(db, "new@example.com", real)
    assert err.value.status_code == 429
    db.query(AuthThrottle).delete()
    db.commit()
    assert emp_service.verify_registration_otp(db, "new@example.com", real) is False, "the guessed-at code is void"


# ── HttpOnly refresh cookie (HR_REFRESH_COOKIE) ──────────────────────────────────────────────────────────────────────

def test_cookie_mode_keeps_the_refresh_token_out_of_the_page(world, monkeypatch):
    from app.core.refresh_cookie import COOKIE_NAME, RefreshCookieMiddleware
    monkeypatch.setattr(settings, "REFRESH_COOKIE", True)
    monkeypatch.setattr(settings, "REFRESH_COOKIE_SECURE", False)        # the test client talks plain http
    world["app"].add_middleware(RefreshCookieMiddleware)
    c = TestClient(world["app"])
    r = c.post("/auth/login", json={"email": "amy@example.com", "password": PW})
    assert r.status_code == 200 and r.json()["refresh_token"] is None
    set_cookie = r.headers["set-cookie"]
    assert COOKIE_NAME in set_cookie and "HttpOnly" in set_cookie and "Path=/auth" in set_cookie
    refreshed = c.post("/auth/refresh")                                    # no body: the cookie is used
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["refresh_token"] is None and COOKIE_NAME in refreshed.headers["set-cookie"]
    out = c.post("/auth/logout", headers={"Authorization": f"Bearer {refreshed.json()['access_token']}"})
    assert out.status_code == 200 and f'{COOKIE_NAME}=""' in out.headers["set-cookie"]


def test_nightly_purge_removes_long_ended_sessions_and_stale_counters(world, monkeypatch):
    from app.modules.billing import scheduler
    db = world["db"]
    old = datetime.utcnow() - timedelta(days=60)
    db.add_all([
        AuthSession(id="old-ended", employee_id=world["amy"].id, refresh_jti="j1", created_at=old, last_used_at=old, expires_at=old + timedelta(days=1),
                    revoked_at=old),
        AuthSession(id="live", employee_id=world["amy"].id, refresh_jti="j2", created_at=datetime.utcnow(), last_used_at=datetime.utcnow(),
                    expires_at=datetime.utcnow() + timedelta(days=7)),
        AuthThrottle(key="login:stale", failures=2, window_started_at=old, updated_at=old),
        AuthThrottle(key="login:locked", failures=9, window_started_at=datetime.utcnow(), updated_at=old,
                     locked_until=datetime.utcnow() + timedelta(hours=1)),
    ])
    db.commit()
    monkeypatch.setattr("app.database.SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)
    scheduler._purge_auth_rows()
    assert {r.id for r in db.query(AuthSession)} == {"live"}
    assert {r.key for r in db.query(AuthThrottle)} == {"login:locked"}      # a lock still running is kept
