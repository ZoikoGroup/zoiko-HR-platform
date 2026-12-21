"""Refresh token in an HttpOnly cookie (HR_REFRESH_COOKIE=true).

By default the refresh token travels in the JSON body and the browser keeps it in localStorage, where any script on the
page can read it. With HR_REFRESH_COOKIE on, every /auth response that carries a `refresh_token` has it moved into an
HttpOnly, Secure, SameSite cookie scoped to /auth, and the body says `refresh_token: null`; /auth/refresh reads the cookie
when the body has no token, and /auth/logout clears it. One middleware does this for every sign-in route (password,
organisation choice, Google, MFA, support sign-in) so none of them can forget.

Only turn it on when the app and the API are on the same site (app.example.com + api.example.com): a cookie from another
site is a third-party cookie, which many browsers block, and the user would be signed out at the first refresh. The
frontend copes with both modes (it sends credentials to /auth and simply has no token to store in cookie mode).
"""
import json

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

COOKIE_NAME = "zhr_refresh"
COOKIE_PATH = "/auth"


def _settings():
    from app.config import settings
    return settings


def enabled() -> bool:
    return bool(getattr(_settings(), "REFRESH_COOKIE", False))


def read(request: Request):
    if not enabled():
        return None
    return request.cookies.get(COOKIE_NAME) or None


def _cookie_kwargs() -> dict:
    s = _settings()
    samesite = (getattr(s, "REFRESH_COOKIE_SAMESITE", "lax") or "lax").lower()
    if samesite not in ("lax", "strict", "none"):
        samesite = "lax"
    secure = bool(getattr(s, "REFRESH_COOKIE_SECURE", True)) or samesite == "none"   # browsers refuse SameSite=None without Secure
    kw = {"httponly": True, "secure": secure, "samesite": samesite, "path": COOKIE_PATH}
    domain = (getattr(s, "REFRESH_COOKIE_DOMAIN", "") or "").strip()
    if domain:
        kw["domain"] = domain
    return kw


def _max_age() -> int:
    from app.core.privacy import sessions
    return int(sessions.refresh_idle().total_seconds())


class RefreshCookieMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if not enabled() or not request.url.path.startswith("/auth"):
            return response
        if request.url.path.rstrip("/") == "/auth/logout":
            response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, domain=_cookie_kwargs().get("domain"))
            return response
        if response.status_code >= 400 or "application/json" not in response.headers.get("content-type", ""):
            return response
        body = b""
        async for chunk in response.body_iterator:
            body += chunk if isinstance(chunk, bytes) else chunk.encode()
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        token = data.get("refresh_token") if isinstance(data, dict) else None
        if token:
            data["refresh_token"] = None
            body = json.dumps(data).encode()
        out = Response(content=body, status_code=response.status_code)
        # keep every original header (several Set-Cookie lines included) except the length, which the new body sets
        out.raw_headers = [(k, v) for k, v in response.raw_headers if k.lower() != b"content-length"] + \
                          [(k, v) for k, v in out.raw_headers if k.lower() == b"content-length"]
        if token:
            out.set_cookie(COOKIE_NAME, token, max_age=_max_age(), **_cookie_kwargs())
        return out
