"""Request ids, the readiness probe's Redis check, and error tracking staying off without a DSN."""
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import observability


def _mini_app(raise_error: bool = False):
    app = FastAPI()
    seen = {}

    @app.get("/x")
    def x():
        seen["rid"] = observability.current_request_id()
        logging.getLogger("zoiko.test").info("inside")
        if raise_error:
            raise RuntimeError("boom")
        return {"ok": True}

    from app.core.exceptions import generic_exception_handler
    app.add_exception_handler(Exception, generic_exception_handler)
    app.add_middleware(observability.RequestIdMiddleware)
    return app, seen


def test_every_response_gets_a_request_id_and_handlers_see_it():
    app, seen = _mini_app()
    r = TestClient(app).get("/x")
    rid = r.headers["X-Request-ID"]
    assert len(rid) == 32 and seen["rid"] == rid
    assert observability.current_request_id() == "-"  # reset after the request


def test_a_sane_incoming_id_is_kept_and_junk_is_replaced():
    app, _ = _mini_app()
    c = TestClient(app)
    assert c.get("/x", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"] == "abc-123"
    bad = c.get("/x", headers={"X-Request-ID": "<script>alert(1)</script>"}).headers["X-Request-ID"]
    assert bad != "<script>alert(1)</script>" and len(bad) == 32
    assert len(c.get("/x", headers={"X-Request-ID": "x" * 200}).headers["X-Request-ID"]) == 32


def test_a_500_names_the_request_id():
    app, _ = _mini_app(raise_error=True)
    r = TestClient(app, raise_server_exceptions=False).get("/x")
    assert r.status_code == 500
    assert r.json()["request_id"] == r.headers["X-Request-ID"]


def test_log_records_carry_the_request_id():
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "m", None, None)
    observability.RequestIdLogFilter().filter(rec)
    assert rec.request_id == "-"
    token = observability._request_id.set("abc12345")
    try:
        rec2 = logging.LogRecord("t", logging.INFO, __file__, 1, "m", None, None)
        observability.RequestIdLogFilter().filter(rec2)
        assert rec2.request_id == "abc12345"
        assert "[rid=abc12345]" in logging.Formatter(observability.LOG_FORMAT).format(rec2)
    finally:
        observability._request_id.reset(token)


def test_error_tracking_is_off_without_a_dsn(monkeypatch):
    monkeypatch.delenv("HR_SENTRY_DSN", raising=False)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert observability.init_error_tracking("testing") is False


def test_main_app_sends_the_header():
    from app.main import app
    r = TestClient(app).get("/")
    assert r.headers.get("X-Request-ID")


# ── readiness probe ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def probe():
    from app.main import app
    return TestClient(app)


def test_health_reports_redis_off_when_not_configured(probe, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "REDIS_URL", "")
    r = probe.get("/super-admin/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {"database": "ok", "redis": "off"}}


def test_health_degraded_when_redis_down_and_503_when_strict(probe, monkeypatch):
    from app.config import settings
    from app.core import redis_client
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:1/0")
    monkeypatch.setattr(redis_client, "ping", lambda: False)
    r = probe.get("/super-admin/health")
    assert r.status_code == 200 and r.json()["status"] == "degraded" and r.json()["checks"]["redis"] == "down"
    assert probe.get("/super-admin/health?strict=1").status_code == 503
    monkeypatch.setattr(redis_client, "ping", lambda: True)
    ok = probe.get("/super-admin/health?strict=1")
    assert ok.status_code == 200 and ok.json()["checks"]["redis"] == "ok"
