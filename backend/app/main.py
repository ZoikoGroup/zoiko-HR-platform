"""
main.py
-------
Entry point of the standalone Zoiko HR Platform backend.

Only HR modules are registered:
  - auth + employee management  (app.modules.employee)
  - HR module + sub-modules      (app.modules.hr)
  - Super Admin                  (app.modules.super_admin)
  - Billing & Subscription       (app.modules.billing)

The schema is created on boot via Base.metadata.create_all (create_all is
additive-only and safe for the platform's own dedicated database).
"""

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.config import settings
from app.database import engine, Base, initialize_database
from app.core.exceptions import (
    ZoikoException,
    zoiko_exception_handler,
    generic_exception_handler,
)
from app.core.rate_limiter import limiter
from app.core import query_stats as _query_stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
from app.core.privacy import redact as _privacy_redact  # noqa: E402
_privacy_redact.install()      # ZHR-PRIV-001 C10: a slip that logs an e-mail, token or national id logs a placeholder instead
from app.core import observability as _observability  # noqa: E402
_observability.install_logging()   # every log line names its request ("[rid=...]"), matching the X-Request-ID header
_observability.init_error_tracking(  # opt-in: only with HR_SENTRY_DSN set; events pass the privacy scrubber
    environment=(os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower())
logger = logging.getLogger("zoiko.hr")


def _start_leader_work() -> None:
    """Everything only the background-job leader does: at startup in the elected process, or later in a process that
    takes over from a leader that went away. Each step is idempotent and isolated, so one failing never stops the rest."""
    # Document templates: keep the 566-item catalogue (gate R0) and the suspended research packs in step with the code, so the
    # implemented flags added by later releases reach the database without a data migration.
    try:
        from app.modules.doc_templates.bootstrap import ensure_catalogue

        ensure_catalogue()
    except Exception as e:
        logger.warning("[startup] Template catalogue sync could not run: %s", e)

    # Company Profile: every organisation has its row in Settings (empty until HR fills it).
    try:
        from app.database import SessionLocal as _ProfileSession
        from app.modules.hr import company_profile as _company_profile

        _profile_db = _ProfileSession()
        try:
            _created = _company_profile.backfill_all(_profile_db)
            if _created:
                logger.info("[startup] Company Profile: created %d missing row(s).", _created)
        finally:
            _profile_db.close()
    except Exception as e:
        logger.warning("[startup] Company Profile backfill could not run: %s", e)

    # Background scheduler: plan-change execution (every minute) + daily billing walks.
    try:
        from app.modules.billing.scheduler import start_scheduler

        start_scheduler()
    except Exception as e:
        logger.warning("[startup] Scheduler could not be started: %s", e)

    # Webhook delivery + workflow execution worker (ZHR-24/25).
    try:
        from app.modules.integrations.worker import start_worker

        start_worker()
    except Exception as e:
        logger.warning("[startup] Integrations worker could not be started: %s", e)

    try:
        from app.modules.support_access.scheduler import start_support_scheduler

        start_support_scheduler()
    except Exception as e:
        logger.warning("[startup] Support-access maintenance could not start: %s", e)


@asynccontextmanager
async def lifespan(application: FastAPI):
    # create_all is additive-only and never alters existing tables/columns.
    initialize_database()
    logger.info("[startup] Tables ready: %s", sorted(Base.metadata.tables.keys()))
    # The AI provider's SDK import and client setup take seconds on a cold start; do it now, off the request path, so
    # the first Copilot answer or dictation does not pay for it. No network call and no effect if no key is set.
    def _warm_ai_client():
        try:
            from app.modules.assistant import llm_providers
            if getattr(settings, "GROQ_API_KEY", ""):
                llm_providers.get_provider().client()
        except Exception:
            logger.debug("AI client warm-up skipped", exc_info=True)
    import threading as _threading
    _threading.Thread(target=_warm_ai_client, name="ai-client-warmup", daemon=True).start()
    # Everything below only reports, seeds idempotent rows or starts background jobs, and on the production VM it costs a
    # minute or more of database round trips. Run it in a thread so the worker answers requests (and the deploy's health
    # check) within seconds instead of after it (Dec 2026: startup reached ~2 min and every deploy rolled back). Tests run
    # it inline so their behaviour is unchanged.
    def _after_start() -> None:
        try:  # uploaded files on a disk that is wiped on redeploy is the usual cause of "file not available on the server"
            from app.modules.hr.documents.storage_service import storage_config_problems
            for problem in storage_config_problems():
                logger.warning("[startup] Document storage: %s", problem)
        except Exception:  # a settings check must never stop the app from starting
            logger.debug("document storage check failed", exc_info=True)

        # Entitlement matrix visibility: report count so an empty table is never silent.
        try:
            from sqlalchemy import text as _sql_text, inspect as _inspect
            with engine.connect() as _conn:
                _count = _conn.execute(
                    _sql_text("SELECT COUNT(*) FROM plan_entitlement_mappings")
                ).scalar()
            if _count == 0:
                logger.warning(
                    "[startup] plan_entitlement_mappings: 0 rows — "
                    "entitlement matrix not yet approved."
                )
            else:
                logger.info("[startup] plan_entitlement_mappings: %d rows.", _count)
        except Exception:
            # Table may not exist yet on a fresh DB before migration runs.
            logger.info("[startup] plan_entitlement_mappings: table not yet created.")

        # Platform settings: seed any default keys missing from the table. Runs on
        # every boot (not just first bootstrap) so a setting added after a
        # platform was already bootstrapped — and bootstrap subsequently disabled,
        # per the README's recommendation — still gets its default row.
        try:
            from app.modules.super_admin.router import _seed_platform_settings
            from app.database import SessionLocal as _SessionLocal

            _settings_db = _SessionLocal()
            try:
                created = _seed_platform_settings(_settings_db)
                if created:
                    logger.info("[startup] Platform settings: seeded %d missing key(s).", created)
            finally:
                _settings_db.close()
        except Exception as e:
            logger.warning("[startup] Platform settings seed could not run: %s", e)

        # Background jobs run in exactly one process, however many workers/containers are serving requests. A process that
        # loses the startup election keeps watching and takes the jobs over if the leader goes away (app/core/leader.py).
        from app.core.leader import acquire_background_leadership, watch_for_leadership
        from app.database import engine as _engine

        if acquire_background_leadership(_engine):
            _start_leader_work()
        else:
            logger.info("[startup] Another process runs the background jobs; this one only serves requests.")
            watch_for_leadership(_engine, _start_leader_work)

        # Support-access revocation fan-out (ZHR-PRIV-001 Phase 7): a revocation on one node must be known to the others
        # within the cache TTL. Best effort - without Redis each node still bounds staleness by its own TTL.
        try:
            from app.modules.support_access import cache as _support_cache

            _support_cache.start_subscriber()
        except Exception as e:
            logger.warning("[startup] Support-access revocation subscriber could not start: %s", e)

        # Route→feature sweep (Prompt 6): report FEATURE_KEYS with zero mapped
        # routes and flag any mapped route that no longer exists (drift). Report-only
        # by design; enable hard enforcement via HR_ENFORCE_ENTITLEMENTS.
        try:
            from app.modules.billing.route_entitlement_map import sweep_route_entitlement_map

            sweep_route_entitlement_map(application)
            logger.info(
                "[startup] Route entitlement map: %d routes mapped.",
                len(__import__("app.modules.billing.route_entitlement_map", fromlist=["ROUTE_ENTITLEMENT_MAP"]).ROUTE_ENTITLEMENT_MAP),
            )
        except Exception as e:
            logger.warning("[startup] Entitlement map sweep could not run: %s", e)

    from app.config import _running_tests
    if _running_tests():
        _after_start()
    else:
        def _after_start_safely() -> None:
            try:
                _after_start()
            except Exception:
                logger.exception("[startup] Background startup tasks failed")
        _threading.Thread(target=_after_start_safely, name="startup-tasks", daemon=True).start()

    yield
    try:
        from app.core.leader import stop_leadership_watch

        stop_leadership_watch()
    except Exception:
        pass
    # let emails that are still queued go out before the process exits
    try:
        from app.services.email_service import flush_email_queue

        flush_email_queue(timeout=25)
    except Exception:
        pass
    try:
        from app.modules.integrations.worker import stop_worker

        stop_worker()
    except Exception:
        pass
    try:
        from app.modules.support_access import cache as _support_cache

        _support_cache.stop_subscriber()
    except Exception:
        pass
    try:
        from app.modules.support_access.scheduler import stop_support_scheduler

        stop_support_scheduler()
    except Exception:
        pass
    # Dispose all pooled connections before shutdown so Neon's SSL teardown
    # doesn't race with SQLAlchemy's pool-reset rollback.
    try:
        from app.modules.billing.scheduler import stop_scheduler

        stop_scheduler()
    except Exception:
        pass
    engine.dispose()
    logger.info("[shutdown] Database connection pool disposed.")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    # API docs/schema expose all ~482 routes; keep them out of production.
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    lifespan=lifespan,
)


_QUERY_STATS = _query_stats.install()     # HR_LOG_QUERY_STATS=true only (dev); off in production by default


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)
    start = datetime.utcnow()
    # Started by the outermost QueryStatsMiddleware (so entitlement-middleware queries count too); fallback for safety.
    stats = (_query_stats.current() or _query_stats.start()) if _QUERY_STATS else None
    response = await call_next(request)
    elapsed = (datetime.utcnow() - start).total_seconds()
    if stats is not None:
        try:
            response.headers["X-Query-Count"] = str(stats.count)
            response.headers["X-DB-Time"] = f"{stats.db_seconds * 1000:.1f}"
            response.headers["X-Pool-Checkouts"] = str(stats.checkouts)
        except Exception:
            pass  # headers may be read-only for a streamed response; the log line still carries the numbers
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} "
            f"queries={stats.count} db_ms={stats.db_seconds * 1000:.1f} "
            f"checkouts={stats.checkouts} total_ms={elapsed * 1000:.1f}"
        )
        if stats.slowest_sql is not None:
            logger.info(f"    slowest {stats.slowest_ms * 1000:.1f} ms  {stats.slowest_sql}")
        for ms, sql in stats.statements:
            logger.info(f"    {ms:>7.1f} ms  {sql}")
    else:
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} ({elapsed:.3f}s) "
            f"from {request.client.host if request.client else 'unknown'}"
        )
    return response


_cors_origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
# CORSMiddleware is added last (outermost) — see below the other middleware.

app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

# Real client IP for audit rows (trusted-proxy aware) — see core/client_ip.py.
from app.core.client_ip import ClientIPMiddleware, register_ip_stamping  # noqa: E402
from app.modules.billing.models import BillingAuditLog as _BillingAuditLog  # noqa: E402
from app.modules.super_admin.models import AuditLog as _AuditLog, LoginActivity as _LoginActivity  # noqa: E402

register_ip_stamping(_AuditLog, _LoginActivity, _BillingAuditLog)
app.add_middleware(ClientIPMiddleware)
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Redis response cache ─────────────────────────────────────────────────────
# Transparently caches GET responses and invalidates on writes. Only active
# when HR_REDIS_URL is set; zero overhead when Redis is unavailable.
try:
    from app.core.cache_middleware import CacheMiddleware
    app.add_middleware(CacheMiddleware)
    logger.info("[startup] Response cache middleware loaded.")
except Exception as e:
    logger.warning("[startup] Cache middleware could not be loaded: %s", e)
app.add_exception_handler(ZoikoException, zoiko_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Refresh token in an HttpOnly cookie instead of the response body when HR_REFRESH_COOKIE is on (app/core/refresh_cookie.py).
from app.core.refresh_cookie import RefreshCookieMiddleware  # noqa: E402
app.add_middleware(RefreshCookieMiddleware)


# ── Platform-wide UTC timestamp normalization ──────────────────────────────
# Every module stores timestamps as naive UTC; FastAPI serializes them without
# a timezone designator, which browsers then parse as local time (wrong).
# This outermost middleware appends "Z" to any timezone-less ISO timestamp in
# JSON responses so the frontend renders the correct instant everywhere.
@app.middleware("http")
async def normalize_utc_datetimes_middleware(request: Request, call_next):
    from starlette.responses import Response

    from app.core.utc_datetimes import append_utc_suffix

    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        return response
    content_encoding = response.headers.get("content-encoding", "")
    if content_encoding and "gzip" in content_encoding.lower():
        return response

    # Inside a BaseHTTPMiddleware Starlette hands us a _StreamingResponse, so
    # the body must be drained from `body_iterator` (there is no `.body()`).
    body_parts = []
    if hasattr(response, "body"):
        body_parts.append(response.body())
    elif hasattr(response, "body_iterator"):
        async for chunk in response.body_iterator:
            body_parts.append(chunk)
    if not body_parts:
        return response

    original_body = b"".join(body_parts)
    normalized = append_utc_suffix(original_body)
    if normalized is None:
        normalized = original_body

    headers = dict(response.headers)
    headers.pop("content-length", None)
    return Response(
        status_code=response.status_code,
        headers=headers,
        media_type=response.media_type,
        content=normalized,
    )


# Compress larger responses (lists, dashboards, exports). Added after the UTC normalizer above so the
# normalizer still sees plain JSON; small bodies are left alone, and already-encoded ones are skipped.
from app.core.compression import SelectiveGZipMiddleware

app.add_middleware(SelectiveGZipMiddleware, minimum_size=1000)


# ── Route-level entitlement enforcement (Prompt 6) ─────────────────────────
# Opt-in via HR_ENFORCE_ENTITLEMENTS (default OFF). When enabled, requests to
# routes listed in route_entitlement_map.py are blocked (403) unless the caller's
# organization is ENTITLED_AVAILABLE for the mapped feature key (or READ_ONLY
# for reads, Section 14.1). HR_ENTITLEMENTS_ENFORCE_KEYS (comma list) restricts
# hard enforcement to a subset of keys for a staged rollout — every other guarded
# route stays pass-through. The startup sweep in the lifespan stays report-only
# regardless, so dev/test can run without an approved entitlement matrix.
if settings.ENFORCE_ENTITLEMENTS:
    from app.modules.billing.entitlement_middleware import EntitlementMiddleware
    from app.database import SessionLocal

    _enforce_keys = frozenset(
        k.strip() for k in settings.ENFORCE_ENTITLEMENTS_KEYS.split(",") if k.strip()
    )
    app.add_middleware(
        EntitlementMiddleware,
        db_session_factory=SessionLocal,
        enforce_keys=_enforce_keys,
        allow_read_in_read_only=settings.ENTITLEMENTS_ALLOW_READ_IN_READ_ONLY,
        routes_provider=lambda: app.routes,
    )
# Trust boundary (ZHR-PRIV-001): added after every other middleware so it runs first, before the response cache can answer.
from app.core.privacy.middleware import PrivacyContextMiddleware  # noqa: E402
app.add_middleware(PrivacyContextMiddleware)
from app.core.privacy import tenant_scope as _tenant_scope  # noqa: E402
_tenant_scope.install()          # every tenant-plane query is limited to the caller's organization by the session itself
from app.core.privacy import db_tenant as _db_tenant  # noqa: E402
_db_tenant.install()             # M5: every PostgreSQL transaction says which organization it acts for (row-level security)
# Repeated reads of settings/templates/plan rows inside one GET request hit the database once (app/core/request_read_cache.py).
# Installed after the tenant scope so the cached statement is the final, tenant-limited one.
from app.core import request_read_cache as _read_cache  # noqa: E402
_read_cache.install()
app.add_middleware(_read_cache.RequestReadCacheMiddleware)
if _QUERY_STATS:
    # Outermost layer, so every query of the request (entitlement checks included) is counted. Dev only.
    app.add_middleware(_query_stats.QueryStatsMiddleware)

# Just inside CORS (which must stay outermost, Employee BUG-7 below): every reply that passes the app's layers, refusals
# included, carries X-Request-ID, and every log line of the request names it, so a reported failure can be traced to its
# log lines and error event. The 500 handler reads the id from the request scope (ServerErrorMiddleware is outside both).
app.add_middleware(_observability.RequestIdMiddleware)

# Browser protections on every API reply: no content sniffing, no framing, no address leaked to other sites, HTTPS only
# (browsers ignore the last one over plain http, so local development is unaffected). A route's own header wins.
from app.core.security_headers import SecurityHeadersMiddleware  # noqa: E402
app.add_middleware(SecurityHeadersMiddleware)

# Employee BUG-7: CORS must be the OUTERMOST layer. Starlette runs the middleware added last first, so when CORS was added
# early, a reply produced by an outer layer (a plan refusal from EntitlementMiddleware, the privacy boundary, a 429 from
# the rate limiter) carried no Access-Control-Allow-Origin header: the browser hid it and the page showed "Failed to
# fetch" instead of the real reason. Added here, every reply — refusals included — reaches the page readably.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    # Idempotency-Key: sent by billingService/checkoutService/assistantService
    # on mutating requests (Stripe checkout, plan changes, workflow execution).
    # Missing it here made the CORS preflight for those calls fail with a
    # literal 400 ("Disallowed CORS headers") — the browser then blocks the
    # real request before it's ever sent, which is what made the "Pay &
    # Upgrade via Stripe" button silently do nothing.
    # X-Confirmation-Id / X-Confirmation-Token: sent by superAdminService.deleteOrganization
    # on the hard-delete DELETE call (two-step confirmation, Prompt 5). Missing them here
    # made the CORS preflight fail, so the browser blocked the real DELETE before it was
    # ever sent — the super-admin "delete organization" button silently did nothing.
    # If-Match: sent by copilotDraftsService on every AI-draft change (submit, edit, approve, cancel, hand off). Missing it
    # here made the preflight fail and the browser reported "Failed to fetch".
    allow_headers=["Authorization", "Content-Type", "Accept", "Idempotency-Key", "If-Match", "X-Confirmation-Id", "X-Confirmation-Token"],
    # Content-Disposition isn't on the CORS response-header safelist, so
    # without this, frontend `fetch()` calls against /hr/documents/{id}/file
    # (frontend and backend run on different origins/ports) can never read
    # the real filename off the response — every document view/download
    # silently falls back to a generic "document-{id}" name.
    expose_headers=["Content-Disposition", "ETag", "X-Query-Count", "X-DB-Time", "X-Pool-Checkouts", "X-Request-ID", "X-Preview-Page"],
)

if settings.ENFORCE_ENTITLEMENTS:
    try:
        from app.services.email_service import link_config_problems
        for problem in link_config_problems():
            logger.warning("[startup] Email links: %s", problem)
    except Exception:  # a settings check must never stop the app from starting
        logger.debug("email link settings check failed", exc_info=True)
    logger.info(
        "[startup] Entitlement enforcement ENABLED (HR_ENFORCE_ENTITLEMENTS=true)."
        "%s",
        f" Keys restricted to: {sorted(_enforce_keys)}" if _enforce_keys else "",
    )
else:
    logger.info("[startup] Entitlement enforcement disabled (report-only sweep).")


# ── Router imports (each imported independently so one failure never
#    silences the rest) ───────────────────────────────────────────────────────
def _safe_import(import_fn, name):
    try:
        return import_fn()
    except Exception as e:
        msg = f"Failed to import {name}: {e}"
        logger.error(msg, exc_info=True)
        raise RuntimeError(f"CRITICAL startup failure: {msg}") from e


auth_router        = _safe_import(lambda: __import__("app.modules.employee.router", fromlist=["auth_router"]).auth_router, "employee.auth_router")
employee_router    = _safe_import(lambda: __import__("app.modules.employee.router", fromlist=["employee_router"]).employee_router, "employee.employee_router")
hr_router          = _safe_import(lambda: __import__("app.modules.hr.router", fromlist=["hr_router"]).hr_router, "hr.hr_router")
attendance_router  = _safe_import(lambda: __import__("app.modules.hr.attendance_router", fromlist=["attendance_router"]).attendance_router, "hr.attendance_router")
asset_router       = _safe_import(lambda: __import__("app.modules.hr.asset_router", fromlist=["asset_router"]).asset_router, "hr.asset_router")
learning_router    = _safe_import(lambda: __import__("app.modules.hr.learning_router", fromlist=["learning_router"]).learning_router, "hr.learning_router")
onboarding_portal_router = _safe_import(lambda: __import__("app.modules.hr.onboarding_portal_router", fromlist=["portal_router"]).portal_router, "hr.onboarding_portal_router")
org_structure_router = _safe_import(lambda: __import__("app.modules.hr.org_structure_router", fromlist=["structure_router"]).structure_router, "hr.org_structure_router")
hr_reference_router = _safe_import(lambda: __import__("app.modules.hr.reference_router", fromlist=["reference_router"]).reference_router, "hr.reference_router")
recruitment_router = _safe_import(lambda: __import__("app.modules.hr.recruitment_router", fromlist=["recruitment_router"]).recruitment_router, "hr.recruitment_router")
workforce_router   = _safe_import(lambda: __import__("app.modules.hr.workforce_router", fromlist=["workforce_router"]).workforce_router, "hr.workforce_router")
org_config_router  = _safe_import(lambda: __import__("app.modules.hr.org_config_router", fromlist=["org_config_router"]).org_config_router, "hr.org_config_router")
super_admin_router = _safe_import(lambda: __import__("app.modules.super_admin.router", fromlist=["router"]).router, "super_admin.router")
command_center_router = _safe_import(lambda: __import__("app.modules.super_admin.command_center_router", fromlist=["router"]).router, "super_admin.command_center_router")
notification_recipient_router = _safe_import(lambda: __import__("app.modules.super_admin.notification_router", fromlist=["recipient_router"]).recipient_router, "super_admin.notification_router")
integrations_connect_router = _safe_import(lambda: __import__("app.modules.integrations.router", fromlist=["connect_router"]).connect_router, "integrations.connect_router")
integrations_hub_router = _safe_import(lambda: __import__("app.modules.integrations.router", fromlist=["hub_router"]).hub_router, "integrations.hub_router")
integrations_workflow_router = _safe_import(lambda: __import__("app.modules.integrations.router", fromlist=["workflow_router"]).workflow_router, "integrations.workflow_router")
tenant_approval_router = _safe_import(lambda: __import__("app.modules.employee.approval_router", fromlist=["router"]).router, "employee.approval_router")
sa_tenant_admin_router = _safe_import(lambda: __import__("app.modules.super_admin.tenant_admin_router", fromlist=["router"]).router, "super_admin.tenant_admin_router")
sa_platform_accounts_router = _safe_import(lambda: __import__("app.modules.super_admin.platform_accounts_router", fromlist=["router"]).router, "super_admin.platform_accounts_router")
sa_activity_router = _safe_import(lambda: __import__("app.modules.super_admin.activity_router", fromlist=["router"]).router, "super_admin.activity_router")
assistant_router   = _safe_import(lambda: __import__("app.modules.assistant.router", fromlist=["assistant_router"]).assistant_router, "assistant.assistant_router")
billing_router     = _safe_import(lambda: __import__("app.modules.billing.router", fromlist=["billing_router"]).billing_router, "billing.billing_router")
sales_public_router = _safe_import(lambda: __import__("app.modules.sales_leads.router", fromlist=["public_router"]).public_router, "sales_leads.public_router")
sales_admin_router = _safe_import(lambda: __import__("app.modules.sales_leads.router", fromlist=["admin_router"]).admin_router, "sales_leads.admin_router")
demo_public_router = _safe_import(lambda: __import__("app.modules.sales_leads.demo", fromlist=["public_router"]).public_router, "sales_leads.demo.public_router")
demo_admin_router = _safe_import(lambda: __import__("app.modules.sales_leads.demo", fromlist=["admin_router"]).admin_router, "sales_leads.demo.admin_router")
billing_public_router = _safe_import(lambda: __import__("app.modules.billing.router", fromlist=["public_billing_router"]).public_billing_router, "billing.public_billing_router")
billing_webhook_router = _safe_import(lambda: __import__("app.modules.billing.router", fromlist=["webhook_router"]).webhook_router, "billing.webhook_router")
billing_quotation_router = _safe_import(lambda: __import__("app.modules.billing.router", fromlist=["quotation_router"]).quotation_router, "billing.quotation_router")
support_platform_router = _safe_import(lambda: __import__("app.modules.support_access.router", fromlist=["platform_router"]).platform_router, "support_access.platform_router")
support_tenant_router = _safe_import(lambda: __import__("app.modules.support_access.router", fromlist=["tenant_router"]).tenant_router, "support_access.tenant_router")
support_data_router = _safe_import(lambda: __import__("app.modules.support_access.router", fromlist=["support_data_router"]).support_data_router, "support_access.support_data_router")

support_login_operator_router = _safe_import(lambda: __import__("app.modules.support_login.router", fromlist=["operator_router"]).operator_router, "support_login.operator_router")
support_login_tenant_router = _safe_import(lambda: __import__("app.modules.support_login.router", fromlist=["tenant_router"]).tenant_router, "support_login.tenant_router")
support_login_session_router = _safe_import(lambda: __import__("app.modules.support_login.router", fromlist=["session_router"]).session_router, "support_login.session_router")
doc_templates_routers = _safe_import(lambda: [getattr(__import__("app.modules.doc_templates.router", fromlist=["x"]), n) for n in (
    "templates_router", "documents_router", "ess_router", "entities_router", "distributions_router", "public_router")],
    "doc_templates.router")
# Mounted before hr_router: hr_router owns /hr/documents/{document_id}, and these must never be shadowed by a sibling path.
for _r in doc_templates_routers:
    app.include_router(_r)
# Recruitment, workforce planning and onboarding documents (Prompt 2): offer letters, records, forms and checklists.
document_flow_routers = _safe_import(lambda: [
    __import__("app.modules.hr.recruitment_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.recruitment_insights", fromlist=["x"]).router,     # KPIs and panels of the Recruitment screens
    __import__("app.modules.hr.offer_letter_setup", fromlist=["x"]).router,      # one-step offer letter setup per work country
    __import__("app.modules.hr.onboarding_letter_setup", fromlist=["x"]).router, # one-step onboarding document setup (HR-ONB-007/-004)
    __import__("app.modules.hr.offer_letter_template", fromlist=["x"]).router,   # the organisation's own offer letter (Settings)
    __import__("app.modules.hr.offer_letter_edit", fromlist=["x"]).router,       # one offer's letter: edited on the page, signed (Offers)
    __import__("app.modules.hr.workforce_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.onboarding_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.onboarding_documents", fromlist=["x"]).portal_router,
    # Prompt 3: policies (library, hub, Mira sync), leave, working time and compensation documents
    __import__("app.modules.hr.policy_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.policy_documents", fromlist=["x"]).me_router,
    __import__("app.modules.hr.leave_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.time_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.compensation_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.compensation_documents", fromlist=["x"]).me_router,
    # Prompt 4: probation, appraisals, PIPs, training records, employment changes; go-live tooling and platform controls
    __import__("app.modules.hr.performance_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.performance_documents", fromlist=["x"]).me_router,
    # Performance → Reviews & Appraisals (review cycles) and the employee's My Performance overview
    __import__("app.modules.hr.performance_cycles", fromlist=["x"]).router,
    __import__("app.modules.hr.performance_cycles", fromlist=["x"]).me_router,
    __import__("app.modules.hr.learning_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.change_documents", fromlist=["x"]).router,
    __import__("app.modules.hr.change_documents", fromlist=["x"]).me_router,
    __import__("app.modules.doc_templates.golive", fromlist=["x"]).router,
    __import__("app.modules.doc_templates.golive", fromlist=["x"]).me_router,
    __import__("app.modules.doc_templates.golive", fromlist=["x"]).platform_router,
], "hr.document_flows")
for _r in document_flow_routers:
    app.include_router(_r)
# Offer package (10 onboarding documents): settings, clause library, readiness, previews, portal acknowledgements
offer_package_routers = _safe_import(lambda: [
    __import__("app.modules.hr.onboarding_package_router", fromlist=["x"]).router,
    __import__("app.modules.hr.onboarding_package_router", fromlist=["x"]).portal_router,
    # Organization › View audit log: the organisation's own activity (organisation admins)
    __import__("app.modules.hr.org_audit_router", fromlist=["x"]).router,
    # every organisation's own fields, rules, automation, countersigners, test package and setup score
    __import__("app.modules.hr.onboarding_setup_router", fromlist=["x"]).router,
    # "Set up docs for your organisation" and the Word template import (behind HR_ONBOARDING_DOCS_SETUP)
    __import__("app.modules.hr.docs_setup_router", fromlist=["x"]).router,
], "hr.onboarding_package")
for _r in offer_package_routers or []:
    app.include_router(_r)
# Documents module (ZHR-DOCS-ARCH-001): mounted before hr_router so literal paths under /hr/documents/... are not captured
# by hr_router's /hr/documents/{document_id}.
documents_routers = _safe_import(lambda: [
    __import__("app.modules.hr.documents.me_router", fromlist=["x"]).router,
    __import__("app.modules.hr.documents.approval_router", fromlist=["x"]).router,
    __import__("app.modules.hr.documents.admin_router", fromlist=["x"]).router,
    __import__("app.modules.hr.documents.company_router", fromlist=["x"]).router,
    __import__("app.modules.hr.documents.company_router", fromlist=["x"]).me_router,
    __import__("app.modules.hr.documents.automation.router", fromlist=["x"]).router,
], "hr.documents")
for _r in documents_routers or []:
    app.include_router(_r)
# Attendance engine (attendance plan): self-service punching under /hr/me/attendance, mounted before hr_router.
attendance_routers = _safe_import(lambda: [
    __import__("app.modules.hr.attendance.me_router", fromlist=["x"]).router,
], "hr.attendance")
for _r in attendance_routers or []:
    app.include_router(_r)
# Offboarding: exit cases (/hr/offboarding), My Exit and Offboarding Tasks (/hr/me/offboarding), exit documents link.
offboarding_routers = _safe_import(lambda: [
    __import__("app.modules.hr.offboarding.router", fromlist=["x"]).router,
    __import__("app.modules.hr.offboarding.router", fromlist=["x"]).me_router,
    __import__("app.modules.hr.offboarding.router", fromlist=["x"]).public_router,
], "hr.offboarding")
for _r in offboarding_routers or []:
    app.include_router(_r)
# Careers page: HR settings and postings (/hr/recruitment/careers, /hr/recruitment/requisitions/{id}/careers-posting) and the
# public page with its apply form (/public/careers/...). Mounted before recruitment_router.
careers_routers = _safe_import(lambda: [
    __import__("app.modules.hr.careers", fromlist=["x"]).router,
    __import__("app.modules.hr.careers", fromlist=["x"]).posting_router,
    __import__("app.modules.hr.careers", fromlist=["x"]).public_router,
], "hr.careers")
for _r in careers_routers or []:
    app.include_router(_r)
# The candidate's answer to an interview invitation (/public/interview-response/{token}, no sign-in)
interview_rsvp_router = _safe_import(lambda: __import__("app.modules.hr.interview_rsvp", fromlist=["x"]).public_router, "hr.interview_rsvp")
if interview_rsvp_router:
    app.include_router(interview_rsvp_router)
# Leave → Leave Policy: upload the leave policy / handbook, AI drafts the set-up, HR reviews and applies (/hr/leaves/policy)
leave_policy_router = _safe_import(lambda: __import__("app.modules.hr.leave_policy", fromlist=["x"]).router, "hr.leave_policy")
if leave_policy_router is not None:
    app.include_router(leave_policy_router)
app.include_router(support_data_router)
app.include_router(support_login_operator_router)
app.include_router(support_login_tenant_router)
app.include_router(support_login_session_router)
app.include_router(support_tenant_router)
app.include_router(auth_router)
app.include_router(employee_router)
app.include_router(hr_router)
app.include_router(attendance_router)
app.include_router(asset_router)
app.include_router(learning_router)
app.include_router(recruitment_router)
app.include_router(hr_reference_router)
app.include_router(org_structure_router)
app.include_router(onboarding_portal_router)
app.include_router(workforce_router)
app.include_router(org_config_router)
app.include_router(super_admin_router)
app.include_router(support_platform_router)
app.include_router(notification_recipient_router)
app.include_router(command_center_router)
app.include_router(integrations_connect_router)
app.include_router(integrations_hub_router)
app.include_router(integrations_workflow_router)
app.include_router(sa_activity_router)
app.include_router(sa_tenant_admin_router)
app.include_router(tenant_approval_router)
app.include_router(sa_platform_accounts_router)
app.include_router(assistant_router)
app.include_router(billing_router)
app.include_router(billing_public_router)
app.include_router(sales_public_router)
app.include_router(sales_admin_router)
app.include_router(demo_public_router)
app.include_router(demo_admin_router)
app.include_router(billing_webhook_router)
app.include_router(billing_quotation_router)


@app.get("/", include_in_schema=False, tags=["Meta"])
def root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs" if settings.DEBUG else None,
        "health": "/super-admin/health",
    }
