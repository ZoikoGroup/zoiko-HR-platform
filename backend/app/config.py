"""
config.py
---------
Configuration for the standalone Zoiko HR Platform backend.

Every variable is read from the environment (or a local .env file). HR-specific
variables are prefixed with HR_ so this platform never reads the monolith's
DATABASE_URL / SECRET_KEY even when both live on the same machine. A missing
required variable refuses startup on purpose.
"""

from pydantic import Field, field_validator, AliasChoices
from pydantic_settings import BaseSettings, SettingsConfigDict

# pydantic only fills the Settings fields below from .env. A few modules read os.environ directly
# (ENVIRONMENT, UPLOAD_BASE_DIR, HR_DB_POOL_SIZE, HR_BACKGROUND_JOBS, ...), which silently ignored those
# lines when they were set in .env. Publishing .env into the process environment makes one file work for both;
# real environment variables (systemd, Docker, Cloud Run) still take precedence.
try:
    from dotenv import load_dotenv

    load_dotenv(".env", override=False)
except ImportError:  # python-dotenv ships with pydantic-settings; never block startup over it
    pass


# The key signs every login token, signed file link and support grant, and the stored-file encryption key is derived
# from it. These values are public (this repository's history, examples and CI), so a server using one would let anyone
# sign a Super Admin login.
KNOWN_PUBLIC_SECRET_KEYS = frozenset({
    "test-secret", "secret", "secret-key", "secretkey", "changeme", "change-me", "change_me", "your-secret-key",
    "your_secret_key", "replace-me", "replace_me", "ci-test-secret-key-not-for-production",
    "zhr-test-only-secret-key-never-use-in-production",
})
TEST_SECRET_KEY = "zhr-test-only-secret-key-never-use-in-production"
RECOMMENDED_SECRET_KEY_LENGTH = 32
MAX_ACCESS_TOKEN_MINUTES = 60


def _running_tests() -> bool:
    import os
    import sys
    env = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    return env in {"test", "testing"} or "pytest" in sys.modules or bool(os.getenv("PYTEST_CURRENT_TEST"))


def checked_secret_key(value: str) -> str:
    """The signing key to use, or a refusal to start. Tests get a fixed built-in key when none is set; everywhere else an
    empty or publicly known key stops startup, and a short one is logged loudly (it can be guessed offline from any one
    token, so rotate it)."""
    key = (value or "").strip()
    if _running_tests():
        return key or TEST_SECRET_KEY
    if not key:
        raise ValueError(
            "HR_SECRET_KEY is not set. Generate one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    if key.lower() in KNOWN_PUBLIC_SECRET_KEYS:
        raise ValueError(
            "HR_SECRET_KEY is a publicly known value; anyone could sign logins with it. Generate a new one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    if len(key) < RECOMMENDED_SECRET_KEY_LENGTH:
        import logging
        logging.getLogger("zoiko").error(
            "[startup] HR_SECRET_KEY is only %d characters; a short key can be guessed from any one login token. "
            "Replace it with at least %d random characters (secrets.token_urlsafe(48)). Every user will need to sign "
            "in again, and support grants and signed links issued with the old key stop working.",
            len(key), RECOMMENDED_SECRET_KEY_LENGTH)
    return key


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Database ──────────────────────────────────────────────────────────
    # HR_ prefixed so it can never collide with the monolith's DATABASE_URL.
    # PostgreSQL (Neon) only — required (see app/database.py).
    DATABASE_URL: str = Field(default="sqlite:///:memory:", validation_alias="HR_DATABASE_URL")
    # M5 (docs/privacy/rls_switch_runbook.md): the tables' owner (zhr_migrator), for migrations, row-level-security grants
    # and the pre-deploy backup, once the app itself connects as the row-level-security-bound zhr_app_tenant role.
    # Unset: those use HR_DATABASE_URL, as before.
    MIGRATION_DATABASE_URL: str | None = Field(default=None, validation_alias="HR_MIGRATION_DATABASE_URL")

    # ── JWT / Auth ────────────────────────────────────────────────────────
    # HR_ prefixed namespace — tokens issued here are unreadable by the
    # monolith and vice-versa, even with an identical SECRET_KEY.
    # No usable default: an unset HR_SECRET_KEY, or one anyone can read (this file, the examples, CI), refuses startup
    # instead of silently signing logins, file links and support grants with a public value (_check_secret_key below).
    # Only a test run gets a built-in value.
    SECRET_KEY: str = Field(default="", validation_alias="HR_SECRET_KEY")
    ALGORITHM: str = Field(default="HS256", validation_alias="HR_ALGORITHM")
    # Access tokens are short-lived; the client refreshes them silently (app/core/privacy/sessions.py). Capped at
    # MAX_ACCESS_TOKEN_MINUTES whatever the environment says: a day-long token outlived a logout or a stolen laptop.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=30, validation_alias="HR_ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    # A session ends after this many days without a refresh, and after SESSION_MAX_DAYS in all.
    REFRESH_IDLE_DAYS: int = Field(default=7, validation_alias="HR_REFRESH_IDLE_DAYS")
    SESSION_MAX_DAYS: int = Field(default=30, validation_alias="HR_SESSION_MAX_DAYS")
    # Refresh token in an HttpOnly cookie instead of the response body (then page scripts can never read it). Turn on
    # only when the app and the API share a site (e.g. app.example.com + api.example.com), or browsers that block
    # third-party cookies will drop it. SameSite "lax" for a shared site; "none" needs HTTPS (Secure).
    REFRESH_COOKIE: bool = Field(default=False, validation_alias="HR_REFRESH_COOKIE")
    REFRESH_COOKIE_SAMESITE: str = Field(default="lax", validation_alias="HR_REFRESH_COOKIE_SAMESITE")
    REFRESH_COOKIE_DOMAIN: str = Field(default="", validation_alias="HR_REFRESH_COOKIE_DOMAIN")
    REFRESH_COOKIE_SECURE: bool = Field(default=True, validation_alias="HR_REFRESH_COOKIE_SECURE")

    # ── Support-grant capability signing (ZHR-PRIV-001 B06) ────────────────
    # The signing key for signed support capabilities. Empty -> a key derived from SECRET_KEY (fine for dev/test).
    # In production set a dedicated, rotated key (an asymmetric PEM here would let verify happen without the private key).
    SUPPORT_GRANT_SIGNING_KEY: str = Field(default="", validation_alias="HR_SUPPORT_GRANT_SIGNING_KEY")

    # How long an MFA check stays "fresh enough" to keep using a support capability (ZHR-PRIV-001 B06, Phase 6).
    SUPPORT_GRANT_MFA_MAX_AGE_SECONDS: int = Field(
        default=3600, validation_alias="HR_SUPPORT_GRANT_MFA_MAX_AGE_SECONDS"
    )
    # DEV/TEST ESCAPE HATCH. When false, the JIT support-access surface stops demanding a fresh second factor:
    # `require_fresh_mfa` becomes a no-op and `grant_context` skips the `mfa_at` freshness check. The page also
    # stops opening the step-up dialog because /catalog publishes this flag. KEEP TRUE IN PRODUCTION - it is the
    # ZHR-PRIV-001 B06/B07 control on break-glass, the kill switch, and reads of customer tenant data.
    SUPPORT_ACCESS_MFA_REQUIRED: bool = Field(default=True, validation_alias="HR_SUPPORT_ACCESS_MFA_REQUIRED")
    # A capability can never be issued longer than this, whatever the request asked for.
    SUPPORT_GRANT_MAX_TTL_MINUTES: int = Field(default=120, validation_alias="HR_SUPPORT_GRANT_MAX_TTL_MINUTES")
    # Break-glass is shorter and read-only.
    SUPPORT_BREAKGLASS_MAX_MINUTES: int = Field(default=60, validation_alias="HR_SUPPORT_BREAKGLASS_MAX_MINUTES")

    # ── App Info ──────────────────────────────────────────────────────────
    APP_NAME: str = Field(default="Zoiko HR Platform Backend", validation_alias="HR_APP_NAME")
    APP_VERSION: str = Field(default="1.0.0", validation_alias="HR_APP_VERSION")
    DEBUG: bool = Field(default=False, validation_alias="HR_DEBUG")

    # ── Per-request query instrumentation (app/core/query_stats.py) ────────
    # When True, every SQL statement of a request is counted and timed, the
    # request log line gains "queries= db_ms= checkouts=" plus the slowest
    # statement, and the response gets X-Query-Count / X-DB-Time headers so
    # tooling can benchmark without parsing logs. Off by default: pays only
    # one attribute read per query when disabled.
    LOG_QUERY_STATS: bool = Field(default=False, validation_alias="HR_LOG_QUERY_STATS")
    # Also log every statement (SQL truncated to 200 chars, no bound values)
    # per request — for N+1 hunting. Keep off on noisy services.
    LOG_QUERY_SQL: bool = Field(default=False, validation_alias="HR_LOG_QUERY_SQL")

    @field_validator("SECRET_KEY", mode="after")
    @classmethod
    def _check_secret_key(cls, value: str) -> str:
        return checked_secret_key(value)

    @field_validator("ACCESS_TOKEN_EXPIRE_MINUTES", mode="after")
    @classmethod
    def _cap_access_token_minutes(cls, value: int) -> int:
        if value > MAX_ACCESS_TOKEN_MINUTES or value < 1:
            import logging
            logging.getLogger("zoiko").warning(
                "[startup] HR_ACCESS_TOKEN_EXPIRE_MINUTES=%s is outside 1..%d; using %d. Sessions stay signed in through "
                "silent refresh, so a long access token only widens what a stolen one can do.",
                value, MAX_ACCESS_TOKEN_MINUTES, min(max(value, 1), MAX_ACCESS_TOKEN_MINUTES))
        return min(max(value, 1), MAX_ACCESS_TOKEN_MINUTES)

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "prod", "production"}:
                return False
            if normalized in {"dev", "development"}:
                return True
        return value

    # ── CORS ──────────────────────────────────────────────────────────────
    # This default is a fallback only — the real deployed server's .env sets
    # CORS_ORIGINS explicitly (see backend/.env.example). The production
    # origins are included here too as a safety net in case that env var is
    # ever missing: app.zoikohr.com (authenticated platform) and
    # zoikohr.com/www.zoikohr.com (public marketing site + its chat widget).
    CORS_ORIGINS: str = (
        "https://app.zoikohr.com,https://zoikohr.com,https://www.zoikohr.com,"
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:3001,http://127.0.0.1:3001,"  # Next.js falls back here when 3000 is taken
        "http://localhost:5173,http://localhost:5174,http://localhost:5175,http://localhost:5176,"
        "http://127.0.0.1:5173,http://127.0.0.1:5174,http://127.0.0.1:5175,http://127.0.0.1:5176"
    )

    # ── Reverse proxy ─────────────────────────────────────────────────────
    # Comma-separated IPs/CIDRs of proxies / load balancers allowed to set
    # X-Forwarded-For (e.g. "10.0.0.0/8,35.191.0.0/16"). Empty = trust nobody, so
    # the audit trail records the direct peer. Set this in any proxied deployment
    # or every audit row will show the load balancer's address.
    TRUSTED_PROXIES: str = Field(default="", validation_alias="HR_TRUSTED_PROXIES")

    # ── Frontend base URL (used only to build links embedded in emails) ────
    FRONTEND_URL: str = "http://localhost:5173"
    # Public URL of THIS API. Emailed invite/reset links point at it (/auth/reset-password,
    # /auth/accept-invite), so it must be reachable by users, not just localhost.
    API_BASE_URL: str = "http://localhost:8000"

    # ── Super Admin bootstrap ─────────────────────────────────────────────
    # Secret key that unlocks the POST /super-admin/bootstrap endpoint and the
    # scripts/seed_super_admin.py CLI. Leave empty to DISABLE both.
    SUPER_ADMIN_SETUP_KEY: str = ""

    # ── Email / SMTP (used by app/services/email_service.py) ───────────────
    SMTP_HOST: str = "smtpout.secureserver.net"
    SMTP_PORT: str = "465"
    SMTP_USERNAME: str = "info@zoikohr.com"
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "info@zoikohr.com"
    SMTP_USE_TLS: str = "true"
    # Who is told about a new "Request Pricing" submission (comma separated). Blank = the SMTP_FROM_EMAIL inbox.
    SALES_NOTIFY_EMAIL: str = ""

    # ── Email branding / layout (app/email_templates/_layouts) ─────────────
    # Absolute public HTTPS base the email logo PNGs are served from
    # (frontend/public/email/ is published at {FRONTEND_URL}/email). Blank ->
    # {FRONTEND_URL}/email when FRONTEND_URL is https, else the production app
    # host, so an email never embeds a relative/localhost image URL.
    HR_EMAIL_ASSET_BASE_URL: str = ""
    # Attach the logo as a CID inline part instead of a remote URL (for
    # image-blocking recipient environments). Off by default.
    HR_EMAIL_INLINE_LOGO: bool = False
    # Queue emails and send them from a background thread so a request never waits on SMTP (set false to send inline).
    EMAIL_SEND_ASYNC: bool = Field(default=True, validation_alias="HR_EMAIL_SEND_ASYNC")
    # Monitored support route linked from every email footer.
    HR_EMAIL_SUPPORT_URL: str = "https://app.zoikohr.com/contact"

    # ── Assistant / LLM (app/modules/assistant) ─────────────────────────────
    # Groq is the chat-completion provider (llm_client.py); embeddings are a
    # separate local model (embeddings.py) since Groq has no embeddings API.
    # The provider gateway (llm_providers.py) picks the provider; "groq" is the only one so far.
    LLM_PROVIDER: str = Field(default="groq", validation_alias="HR_LLM_PROVIDER")
    GROQ_API_KEY: str = Field(default="", validation_alias="HR_GROQ_API_KEY")
    # llama-3.3-70b-versatile was retired from Groq's catalog; gpt-oss-120b
    # is the current flagship general-purpose chat model with reliable JSON
    # mode. Re-verify against `client.models.list()` before changing this.
    GROQ_MODEL: str = Field(default="openai/gpt-oss-120b", validation_alias="HR_GROQ_MODEL")
    # Small model for bounded helper calls (follow-up query rewrite) and the
    # fallback when the main model errors before streaming starts.
    GROQ_FAST_MODEL: str = Field(default="openai/gpt-oss-20b", validation_alias="HR_GROQ_FAST_MODEL")
    GROQ_FALLBACK_MODEL: str = Field(default="openai/gpt-oss-20b", validation_alias="HR_GROQ_FALLBACK_MODEL")
    # gpt-oss models think before their first visible token; "low" measured
    # ~0.17s to first token vs ~0.75s at the provider default. Ignored for
    # models without reasoning.
    GROQ_REASONING_EFFORT: str = Field(default="low", validation_alias="HR_GROQ_REASONING_EFFORT")
    # D10 speech input: the person's recording is turned into text by Whisper on the same provider (Groq), in memory
    # only. whisper-large-v3 is the most accurate (accents, names, many languages); whisper-large-v3-turbo is faster.
    STT_MODEL: str = Field(default="whisper-large-v3", validation_alias="HR_STT_MODEL")
    STT_MAX_SECONDS: int = Field(default=120, validation_alias="HR_STT_MAX_SECONDS")
    STT_MAX_BYTES: int = Field(default=10 * 1024 * 1024, validation_alias="HR_STT_MAX_BYTES")
    # Prior turns sent to the model as conversation context (Prompt/Guardrail
    # spec: bounded, delimited as data). 0 disables memory.
    ASSISTANT_CONTEXT_TURNS: int = Field(default=4, validation_alias="HR_ASSISTANT_CONTEXT_TURNS")
    # When the organization has no approved content for an HR question, answer
    # with clearly labelled general HR guidance (never stated as company
    # policy) instead of only "no reliable answer". False restores strict
    # evidence-only answering.
    ASSISTANT_GENERAL_GUIDANCE: bool = Field(default=True, validation_alias="HR_ASSISTANT_GENERAL_GUIDANCE")
    # The docs/new_docs engineering wireframes are design specs, not guides to the live app; answering from them
    # named menus that don't exist. Off: they are never used as evidence (retrieval_service.SPEC_DOC_TITLES).
    ASSISTANT_USE_SPEC_DOCS: bool = Field(default=False, validation_alias="HR_ASSISTANT_USE_SPEC_DOCS")
    EMBEDDING_MODEL: str = Field(default="BAAI/bge-small-en-v1.5", validation_alias="HR_EMBEDDING_MODEL")
    # Where the embedding model files are kept. Blank = fastembed's default (the system temp folder, which Windows and
    # some hosts clean out, leaving a broken model). Set a durable folder to avoid re-downloads and broken caches.
    EMBEDDING_CACHE_DIR: str = Field(default="", validation_alias="HR_EMBEDDING_CACHE_DIR")

    # ── Copilot limits (M1-10) ──────────────────────────────────────────────
    # Questions per signed-in user, and per organization, on the chat endpoint (slowapi syntax, ";" separates limits).
    COPILOT_USER_RATE_LIMIT: str = Field(default="20/minute;300/day", validation_alias="HR_COPILOT_USER_RATE_LIMIT")
    COPILOT_ORG_RATE_LIMIT: str = Field(default="120/minute", validation_alias="HR_COPILOT_ORG_RATE_LIMIT")
    # Model tokens (input + output) one organization may use per UTC day; then the assistant answers "try again
    # tomorrow" until midnight UTC. ~4,000 tokens per answer today, so 2,000,000 is roughly 500 answers. 0 = no cap.
    COPILOT_DAILY_TOKEN_BUDGET_PER_ORG: int = Field(default=2_000_000, validation_alias="HR_COPILOT_DAILY_TOKEN_BUDGET_PER_ORG")

    # ── Copilot monitoring (M1-17, scripts/copilot_monitor.py) ──────────────
    # USD per 1M tokens as [input, output] per model, for the ESTIMATED daily spend. Defaults: Groq list prices as
    # reported by third-party trackers in Nov 2026 — check console.groq.com/pricing and override here when they change.
    COPILOT_PRICES_USD_PER_MTOK: str = Field(
        default='{"openai/gpt-oss-120b": [0.15, 0.60], "openai/gpt-oss-20b": [0.075, 0.30]}',
        validation_alias="HR_COPILOT_PRICES_USD_PER_MTOK")
    # Alert thresholds over the last 24 hours. Rates only alert once there are COPILOT_ALERT_MIN_ANSWERS answers.
    COPILOT_ALERT_MIN_ANSWERS: int = Field(default=20, validation_alias="HR_COPILOT_ALERT_MIN_ANSWERS")
    COPILOT_ALERT_ERROR_RATE_PCT: float = Field(default=5.0, validation_alias="HR_COPILOT_ALERT_ERROR_RATE_PCT")
    COPILOT_ALERT_P95_FIRST_WORD_MS: int = Field(default=2500, validation_alias="HR_COPILOT_ALERT_P95_FIRST_WORD_MS")
    COPILOT_ALERT_FALLBACK_RATE_PCT: float = Field(default=10.0, validation_alias="HR_COPILOT_ALERT_FALLBACK_RATE_PCT")
    COPILOT_ALERT_PROVIDER_ERRORS: int = Field(default=5, validation_alias="HR_COPILOT_ALERT_PROVIDER_ERRORS")
    COPILOT_ALERT_DAILY_SPEND_USD: float = Field(default=5.0, validation_alias="HR_COPILOT_ALERT_DAILY_SPEND_USD")
    # D9 controlled drafting: released in this environment at all (then each organization still turns it on). Default off.
    COPILOT_DRAFTING_RELEASED: bool = Field(default=False, validation_alias="HR_COPILOT_DRAFTING_RELEASED")
    # D9 pilot limits (IMP-12): drafts being generated at once, per person and per organization; days a draft stays open
    COPILOT_DRAFT_CONCURRENT_PER_USER: int = Field(default=1, validation_alias="HR_COPILOT_DRAFT_CONCURRENT_PER_USER")
    COPILOT_DRAFT_CONCURRENT_PER_ORG: int = Field(default=5, validation_alias="HR_COPILOT_DRAFT_CONCURRENT_PER_ORG")
    COPILOT_DRAFT_EXPIRY_DAYS: int = Field(default=30, validation_alias="HR_COPILOT_DRAFT_EXPIRY_DAYS")
    # M6 workflow agent: released in this environment at all (then each organization still turns it on). Default off.
    COPILOT_AGENT_RELEASED: bool = Field(default=False, validation_alias="HR_COPILOT_AGENT_RELEASED")
    # hours an unconfirmed plan stays open before it expires (it is rebuilt from the record when asked again)
    COPILOT_AGENT_PLAN_EXPIRY_HOURS: int = Field(default=24, validation_alias="HR_COPILOT_AGENT_PLAN_EXPIRY_HOURS")

    # ── Real e-mail addresses only (app/core/email_quality.py, employee/service verification) ─────────
    # EMAIL_REAL_ONLY refuses placeholder and disposable addresses wherever an account or contact address is entered.
    # EMAIL_DNS_CHECK also asks DNS whether the domain can receive mail (an inconclusive lookup never blocks anyone).
    # REQUIRE_EMAIL_VERIFICATION requires a self-serve workspace admin to confirm the registered address before signing in.
    EMAIL_REAL_ONLY: bool = True
    EMAIL_DNS_CHECK: bool = True
    REQUIRE_EMAIL_VERIFICATION: bool = True
    EMAIL_VERIFY_TTL_HOURS: int = 48

    # ── Tenant privacy (docs/privacy, ZHR-PRIV-001) ─────────────────────────────────────────────────────
    # A platform (super admin) view never shows a group smaller than this as a number: it shows "<N" instead.
    PRIVACY_MIN_COHORT: int = Field(default=10, validation_alias="HR_PRIVACY_MIN_COHORT")
    # Platform sessions end after this many idle minutes (the access token of a super admin is capped to it).
    PLATFORM_IDLE_TIMEOUT_MINUTES: int = Field(default=15, validation_alias="HR_PLATFORM_IDLE_TIMEOUT_MINUTES")
    # A platform session cannot be refreshed past this many hours; after that the person signs in (and passes MFA) again.
    PLATFORM_SESSION_MAX_HOURS: int = Field(default=8, validation_alias="HR_PLATFORM_SESSION_MAX_HOURS")
    # Every platform sign-in needs a second factor. Turn this on once the platform accounts have enrolled (an account without an
    # enrolled factor is then asked to enrol at its next sign-in). An account that HAS enrolled is always asked, on or off.
    # High-impact bulk actions in a tenant (delete-all, large bulk deletes) need a SECOND organization admin to approve before they run
    # (ZHR-PRIV-001 D09). Off by default so existing single-admin organizations keep working; turn on per deployment.
    DUAL_CONTROL_HIGH_IMPACT: bool = Field(default=False, validation_alias="HR_DUAL_CONTROL_HIGH_IMPACT")
    DUAL_CONTROL_BULK_THRESHOLD: int = Field(default=5, validation_alias="HR_DUAL_CONTROL_BULK_THRESHOLD")
    PLATFORM_MFA_REQUIRED: bool = Field(default=False, validation_alias="HR_PLATFORM_MFA_REQUIRED")

    # ── Document templates (app/modules/doc_templates, ZHR-ELT-TPL-001) ──────────────────────────────────────
    # Where generated PDFs/HTML are written. Like every upload root it MUST be on persistent storage (see README).
    # Blank = $UPLOAD_BASE_DIR/generated_documents.
    GENERATED_DOCS_DIR: str = Field(default="", validation_alias="HR_GENERATED_DOCS_DIR")
    # TENANT_ATTESTED release mode: a tenant releases Zoiko's starter content under its own legal responsibility
    # (docs/templates/release_modes.md). The plan must also include hr.documents.tenant_attestation. L3 templates stay
    # off unless explicitly enabled here, and then still need the tenant's named legal counsel on the release.
    TEMPLATES_ENABLED: bool = Field(default=True, validation_alias="HR_TEMPLATES_ENABLED")   # release gate R6: off = no new documents
    # Onboarding package v2 (Company Profile, one formatting standard with Noto Sans for the rupee sign). Off = v1 rendering.
    ONBOARDING_PACKAGE_V2: bool = Field(default=True, validation_alias="HR_ONBOARDING_PACKAGE_V2")
    # "Set up docs for your organisation" (Onboarding › Settings): the upload wizard and the Word template import. On for
    # every organisation by default; HR_ONBOARDING_DOCS_SETUP=false switches it off, and HR_ONBOARDING_DOCS_SETUP_ORGS
    # (comma-separated organisation ids) limits it to those organisations (blank = every organisation).
    ONBOARDING_DOCS_SETUP: bool = Field(default=True, validation_alias="HR_ONBOARDING_DOCS_SETUP")
    ONBOARDING_DOCS_SETUP_ORGS: str = Field(default="", validation_alias="HR_ONBOARDING_DOCS_SETUP_ORGS")
    # Malware scanning of uploaded company documents (clamd). In production, uploads are refused when no scanner is set.
    CLAMAV_HOST: str = Field(default="", validation_alias="CLAMAV_HOST")
    CLAMAV_PORT: int = Field(default=3310, validation_alias="CLAMAV_PORT")
    # File types the setup wizard accepts: Word and PDF by default; "docx" alone for Word only, or "docx,pdf,txt" to also
    # accept text files. A PDF template becomes plain paragraphs and headings (Word keeps lists, tables and bold text).
    DOCS_SETUP_FILE_TYPES: str = Field(default="docx,pdf", validation_alias="HR_DOCS_SETUP_FILE_TYPES")
    DOCS_SETUP_OCR_LANGUAGES: str = Field(default="eng+hin", validation_alias="HR_DOCS_SETUP_OCR_LANGUAGES")
    # Path to the Tesseract program when it is not on the PATH (blank: the PATH, then its usual install folders)
    TESSERACT_CMD: str = Field(default="", validation_alias="HR_TESSERACT_CMD")
    # Request-scoped read cache for settings/template/plan rows during GET requests (app/core/request_read_cache.py)
    REQUEST_READ_CACHE: bool = Field(default=True, validation_alias="HR_REQUEST_READ_CACHE")
    TEMPLATES_TENANT_ATTESTATION_ENABLED: bool = Field(default=True, validation_alias="HR_TEMPLATES_TENANT_ATTESTATION_ENABLED")
    TEMPLATES_TENANT_ATTESTATION_L3_ENABLED: bool = Field(default=True, validation_alias="HR_TEMPLATES_TENANT_ATTESTATION_L3_ENABLED")
    # Candidate e-signature links and the e-mail one-time codes that guard every signature.
    DOC_SIGN_LINK_TTL_DAYS: int = Field(default=7, validation_alias="HR_DOC_SIGN_LINK_TTL_DAYS")
    DOC_SIGN_OTP_TTL_MINUTES: int = Field(default=10, validation_alias="HR_DOC_SIGN_OTP_TTL_MINUTES")
    DOC_SIGN_OTP_MAX_ATTEMPTS: int = Field(default=5, validation_alias="HR_DOC_SIGN_OTP_MAX_ATTEMPTS")

    # Careers page apply form: Cloudflare Turnstile (a free CAPTCHA). Both blank = no CAPTCHA (rate limiting and a hidden
    # honeypot field still apply). Get the pair at dash.cloudflare.com > Turnstile, for the frontend's domain.
    TURNSTILE_SITE_KEY: str = Field(default="", validation_alias=AliasChoices("HR_TURNSTILE_SITE_KEY", "TURNSTILE_SITE_KEY"))
    TURNSTILE_SECRET_KEY: str = Field(default="", validation_alias=AliasChoices("HR_TURNSTILE_SECRET_KEY", "TURNSTILE_SECRET_KEY"))
    # ── Sign in with Google (app/modules/employee/google_auth.py) ───────────────
    # Blank = the "Continue with Google" button says it is not set up. Register {API_BASE_URL}/auth/google/callback as an
    # authorized redirect URI in the Google Cloud console (or set GOOGLE_REDIRECT_URI to the exact address registered there).
    GOOGLE_CLIENT_ID: str = Field(default="", validation_alias=AliasChoices("HR_GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_ID"))
    GOOGLE_CLIENT_SECRET: str = Field(default="", validation_alias=AliasChoices("HR_GOOGLE_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET"))
    GOOGLE_REDIRECT_URI: str = Field(default="", validation_alias=AliasChoices("HR_GOOGLE_REDIRECT_URI", "GOOGLE_REDIRECT_URI"))

    # ── Stripe (app/modules/billing/stripe_sync_service.py) ───────────────────
    # Optional, blank-default. Section 17/H2 approvals land before live billing;
    # until then these are TEST-MODE-ONLY keys. If HR_STRIPE_SECRET_KEY is empty,
    # sync_plan_to_stripe logs and no-ops (mirrors the _safe_import pattern in
    # main.py — absence degrades gracefully, never crashes).
    STRIPE_SECRET_KEY: str = Field(default="", validation_alias=AliasChoices("HR_STRIPE_SECRET_KEY", "STRIPE_SECRET_KEY"))
    STRIPE_WEBHOOK_SECRET: str = Field(default="", validation_alias=AliasChoices("HR_STRIPE_WEBHOOK_SECRET", "STRIPE_WEBHOOK_SECRET"))
    STRIPE_PUBLISHABLE_KEY: str = Field(default="", validation_alias=AliasChoices("HR_STRIPE_PUBLISHABLE_KEY", "STRIPE_PUBLISHABLE_KEY"))

    # ── Route-level entitlement enforcement (Prompt 6) ─────────────────────
    # When True, the entitlement middleware blocks requests to feature-guarded
    # routes (route_entitlement_map.py) if the caller's org is NOT entitled to
    # the mapped feature key. Default OFF: the startup sweep stays report-only
    # (coverage warnings + drift checks) so the platform runs without mappings
    # in dev/test. Flip on in an environment where the entitlement matrix is
    # approved and seeding guarantees mapping rows exist.
    ENFORCE_ENTITLEMENTS: bool = Field(
        default=True, validation_alias="HR_ENFORCE_ENTITLEMENTS"
    )

    # Staged rollout governor (ZHR-COM-ENT-001 "safe enforcement"): a comma-
    # separated list of feature keys to hard-enforce. When non-empty, ONLY those
    # keys are blocked and every other guarded route stays pass-through
    # (report-only). Empty means enforce the whole route map. This lets ops flip
    # one module at a time after each row of the approved entitlement matrix is
    # seeded, instead of all-or-nothing enforcement.
    ENFORCE_ENTITLEMENTS_KEYS: str = Field(
        default="", validation_alias="HR_ENTITLEMENTS_ENFORCE_KEYS"
    )

    # Org-level staged rollout governor — independent axis from
    # ENFORCE_ENTITLEMENTS_KEYS. A comma-separated list of organization IDs to
    # hard-enforce; empty means enforce for every organization (unchanged
    # behavior). This value only SEEDS the super_admin_platform_settings row
    # "entitlement_staged_org_ids" on first boot — after that, the live value
    # is read from the database (editable via PUT /super-admin/platform-
    # settings/entitlement_staged_org_ids without a redeploy). See the runbook
    # comment at the top of entitlement_middleware.py.
    ENFORCE_ENTITLEMENTS_ORG_IDS: str = Field(
        default="", validation_alias="HR_ENTITLEMENTS_ENFORCE_ORG_IDS"
    )

    # ── Entitlement cache backend (app/core/cache.py) ───────────────────────
    # Empty (default): process-local in-memory cache — fine for a single
    # instance, but invisible across multiple workers/containers. Set to a
    # redis:// URL before running more than one backend process/instance, or
    # a plan change on one instance won't invalidate another's stale cache.
    REDIS_URL: str = Field(default="", validation_alias="HR_REDIS_URL")

    # Number of uvicorn workers the app runs as. Drives the org-access cache TTL
    # (Part B: 30s single worker / 5s multi-worker without Redis) and, in Part D,
    # sizing the connection pool so workers × per-worker pools stay under the
    # Postgres connection limit. Plain WEB_CONCURRENCY is accepted too because
    # .env.production already carries WEB_CONCURRENCY=2 without the HR_ alias.
    WEB_CONCURRENCY: int = Field(
        default=1, validation_alias=AliasChoices("HR_WEB_CONCURRENCY", "WEB_CONCURRENCY")
    )

    # Part D: route DB connections through Neon's PgBouncer-compatible pooled
    # host ("-pooler") once workers × pool exceeds the direct-connection limit
    # (HR_DB_CONNECTION_LIMIT). The pooler host is derived from HR_DATABASE_URL
    # automatically at engine build time.
    USE_NEON_POOLER: bool = Field(default=False, validation_alias="HR_USE_NEON_POOLER")

    # READ_ONLY (Section 14.1) is a read-compatible mode: reads (GET/HEAD) pass
    # and only mutations are blocked. Set False to treat READ_ONLY like a full
    # block (still safe, just less ergonomic during downgrade-pending windows).
    ENTITLEMENTS_ALLOW_READ_IN_READ_ONLY: bool = Field(
        default=True, validation_alias="HR_ENTITLEMENTS_ALLOW_READ_IN_READ_ONLY"
    )

    # ── Public assistant (zoikohr.com) ──────────────────────────────────────
    # Organization that owns the seeded is_public=True knowledge content and
    # that audit/safety log rows for anonymous public queries are attributed
    # to (both organization_id columns are NOT NULL). Set after running
    # scripts/seed_public_assistant.py. 0 disables the public endpoint.
    PUBLIC_ORG_ID: int = Field(default=0, validation_alias="HR_PUBLIC_ORG_ID")
    # Organization whose PUBLISHED knowledge is the platform-wide HR standard
    # every organization's assistant answers from (scripts/seed_real_policy_docs.py
    # loads docs/new_docs there once). Not public: never served to the
    # zoikohr.com visitor assistant. 0 disables platform-wide knowledge.
    PLATFORM_KNOWLEDGE_ORG_ID: int = Field(default=0, validation_alias="HR_PLATFORM_KNOWLEDGE_ORG_ID")


settings = Settings()
