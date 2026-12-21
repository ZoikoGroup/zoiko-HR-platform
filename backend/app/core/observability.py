"""Request ids and error tracking.

Request id: every request gets one (a sane X-Request-ID sent by nginx or the browser is kept, anything else is replaced),
it rides on every log line written while the request runs ("[rid=...]"), goes back in the X-Request-ID response header and
in the body of a 500, so a user's "it failed" can be matched to the exact log lines and error event.

Error tracking: opt-in. With HR_SENTRY_DSN (or SENTRY_DSN) set and sentry-sdk installed, unhandled errors go to Sentry with
the request id as a tag. Nothing personal is sent: send_default_pii is off and every event passes through the privacy
scrubber (no bodies, headers, cookies, user data or local variables; messages are pattern-redacted). Without a DSN nothing
is initialised and nothing leaves the server.
"""
from __future__ import annotations

import contextvars
import logging
import os
import re
import uuid

logger = logging.getLogger("zoiko.observability")

HEADER = "X-Request-ID"
_HEADER_BYTES = HEADER.lower().encode()
# the same rule the privacy middleware has always applied to an upstream id (app/core/privacy/middleware.py)
_SANE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("zoiko_request_id", default="-")


def current_request_id() -> str:
    return _request_id.get()


def request_id_of(request) -> str | None:
    """The id of a request, also after the middleware has returned (error handlers run outside it)."""
    try:
        rid = (request.scope.get("state") or {}).get("request_id")
    except Exception:
        rid = None
    if rid:
        return rid
    rid = _request_id.get()
    return None if rid == "-" else rid


def _new_id() -> str:
    return uuid.uuid4().hex


def _incoming_id(scope) -> str | None:
    for name, value in scope.get("headers") or ():
        if name == _HEADER_BYTES:
            try:
                text = value.decode("latin-1").strip()
            except Exception:
                return None
            return text if _SANE.match(text) else None
    return None


class RequestIdMiddleware:
    """Pure ASGI (works for streaming responses too). Added last so it is the outermost layer and every other layer's logs,
    refusals included, carry the id."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        rid = _incoming_id(scope) or _new_id()
        token = _request_id.set(rid)
        scope.setdefault("state", {})["request_id"] = rid
        _tag_error_tracker(rid)

        async def send_with_id(message):
            if message.get("type") == "http.response.start":
                headers = [(k, v) for k, v in (message.get("headers") or []) if k.lower() != _HEADER_BYTES]
                headers.append((_HEADER_BYTES, rid.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            _request_id.reset(token)


class RequestIdLogFilter(logging.Filter):
    """Gives every record a `request_id` attribute ("-" outside a request: startup, scheduler jobs)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = _request_id.get()
        return True


LOG_FORMAT = "%(asctime)s [%(levelname)s] [rid=%(request_id)s] %(message)s"


def install_logging() -> None:
    """Attach the filter to the root logger's handlers and switch their format to one that shows the id. Handlers added
    later (uvicorn's own) are not touched: a format naming %(request_id)s on a handler without the filter would break."""
    root = logging.getLogger()
    f = RequestIdLogFilter()
    for h in root.handlers:
        if not any(isinstance(x, RequestIdLogFilter) for x in h.filters):
            h.addFilter(f)
        h.setFormatter(logging.Formatter(LOG_FORMAT))


# ── Error tracking ────────────────────────────────────────────────────────────────────────────────────────────────────
_sentry_on = False


def sentry_dsn() -> str:
    return (os.environ.get("HR_SENTRY_DSN") or os.environ.get("SENTRY_DSN") or "").strip()


def init_error_tracking(environment: str = "", release: str = "") -> bool:
    """Start Sentry when a DSN is set. Returns whether it is on. Never raises: monitoring must not stop the app booting."""
    global _sentry_on
    dsn = sentry_dsn()
    if not dsn:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("[observability] A Sentry DSN is set but sentry-sdk is not installed; errors are not tracked.")
        return False
    try:
        from app.core.privacy.redact import scrub_error_event

        def _before_send(event, hint):
            return scrub_error_event(event, hint)

        try:
            rate = float(os.environ.get("HR_SENTRY_TRACES_SAMPLE_RATE") or 0)
        except ValueError:
            rate = 0.0
        sentry_sdk.init(
            dsn=dsn,
            environment=environment or None,
            release=(release or os.environ.get("HR_RELEASE") or None),
            send_default_pii=False,
            include_local_variables=False,
            max_request_body_size="never",
            traces_sample_rate=rate,
            before_send=_before_send,
            before_send_transaction=_before_send,
        )
        _sentry_on = True
        logger.info("[observability] Error tracking on (environment=%s).", environment or "-")
        return True
    except Exception as exc:  # a bad DSN must not take the API down
        logger.error("[observability] Error tracking could not start: %s", exc)
        return False


def _tag_error_tracker(rid: str) -> None:
    if not _sentry_on:
        return
    try:
        import sentry_sdk
        sentry_sdk.get_isolation_scope().set_tag("request_id", rid)
    except Exception:
        pass
