"""
core/exceptions.py
------------------
Custom error classes and handlers for the entire application.

Why custom exceptions?
  FastAPI by default returns technical errors. We want clean, consistent
  JSON error responses that the frontend can easily understand.

Standard error response format we use everywhere:
  {
    "success": false,
    "error": "NOT_FOUND",
    "message": "Employee with id 5 not found"
  }
"""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import settings

_ALLOWED_ORIGINS = {o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()}


def _cors_headers(request: Request) -> dict:
    """Return CORS headers matching the CORSMiddleware allow-list in main.py.

    Error responses bypass CORSMiddleware (exception handlers run outside its
    scope), so this must independently check the origin against the same
    allow-list rather than reflecting any Origin header back — otherwise any
    site could make credentialed requests and read error bodies.
    """
    origin = request.headers.get("origin", "")
    headers = {
        "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
        "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Idempotency-Key, If-Match, X-Confirmation-Id, X-Confirmation-Token",
        "Access-Control-Expose-Headers": "Content-Disposition",
    }
    if origin in _ALLOWED_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
    return headers


# ── Custom Exception Classes ──────────────────────────────────────────────────

class ZoikoException(HTTPException):
    """Base exception for all Zoiko errors. All custom errors inherit from this."""
    def __init__(self, status_code: int, error_code: str, message: str):
        super().__init__(status_code=status_code, detail=message)
        self.error_code = error_code
        self.message = message


class NotFoundException(ZoikoException):
    """Use when a requested resource doesn't exist (404)."""
    def __init__(self, resource: str, identifier=None):
        msg = f"{resource} not found"
        if identifier:
            msg = f"{resource} with id '{identifier}' not found"
        super().__init__(status_code=404, error_code="NOT_FOUND", message=msg)


class AlreadyExistsException(ZoikoException):
    """Use when trying to create something that already exists (409)."""
    def __init__(self, resource: str, field: str = None):
        msg = f"{resource} already exists"
        if field:
            msg = f"{resource} with this {field} already exists"
        super().__init__(status_code=409, error_code="ALREADY_EXISTS", message=msg)


class UnauthorizedException(ZoikoException):
    """Use when user is not logged in or token is invalid (401)."""
    def __init__(self, message: str = "Authentication required. Please log in."):
        super().__init__(status_code=401, error_code="UNAUTHORIZED", message=message)


class ForbiddenException(ZoikoException):
    """Use when user is logged in but doesn't have permission (403)."""
    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(status_code=403, error_code="FORBIDDEN", message=message)


class BadRequestException(ZoikoException):
    """Use when the request data is invalid or makes no logical sense (400)."""
    def __init__(self, message: str):
        super().__init__(status_code=400, error_code="BAD_REQUEST", message=message)


# ── Global Exception Handlers ─────────────────────────────────────────────────
# These are registered in main.py so every error returns our clean JSON format.

async def zoiko_exception_handler(request: Request, exc: ZoikoException):
    """Handles all our custom ZoikoException errors."""
    content = {
        "success": False,
        "error": exc.error_code,
        "message": exc.message,
        "detail": exc.message,
    }
    # Optional structured details (e.g. the failed upload checks); never overrides the standard keys.
    for key, value in (getattr(exc, "extra", None) or {}).items():
        content.setdefault(key, value)
    return JSONResponse(status_code=exc.status_code, content=content, headers=_cors_headers(request))


async def generic_exception_handler(request: Request, exc: Exception):
    """Catches any unexpected server error and returns a clean message.

    The generic text exists so production users never see a stack trace, but it
    also hid every real cause behind "Something went wrong on the server" during
    development — a report of that shape is impossible to act on. So when DEBUG
    is on, the exception class and message ride along in a separate field; the
    user-facing `message` stays identical either way.
    """
    import logging

    # Two requests added the same address to one organization at the same moment: both passed the friendly check, the
    # database's unique index refused the second. That person gets the same answer the check gives, never a raw DB error.
    from app.modules.employee import identity
    if identity.is_duplicate_email_error(exc):
        logging.getLogger("zoiko").info("duplicate e-mail refused by the database on %s %s", request.method, request.url.path)
        dup = identity.duplicate_email_exception_from(exc)
        return JSONResponse(status_code=dup.status_code, headers=_cors_headers(request),
                            content={"success": False, "error": dup.error_code, "message": dup.message, "detail": dup.message})

    logging.getLogger("zoiko").error(f"Unhandled error on {request.method} {request.url.path}: {exc}", exc_info=True)

    content = {
        "success": False,
        "error": "INTERNAL_SERVER_ERROR",
        "message": "Something went wrong on the server. Please try again later.",
    }
    # The id support needs to find this exact failure in the logs (and in the error tracker).
    # Read from the request's scope: this handler runs in Starlette's outermost error layer, after the request-id layer
    # has finished, so the id is not in the context any more and its header was never added to this reply.
    from app.core.observability import HEADER as _RID_HEADER, request_id_of
    rid = request_id_of(request)
    extra_headers = {}
    if rid:
        content["request_id"] = rid
        extra_headers[_RID_HEADER] = rid
    if settings.DEBUG:
        content["detail"] = f"{type(exc).__name__}: {exc}"
        content["path"] = f"{request.method} {request.url.path}"

    return JSONResponse(
        status_code=500,
        content=content,
        headers={**_cors_headers(request), **extra_headers},
    )
