"""Request-scoped tenant context (ZHR-PRIV-001 C01, C09).

The tenant is resolved ONLY from the authenticated identity: never from a URL, query string, body or header. Code that
touches tenant data asks `current_tenant()`; with no context it RAISES (fail closed) rather than returning everything.
"""
from __future__ import annotations

import contextvars
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

TENANT = "TENANT"
PLATFORM = "PLATFORM"
SERVICE = "SERVICE"
# M5: a block of code that must read across organizations on purpose (sign-in by e-mail, schedulers that visit every
# organization). Row-level security lets it through; only system_context() below enters it, from an allow-listed module.
SYSTEM = "SYSTEM"


class NoTenantContext(RuntimeError):
    """Tenant data was requested with no tenant context set. This is always a bug or an attack: it is never 'show all'."""


@dataclass(frozen=True)
class Ctx:
    plane: str
    tenant_id: Optional[int]
    actor_id: Optional[int]
    correlation_id: str
    role: Optional[str] = None


_ctx: contextvars.ContextVar[Optional[Ctx]] = contextvars.ContextVar("zhr_privacy_ctx", default=None)
# M5: one mutable holder per HTTP request (the middleware opens it). An anonymous request that identifies its subject
# (sign-in, registration) records that here, and every copy of the request's context sees it - FastAPI runs a sync
# handler and its response serialization in worker threads, each with a COPY of the context, so a plain set_context()
# inside the handler would not reach the response.
_request_box: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("zhr_privacy_request_box", default=None)
ANONYMOUS = "ANONYMOUS"


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def set_context(plane: str, tenant_id: Optional[int], actor_id: Optional[int], correlation_id: Optional[str] = None, role: Optional[str] = None):
    """Set the context; returns a token for `reset_context`."""
    prior = _ctx.get()
    cid = correlation_id or (prior.correlation_id if prior else new_correlation_id())
    return _ctx.set(Ctx(plane=plane, tenant_id=tenant_id, actor_id=actor_id, correlation_id=cid, role=role if role is not None else (prior.role if prior else None)))


def reset_context(token) -> None:
    _ctx.reset(token)


def current() -> Optional[Ctx]:
    c = _ctx.get()
    if c is None or c.plane == ANONYMOUS:
        box = _request_box.get()
        if box and box.get("ctx") is not None:
            return box["ctx"]                    # the anonymous request has identified its subject (identified_as)
    return c


def current_plane() -> Optional[str]:
    c = current()
    return c.plane if c else None


def current_actor() -> Optional[int]:
    c = current()
    return c.actor_id if c else None


def current_tenant() -> int:
    """The tenant of the caller. Raises NoTenantContext when there is none, and for platform subjects (who have no tenant)."""
    c = current()
    if c is None or c.tenant_id is None or c.plane == PLATFORM:
        raise NoTenantContext("no tenant context: tenant data is unavailable")
    return c.tenant_id


def correlation_id() -> str:
    c = current()
    return c.correlation_id if c else "-"


@contextmanager
def tenant_context(tenant_id: int, actor_id: Optional[int] = None, plane: str = TENANT):
    """Run a block (a background job, a script) as one tenant. Jobs must pass tenant_id and actor_id explicitly."""
    if tenant_id is None:
        raise NoTenantContext("a tenant job needs a tenant_id")
    token = set_context(plane, tenant_id, actor_id)
    try:
        yield
    finally:
        reset_context(token)


@contextmanager
def _system_block():
    prior = _ctx.get()
    token = set_context(SYSTEM, None, prior.actor_id if prior else None)
    try:
        yield
    finally:
        reset_context(token)


def system_function(*, reason: str):
    """Decorator: the whole function is an identity primitive that reads across organizations (find the account a
    one-time e-mailed token or an address belongs to). Checked when the module is imported: only allow-listed modules may
    use it. Prefer system_context() around the lookup itself when the rest of the function acts for one organization."""
    import functools
    from app.core.privacy.tenant_scope import ALLOWED_SYSTEM_MODULES
    if not reason or not reason.strip():
        raise ValueError("system_function needs a reason")

    def decorate(fn):
        if not (fn.__module__ or "").startswith(ALLOWED_SYSTEM_MODULES):
            raise PermissionError(f"{fn.__module__}.{fn.__qualname__} may not read across organizations")

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with _system_block():
                return fn(*args, **kwargs)
        return wrapper
    return decorate


def scheduled(fn, *, reason: str):
    """A scheduled job (APScheduler) that visits every organization: each run executes in the SYSTEM plane. Checked
    against the allow-list for the module that REGISTERS it, when it registers it."""
    import functools
    if not reason or not reason.strip():
        raise ValueError("scheduled needs a reason")
    _allowed_caller(2)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _system_block():
            return fn(*args, **kwargs)
    return wrapper


@contextmanager
def system_context(*, reason: str):
    """Run a block across organizations on purpose: the sign-in lookup by e-mail, a scheduler that visits every
    organization. Allowed only from the modules in tenant_scope.ALLOWED_SYSTEM_MODULES (a test fails if anything else
    calls it); `reason` says why, for the reader. Inside, PostgreSQL row-level security lets the queries through
    (core/privacy/db_tenant.py); keep the block as small as the lookup itself and set a tenant context for the work."""
    import inspect
    from app.core.privacy.tenant_scope import ALLOWED_SYSTEM_MODULES
    if not reason or not reason.strip():
        raise ValueError("system_context needs a reason")
    caller = inspect.stack()[2].frame.f_globals.get("__name__", "")      # [0] here, [1] contextlib, [2] the caller
    if not caller.startswith(ALLOWED_SYSTEM_MODULES):
        raise PermissionError(f"{caller} may not read across organizations")
    with _system_block():
        yield


def open_request_box():
    """Called by the privacy middleware once per request; returns the token for close_request_box."""
    return _request_box.set({})


def close_request_box(token) -> None:
    _request_box.reset(token)


def _allowed_caller(depth: int) -> str:
    import inspect
    from app.core.privacy.tenant_scope import ALLOWED_SYSTEM_MODULES
    caller = inspect.stack()[depth].frame.f_globals.get("__name__", "")
    if not caller.startswith(ALLOWED_SYSTEM_MODULES):
        raise PermissionError(f"{caller} may not change the request's organization")
    return caller


def identified_as(account=None, *, organization_id: Optional[int] = None) -> None:
    """An anonymous request (sign-in, registration, password reset, support sign-in) has established WHO it acts for:
    from here to the end of the request it acts as that account - its organization, or the platform for a platform
    account - in the application's query filter and in PostgreSQL row-level security. Allowed only from the
    allow-listed modules. Outside an HTTP request (a script, a test) it changes nothing."""
    _allowed_caller(2)
    prior = _ctx.get()
    cid = prior.correlation_id if prior else new_correlation_id()
    if account is None:                          # registration: the organization exists, its first account not yet
        if organization_id is None:
            raise NoTenantContext("identified_as needs an account or an organization_id")
        new = Ctx(plane=TENANT, tenant_id=int(organization_id), actor_id=None, correlation_id=cid)
    else:
        org = getattr(account, "organization_id", None)
        role = getattr(getattr(account, "role", None), "value", getattr(account, "role", None))
        if role == "super_admin" or org is None:
            new = Ctx(plane=PLATFORM, tenant_id=None, actor_id=account.id, correlation_id=cid, role=role)
        else:
            new = Ctx(plane=TENANT, tenant_id=int(org), actor_id=account.id, correlation_id=cid, role=role)
    box = _request_box.get()
    if box is not None:
        box["ctx"] = new
    # outside an HTTP request (a script, a test calling the service directly) nothing changes: setting the context here
    # would outlive the call and leak into whatever runs next on this thread


def request_as_system(*, reason: str) -> None:
    """A public, token-gated route (a candidate's single-use signing link, a leaver's document link, document
    verification): no one is signed in, and the token - not an organization - decides what may be read. The rest of
    the request runs in the SYSTEM plane. Use as a router dependency in an allow-listed module."""
    if not reason or not reason.strip():
        raise ValueError("request_as_system needs a reason")
    _allowed_caller(2)
    prior = _ctx.get()
    new = Ctx(plane=SYSTEM, tenant_id=None, actor_id=None, correlation_id=prior.correlation_id if prior else new_correlation_id())
    box = _request_box.get()
    if box is not None:
        box["ctx"] = new
    # outside an HTTP request (a script, a test calling the service directly) nothing changes: setting the context here
    # would outlive the call and leak into whatever runs next on this thread
