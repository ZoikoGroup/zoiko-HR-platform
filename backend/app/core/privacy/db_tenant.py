"""M5 tenant isolation, step 2: tell PostgreSQL who is asking, on every transaction (ZHR-PRIV-001 C02, C04).

Row-level security (core/privacy/rls.py) decides what a transaction may see from two settings:

    app.tenant_id   the organization the request or job acts for ('' = none: no tenant data at all, fail closed)
    app.plane       TENANT | PLATFORM | ANONYMOUS | SERVICE | SYSTEM
                    (PLATFORM also sees Zoiko's own CONTROL records; SYSTEM is an allow-listed cross-organization block:
                    context.system_context(), or one statement marked tenant_scope.unscoped_for_system())

This module sets both from the request context (core/privacy/context.py) at the start of every database transaction, with
`set_config(..., true)` - the same as SET LOCAL: the value ends with the transaction, so a pooled connection can never carry
one request's organization into the next. If the context changes inside an open transaction (a job moving to the next
organization without committing), the settings are re-applied before the next query.

Today this changes nothing for the application: it still connects as the tables' owner, and PostgreSQL does not apply
row-level security to the owner (rls.enable_sql without FORCE). It is what makes the switch to the zhr_app_tenant role
(docs/privacy/db_roles.md, decision D8) possible: once the app connects as that role, these settings ARE the boundary.

    HR_DB_TENANT_SETTINGS = on (default) | off

Audit (step 3's work list): with HR_RLS_AUDIT=<file.json>, every ORM query that row-level security WOULD refuse - a tenant
data table read or written with no organization set, or a Zoiko-only table outside the platform plane - is recorded with
the code location that ran it, and the totals are written to that file when the process exits. Nothing is blocked; it only
lists the places to move behind an allow-listed path before enforcement is switched on.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import sys
import threading
from collections import Counter
from typing import Optional

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.privacy import context as ctx

logger = logging.getLogger("zoiko.privacy")

_SET_SQL = "SELECT set_config('app.tenant_id', %(tenant)s, true), set_config('app.plane', %(plane)s, true)"
_INFO_KEY = "zhr_db_tenant"
_installed = False


def enabled() -> bool:
    return (os.environ.get("HR_DB_TENANT_SETTINGS") or "on").strip().lower() not in ("0", "off", "false", "no")


def settings_for(c: Optional[ctx.Ctx]) -> tuple[str, str]:
    """(app.tenant_id, app.plane) for a context. A platform subject never carries a tenant; no context -> ('', '').

    The platform plane (super admin) reads across organizations in the database, as SYSTEM: managing organizations,
    their accounts, counts and logs is its job, and the trust boundary already keeps platform tokens off every tenant
    data route (core/privacy/middleware.py). What row-level security adds is that one ORGANIZATION can never reach
    another's rows. A separate platform role limited to Zoiko's own records is later hardening (rls_switch_runbook.md)."""
    if c is None:
        return "", ""
    if c.plane == ctx.PLATFORM:
        return "", ctx.SYSTEM
    plane = c.plane or ""
    tenant = str(int(c.tenant_id)) if c.tenant_id is not None and plane not in (ctx.PLATFORM, ctx.SYSTEM) else ""
    return tenant, plane


def _apply(session: Session, connection, wanted: tuple[str, str]) -> None:
    connection.exec_driver_sql(_SET_SQL, {"tenant": wanted[0], "plane": wanted[1]})
    session.info[_INFO_KEY] = wanted


def _after_begin(session: Session, _transaction, connection) -> None:
    if not enabled() or connection.dialect.name != "postgresql":
        return
    _apply(session, connection, settings_for(ctx.current()))


_SYSTEM_SETTINGS = ("", ctx.SYSTEM)


def _before_execute(state):
    if not enabled():
        return None
    session = state.session
    wanted = settings_for(ctx.current())
    if state.execution_options.get("unscoped_for_system"):
        # one statement marked cross-organization on purpose (tenant_scope.unscoped_for_system, allow-listed callers
        # only): it runs as SYSTEM, then the transaction's own organization is restored before anything else runs
        connection = session.connection()
        if connection.dialect.name != "postgresql":
            return None
        _apply(session, connection, _SYSTEM_SETTINGS)
        try:
            frozen = state.invoke_statement().freeze()      # every row fetched while SYSTEM is in force
        finally:
            _apply(session, connection, wanted)
        return frozen()
    if _INFO_KEY not in session.info or not session.in_transaction():
        return None                              # the transaction has not begun: _after_begin sets it
    if session.info.get(_INFO_KEY) != wanted:
        connection = session.connection()
        if connection.dialect.name == "postgresql":
            _apply(session, connection, wanted)
    return None


def _before_flush(session: Session, _flush_context, _instances) -> None:
    """Writes do not pass through do_orm_execute: re-apply the settings before a flush when the context changed since
    (a sign-in recording its audit row inside system_context, a job moving to the next organization)."""
    if not enabled() or _INFO_KEY not in session.info or not session.in_transaction():
        return
    wanted = settings_for(ctx.current())
    if session.info.get(_INFO_KEY) != wanted:
        connection = session.connection()
        if connection.dialect.name == "postgresql":
            _apply(session, connection, wanted)


def _after_end(session: Session, transaction) -> None:
    if transaction.parent is None:               # the outermost transaction (not a savepoint): SET LOCAL ended with it
        session.info.pop(_INFO_KEY, None)


# ── audit: what row-level security would refuse ─────────────────────────────────────────────────────────────────────
_audit_hits: Counter = Counter()
_audit_lock = threading.Lock()
_kinds: Optional[dict] = None


def _table_kinds() -> dict:
    """{table: 'DATA' | 'CONTROL'} for every table under a row-level-security policy."""
    global _kinds
    if _kinds is None:
        from app.core.privacy import rls
        from app.database import Base
        _kinds = {p["table"]: p["kind"] for p in rls.policy_plan(Base.metadata)}
    return _kinds


def would_refuse(tables, c: Optional[ctx.Ctx]) -> list[str]:
    """The tables in a query that row-level security would hide from this context (empty = allowed)."""
    tenant, plane = settings_for(c)
    if plane == ctx.SYSTEM:
        return []                                # an allow-listed cross-organization block
    kinds = _table_kinds()
    refused = []
    for t in tables:
        kind = kinds.get(t)
        if kind is None or tenant:
            continue                             # no policy, or an organization is set (the policy then filters to it)
        if kind == "CONTROL" and plane == ctx.PLATFORM:
            continue
        refused.append(t)
    return refused


def _caller() -> str:
    """The first application frame outside SQLAlchemy and this layer: where to look."""
    frame = sys._getframe(2)
    while frame is not None:
        mod = frame.f_globals.get("__name__", "")
        if mod.startswith("app.") and not mod.startswith(("app.core.privacy", "app.database")):
            return f"{mod}:{frame.f_code.co_name}"
        frame = frame.f_back
    return "(outside app)"


def _audit(state) -> None:
    tables = {m.local_table.name for m in state.all_mappers if getattr(m, "local_table", None) is not None}
    if not tables:
        return
    if state.execution_options.get("unscoped_for_system"):
        return                                   # marked cross-organization on purpose: runs as SYSTEM
    c = ctx.current()
    refused = would_refuse(tables, c)
    if not refused:
        return
    plane = (c.plane if c else None) or "NO_CONTEXT"
    key = (plane, _caller(), ",".join(sorted(refused)), "")
    with _audit_lock:
        _audit_hits[key] += 1


def would_refuse_write(table: str, organization_id, c: Optional[ctx.Ctx]) -> bool:
    """Would the policy's WITH CHECK refuse writing a row with this organization_id from this context?"""
    tenant, plane = settings_for(c)
    if plane == ctx.SYSTEM:
        return False
    kind = _table_kinds().get(table)
    if kind is None:
        return False
    return not (tenant and organization_id is not None and str(organization_id) == tenant)


def _audit_flush(session: Session, _flush_context, _instances) -> None:
    c = ctx.current()
    for obj in list(session.new) + list(session.dirty):
        table = getattr(getattr(obj, "__table__", None), "name", None)
        if table is None or "organization_id" not in obj.__table__.c:
            continue                             # child tables are checked through their parent's row
        if would_refuse_write(table, getattr(obj, "organization_id", None), c):
            plane = (c.plane if c else None) or "NO_CONTEXT"
            key = (plane, _caller(), table, "write")
            with _audit_lock:
                _audit_hits[key] += 1


def audit_report() -> list[dict]:
    with _audit_lock:
        items = list(_audit_hits.items())
    return [{"plane": p, "where": w, "tables": t.split(","), "write": s == "write", "count": n}
            for (p, w, t, s), n in sorted(items, key=lambda kv: (kv[0][0], kv[0][1]))]


def _write_audit() -> None:
    path = os.environ.get("HR_RLS_AUDIT")
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(audit_report(), fh, indent=1)
    except OSError as exc:
        logger.warning("could not write the row-level-security audit to %s: %s", path, exc)


def install() -> None:
    global _installed
    if _installed:
        return
    event.listen(Session, "after_begin", _after_begin)
    event.listen(Session, "do_orm_execute", _before_execute)
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "after_transaction_end", _after_end)
    if os.environ.get("HR_RLS_AUDIT"):
        event.listen(Session, "do_orm_execute", _audit)
        event.listen(Session, "before_flush", _audit_flush)
        atexit.register(_write_audit)
    _installed = True
