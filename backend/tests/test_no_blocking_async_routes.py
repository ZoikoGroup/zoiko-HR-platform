"""Guard: no ``async def`` route may do blocking work on the event loop.

FastAPI runs plain ``def`` handlers in a threadpool, but an ``async def``
handler runs directly on the event loop. A synchronous SQLAlchemy query, an
LLM call, OCR, PDF/docx parsing or Stripe processing inside one freezes every
other request on that uvicorn worker until it finishes.

This test walks every route registered on ``app.main.app`` and, for each
``async def`` endpoint, parses its source and fails if the body calls a
known-blocking thing directly. Blocking work is fine when it is handed to
``run_in_threadpool(...)`` / ``asyncio.to_thread(...)`` (the call is then an
argument, not a direct call) or lives in a nested helper function that is run
that way.
"""
from __future__ import annotations

import ast
import inspect
import textwrap

from fastapi.routing import APIRoute


# Attribute calls on the request's DB session (sync SQLAlchemy).
_DB_NAMES = {"db", "session"}
_DB_METHODS = {
    "query", "execute", "commit", "flush", "refresh", "add", "add_all",
    "delete", "get", "scalar", "scalars", "merge", "rollback",
}

# Function / method names that are blocking wherever they appear.
_BLOCKING_CALLS = {
    "analyse_text",
    "process_webhook_event",
    "parse_cv",
    "image_to_string",       # pytesseract
    "extract_text",
    "extract_text_from_pdf",
    "extract_text_from_docx",
    "construct_event",       # stripe.Webhook.construct_event
}

# Names / module prefixes whose any call blocks.
_BLOCKING_MODULES = {"pytesseract", "stripe", "requests", "time"}

# Calls whose arguments are run off the loop: anything inside them is fine.
_OFFLOAD_CALLS = {"run_in_threadpool", "to_thread", "run_in_executor", "iterate_in_threadpool"}

# Async endpoints that are allowed to stay as they are. Every entry must say why.
_ALLOW: dict[str, str] = {
}


def _call_name(func: ast.AST) -> tuple[str | None, str | None]:
    """Return (base_name, attr_name) for a call target."""
    if isinstance(func, ast.Name):
        return None, func.id
    if isinstance(func, ast.Attribute):
        base = func.value
        while isinstance(base, ast.Attribute):
            base = base.value
        base_name = base.id if isinstance(base, ast.Name) else None
        return base_name, func.attr
    return None, None


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.hits: list[str] = []
        self._depth = 0  # nesting depth of function defs below the endpoint

    # Nested helpers are expected to be run via run_in_threadpool; skip them.
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if self._depth == 0:
            self._depth += 1
            for stmt in node.body:
                self.visit(stmt)
            self._depth -= 1
        # nested sync helper: not executed on the loop directly

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        if self._depth == 0:
            self._depth += 1
            for stmt in node.body:
                self.visit(stmt)
            self._depth -= 1
        else:
            # nested async generator / function still runs on the loop
            for stmt in node.body:
                self.visit(stmt)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return  # lambdas are typically passed to run_in_threadpool

    def visit_Call(self, node: ast.Call) -> None:
        base, name = _call_name(node.func)
        if name in _OFFLOAD_CALLS:
            # The callable and its args are executed in a thread; don't descend.
            return
        hit = None
        if base in _DB_NAMES and name in _DB_METHODS and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name):
            hit = f"{base}.{name}()"
        elif name in _BLOCKING_CALLS:
            hit = f"{name}()"
        elif base in _BLOCKING_MODULES and isinstance(node.func, ast.Attribute):
            hit = f"{base}...{name}()"
        elif any(isinstance(a, ast.Name) and a.id in _DB_NAMES for a in node.args) or any(
            isinstance(k.value, ast.Name) and k.value.id in _DB_NAMES for k in node.keywords
        ):
            # A sync service function handed the DB session does sync queries.
            hit = f"{name}(db, ...)"
        if hit:
            self.hits.append(f"line {node.lineno}: {hit}")
        self.generic_visit(node)


def _walk_routes(routes, _depth=0):
    """Yield every APIRoute, descending into included routers.

    Newer FastAPI keeps included routers as nested route objects
    (``_IncludedRouter.original_router``) instead of flattening them.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        inner = getattr(route, "original_router", None) or getattr(route, "router", None)
        if inner is not None and hasattr(inner, "routes") and _depth < 20:
            yield from _walk_routes(inner.routes, _depth + 1)


def _async_endpoints():
    import app.main  # noqa: WPS433

    seen = set()
    for route in _walk_routes(app.main.app.routes):
        fn = inspect.unwrap(route.endpoint)
        if not inspect.iscoroutinefunction(fn):
            continue
        key = f"{fn.__module__}.{fn.__qualname__}"
        if key in seen:
            continue
        seen.add(key)
        yield key, fn


def find_blocking_async_routes() -> dict[str, list[str]]:
    problems: dict[str, list[str]] = {}
    for key, fn in _async_endpoints():
        if key in _ALLOW:
            continue
        try:
            src = textwrap.dedent(inspect.getsource(fn))
        except (OSError, TypeError):
            continue
        tree = ast.parse(src)
        finder = _Finder()
        finder.visit(tree.body[0])
        if finder.hits:
            problems[key] = finder.hits
    return problems


def test_async_routes_do_not_block_the_event_loop():
    problems = find_blocking_async_routes()
    assert not problems, (
        "async def endpoints doing blocking work on the event loop "
        "(make them plain `def`, or wrap the work in run_in_threadpool):\n"
        + "\n".join(f"  {k}: {', '.join(v)}" for k, v in sorted(problems.items()))
    )


def test_allow_list_entries_still_exist():
    keys = {k for k, _ in _async_endpoints()}
    stale = [k for k in _ALLOW if k not in keys]
    assert not stale, f"stale allow-list entries: {stale}"


def test_finder_flags_direct_db_use_and_ignores_offloaded_work():
    flagged = textwrap.dedent('''
        async def bad(db):
            await something()
            db.query(X).all()
    ''')
    ok = textwrap.dedent('''
        async def good(db, file):
            raw = await file.read()
            def _work():
                db.query(X).all()
                db.commit()
            return await run_in_threadpool(_work)
    ''')
    ok2 = textwrap.dedent('''
        async def good2(db):
            return await run_in_threadpool(process_webhook_event, db, {})
    ''')
    for src, expected in ((flagged, True), (ok, False), (ok2, False)):
        f = _Finder()
        f.visit(ast.parse(src).body[0])
        assert bool(f.hits) is expected, (src, f.hits)
