"""
Email service for sending approval workflow notifications and Billing module emails.
Templates are Jinja2 files in app/email_templates/ that all extend
_layouts/base.html (shared Zoiko HR header/logo, mobile-safe layout, footer).
Rendering uses autoescape + StrictUndefined: values are HTML-escaped and a
missing variable fails the send loudly instead of rendering a blank field.
Uses SMTP settings from PlatformSetting table (falls back to app.config.settings).
The SMTP password is read only from app.config.settings (.env), never from the DB.
"""

import os
import re
import html as _html
import ssl
import smtplib
import logging
import queue
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from app.services.link_settings import is_other_product_host, link_config_problems as _link_config_problems

import certifi
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound
from markupsafe import Markup

from app.config import settings as _app_settings

logger = logging.getLogger("zoiko")

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "email_templates")

# Production app host. Used as the logo asset host when FRONTEND_URL is not a
# public https origin (local dev), so emails never embed localhost images.
PRODUCTION_APP_URL = "https://app.zoikohr.com"

# Raster logo assets built by scripts/build_email_assets.py. Aspect ratio of
# the source SVG is 5241.58:895.85 -> 180x31 display size (360px @2x file).
LOGO_FILE = "zoikohr-logo-email@2x.png"
LOGO_DARK_FILE = "zoikohr-logo-email-white@2x.png"
FAVICON_FILE = "zoikohr-favicon@2x.png"  # the Zoiko HR app icon (frontend/public/favicon.svg), 64px for a 32px display
_LOGO_CIDS = {LOGO_FILE: "zoikohr-logo", LOGO_DARK_FILE: "zoikohr-logo-white", FAVICON_FILE: "zoikohr-favicon"}

# Zoiko HR brand palette (from the logo). White text on primary is 8.3:1 and
# primary on white is 8.3:1 — both clear WCAG 2.2 AA for text (4.5:1) and
# non-text/button (3:1). Accents are decorative only (never carry text).
PALETTE = {
    "primary": "#06508d",
    "accent_cyan": "#4bc5d4",
    "accent_gold": "#eec23b",
}

FONT_STACK = Markup("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif")

# Inline styles for body copy in child templates (style="{{ S.p }}"). Kept
# inline because many clients strip or ignore <style>.
EMAIL_STYLES = {
    "h1": Markup(f"margin:0 0 18px 0;font-family:{FONT_STACK};font-size:22px;line-height:30px;font-weight:700;color:#0f172a;"),
    "p": Markup(f"margin:0 0 16px 0;font-family:{FONT_STACK};font-size:15px;line-height:24px;color:#1f2937;"),
    "muted": Markup(f"margin:0 0 16px 0;font-family:{FONT_STACK};font-size:14px;line-height:21px;color:#4b5563;"),
    "strong": Markup("color:#0f172a;font-weight:700;"),
    "link": Markup(f"color:{PALETTE['primary']};text-decoration:underline;"),
    "h2": Markup(f"margin:24px 0 8px 0;font-family:{FONT_STACK};font-size:18px;line-height:26px;font-weight:700;color:#0f172a;"),
}

# Badge / notice tones: fg on bg is >= 4.5:1 in both light and dark schemes.
BADGE_TONES = {
    "success": {"fg": "#065f46", "bg": "#d1fae5", "border": "#6ee7b7", "dark_fg": "#6ee7b7", "dark_bg": "#064e3b"},
    "warning": {"fg": "#92400e", "bg": "#fef3c7", "border": "#fcd34d", "dark_fg": "#fcd34d", "dark_bg": "#78350f"},
    "danger": {"fg": "#991b1b", "bg": "#fee2e2", "border": "#fca5a5", "dark_fg": "#fca5a5", "dark_bg": "#7f1d1d"},
    "info": {"fg": "#06508d", "bg": "#e0f2fe", "border": "#7dd3fc", "dark_fg": "#7dd3fc", "dark_bg": "#0c4a6e"},
    "neutral": {"fg": "#374151", "bg": "#f3f4f6", "border": "#d1d5db", "dark_fg": "#e5e7eb", "dark_bg": "#374151"},
}

_RTL_LANGUAGES = {"ar", "he", "fa", "ur", "yi", "ps", "sd", "ug", "dv", "ku"}

_jinja_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
_jinja_env.globals.update(
    S=EMAIL_STYLES,
    PALETTE=PALETTE,
    BADGE_TONES=BADGE_TONES,
    FONT_STACK=FONT_STACK,
)

# Subjects are plain text (a mail header), so no HTML escaping — but still
# strict, so a missing variable can't silently produce a broken subject.
_subject_env = Environment(autoescape=False, undefined=StrictUndefined)

_TAG_RE = re.compile(r"<[^>]+>")


class EmailTemplateMissing(Exception):
    """Raised when a template file does not exist (logged as template_missing)."""


@dataclass
class RenderedEmail:
    subject: str
    html: str
    text: str
    inline_images: tuple = ()  # (cid, filename) pairs when CID logo mode is on
    branding: dict = None
    inline_data: tuple = ()  # (cid, png bytes) pairs, e.g. the organization's own logo


def _frontend_url() -> str:
    return (getattr(_app_settings, "FRONTEND_URL", "") or "").strip().rstrip("/")


def link_config_problems() -> list[str]:
    """Plain-language problems with the settings that decide where links in emails go (empty when fine)."""
    return _link_config_problems(_frontend_url(), PRODUCTION_APP_URL)


def _login_url() -> str:
    """Login link for emails, derived from FRONTEND_URL (never a hardcoded
    third-party host). A FRONTEND_URL that points at the umbrella platform instead of the Zoiko HR app (a mix-up in the
    server settings) is ignored so the button still opens Zoiko HR."""
    base = _frontend_url()
    if not base or is_other_product_host(base):
        return f"{PRODUCTION_APP_URL}/login"
    return f"{base}/login"


# Kept for importers (e.g. employee router); resolved from FRONTEND_URL.
LOGIN_URL = _login_url()


def _safe_https_url(url) -> str:
    """Return `url` only if it is an absolute https URL with a host, else ""."""
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    return url


def _is_public_host(url: str) -> bool:
    """False for localhost, private/loopback IPs and bare intranet names, which a recipient's mail client
    could never load a logo from."""
    import ipaddress

    host = (urlparse(url).hostname or "").lower()
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host  # a normal DNS name
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)


def email_asset_base() -> str:
    """Absolute public HTTPS base URL for email image assets. SVG, data: URIs
    and relative paths are never used (Gmail strips data URIs; clients don't
    render SVG)."""
    configured = (getattr(_app_settings, "HR_EMAIL_ASSET_BASE_URL", "") or "").strip().rstrip("/")
    if configured:
        if not _safe_https_url(configured):
            logger.warning("[email] HR_EMAIL_ASSET_BASE_URL is not an absolute https URL: %s", configured)
        return configured
    frontend = _frontend_url()
    if _safe_https_url(frontend) and _is_public_host(frontend):
        return f"{frontend}/email"
    return f"{PRODUCTION_APP_URL}/email"


ORG_LOGO_CID = "org-logo"
ORG_LOGO_MAX_DISPLAY = (110, 32)  # px, kept smaller than the organization name beside it; the inlined file is up to 2x this so it stays sharp on high-DPI screens


def _org_logo_for_email(png: bytes):
    """Scale an organization logo down for email and return (png, display_width, display_height), or None when the
    image cannot be read."""
    try:
        import io as _io
        from PIL import Image

        img = Image.open(_io.BytesIO(png))
        img.load()
        img = img.convert("RGBA")
        max_w, max_h = ORG_LOGO_MAX_DISPLAY
        img.thumbnail((max_w * 2, max_h * 2))
        scale = 0.5  # shown at half its pixel size (2x)
        if img.height * scale < 24:  # a small upload: show it larger rather than unreadably tiny
            scale = min(1.0, max_w / img.width, max_h / img.height)
        width, height = max(1, round(img.width * scale)), max(1, round(img.height * scale))
        out = _io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue(), width, height
    except Exception as e:
        logger.warning(f"[email] Organization logo could not be prepared for email: {e}")
        return None


_ORG_LOGO_CACHE: dict = {}


def _uploaded_org_logo(db, organization_id):
    """The logo the organization uploaded (Onboarding › Settings › Offer package), prepared for email, or None."""
    from app.modules.hr import onboarding_package

    cfg = onboarding_package.get_config(db, organization_id)
    key = cfg.get("logo_key")
    if not key:
        return None
    if key not in _ORG_LOGO_CACHE:  # the storage key changes on every upload, so a cached entry never goes stale
        data = onboarding_package.logo_bytes(db, organization_id, cfg)
        _ORG_LOGO_CACHE[key] = _org_logo_for_email(data) if data else None
    return _ORG_LOGO_CACHE[key]


def org_logo_token(logo_key: str) -> str:
    """The public name of an uploaded logo version: changes with every upload, so mail clients never show an old one."""
    import hashlib
    return hashlib.sha256(str(logo_key).encode("utf-8")).hexdigest()[:20]


def _org_logo_public_url(db, organization_id) -> str:
    """A public https address of the organization's email logo (served by GET /public/onboarding/email-logo/...), or "" when
    this API is not reachable from the internet (local development): the logo is then attached as an inline image."""
    api = (getattr(_app_settings, "API_BASE_URL", "") or "").strip().rstrip("/")
    if not organization_id or not (_safe_https_url(api) and _is_public_host(api)):
        return ""
    try:
        from app.modules.hr import onboarding_package
        key = onboarding_package.get_config(db, organization_id).get("logo_key") if db is not None else None
        if key is None and db is None:
            from app.database import SessionLocal
            own = SessionLocal()
            try:
                key = onboarding_package.get_config(own, organization_id).get("logo_key")
            finally:
                own.close()
    except Exception as e:
        logger.warning(f"[email] Could not read the logo setting of organization_id={organization_id}: {e}")
        return ""
    return f"{api}/public/onboarding/email-logo/{int(organization_id)}/{org_logo_token(key)}.png" if key else ""


def _layout_context(branding: dict, context: dict, org_logo=None, org_logo_url: str = "") -> dict:
    """Variables owned by the base layout. Applied last so a caller's context
    can never replace the Zoiko HR logo (§5.2 immutable identity).

    The organization is the main brand of its own emails: its logo (or its name) heads the email and the Zoiko HR
    logo moves to the footer as "Powered by Zoiko HR". Emails with no organization keep Zoiko HR as the header brand."""
    inline_logo = bool(getattr(_app_settings, "HR_EMAIL_INLINE_LOGO", False))
    base = email_asset_base()

    def _logo(filename):
        return f"cid:{_LOGO_CIDS[filename]}" if inline_logo else f"{base}/{filename}"

    locale = str(context.get("locale") or "en").replace("_", "-")
    primary_lang = locale.split("-")[0].lower()
    return {
        "asset_base": base,
        "logo_src": _logo(LOGO_FILE),
        "logo_dark_src": _logo(LOGO_DARK_FILE),
        "favicon_src": _logo(FAVICON_FILE),
        "org_brand": bool(branding.get("tenant_name")),
        # a hosted logo (public https) shows in the header like an image on a web page; only when there is no public
        # address is it attached inline (cid:), which some clients also list as an attachment
        "org_logo_src": (org_logo_url or f"cid:{ORG_LOGO_CID}") if org_logo else _safe_https_url(branding.get("logo_url")),
        "org_logo_width": org_logo[1] if org_logo else 0,
        "org_logo_height": org_logo[2] if org_logo else 0,
        "tenant_name": branding.get("tenant_name", ""),
        "support_url": _safe_https_url(getattr(_app_settings, "HR_EMAIL_SUPPORT_URL", "")) or "https://app.zoikohr.com/contact",
        # the Zoiko HR band at the foot of an organization's emails
        "zhr_site_url": PRODUCTION_APP_URL,
        "zhr_terms_url": f"{PRODUCTION_APP_URL}/terms",
        "lang": locale,
        "dir": "rtl" if primary_lang in _RTL_LANGUAGES else "ltr",
        "delivery_class": str(context.get("delivery_class") or "A").upper(),
        "unsubscribe_url": _safe_https_url(context.get("unsubscribe_url")),
    }


def _render_subject(subject: str, context: dict) -> str:
    if "{{" in subject or "{%" in subject:
        subject = _subject_env.from_string(subject).render(context)
    # A subject is a single header line: collapse any whitespace/newlines.
    return re.sub(r"\s+", " ", subject).strip()


def _html_to_text(html: str) -> str:
    """HTML -> plain-text for the multipart 'alternative' part. Drops <head>,
    comments (incl. MSO/VML blocks, so buttons aren't duplicated) and hidden
    blocks (preheader, spacer, dark-mode logo); keeps link targets."""
    text = re.sub(r"(?is)<head\b.*?</head>", "", html)
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    text = re.sub(r'(?is)<div\b[^>]*style="display:none[^"]*"[^>]*>.*?</div>', "", text)
    text = re.sub(r"(?is)<img\b[^>]*>", "", text)

    def _link(match):
        href, label = match.group(1), _TAG_RE.sub("", match.group(2)).strip()
        if not label or label == href or href.startswith("mailto:"):
            return label or href
        return f"{label}: {href}"

    text = re.sub(r'(?is)<a\b[^>]*href="([^"]*)"[^>]*>(.*?)</a>', _link, text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>", "\n", text)
    text = _TAG_RE.sub("", text)
    text = _html.unescape(text)
    text = text.replace("‌", "").replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def render_email(
    template_name: str,
    context: dict,
    organization_id=None,
    db=None,
    template_body: str = None,
) -> RenderedEmail:
    """Render subject, HTML and plain-text parts for a template.

    Raises EmailTemplateMissing if the template file doesn't exist, and
    jinja2 UndefinedError if the template references a variable the caller
    didn't supply."""
    branding = dict(_get_org_branding(organization_id, db=db))
    org_logo = branding.pop("org_logo", None)
    letter_name = _letter_company_name(template_name, context)
    if letter_name and branding.get("tenant_name"):
        branding["tenant_name"] = branding["company_name"] = letter_name
    full_context = {**branding, **context}
    org_logo_url = _org_logo_public_url(db, organization_id) if org_logo else ""
    full_context.update(_layout_context(branding, context, org_logo, org_logo_url))
    full_context["footer_contact"] = footer_contact_for(template_name)
    full_context["org_hr_name"] = branding.get("org_hr_name", "")
    full_context["org_hr_email"] = branding.get("org_hr_email", "")

    try:
        if template_body is not None:
            template = _jinja_env.from_string(template_body)
        else:
            template = _jinja_env.get_template(template_name)
    except TemplateNotFound as e:
        raise EmailTemplateMissing(template_name) from e

    subject = _render_subject(context.get("subject", "Zoiko HR notification"), full_context)
    html_body = template.render(**full_context)
    inline = ()
    if full_context["logo_src"].startswith("cid:"):
        inline = tuple((cid, filename) for filename, cid in _LOGO_CIDS.items())
    inline_data = ((ORG_LOGO_CID, org_logo[0]),) if org_logo and full_context["org_brand"] and not org_logo_url else ()
    return RenderedEmail(
        subject=subject, html=html_body, text=_html_to_text(html_body),
        inline_images=inline, branding=branding, inline_data=inline_data,
    )


def _get_smtp_settings(db=None) -> dict:
    """SMTP connection settings: host, port, username, password, from_email, use_tls.

    The environment (.env / deployment config) is authoritative. The password only ever comes from there, and
    a login only works together with its own username and sender address, so letting an older
    `super_admin_platform_settings` row override the others sent mail from a stale address (registration
    emails arrived from another product mailbox that row had been seeded with). A platform setting is used only
    for a value the environment leaves empty.
    """
    from app.config import settings as _settings
    env = {
        "host": _settings.SMTP_HOST,
        "port": _settings.SMTP_PORT,
        "username": _settings.SMTP_USERNAME,
        "password": _settings.SMTP_PASSWORD,
        "from_email": _settings.SMTP_FROM_EMAIL,
        "use_tls": _settings.SMTP_USE_TLS,
    }
    try:
        from app.modules.super_admin.models import PlatformSetting

        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            rows = db.query(PlatformSetting).filter(PlatformSetting.category == "email").all()
            mapping = {r.key: r.value for r in rows if r.value}
            fallback = {
                "host": mapping.get("smtp_host"),
                "port": mapping.get("smtp_port"),
                "username": mapping.get("smtp_username"),
                "from_email": mapping.get("smtp_from_email"),
                "use_tls": mapping.get("smtp_use_tls"),
            }
            merged = dict(env)
            for key, db_value in fallback.items():
                if env[key] in (None, "") and db_value not in (None, ""):
                    merged[key] = db_value
            return merged
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not load SMTP settings from DB, using defaults: {e}")
        return env


_BRANDING_DEFAULTS = {
    "company_name": "Zoiko HR",
    "tenant_name": "",
    "support_email": "",
    "website": "",
    "logo_url": "",
    "invoice_footer": "",
    "legal_entity": "",
    "billing_address": "",
    "billing_phone": "",
}


def _load_org_logo(db, organization_id):
    """The organization's uploaded logo for its emails; a storage problem must never stop the email itself."""
    try:
        return _uploaded_org_logo(db, organization_id)
    except Exception as e:
        logger.warning(f"[email] Could not load the logo of organization_id={organization_id}: {e}")
        return None


def _org_hr_contact(db, organization_id) -> dict:
    """The HR contact people are told to ask (Settings › Company Profile); empty when it is not set or cannot be read."""
    try:
        from app.modules.hr import company_profile as CP
        profile = CP.get_profile(db, organization_id)
        email = str(profile.get("hr_contact_email") or "").strip()
        return {"org_hr_name": str(profile.get("hr_contact_name") or "").strip(),
                "org_hr_email": email if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) else ""}
    except Exception as e:
        logger.warning(f"[email] Could not read the HR contact of organization_id={organization_id}: {e}")
        return {}


# Emails about the organization's Zoiko HR account (billing, access, platform admin): questions go to Zoiko HR Support.
# Every other organization email sends questions to the organization's own HR contact.
_PLATFORM_SUPPORT_TEMPLATES = frozenset({
    "account_status.html", "approved.html", "rejected.html", "suspended.html", "reactivated.html", "invoice_sent.html",
    "past_due_notice.html", "payment_received.html", "refund_processed.html", "plan_upgraded.html",
    "subscription_renewed.html", "new_organization_created.html", "registration_received.html",
    "org_registration_otp.html", "support_access_granted.html", "support_login_requested.html", "hr_ticket_created.html",
})
_PLATFORM_SUPPORT_PREFIXES = ("org_admin_", "delinquency_", "quote_", "demo_", "pricing_", "evaluation_")


def footer_contact_for(template_name: str) -> str:
    name = (template_name or "").rsplit("/", 1)[-1]
    if name in _PLATFORM_SUPPORT_TEMPLATES or name.startswith(_PLATFORM_SUPPORT_PREFIXES):
        return "platform"
    return "hr"


# E-mails that go with a candidate's or new hire's letters: headed by the same company name the letter prints (BUG-10), which
# their senders pass as organization_name (company_profile.registered_name), not by the account's display name.
_COMPANY_NAME_PREFIXES = ("interview_", "offer_", "onboarding_", "candidate_", "orientation_", "careers_application_")


def _letter_company_name(template_name: str, context: dict) -> str:
    name = (template_name or "").rsplit("/", 1)[-1]
    return str(context.get("organization_name") or "").strip() if name.startswith(_COMPANY_NAME_PREFIXES) else ""


def _get_org_branding(organization_id=None, db=None) -> dict:
    """Look up HR Organization branding for organization_id and return the
    template-context branding fields, with safe fallbacks. Returns the
    platform defaults if organization_id is None or the lookup fails.
    `tenant_name` is the organization's own name ("" when there is none);
    `company_name` falls back to "Zoiko HR".
    """
    if not organization_id:
        return dict(_BRANDING_DEFAULTS)
    try:
        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            from app.modules.hr.models import Organization
            row = db.query(Organization).filter(Organization.id == organization_id).first()
            tenant_name = (row.organization_name or row.display_name or "").strip() if row else ""
            company_name = tenant_name or _BRANDING_DEFAULTS["company_name"]

            reg_parts = []
            legal_entity = company_name
            if reg_parts:
                legal_entity = f"{company_name} — {', '.join(reg_parts)}"

            addr_parts = [
                row.address, row.city, row.state, row.country,
            ] if row else []
            billing_address = ", ".join(p for p in addr_parts if p)

            return {
                "company_name": company_name,
                "tenant_name": tenant_name,
                "support_email": "",
                "website": row.website or "" if row else "",
                "logo_url": row.logo_url or "" if row else "",
                "invoice_footer": "",
                "legal_entity": legal_entity,
                "billing_address": billing_address,
                "billing_phone": "",
                "org_logo": _load_org_logo(db, organization_id) if row else None,
                **(_org_hr_contact(db, organization_id) if row else {}),
            }
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not load org branding for organization_id={organization_id}: {e}")
        return dict(_BRANDING_DEFAULTS)


# ═══════════════════════════ SMTP delivery ═══════════════════════════
#
# Outgoing mail is serialized per process and spaced out. Scheduled walks
# (evaluation reminders, expiry, invoice runs) can fire dozens of sends within
# the same second, and shared-host SMTP relays answer that burst by accepting
# the TCP/TLS connection and then dropping it mid-session — which surfaced as a
# bare "Connection unexpectedly closed". One connection at a time plus a short
# gap keeps the relay happy; a dropped connection is also retried with backoff
# instead of being recorded as a failed send.

_SMTP_LOCK = threading.Lock()
_SMTP_MIN_GAP_SECONDS = 0.5
_SMTP_MAX_ATTEMPTS = 3
_SMTP_BACKOFF_SECONDS = (2, 7)
_SMTP_CONNECT_TIMEOUT = 20
_SMTP_COMMAND_TIMEOUT = 30
_last_smtp_connect_at = 0.0


def _smtp_error_text(e: Exception) -> str:
    """Actionable, non-cryptic delivery error for the audit log."""
    code = None
    smtp_code = getattr(e, "smtp_code", None)
    if smtp_code is not None:
        code = smtp_code
    elif getattr(e, "recipients", None):
        first = next(iter(e.recipients.values()), None)
        code = getattr(first, "recip_code", None)
    parts = [type(e).__name__]
    if code:
        parts.append(f"SMTP {code}")
    parts.append(str(e) or "no response from server")
    return " | ".join(parts)[:300]


def _is_permanent_smtp_error(e: Exception) -> bool:
    """Auth failures, refused senders/recipients and TLS trust failures will
    not fix themselves. Retrying them is what gets a mail provider to block the
    sending IP, so they fail immediately with the provider's own wording."""
    if isinstance(e, (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused,
                      smtplib.SMTPSenderRefused, ssl.SSLCertVerificationError)):
        return True
    if isinstance(e, smtplib.SMTPResponseException):
        return 500 <= (e.smtp_code or 0) < 600
    if isinstance(e, smtplib.SMTPDataError):
        code = None
        if getattr(e, "recipients", None):
            first = next(iter(e.recipients.values()), None)
            code = getattr(first, "recip_code", None)
        return code is None or code >= 500
    return False


def _smtp_send_once(smtp: dict, envelope_from: str, to_email: str, message: str) -> None:
    port = int(smtp["port"])
    use_tls = str(smtp.get("use_tls", "true")).strip().lower() in ("1", "true", "yes")
    context_ssl = ssl.create_default_context(cafile=certifi.where())
    implicit_tls = not (use_tls and port != 465)
    server = (
        smtplib.SMTP_SSL(smtp["host"], port, context=context_ssl, timeout=_SMTP_CONNECT_TIMEOUT)
        if implicit_tls
        else smtplib.SMTP(smtp["host"], port, timeout=_SMTP_CONNECT_TIMEOUT)
    )
    try:
        # Connect timeout above covers the TCP/TLS handshake; the command
        # timeout covers the conversation (a stalled DATA read is the other way
        # a relay hangs a send on).
        server.sock.settimeout(_SMTP_COMMAND_TIMEOUT)
        server.ehlo()
        if not implicit_tls:
            server.starttls(context=context_ssl)
            server.ehlo()
        if smtp.get("username") and smtp.get("password"):
            server.login(smtp["username"], smtp["password"])
        server.sendmail(envelope_from, to_email, message)
    finally:
        try:
            server.quit()
        except Exception:
            server.close()


def _deliver_via_smtp(smtp: dict, envelope_from: str, to_email: str, message) -> str:
    """Send one message. Returns "" on success, an error string on failure.

    Serialized process-wide, spaced in time, and retried with backoff when the
    relay drops a connection. Permanent rejections are never retried."""
    global _last_smtp_connect_at

    body = message.as_string() if hasattr(message, "as_string") else message
    last_error = "unknown SMTP failure"
    with _SMTP_LOCK:
        for attempt in range(1, _SMTP_MAX_ATTEMPTS + 1):
            wait = _last_smtp_connect_at + _SMTP_MIN_GAP_SECONDS - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                _smtp_send_once(smtp, envelope_from, to_email, body)
                _last_smtp_connect_at = time.monotonic()
                return ""
            except Exception as e:
                _last_smtp_connect_at = time.monotonic()
                last_error = _smtp_error_text(e)
                permanent = _is_permanent_smtp_error(e)
                logger.warning(
                    "[email] SMTP attempt %s/%s to %s failed: %s",
                    attempt, _SMTP_MAX_ATTEMPTS, to_email, last_error,
                )
                if permanent or attempt == _SMTP_MAX_ATTEMPTS:
                    return last_error
                time.sleep(_SMTP_BACKOFF_SECONDS[min(attempt - 1, len(_SMTP_BACKOFF_SECONDS) - 1)])
    return last_error


def _log_email_delivery(
    email: str,
    template_name: str,
    subject: str,
    status: str,
    error_message: str = None,
    organization_id: int = None,
    context_data: dict = None,
    db=None,
):
    """Write an EmailDeliveryLog row to the database for delivery audit evidence."""
    try:
        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            from app.modules.super_admin.models import EmailDeliveryLog
            log_row = EmailDeliveryLog(
                organization_id=organization_id,
                recipient_email=email,
                template_name=template_name,
                subject=subject[:300] if subject else None,
                status=status,
                error_message=error_message[:1000] if error_message else None,
                context_data={k: str(v) for k, v in (context_data or {}).items() if k not in ("password", "token")},
            )
            db.add(log_row)
            db.commit()
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Failed to write EmailDeliveryLog: {e}")


def _build_message(rendered: RenderedEmail, attachments=None) -> MIMEMultipart:
    """multipart/alternative(text, html) — wrapped in multipart/related when
    a logo (Zoiko HR's in CID mode, or the organization's) is CID-inlined, and in multipart/mixed when there are PDFs."""
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(rendered.text, "plain", "utf-8"))
    html_part = MIMEText(rendered.html, "html", "utf-8")
    if rendered.inline_images or rendered.inline_data:
        related = MIMEMultipart("related")
        related.attach(html_part)
        images = []
        for cid, filename in rendered.inline_images:
            with open(os.path.join(TEMPLATE_DIR, "assets", filename), "rb") as f:
                images.append((cid, filename, f.read()))
        images += [(cid, f"{cid}.png", data) for cid, data in rendered.inline_data]
        for cid, _filename, data in images:
            image = MIMEImage(data, _subtype="png")
            image.add_header("Content-ID", f"<{cid}>")
            # inline, with no file name: a named part is listed by Gmail as an attachment (org-logo.png) under the
            # subject even though it is shown in the email
            image.add_header("Content-Disposition", "inline")
            image.add_header("X-Attachment-Id", cid)
            related.attach(image)
        alternative.attach(related)
    else:
        alternative.attach(html_part)

    if not attachments:
        return alternative
    mixed = MIMEMultipart("mixed")
    mixed.attach(alternative)
    for filename, data in attachments:
        if filename.lower().endswith(".ics"):
            # a calendar invitation: mail clients offer "add to calendar" for text/calendar parts
            text = data.decode("utf-8") if isinstance(data, bytes) else data
            method = next((m for m in ("CANCEL", "PUBLISH") if f"METHOD:{m}" in text), "REQUEST")
            part = MIMEText(text, "calendar", "utf-8")
            part.set_param("method", method)
        else:
            part = MIMEApplication(data, _subtype="pdf")
        part.add_header("Content-Disposition", "attachment", filename=filename)
        mixed.attach(part)
    return mixed


# ═══════════════════════ Background sending ═══════════════════════
#
# One SMTP delivery takes several seconds (connect, TLS, login, send), and a request such as registration sends
# five emails. Sent inside the request that took ~25 s, longer than the browser's 20 s timeout, so people were
# told "the server took too long" for an account that had in fact been created. Request code now renders the
# message and writes it to the durable outbox (app/services/email_outbox.py, table email_outbox) in its own short
# transaction; the email worker thread of the process wakes up and sends it within seconds, and the background-job
# leader sweeps the outbox for retries and for rows a stopped process left behind. A crash, restart or deploy no
# longer loses queued mail. Anything that needs the outcome (a workflow step passes error_out, callers can pass
# wait=True) still sends immediately.
#
# _enqueue_email(job) still runs an arbitrary callable on the worker thread (used by document shares, whose state is
# kept in their own tables); such jobs are in memory only.

_EMAIL_QUEUE: "queue.Queue" = queue.Queue()
_email_worker = None
_email_worker_lock = threading.Lock()
_outbox_kick_pending = threading.Event()


def _async_enabled() -> bool:
    import sys

    if "pytest" in sys.modules:  # tests assert on the send itself
        return False
    return bool(getattr(_app_settings, "EMAIL_SEND_ASYNC", True))


def _email_worker_loop() -> None:
    while True:
        job = _EMAIL_QUEUE.get()
        try:
            job()
        except Exception:  # a bad message must never stop the worker
            logger.exception("[email] background send failed")
        finally:
            _EMAIL_QUEUE.task_done()


def _enqueue_email(job) -> None:
    global _email_worker
    with _email_worker_lock:
        if _email_worker is None or not _email_worker.is_alive():
            _email_worker = threading.Thread(target=_email_worker_loop, name="email-sender", daemon=True)
            _email_worker.start()
    _EMAIL_QUEUE.put(job)


def _drain_outbox_job() -> None:
    _outbox_kick_pending.clear()  # cleared first: a message written while this runs queues another pass
    drain_outbox()


def _kick_outbox() -> None:
    """Wake this process's email worker to send what is due in the outbox (at most one pass waiting at a time)."""
    if not _outbox_kick_pending.is_set():
        _outbox_kick_pending.set()
        _enqueue_email(_drain_outbox_job)


def flush_email_queue(timeout: float = 30.0) -> bool:
    """Wait (up to timeout seconds) for this process's queued work to finish, e.g. at shutdown. True when it drained.
    Messages are durable in the outbox, so whatever is not sent by then is sent later (by the leader's sweep)."""
    deadline = time.monotonic() + timeout
    while _EMAIL_QUEUE.unfinished_tasks and time.monotonic() < deadline:
        time.sleep(0.2)
    return not _EMAIL_QUEUE.unfinished_tasks


_SMTP_5XX = re.compile(r"^\w+ \| SMTP 5\d\d\b")  # as written by _smtp_error_text: "<Error> | SMTP <code> | <text>"


def _is_permanent_outbox_error(error: str) -> bool:
    """A 5xx refusal (recipient, sender or content) that a later retry will not fix. Authentication and TLS-trust failures
    are configuration problems: they are retried (minutes apart), so the mail goes out once the settings are fixed."""
    error = str(error or "")
    if error.startswith(("SMTPAuthenticationError", "SSLCertVerificationError")):
        return False
    return bool(_SMTP_5XX.match(error))


def outbox_send(row: dict) -> tuple:
    """Send one claimed outbox row. Returns (error, permanent); error "" when sent. Records a successful send in the
    delivery log (failures are recorded once, when final: outbox_final_failure)."""
    smtp = _get_smtp_settings()
    if not smtp.get("host"):
        return "SMTP is not configured (no host)", False
    error = _deliver_via_smtp(smtp, row["envelope_from"], row["to_address"], row["message"] or "")
    if error:
        return error, _is_permanent_outbox_error(error)
    logger.info(f"[email] Sent to {row['to_address']} | template={row.get('template_name')}")
    _log_email_delivery(
        email=row["to_address"], template_name=row.get("template_name") or "", subject=row.get("subject"), status="sent",
        organization_id=row.get("org_id"), context_data=row.get("log_context") or {},
    )
    return "", False


def outbox_final_failure(row: dict, error: str) -> None:
    """A message that will not be retried again: delivery log entry, and a bounced address marked on the profile."""
    _log_email_delivery(
        email=row["to_address"], template_name=row.get("template_name") or "", subject=row.get("subject"), status="failed",
        error_message=error, organization_id=row.get("org_id"), context_data=row.get("log_context") or {},
    )
    from app.modules.hr import email_status
    if email_status.is_recipient_bounce(error):
        email_status.mark_bounced(None, row.get("org_id"), row["to_address"])


def drain_outbox(max_rows=None) -> int:
    """Send every due outbox row (any process's), one claimed row at a time. Returns how many were handled."""
    from app.services import email_outbox
    return email_outbox.drain(outbox_send, on_final_failure=outbox_final_failure, max_rows=max_rows)


# every place a template or subject names a person (organization, plan, document and file names are left as they are)
PERSON_NAME_KEYS = ("first_name", "full_name", "recipient_name", "recipient_first_name", "candidate_name", "requester_name",
                    "decider_name", "admin_name", "employee_name", "manager_name", "sender_name", "assignee_name", "author_name",
                    "creator_name", "interviewer_name", "inviter_name", "hr_contact_name", "recorded_by")
_TEXT_WITH_NAMES = ("subject", "heading", "intro", "message")


def with_display_names(context: dict) -> dict:
    """The context with people's names capitalised (HR Admin BUG-4), also where the subject or heading already has them."""
    from app.core.person_names import display_name
    out, changed = dict(context), {}
    for key in PERSON_NAME_KEYS:
        shown = display_name(out.get(key))
        if shown != out.get(key):
            changed[str(out[key]).strip()] = shown
            out[key] = shown
    for raw in sorted(changed, key=len, reverse=True):
        if " " not in raw:
            continue                                   # a single word may be an ordinary word of the sentence
        for key in _TEXT_WITH_NAMES:
            if isinstance(out.get(key), str):
                out[key] = re.sub(rf"(?<!\w){re.escape(raw)}(?!\w)", lambda _m, v=changed[raw]: v, out[key])
    return out


def send_approval_email(
    email: str,
    template_name: str,
    context: dict,
    db=None,
    organization_id=None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
    error_out: list = None,
    wait: bool = False,
) -> bool:
    """Queue (default) or immediately send an email. Returns True when it was queued or sent; the delivery result
    is recorded in the email delivery log either way. wait=True, or passing error_out, sends before returning."""
    context = with_display_names(context)
    if wait or error_out is not None or not _async_enabled():
        return _send_approval_email_now(
            email, template_name, context, db=db, organization_id=organization_id, attachments=attachments,
            from_email_override=from_email_override, from_display_name_override=from_display_name_override,
            template_body=template_body, error_out=error_out,
        )
    return _queue_approval_email(
        email, template_name, dict(context), organization_id=organization_id, attachments=attachments,
        from_email_override=from_email_override, from_display_name_override=from_display_name_override,
        template_body=template_body,
    )


def _queue_approval_email(email, template_name, context, organization_id=None, attachments=None, from_email_override=None,
                          from_display_name_override=None, template_body=None) -> bool:
    """Render now and write the finished message to the durable outbox. Rendering runs outside the request's privacy
    context and with its own sessions, exactly as the old worker thread did (it never saw the caller's session). If the
    outbox cannot be written (database unavailable), the message is sent from memory as before rather than dropped."""
    import contextvars

    def _render():
        return _compose_email(
            email, template_name, context, db=None, organization_id=organization_id, attachments=attachments,
            from_email_override=from_email_override, from_display_name_override=from_display_name_override,
            template_body=template_body,
        )

    composed = contextvars.Context().run(_render)
    if composed is None:
        return False
    msg, envelope_from, subject, _smtp = composed
    try:
        from app.services import email_outbox
        email_outbox.enqueue(
            to_address=email, envelope_from=envelope_from, message=msg.as_string(), subject=subject,
            template_name=template_name, org_id=organization_id, log_context=email_outbox.log_context_of(context),
        )
    except Exception as e:
        logger.warning(f"[email] Could not write to the outbox ({type(e).__name__}); sending from memory instead")
        _enqueue_email(lambda: _send_approval_email_now(
            email, template_name, context, db=None, organization_id=organization_id, attachments=attachments,
            from_email_override=from_email_override, from_display_name_override=from_display_name_override,
            template_body=template_body, error_out=None,
        ))
        return True
    _kick_outbox()
    return True


def _compose_email(
    email: str,
    template_name: str,
    context: dict,
    db=None,
    organization_id=None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
):
    """Render and build the complete message. Returns (message, envelope_from, subject, smtp settings), or None when the template is
    missing or does not render (logged and recorded as `failed`)."""
    try:
        rendered = render_email(template_name, context, organization_id=organization_id, db=db, template_body=template_body)
    except Exception as e:
        reason = "template_missing" if isinstance(e, EmailTemplateMissing) else f"render_error: {e}"
        logger.error(f"[email] Not sent to {email} | template={template_name} | {reason}")
        _log_email_delivery(
            email=email,
            template_name=template_name,
            subject=context.get("subject"),
            status="failed",
            error_message=reason,
            organization_id=organization_id,
            context_data=context,
            db=db,
        )
        return None

    subject = rendered.subject
    branding = rendered.branding or {}
    smtp = _get_smtp_settings(db=db)

    envelope_from = smtp["from_email"]
    header_from = from_email_override or envelope_from
    to_email = email
    # The sender is always Zoiko HR (or the explicit override, e.g. "Zoiko HR Security"). It must not be the
    # organization's own name: tenants choose that text, and a mailbox that shows "<their name>" as the sender of
    # a platform email looks like impersonation.
    sender_name = from_display_name_override or "Zoiko HR"
    # Replies reach a person (BUG-10): the colleague who sent it (sender_email, e.g. the recruiter), else for an
    # organization's people emails its HR contact (Company Profile), else the support address.
    hr_reply = branding.get("org_hr_email") if organization_id and footer_contact_for(template_name) == "hr" else ""
    reply_to = (context.get("sender_email") or context.get("support_email") or hr_reply
                or branding.get("support_email"))

    msg = _build_message(rendered, attachments)
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{header_from}>"
    msg["To"] = to_email
    if reply_to:
        msg["Reply-To"] = reply_to
    return msg, envelope_from, subject, smtp


def _send_approval_email_now(
    email: str,
    template_name: str,
    context: dict,
    db=None,
    organization_id=None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
    error_out: list = None,
) -> bool:
    """Send an email via SMTP with delivery audit logging. On a delivery failure the reason is appended to
    `error_out` when a list is passed.

    A missing template or an unrendered variable fails the send (logged and
    recorded as `failed`) — no fallback HTML is ever sent in its place.
    """
    composed = _compose_email(
        email, template_name, context, db=db, organization_id=organization_id, attachments=attachments,
        from_email_override=from_email_override, from_display_name_override=from_display_name_override,
        template_body=template_body,
    )
    if composed is None:
        return False
    msg, envelope_from, subject, smtp = composed
    to_email = email
    error = _deliver_via_smtp(smtp, envelope_from, to_email, msg)
    if error:
        if error_out is not None:
            error_out.append(error)
        logger.error(f"[email] Failed to send to {to_email} | template={template_name} | error={error}")
        _log_email_delivery(
            email=to_email,
            template_name=template_name,
            subject=subject,
            status="failed",
            error_message=error,
            organization_id=organization_id,
            context_data=context,
            db=db,
        )
        from app.modules.hr import email_status
        if email_status.is_recipient_bounce(error):         # the mailbox does not exist: say so on the person's profile
            email_status.mark_bounced(db, organization_id, to_email)
        return False

    logger.info(f"[email] Sent to {to_email} | template={template_name}")
    _log_email_delivery(
        email=to_email,
        template_name=template_name,
        subject=subject,
        status="sent",
        organization_id=organization_id,
        context_data=context,
        db=db,
    )
    return True



def send_org_registration_otp_email(
    email: str,
    org_name: str,
    otp: str,
    ttl_minutes: int = 10,
    db=None,
) -> bool:
    """Send a 6-digit OTP to the organization's registered email during registration."""
    return send_approval_email(
        email,
        "org_registration_otp.html",
        {
            "subject": f"{otp} is your Zoiko HR verification code",
            "org_name": org_name or "your organization",
            "code": otp,
            "ttl_minutes": ttl_minutes,
        },
        db=db,
    )


def send_registration_received(email: str, org_name: str, login_url: str = None, db=None, organization_id=None):
    return send_approval_email(email, "registration_received.html", {
        "subject": f"Welcome to Zoiko HR — {org_name}",
        "organization_name": org_name,
        "action_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_new_organization_created(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    created_at_local: str,
    timezone: str,
    creator_name: str,
    management_url: str,
    db=None,
):
    """Notify a Super Admin that a new organization was created on the platform."""
    return send_approval_email(email, "new_organization_created.html", {
        "subject": f"New organization on Zoiko HR: {organization_name}",
        "recipient_first_name": recipient_first_name,
        "organization_name": organization_name,
        "created_at_local": created_at_local,
        "timezone": timezone,
        "creator_name": creator_name,
        "authenticated_organization_management_page_url": management_url,
    }, db=db)


def send_hr_ticket_created(
    email: str,
    employee_name: str,
    ticket_reference: str,
    issue_summary: str,
    organization_name: str,
    tickets_url: str,
    db=None,
    organization_id=None,
):
    """Notify one org admin that a new HR Assistant support ticket was
    raised. Called once per admin — send_approval_email doesn't support
    multiple recipients, and a per-admin failure (bad address, etc.)
    shouldn't stop the others from being notified."""
    return send_approval_email(email, "hr_ticket_created.html", {
        "subject": f"{employee_name} has asked to talk to HR ({ticket_reference}) | Zoiko HR".replace("{", "(").replace("}", ")"),
        "employee_name": employee_name,
        "ticket_reference": ticket_reference,
        "issue_summary": issue_summary,
        "organization_name": organization_name,
        "tickets_url": tickets_url,
    }, db=db, organization_id=organization_id)


def send_support_login_requested(
    email: str,
    admin_name: str,
    organization_name: str,
    operator_email: str,
    reference: str,
    duration_minutes: int,
    justification: str,
    ticket_reference: str,
    review_url: str,
    db=None,
    organization_id=None,
):
    """Ask one org admin to approve or reject a temporary read-only support sign-in."""
    return send_approval_email(email, "support_login_requested.html", {
        "subject": f"Zoiko support is asking for access to {organization_name} ({reference})",
        "admin_name": admin_name,
        "organization_name": organization_name,
        "operator_email": operator_email,
        "reference": reference,
        "duration_minutes": duration_minutes,
        "justification": justification,
        "ticket_reference": ticket_reference,
        "review_url": review_url,
    }, db=db, organization_id=organization_id)


def _send_interview_email(template, subject_prefix, email, recipient_name, is_candidate, candidate_name, position,
                          organization_name, date_display, time_display, interview_type_label, location, meeting_link,
                          interviewer_name, previous_display=None, ics=None, db=None, organization_id=None, response_url=None):
    return send_approval_email(email, template, {
        "subject": f"{subject_prefix}: {position} | {organization_name}",
        "recipient_name": recipient_name, "is_candidate": is_candidate, "candidate_name": candidate_name,
        "position": position, "organization_name": organization_name, "date_display": date_display,
        "time_display": time_display, "interview_type_label": interview_type_label, "location": location,
        "meeting_link": _safe_https_url(meeting_link), "interviewer_name": interviewer_name,
        "previous_display": previous_display, "response_url": response_url,
    }, db=db, organization_id=organization_id, attachments=[("interview.ics", ics)] if ics else None)


def send_interview_scheduled(email, recipient_name, is_candidate, candidate_name, position, organization_name, date_display,
                             time_display, interview_type_label, location=None, meeting_link=None, interviewer_name=None,
                             ics=None, db=None, organization_id=None, response_url=None):
    """Tell the candidate or the interviewer that an interview was booked (with a calendar invitation). `response_url`: the
    candidate's page to say whether they can attend."""
    return _send_interview_email("interview_scheduled.html", "Interview scheduled", email, recipient_name, is_candidate,
                                 candidate_name, position, organization_name, date_display, time_display,
                                 interview_type_label, location, meeting_link, interviewer_name, ics=ics, db=db,
                                 organization_id=organization_id, response_url=response_url)


def send_interview_rescheduled(email, recipient_name, is_candidate, candidate_name, position, organization_name, date_display,
                               time_display, interview_type_label, previous_display=None, location=None, meeting_link=None,
                               interviewer_name=None, ics=None, db=None, organization_id=None, response_url=None):
    """Tell the candidate or the interviewer that an interview moved (with the updated calendar invitation)."""
    return _send_interview_email("interview_rescheduled.html", "Interview rescheduled", email, recipient_name, is_candidate,
                                 candidate_name, position, organization_name, date_display, time_display,
                                 interview_type_label, location, meeting_link, interviewer_name,
                                 previous_display=previous_display, ics=ics, db=db, organization_id=organization_id,
                                 response_url=response_url)


def send_interview_cancelled(email, recipient_name, is_candidate, candidate_name, position, organization_name, date_display,
                             time_display=None, ics=None, db=None, organization_id=None):
    """Tell the candidate or the interviewer that an interview was cancelled (the invitation is withdrawn)."""
    return _send_interview_email("interview_cancelled.html", "Interview cancelled", email, recipient_name, is_candidate,
                                 candidate_name, position, organization_name, date_display, time_display, None, None,
                                 None, None, ics=ics, db=db, organization_id=organization_id)


def sender_context(person) -> dict:
    """The colleague an email comes from (BUG-10): signs it ("Best regards, Priya Shah, Talent Acquisition") and receives
    the replies. `person` is an Employee/User-like object or a dict with name/title/email; nothing when unknown."""
    if not person:
        return {}
    get = (lambda k: person.get(k)) if isinstance(person, dict) else (lambda k: getattr(person, k, None))
    name = get("name") or " ".join(p for p in (get("first_name"), get("last_name")) if p).strip()
    email = (get("email") or "").strip()
    if not name:
        return {}
    title = get("title") or get("job_title") or ""
    return {"sender_name": name, "sender_title": str(title).strip(), "sender_email": email if "@" in email else ""}


def send_interview_result(email, candidate_name, position, organization_name, cleared: bool, interview_type_label,
                          date_display, message=None, db=None, organization_id=None, sender=None):
    """Tell the candidate the outcome of their interview: cleared (next steps follow) or not taken forward. `sender` (the
    person who recorded it) signs the email and receives the replies."""
    template = "interview_cleared.html" if cleared else "interview_rejected.html"
    subject = (f"Good news about your interview for {position} | {organization_name}" if cleared
               else f"Your interview for {position} | {organization_name}")
    return send_approval_email(email, template, {
        "subject": subject, "candidate_name": candidate_name, "position": position, "organization_name": organization_name,
        "interview_type_label": interview_type_label or "Interview", "date_display": date_display, "message": message,
        **sender_context(sender),
    }, db=db, organization_id=organization_id)


def send_interview_result_recorded(email, recipient_name, candidate_name, position, organization_name, cleared: bool,
                                   interview_type_label, date_display, rating=None, recorded_by=None, candidate_emailed=False,
                                   review_url=None, db=None, organization_id=None):
    """Tell HR admins and the interviewer that an interview's result was recorded."""
    label = "Cleared" if cleared else "Not selected"
    return send_approval_email(email, "interview_result_recorded.html", {
        "subject": f"Interview result: {candidate_name} – {label} ({position}) | {organization_name}",
        "recipient_name": recipient_name, "candidate_name": candidate_name, "position": position,
        "organization_name": organization_name, "cleared": cleared, "result_label": label,
        "interview_type_label": interview_type_label or "Interview", "date_display": date_display, "rating": rating,
        "recorded_by": recorded_by, "candidate_emailed": candidate_emailed, "review_url": review_url,
    }, db=db, organization_id=organization_id)


def send_candidate_status_update(email, candidate_name, position, organization_name, status_label, is_rejection=False,
                                 db=None, organization_id=None):
    """Tell a candidate their application moved to review, or was not taken forward."""
    return send_approval_email(email, "candidate_status_update.html", {
        "subject": f"Your application for {position} | {organization_name}",
        "candidate_name": candidate_name, "position": position, "organization_name": organization_name,
        "status_label": status_label, "is_rejection": is_rejection,
    }, db=db, organization_id=organization_id)


def send_careers_application_received(email, candidate_name, position, organization_name, db=None, organization_id=None):
    """Tell someone who applied on the careers page that their application arrived."""
    return send_approval_email(email, "careers_application_received.html", {
        "subject": f"We've received your application for {position} | {organization_name}",
        "candidate_name": candidate_name, "position": position, "organization_name": organization_name,
    }, db=db, organization_id=organization_id)


def send_careers_new_application(email, recipient_name, candidate_name, candidate_email, position, organization_name,
                                 candidates_url, repeat=False, db=None, organization_id=None):
    """Tell the job's hiring contact that someone applied (or applied again) on the careers page."""
    return send_approval_email(email, "careers_new_application.html", {
        "subject": f"{'Repeat application' if repeat else 'New application'}: {position}",
        "recipient_name": recipient_name, "candidate_name": candidate_name, "candidate_email": candidate_email,
        "position": position, "organization_name": organization_name, "repeat": repeat, "candidates_url": candidates_url,
    }, db=db, organization_id=organization_id)


def send_offer_letter(email, candidate_name, position, organization_name, employment_type_label, remuneration_label,
                      remuneration_display, start_date_display=None, equity=None, entity_name=None, db=None,
                      organization_id=None, sender=None):
    """Key terms of an offer by e-mail (legacy summary). Offer letters themselves are engine documents with a signing link;
    a browser-made PDF is never attached any more. `sender` (the recruiter) signs it and receives the replies."""
    return send_approval_email(email, "offer_letter.html", {
        "subject": f"Your offer for the {_subject_safe(position)} role | {_subject_safe(organization_name)}",
        "candidate_name": candidate_name, "position": position, "organization_name": organization_name,
        "employment_type_label": employment_type_label, "remuneration_label": remuneration_label,
        "remuneration_display": remuneration_display, "start_date_display": start_date_display, "equity": equity,
        "entity_name": entity_name, **sender_context(sender),
    }, db=db, organization_id=organization_id)


def send_offer_outcome(email, admin_name, candidate_name, position, organization_name, accepted, offers_url,
                       start_date_display=None, db=None, organization_id=None):
    """Tell the organization's admins that a candidate accepted or declined an offer."""
    outcome = "Accepted" if accepted else "Declined"
    return send_approval_email(email, "offer_outcome.html", {
        "subject": f"{_subject_safe(candidate_name)} {outcome.lower()} the offer for {_subject_safe(position)} | "
                   f"{_subject_safe(organization_name) or 'Zoiko HR'}",
        "admin_name": admin_name, "candidate_name": candidate_name, "position": position,
        "organization_name": organization_name, "accepted": accepted, "outcome_label": outcome,
        "offers_url": offers_url, "start_date_display": start_date_display,
    }, db=db, organization_id=organization_id)


def send_requisition_approval_request(email, admin_name, requester_name, title_text, department, openings, priority,
                                      organization_name, requisitions_url, location=None, db=None, organization_id=None,
                                      sender=None):
    """Ask an organization admin to approve a submitted job requisition. `sender` (the requester) signs it and receives
    the replies."""
    return send_approval_email(email, "requisition_approval_request.html", {
        "subject": f"Approval needed: {_subject_safe(requester_name)} wants to hire for {_subject_safe(title_text)} | "
                   f"{_subject_safe(organization_name) or 'Zoiko HR'}",
        "admin_name": admin_name, "requester_name": requester_name, "title_text": title_text, "department": department,
        "openings": openings, "priority": priority, "location": location, "organization_name": organization_name,
        "requisitions_url": requisitions_url, **sender_context(sender),
    }, db=db, organization_id=organization_id)


def send_requisition_decision(email, requester_name, title_text, department, approved, decider_name, requisitions_url,
                              db=None, organization_id=None, organization_name=None, sender=None, reason=None):
    """Tell whoever submitted a job requisition that it was approved or rejected. `sender` (the person who decided) signs
    it and receives the replies."""
    decision = "Approved" if approved else "Rejected"
    outcome = "is approved" if approved else "wasn't approved"
    return send_approval_email(email, "requisition_decision.html", {
        "subject": f"Your requisition for {_subject_safe(title_text)} {outcome} | "
                   f"{_subject_safe(organization_name) or 'Zoiko HR'}",
        "requester_name": requester_name, "title_text": title_text, "department": department, "approved": approved,
        "decision_label": decision, "decider_name": decider_name, "requisitions_url": requisitions_url,
        "reason": (reason or "").strip() or None,
        **sender_context(sender),
    }, db=db, organization_id=organization_id)


def _subject_safe(value) -> str:
    """A person's or organization's name inside a subject line: template braces are removed so it is never evaluated."""
    return re.sub(r"[{}%]", "", str(value or "")).strip()


def _welcome_context(welcome_blocks, welcome_message, welcome_signature, next_steps, hr_contact_name, hr_contact_email,
                     sample_values=None) -> dict:
    """The welcome-message sections shared by the offer-accepted e-mail and the pre-onboarding invite."""
    from app.modules.hr import welcome_message as WM
    if welcome_blocks is None:
        welcome_blocks = WM.blocks(welcome_message, sample_values or {}) if welcome_message else []
    hr_email = str(hr_contact_email or "").strip()
    return {
        "welcome_blocks": welcome_blocks,
        "welcome_signature": (welcome_signature or "").strip() or WM.DEFAULT_WELCOME_SIGNATURE,
        "next_steps": list(next_steps or []),
        "hr_contact_name": (hr_contact_name or "").strip(),
        "hr_contact_email": hr_email,
        "support_email": hr_email,          # replies go to the organization's HR contact
    }


def send_onboarding_invite(email, first_name, organization_name, position, portal_url, expires_display,
                           joining_date_display=None, manager_name=None, documents_requested=0, welcome_message=None,
                           welcome_blocks=None, welcome_signature=None, next_steps=None, hr_contact_name=None,
                           hr_contact_email=None, start_passed=False, db=None, organization_id=None):
    """Welcome a new hire and send their pre-onboarding link (no account needed). Also used when HR resends the link.
    welcome_blocks: the organization's rendered welcome message (welcome_message.blocks); welcome_message, plain text, is
    rendered here when blocks are not given."""
    return send_approval_email(email, "onboarding_invite.html", {
        "subject": f"Welcome to {_subject_safe(organization_name)}: here's your pre-onboarding link",
        "first_name": first_name, "organization_name": organization_name, "position": position,
        "portal_url": portal_url, "expires_display": expires_display, "joining_date_display": joining_date_display,
        "start_passed": bool(start_passed), "manager_name": manager_name, "documents_requested": documents_requested,
        **_welcome_context(welcome_blocks, welcome_message, welcome_signature, next_steps, hr_contact_name, hr_contact_email),
    }, db=db, organization_id=organization_id)


def send_offer_accepted_welcome(email, first_name, organization_name, position, start_date_display=None, manager_name=None,
                                accepted_on_display=None, portal_url=None, expires_display=None, signed_letter_in_portal=False,
                                welcome_blocks=None, welcome_message=None, welcome_signature=None, next_steps=None,
                                hr_contact_name=None, hr_contact_email=None, documents=None, attachments=None,
                                start_passed=False, db=None, organization_id=None, wait=False, error_out=None):
    """The one e-mail a candidate gets when their offer is accepted: confirmation, the organization's welcome message,
    next steps and the pre-onboarding link. portal_url None: invites are not automatic, HR sends the link later.
    documents: [{label, url}] other documents of the acceptance (the acceptance confirmation) to link."""
    first = _subject_safe(first_name) or "there"
    company = _subject_safe(organization_name)
    return send_approval_email(email, "offer_accepted_welcome.html", {
        "subject": f"Offer accepted — welcome to {company}, {first}",
        "first_name": first_name or "there", "organization_name": organization_name, "position": position,
        "start_date_display": start_date_display, "start_passed": bool(start_passed), "manager_name": manager_name, "accepted_on_display": accepted_on_display,
        "portal_url": portal_url, "expires_display": expires_display, "signed_letter_in_portal": bool(signed_letter_in_portal),
        "documents": list(documents or []),
        **_welcome_context(welcome_blocks, welcome_message, welcome_signature, next_steps, hr_contact_name, hr_contact_email),
    }, db=db, organization_id=organization_id, attachments=attachments, wait=wait, error_out=error_out)


def send_onboarding_document_request(email, first_name, organization_name, documents, portal_url, joining_date_display=None,
                                     is_reminder=False, db=None, organization_id=None):
    """Ask a new hire for documents (new requests, rejected uploads to redo, or a reminder). documents: [{title, note}]."""
    return send_approval_email(email, "onboarding_document_request.html", {
        "subject": (f"Reminder: we're still waiting for your onboarding documents | {_subject_safe(organization_name)}"
                    if is_reminder else f"A few documents we need for your onboarding | {_subject_safe(organization_name)}"),
        "first_name": first_name, "organization_name": organization_name, "documents": documents,
        "portal_url": portal_url, "joining_date_display": joining_date_display, "is_reminder": is_reminder,
    }, db=db, organization_id=organization_id)


def send_onboarding_task_assigned(email, assignee_name, candidate_name, position, organization_name, tasks, checklists_url,
                                  joining_date_display=None, db=None, organization_id=None):
    """Tell a colleague which onboarding tasks for a new hire are theirs. tasks: [{title, due}]."""
    return send_approval_email(email, "onboarding_task_assigned.html", {
        "subject": f"Your onboarding tasks for {_subject_safe(candidate_name)} | {_subject_safe(organization_name) or 'Zoiko HR'}",
        "assignee_name": assignee_name, "candidate_name": candidate_name, "position": position,
        "organization_name": organization_name, "tasks": tasks, "checklists_url": checklists_url,
        "joining_date_display": joining_date_display,
    }, db=db, organization_id=organization_id)


def send_orientation_invite(email, first_name, organization_name, session_title, date_display, time_display=None,
                            location=None, meeting_link=None, presenter=None, kind="invite", db=None, organization_id=None):
    """Invite a new hire to an orientation session, or tell them it changed (kind=updated) or was cancelled."""
    labels = {"invite": ("Invitation", "You're invited to orientation"),
              "updated": ("Updated", "Your orientation session has changed"),
              "cancelled": ("Cancelled", "Your orientation session is cancelled")}
    label, heading = labels.get(kind, labels["invite"])
    return send_approval_email(email, "orientation_invite.html", {
        "subject": f"{heading}: {_subject_safe(session_title)} | {_subject_safe(organization_name)}",
        "first_name": first_name, "organization_name": organization_name, "session_title": session_title,
        "date_display": date_display, "time_display": time_display, "location": location,
        "meeting_link": _safe_https_url(meeting_link), "presenter": presenter, "kind_label": label, "heading": heading,
        "cancelled": kind == "cancelled",
    }, db=db, organization_id=organization_id)


def send_offboarding_email(email, recipient_name, heading, intro, rows=None, button_url_path=None, button_label=None,
                           db=None, organization_id=None):
    """Offboarding notices (resignation to decide, exit accepted, clearance tasks, exit documents link). rows: [(label,
    value)]. button_url_path is a path in the Zoiko HR app; the e-mail links to FRONTEND_URL + path. Never carries the
    reason for leaving or HR notes."""
    base = _login_url()[: -len("/login")]
    return send_approval_email(email, "offboarding_notice.html", {
        "subject": f"{heading} | {{{{company_name}}}}",
        "recipient_name": recipient_name, "heading": heading, "intro": intro, "rows": list(rows or []),
        "button_url": f"{base}{button_url_path}" if button_url_path else "", "button_label": button_label,
    }, db=db, organization_id=organization_id)


def send_onboarding_completed(email, recipient_name, candidate_name, employee_code, position, organization_name,
                              employees_url, joining_date_display=None, db=None, organization_id=None):
    """Tell admins and the manager that a new hire finished onboarding and became an employee."""
    return send_approval_email(email, "onboarding_completed.html", {
        "subject": f"{_subject_safe(candidate_name)} has finished onboarding | {_subject_safe(organization_name) or 'Zoiko HR'}",
        "recipient_name": recipient_name, "candidate_name": candidate_name, "employee_code": employee_code,
        "position": position, "organization_name": organization_name, "employees_url": employees_url,
        "joining_date_display": joining_date_display,
    }, db=db, organization_id=organization_id)


def send_onboarding_documents_submitted(email, recipient_name, candidate_name, position, organization_name, documents,
                                        review_url, joining_date_display=None, db=None, organization_id=None):
    """The one email HR gets when a new hire has signed and submitted the whole onboarding package (each document's own
    "completed" email is not sent for onboarding documents). documents: [{"title", "status"}]."""
    return send_approval_email(email, "onboarding_documents_submitted.html", {
        "subject": f"{_subject_safe(candidate_name)} has completed their onboarding documents | "
                   f"{_subject_safe(organization_name) or 'Zoiko HR'}",
        "recipient_name": recipient_name, "candidate_name": candidate_name, "position": position,
        "organization_name": organization_name, "documents": list(documents or []), "review_url": review_url,
        "joining_date_display": joining_date_display,
    }, db=db, organization_id=organization_id)


def send_onboarding_submissions_digest(email, recipient_name, candidate_name, position, organization_name, items, review_url,
                                       db=None, organization_id=None):
    """HR's digest of what one new hire handed back (at most one per hire every 10 minutes). items: [{"title", "status"}]."""
    return send_approval_email(email, "onboarding_submissions_digest.html", {
        "subject": f"{_subject_safe(candidate_name)} sent back onboarding documents to review | "
                   f"{_subject_safe(organization_name) or 'Zoiko HR'}",
        "recipient_name": recipient_name, "candidate_name": candidate_name, "position": position,
        "organization_name": organization_name, "items": list(items or []), "review_url": review_url,
    }, db=db, organization_id=organization_id)


def send_leave_request_submitted(
    email: str,
    first_name: str,
    request_reference: str,
    leave_period_display: str,
    leave_request_url: str,
    db=None,
    organization_id=None,
):
    """Notify the employee that their leave request was submitted."""
    return send_approval_email(email, "leave_request_submitted.html", {
        "subject": f"We've received your leave request for {leave_period_display} | {{{{company_name}}}}",
        "first_name": first_name,
        "request_reference": request_reference,
        "leave_period_display": leave_period_display,
        "leave_request_url": leave_request_url,
    }, db=db, organization_id=organization_id)


def send_leave_approved(
    email: str,
    first_name: str,
    request_reference: str,
    leave_period_display: str,
    leave_request_url: str,
    workspace_name: str,
    db=None,
    organization_id=None,
):
    """Notify the employee that their leave request was approved."""
    return send_approval_email(email, "leave_approved.html", {
        "subject": f"Your leave for {leave_period_display} is approved | {{{{company_name}}}}",
        "first_name": first_name,
        "request_reference": request_reference,
        "leave_period_display": leave_period_display,
        "leave_request_url": leave_request_url,
        "workspace_name": workspace_name,
    }, db=db, organization_id=organization_id)


def send_leave_rejected(
    email: str,
    first_name: str,
    request_reference: str,
    leave_request_url: str,
    db=None,
    organization_id=None,
):
    """Notify the employee that their leave request was declined."""
    return send_approval_email(email, "leave_rejected.html", {
        "subject": f"Your leave request {request_reference} wasn't approved | {{{{company_name}}}}",
        "first_name": first_name,
        "request_reference": request_reference,
        "leave_request_url": leave_request_url,
    }, db=db, organization_id=organization_id)


def send_approved(
    email: str,
    org_name: str,
    recipient_first_name: str = "",
    login_url: str = None,
    db=None,
    organization_id=None,
):
    return send_approval_email(email, "approved.html", {
        "subject": f"{org_name} is approved on Zoiko HR",
        "organization_name": org_name,
        "first_name": recipient_first_name or "there",
        "login_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_rejected(
    email: str,
    org_name: str,
    reason: str = "",
    recipient_first_name: str = "",
    action_url: str = None,
    db=None,
    organization_id=None,
):
    return send_approval_email(email, "rejected.html", {
        "subject": f"An update on your Zoiko HR registration for {org_name}",
        "organization_name": org_name,
        "first_name": recipient_first_name or "there",
        "reason": reason,
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_suspended(
    email: str,
    org_name: str,
    recipient_first_name: str = "",
    action_url: str = None,
    db=None,
    organization_id=None,
):
    return send_approval_email(email, "suspended.html", {
        "subject": f"Zoiko HR access for {org_name} is suspended",
        "organization_name": org_name,
        "first_name": recipient_first_name or "there",
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_reactivated(
    email: str,
    org_name: str,
    recipient_first_name: str = "",
    event_time_local: str = "",
    timezone: str = "UTC",
    login_url: str = None,
    db=None,
    organization_id=None,
):
    return send_approval_email(email, "reactivated.html", {
        "subject": f"Zoiko HR access for {org_name} is restored",
        "organization_name": org_name,
        "first_name": recipient_first_name or "there",
        "event_time_local": event_time_local,
        "timezone": timezone,
        "login_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_password_reset(email: str, temp_password: str, first_name: str, db=None, organization_id=None):
    return send_approval_email(email, "password_reset.html", {
        "subject": "Your temporary password for {{company_name}}",
        "first_name": first_name,
        "temporary_password": temp_password,
        "login_url": _login_url(),
    }, db=db, organization_id=organization_id)


# ── Registration Quotation Workflow ─────────────────────────────────────────
# quote_sent.html / quote_accepted.html use the simple {{action_url}} +
# {{first_name}} + {{organization_name}} style (single info card, single CTA).

def send_quotation_proposal_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    plan_name: str,
    amount_display: str,
    valid_until_display: str,
    decision_url: str,
    db=None,
    organization_id=None,
) -> bool:
    return send_approval_email(email, "quote_sent.html", {
        "subject": f"Your Zoiko HR proposal for {organization_name}",
        "first_name": recipient_first_name,
        "organization_name": organization_name,
        "plan_name": plan_name,
        "amount": amount_display,
        "proposal_expiry_date": valid_until_display,
        "action_url": decision_url,
    }, db=db, organization_id=organization_id)


def send_quotation_accepted_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    quote_number: str,
    amount_display: str,
    audience: str = "registrant",
    db=None,
    organization_id=None,
) -> bool:
    """audience: 'registrant' or 'super_admin' — only changes the message
    wording (branched in the template)."""
    return send_approval_email(email, "quote_accepted.html", {
        "subject": (f"{organization_name} accepted quotation {quote_number}" if audience == "super_admin"
                    else f"Thanks for accepting quotation {quote_number} — {organization_name}"),
        "first_name": recipient_first_name,
        "organization_name": organization_name,
        "quote_number": quote_number,
        "amount": amount_display,
        "audience": "super_admin" if audience == "super_admin" else "registrant",
    }, db=db, organization_id=organization_id)


def send_quotation_invoice_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    invoice_number: str,
    amount_display: str,
    currency: str,
    due_date_display: str,
    pay_url: str = None,
    db=None,
    organization_id=None,
) -> bool:
    return send_approval_email(email, "invoice_sent.html", {
        "subject": f"Invoice {invoice_number} from Zoiko HR",
        "first_name": recipient_first_name,
        "organization_name": organization_name,
        "invoice_number": invoice_number,
        "currency": currency,
        "amount": amount_display.replace(f"{currency} ", ""),
        "payment_due_date": due_date_display,
        "action_url": pay_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_invoice_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    issue_date: str,
    due_date: str,
    total_amount: str,
    currency: str = "USD",
    status: str = "Issued",
    balance_due: str = "",
    notes: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    recipient_first_name: str = "",
    line_items: list = None,
    subtotal: str = "",
    tax_amount: str = "",
    amount_paid: str = "",
    reference: str = "",
    pay_url: str = "",
) -> bool:
    attachments = [(pdf_filename or f"{invoice_number}.pdf", pdf_bytes)] if pdf_bytes else None
    balance_due = balance_due or total_amount
    return send_approval_email(email, "invoice_sent.html", {
        "subject": f"Invoice {invoice_number} from Zoiko HR — {currency} {balance_due} due {due_date}",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "recipient_first_name": recipient_first_name or customer_name,
        "invoice_number": invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "total_amount": total_amount,
        "currency": currency,
        "status": status,
        "balance_due": balance_due,
        "amount_paid": amount_paid,
        "reference": reference,
        "notes": notes,
        # invoice_sent.html variables (shared with send_quotation_invoice_email)
        "first_name": recipient_first_name or customer_name,
        "organization_name": customer_name,
        "amount": balance_due,
        "payment_due_date": due_date,
        # the provider's hosted page pays this invoice directly; signing in is the fallback
        "action_url": pay_url or _login_url(),
    }, db=db, organization_id=organization_id, attachments=attachments)


# ── Billing Module Emails ────────────────────────────────────────────────


def send_subscription_renewed_email(
    email: str,
    customer_name: str,
    subscription_number: str,
    plan_name: str,
    term_start: str,
    term_end: str,
    amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "subscription_renewed.html", {
        "subject": f"Your {plan_name} subscription was renewed",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "subscription_number": subscription_number,
        "plan_name": plan_name,
        "term_start": term_start,
        "term_end": term_end,
        "amount": amount,
        "currency": currency,
        # subscription_renewed.html variables
        "first_name": customer_name,
        "organization_name": customer_name,
        "effective_date_local": term_start,
        "action_url": _login_url(),
    }, db=db, organization_id=organization_id)


def send_past_due_notice_email(
    email: str,
    customer_name: str,
    subscription_number: str,
    plan_name: str,
    days_overdue: str,
    overdue_amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
    pay_url: str = "",
) -> bool:
    return send_approval_email(email, "past_due_notice.html", {
        "subject": f"Invoice {subscription_number} is overdue",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "subscription_number": subscription_number,
        "plan_name": plan_name,
        "days_overdue": days_overdue,
        "overdue_amount": overdue_amount,
        "currency": currency,
        # past_due_notice.html variables
        "first_name": customer_name,
        "organization_name": customer_name,
        "action_url": pay_url or _login_url(),  # the provider page pays the invoice directly
    }, db=db, organization_id=organization_id)


def send_payment_receipt_email(
    email: str,
    customer_name: str,
    payment_number: str,
    payment_date: str,
    amount: str,
    currency: str = "USD",
    payment_method: str = "",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "payment_received.html", {
        "subject": "We received your payment — thank you",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "payment_number": payment_number,
        "payment_date": payment_date,
        "amount": amount,
        "currency": currency,
        "payment_method": payment_method,
        # payment_received.html variables
        "first_name": customer_name,
        "invoice_number": payment_number,
        "payment_date_local": payment_date,
        "action_url": _login_url(),
    }, db=db, organization_id=organization_id)


def send_plan_upgraded_email(
    email: str,
    customer_name: str,
    previous_plan_name: str,
    new_plan_name: str,
    billing_cycle: str = "",
    effective_date: str = "",
    amount: str = "",
    currency: str = "USD",
    organization_id=None,
    db=None,
    is_downgrade: bool = False,
) -> bool:
    """Confirm to billing contacts that a plan change has been applied: an upgrade they paid for, or a
    downgrade they scheduled for the end of their billing period. Sent once per change."""
    amount_display = f"{currency} {amount}" if amount else ""
    return send_approval_email(email, "plan_upgraded.html", {
        "subject": f"Your Zoiko HR plan is now {new_plan_name}",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "previous_plan_name": previous_plan_name or "Your previous plan",
        "new_plan_name": new_plan_name,
        "billing_cycle": billing_cycle,
        "amount": amount,
        "currency": currency,
        "amount_display": amount_display,
        # plan_upgraded.html variables
        "first_name": customer_name,
        "organization_name": customer_name,
        "plan_name": new_plan_name,
        "effective_date_local": effective_date,
        "is_downgrade": is_downgrade,
        "action_url": _login_url(),
    }, db=db, organization_id=organization_id)


def send_subscription_cancellation_email(
    email: str,
    customer_name: str,
    plan_name: str,
    ends_on: str,
    resumed: bool = False,
    reason: str = "",
    organization_id=None,
    db=None,
    ended: bool = False,
) -> bool:
    """Tell billing contacts a cancellation was scheduled for the end of the period, withdrawn, or has ended."""
    if ended:
        subject = "Your Zoiko HR subscription has ended"
    elif resumed:
        subject = f"Your Zoiko HR {plan_name} subscription will keep renewing"
    else:
        subject = f"Your Zoiko HR subscription ends on {ends_on}"
    return send_approval_email(email, "subscription_cancellation.html", {
        "subject": subject,
        "login_url": _login_url(),
        "action_url": _login_url(),
        "customer_name": customer_name,
        "first_name": customer_name,
        "organization_name": customer_name,
        "plan_name": plan_name or "Zoiko HR",
        "ends_on": ends_on,
        "resumed": resumed,
        "ended": ended,
        "reason": reason,
    }, db=db, organization_id=organization_id)


def send_refund_email(
    email: str,
    customer_name: str,
    refund_number: str,
    refund_date: str,
    amount: str,
    currency: str = "USD",
    reason: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
) -> bool:
    attachments = [(pdf_filename or f"{refund_number}.pdf", pdf_bytes)] if pdf_bytes else None
    return send_approval_email(email, "refund_processed.html", {
        "subject": "Your Zoiko HR refund is on its way",
        "login_url": _login_url(),
        "customer_name": customer_name,
        "refund_number": refund_number,
        "refund_date": refund_date,
        "amount": amount,
        "currency": currency,
        "reason": reason,
        # refund_processed.html variables
        "first_name": customer_name,
        "organization_name": customer_name,
        "refund_id": refund_number,
        "action_url": _login_url(),
    }, db=db, organization_id=organization_id, attachments=attachments)


# ── Employee / HR Module Emails ──────────────────────────────────────────────


def send_employee_welcome_email(
    email: str,
    employee_name: str = "",
    temporary_password: str = "",
    first_name: str = None,
    workspace_name: str = None,
    organization_id=None,
    db=None,
    set_password_url: str = None,
    set_password_expires: str = None,
) -> bool:
    if not workspace_name:
        workspace_name = _get_org_branding(organization_id, db=db).get("company_name") or ""
    return send_approval_email(email, "welcome.html", {
        "set_password_url": set_password_url, "set_password_expires": set_password_expires,
        "subject": f"Welcome to {{{{company_name}}}}: your Zoiko HR account is ready",
        "employee_name": employee_name,
        "first_name": first_name or employee_name,
        "workspace_name": workspace_name,
        "temporary_password": temporary_password,
        "login_url": _login_url(),
    }, db=db, organization_id=organization_id)


# ── Org Admin Security Emails (Rule C: dedicated "Zoiko HR Security" sender) ─


SECURITY_SENDER = "Zoiko HR Security"


def send_org_admin_invite_email(
    email: str,
    first_name: str,
    inviter_name: str,
    workspace_name: str,
    expires_at_local: str,
    timezone: str,
    action_url: str,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_invite.html", {
        "subject": "{{inviter_name}} invited you to join {{workspace_name}} on Zoiko HR",
        "first_name": first_name,
        "inviter_name": inviter_name,
        "workspace_name": workspace_name,
        "expires_at_local": expires_at_local,
        "timezone": timezone,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_account_activated_email(
    email: str,
    first_name: str,
    workspace_name: str,
    login_url: str = None,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_account_activated.html", {
        "subject": "Your Zoiko HR account is ready",
        "first_name": first_name,
        "workspace_name": workspace_name,
        "login_url": login_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_email_verification(
    email: str,
    first_name: str,
    expires_at_local: str,
    timezone: str,
    action_url: str,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "email_verification.html", {
        "subject": "Please confirm your email address for Zoiko HR",
        "first_name": first_name,
        "expires_at_local": expires_at_local,
        "timezone": timezone,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_password_reset_email(
    email: str,
    first_name: str,
    expires_at_local: str,
    timezone: str,
    action_url: str,
    organization_id=None,
    db=None,
    workspace_name: str = None,
    error_out: list = None,
) -> bool:
    # workspace_name: set when the address has an account in several organizations, so each e-mail says which account its
    # link resets (every link resets ONE account).
    return send_approval_email(email, "org_admin_password_reset.html", {
        "subject": f"Reset your Zoiko HR password for {workspace_name}" if workspace_name else "Reset your Zoiko HR password",
        "workspace_name": workspace_name or "",
        "first_name": first_name,
        "expires_at_local": expires_at_local,
        "timezone": timezone,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER, error_out=error_out)


def send_org_admin_password_changed_email(
    email: str,
    first_name: str,
    event_time_local: str,
    timezone: str,
    action_url: str = None,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_password_changed.html", {
        "subject": "Your Zoiko HR password was changed",
        "first_name": first_name,
        "event_time_local": event_time_local,
        "timezone": timezone,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_account_locked_email(
    email: str,
    first_name: str,
    action_url: str = None,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_account_locked.html", {
        "subject": "Your Zoiko HR account is locked",
        "first_name": first_name,
        "email": email,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_access_removed_email(
    email: str,
    first_name: str,
    workspace_name: str,
    effective_date_local: str,
    action_url: str = None,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_access_removed.html", {
        "subject": "Your access to {{workspace_name}} on Zoiko HR has ended",
        "first_name": first_name,
        "workspace_name": workspace_name,
        "effective_date_local": effective_date_local,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_access_changed_email(
    email: str,
    first_name: str,
    workspace_name: str,
    effective_date_local: str,
    action_url: str = None,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_access_changed.html", {
        "subject": "Your access to {{workspace_name}} on Zoiko HR has changed",
        "first_name": first_name,
        "workspace_name": workspace_name,
        "effective_date_local": effective_date_local,
        "action_url": action_url or _login_url(),
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


_ACCOUNT_STATUS_MESSAGES = {
    "activated": "Your account has been activated and you can now log in to the platform.",
    "deactivated": "Your account has been deactivated. If you believe this is an error, please contact your organization administrator.",
    "suspended": "Your account has been suspended. If you believe this is an error, please contact your organization administrator.",
    "archived": "Your account has been archived and is no longer active. Please contact your organization administrator for details.",
}


def send_employee_account_status_email(
    email: str,
    employee_name: str,
    status: str,
    organization_id=None,
    db=None,
) -> bool:
    status_label = {
        "activated": "Activated",
        "deactivated": "Deactivated",
        "suspended": "Suspended",
        "archived": "Archived",
    }.get(status, status.title())
    return send_approval_email(email, "account_status.html", {
        "subject": (f"Your {{{{company_name}}}} account is now active" if status == "activated"
                    else f"Your {{{{company_name}}}} account has been {status_label.lower()}"),
        "employee_name": employee_name,
        "first_name": employee_name,
        "status": status,
        "status_label": status_label,
        "message": _ACCOUNT_STATUS_MESSAGES.get(
            status,
            "Your account status has been updated by your organization administrator.",
        ),
        "action_url": _login_url() if status == "activated" else "",
    }, db=db, organization_id=organization_id)


_EMPLOYEE_LIFECYCLE_LABELS = {
    "confirmation": ("Your probation is complete", "Congratulations, you've completed your probation and your employment is now confirmed."),
    "promotion": ("Congratulations on your promotion", "Congratulations, you've been promoted. Your employee record has been updated with the change."),
    "transfer": ("Your transfer is confirmed", "Your transfer has been processed and your employee record has been updated."),
    "resignation": ("We've received your resignation", "Thank you for letting us know. Your resignation has been recorded, and HR will be in touch about the next steps."),
    "exit": ("Your exit has been processed", "Your exit from the organization has been processed. Thank you for everything you've contributed."),
}


def send_employee_lifecycle_email(
    email: str,
    employee_name: str,
    event_type: str,
    effective_date: str = "",
    details: str = "",
    organization_id=None,
    db=None,
) -> bool:
    label, message = _EMPLOYEE_LIFECYCLE_LABELS.get(
        event_type, (event_type.title(), "Your employee record has been updated.")
    )
    return send_approval_email(email, "employee_lifecycle.html", {
        "subject": f"{label} — {{{{company_name}}}}",
        "employee_name": employee_name,
        "event_type": event_type,
        "event_label": label,
        "message": message,
        "effective_date": effective_date or "",
        "details": details or "",
        "first_name": employee_name,
        "action_url": _login_url(),
    }, db=db, organization_id=organization_id)


# ── Delinquency Notices & Support Access (Section 10 G1–G5, Section 18 O3) ──

# G4 recipient roles: Organization Owner + Billing Contact + Billing Admin
# receive delinquency notices. Enterprise also routes to an assigned Customer
# Success / Account Executive. Normal HR admins/employees are never sent
# financial amounts or billing terms.
_BILLING_RECIPIENT_ROLES = ("billing_admin",)
_OWNER_ROLE = "super_admin"


def _role_value(role) -> str:
    return role.value if hasattr(role, "value") else str(role)


def resolve_billing_recipients(db, organization_id: int) -> list[str]:
    """G4: resolve the deduplicated authorized billing recipients for an org:
    the Organization Owner (highest-privilege super_admin, else earliest active
    admin) plus every active Billing Admin. Returns unique emails in stable
    order. Never includes normal HR admins/employees."""
    from app.modules.hr.models import Organization
    from app.modules.employee.models import Employee, UserRole

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        return []

    employees = (
        db.query(Employee)
        .filter(
            Employee.organization_id == organization_id,
            Employee.is_active == True,  # noqa: E712
        )
        .order_by(Employee.created_at.asc())
        .all()
    )

    recipients: list[str] = []
    seen: set[str] = set()

    def _add(email):
        if email and email not in seen:
            seen.add(email)
            recipients.append(email)

    owner = next((e for e in employees if _role_value(e.role) == _OWNER_ROLE), None)
    if owner is None:
        owner = next((e for e in employees if _role_value(e.role) in ("admin", "hr_admin")), None)
    if owner is not None:
        _add(owner.email or owner.work_email)

    for e in employees:
        if _role_value(e.role) in _BILLING_RECIPIENT_ROLES:
            _add(e.email or e.work_email)

    return recipients


def is_enterprise_org(db, organization_id: int) -> bool:
    from app.modules.billing.models import BillingSubscription, PlanCode

    sub = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )
    return bool(sub and sub.plan_code == PlanCode.ENTERPRISE)


def _delinquency_billing_ops_email() -> str:
    """Internal Zoiko HR Billing Operations mailbox for Enterprise CS/AE routing.
    Falls back to the platform support/sender email; configurable via env."""
    try:
        from app.config import settings

        return getattr(settings, "BILLING_OPS_EMAIL", None) or getattr(settings, "SMTP_FROM_EMAIL", "")
    except Exception:
        return ""


DELINQUENCY_STAGE_TEMPLATES = {
    "DAY_10_RESTRICT": ("delinquency_day10.html", "Your Zoiko HR payment is {{days_overdue}} days overdue | {{company_name}}"),
    "DAY_20_RESTRICT": ("delinquency_day20.html", "Zoiko HR service restricted: payment still overdue | {{company_name}}"),
    "DAY_45_TERMINATION": ("delinquency_day45.html", "Your Zoiko HR subscription has been terminated | {{company_name}}"),
    "RECOVERED": ("delinquency_recovered.html", "Payment received: your Zoiko HR service is restored | {{company_name}}"),
}


def build_delinquency_context(
    stage: str,
    customer_name: str,
    plan_name: str,
    subscription_number: str,
    days_overdue,
    currency: str,
    overdue_amount: str,
    login_url: str = None,
    export_url: str = "",
) -> tuple[str, dict]:
    """Return (template_name, context) for a delinquency stage notice."""
    template, subject = DELINQUENCY_STAGE_TEMPLATES.get(
        stage, ("delinquency_day10.html", "Your Zoiko HR payment is overdue | {{company_name}}")
    )

    retention_window_days = ""
    if stage == "DAY_45_TERMINATION":
        try:
            from app.modules.billing.delinquency_service import DEFAULT_RETENTION_HOLD_DAYS

            retention_window_days = str(DEFAULT_RETENTION_HOLD_DAYS)
        except Exception:
            retention_window_days = "90"

    login_url = login_url or _login_url()
    return template, {
        "subject": subject,
        "customer_name": customer_name,
        "plan_name": plan_name,
        "subscription_number": subscription_number,
        "days_overdue": str(days_overdue),
        "currency": currency,
        "overdue_amount": overdue_amount,
        "login_url": login_url,
        "export_url": export_url or login_url,
        "retention_window_days": retention_window_days,
    }


def send_delinquency_notice(db, organization_id: int, stage: str, days_overdue: int, amounts: dict | None = None, login_url: str = None, export_url: str = ""):
    """G4/O3: dispatch the correct delinquency notice to the authorized
    billing recipients for the org. `amounts` holds financial detail that is
    only ever rendered for authorized billing contacts (never HR admins)."""
    from app.modules.hr.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    customer_name = org.organization_name or org.display_name or "Your organization" if org else "Your organization"

    plan_name = ""
    subscription_number = ""
    currency = (amounts or {}).get("currency", "USD")
    overdue_amount = (amounts or {}).get("overdue_amount", "0.00")
    try:
        from app.modules.billing.models import BillingSubscription, BillingPlan

        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.organization_id == organization_id)
            .first()
        )
        if sub:
            subscription_number = f"SUB-{sub.id:05d}"
            if sub.plan_code:
                code = str(getattr(sub.plan_code, "value", sub.plan_code))
                plan = (
                    db.query(BillingPlan)
                    .filter(BillingPlan.code == sub.plan_code)
                    .order_by(BillingPlan.id.desc())
                    .first()
                )
                plan_name = (getattr(plan, "name", None) or code.replace("_", " ").title())
    except Exception:
        pass

    recipients = resolve_billing_recipients(db, organization_id)
    template, context = build_delinquency_context(
        stage,
        customer_name=customer_name,
        plan_name=plan_name,
        subscription_number=subscription_number,
        days_overdue=days_overdue,
        currency=currency,
        overdue_amount=overdue_amount,
        login_url=login_url,
        export_url=export_url,
    )

    sent = 0
    for email in recipients:
        if send_approval_email(email, template, dict(context), db=db, organization_id=organization_id):
            sent += 1

    # Enterprise → also route to assigned Customer Success / Account Executive
    # (fallback: internal Billing Operations mailbox).
    if is_enterprise_org(db, organization_id):
        cs_email = _delinquency_billing_ops_email()
        if cs_email:
            if send_approval_email(cs_email, template, dict(context), db=db, organization_id=organization_id):
                sent += 1

    return {"recipients": recipients, "sent": sent, "stage": stage}


# ── Evaluation milestone reminders (ZHR-COM-ENT-001 Section 8.1) ─────────────
# Sent once per evaluation to conversion_owner (single recipient, unlike the
# resolved billing-recipients list delinquency notices use). Copy constraint:
# none of these may state or imply an automatic charge — the evaluation
# simply ends if no plan is activated first.

def send_evaluation_7_days_remaining(
    email: str, org_name: str, evaluation_ends_at_display: str,
    login_url: str = None, db=None, organization_id=None,
):
    return send_approval_email(email, "evaluation_7_days_remaining.html", {
        "subject": f"7 days left in your Zoiko HR evaluation — {org_name}",
        "organization_name": org_name,
        "evaluation_ends_at": evaluation_ends_at_display,
        "login_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_evaluation_2_days_remaining(
    email: str, org_name: str, evaluation_ends_at_display: str,
    login_url: str = None, db=None, organization_id=None,
):
    return send_approval_email(email, "evaluation_2_days_remaining.html", {
        "subject": f"2 days left in your Zoiko HR evaluation — {org_name}",
        "organization_name": org_name,
        "evaluation_ends_at": evaluation_ends_at_display,
        "login_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_evaluation_expired(
    email: str, org_name: str, evaluation_ends_at_display: str,
    login_url: str = None, db=None, organization_id=None,
):
    return send_approval_email(email, "evaluation_expired.html", {
        "subject": f"Your Zoiko HR evaluation has ended — {org_name}",
        "organization_name": org_name,
        "evaluation_ends_at": evaluation_ends_at_display,
        "login_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_support_access_granted_email(
    organization_id: int,
    recipient_email: str,
    grant_duration_hours: int,
    expires_at: str,
    db=None,
):
    """Internal Billing Operations notice that a time-bounded support-access
    grant was issued for an org. Kept minimal — no financial data."""
    try:
        from app.config import settings

        login_url = f"{settings.FRONTEND_URL.rstrip('/')}/super-admin/organizations/{organization_id}" if getattr(settings, "FRONTEND_URL", None) else _login_url()
    except Exception:
        login_url = _login_url()
    return send_approval_email(recipient_email, "support_access_granted.html", {
        "subject": f"Support access granted for organization #{organization_id}",
        "organization_id": str(organization_id),
        "grant_duration_hours": str(grant_duration_hours),
        "expires_at": expires_at,
        "support_url": login_url,
    }, db=db, organization_id=organization_id)


def send_evaluation_started_email(
    email: str, org_name: str, evaluation_end_date: str,
    login_url: str = None, db=None, organization_id=None,
):
    """ZHR-COM-009 Evaluation workspace activated."""
    return send_approval_email(email, "evaluation_started.html", {
        "subject": f"Your Zoiko HR evaluation workspace is ready — {org_name}",
        "organization_name": org_name,
        "evaluation_end_date": evaluation_end_date,
        "action_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_evaluation_halfway_email(
    email: str, org_name: str, evaluation_end_date: str,
    login_url: str = None, db=None, organization_id=None,
):
    """ZHR-COM-010 Evaluation midpoint review."""
    return send_approval_email(email, "evaluation_halfway.html", {
        "subject": f"You're halfway through your Zoiko HR evaluation — {org_name}",
        "organization_name": org_name,
        "evaluation_end_date": evaluation_end_date,
        "action_url": login_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_assigned_email(
    email: str, first_name: str, document_name: str, due_at_local: str,
    action_url: str = None, db=None, organization_id=None,
):
    """ZHR-DOC-001 / ZHR-DOC-007 Document requested/available."""
    return send_approval_email(email, "document_assigned.html", {
        "subject": f"{document_name} is waiting for you in Zoiko HR".replace("{", "(").replace("}", ")"),
        "first_name": first_name,
        "document_name": document_name,
        "due_at_local": due_at_local,
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_performance_review_assigned_email(
    email: str, first_name: str, cycle_name: str, due_at_local: str,
    action_url: str = None, db=None, organization_id=None,
):
    """ZHR-PER-001 / ZHR-PER-004 Performance review assigned."""
    return send_approval_email(email, "performance_review_assigned.html", {
        "subject": f"Your performance review is ready: {cycle_name}" + (
            f" (due {due_at_local})" if due_at_local and str(due_at_local).lower() != "as scheduled" else ""),
        "first_name": first_name,
        "cycle_name": cycle_name,
        "due_at_local": due_at_local,
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_performance_review_submitted_email(
    email: str, first_name: str, cycle_name: str,
    action_url: str = None, db=None, organization_id=None,
):
    """ZHR-PER-003 Performance review submitted."""
    return send_approval_email(email, "performance_review_submitted.html", {
        "subject": f"Your performance review is complete: {cycle_name}",
        "first_name": first_name,
        "cycle_name": cycle_name,
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)



# ── Generated documents (app/modules/doc_templates). No document contents, ever: number, label, dates, a link. ─────────

def send_document_action_required_email(email, first_name, document_label, document_number, action_label, action_phrase,
                                        issuer_name, due_at_local=None, action_url=None, db=None, organization_id=None):
    return send_approval_email(email, "document_action_required.html", {
        "subject": f"Please {action_phrase} document {document_number}",
        "first_name": first_name, "document_label": document_label, "document_number": document_number,
        "action_label": action_label, "action_phrase": action_phrase, "issuer_name": issuer_name,
        "due_at_local": due_at_local, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_reminder_email(email, first_name, document_label, document_number, action_phrase, due_at_local=None,
                                 action_url=None, db=None, organization_id=None):
    return send_approval_email(email, "document_reminder.html", {
        "subject": f"Reminder: document {document_number} still needs you to {action_phrase} it",
        "first_name": first_name, "document_label": document_label, "document_number": document_number,
        "action_phrase": action_phrase, "due_at_local": due_at_local, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_executed_email(email, first_name, document_label, document_number, completed_at_local, action_url=None,
                                 db=None, organization_id=None):
    return send_approval_email(email, "document_executed.html", {
        "subject": f"Everyone has signed document {document_number}",
        "first_name": first_name, "document_label": document_label, "document_number": document_number,
        "completed_at_local": completed_at_local, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_declined_email(email, first_name, document_label, document_number, declined_party, action_url=None,
                                 db=None, organization_id=None):
    return send_approval_email(email, "document_declined.html", {
        "subject": f"The {str(declined_party or 'signer').lower()} declined to sign document {document_number}",
        "first_name": first_name, "document_label": document_label, "document_number": document_number,
        "declined_party": declined_party, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_share_email(email, first_name, sender_name, target_name, files, mode, message=None, action_url=None,
                              attachments=None, error_out=None, db=None, organization_id=None):
    """Company Documents P4: an admin emailed company files. mode "link" points to the employee portal (action_url);
    mode "attachment" carries the files. One email per recipient; error_out collects the delivery error, if any."""
    count = len(files)
    what = f"\u201c{files[0]['title']}\u201d" if count == 1 else f"{count} documents"
    return send_approval_email(email, "document_share.html", {
        # the subject is rendered as a template when it contains {{ or {%: braces in a title or name must stay text
        "subject": f"{sender_name} shared {what} with you".replace("{", "(").replace("}", ")"),
        "first_name": first_name or "there", "sender_name": sender_name, "target_name": target_name, "files": files,
        "file_count": count, "message": message, "mode": mode,
        "action_url": (action_url or _login_url()) if mode == "link" else None,
    }, db=db, organization_id=organization_id, attachments=attachments, error_out=error_out, wait=error_out is not None)


def send_document_expired_email(email, first_name, document_label, document_number, expired_at_local, action_url=None,
                                db=None, organization_id=None):
    return send_approval_email(email, "document_expired.html", {
        "subject": f"Document {document_number} expired before it was completed",
        "first_name": first_name, "document_label": document_label, "document_number": document_number,
        "expired_at_local": expired_at_local, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_candidate_document_sign_email(email, first_name, organization_name, document_number, link_expires_local, action_url,
                                       due_at_local=None, db=None, organization_id=None, wait=False, error_out=None,
                                       sender=None):
    """A candidate's signing link (offer letters and other candidate documents). `sender` (who issued the document) signs
    it and receives the replies."""
    return send_approval_email(email, "candidate_document_sign.html", {
        "subject": f"A document from {_subject_safe(organization_name)} is ready for you to sign",
        "first_name": first_name, "organization_name": organization_name, "document_number": document_number,
        "link_expires_local": link_expires_local, "due_at_local": due_at_local, "action_url": action_url,
        **sender_context(sender),
    }, db=db, organization_id=organization_id, wait=wait, error_out=error_out)



def send_candidate_document_available_email(email, first_name, organization_name, document_label, document_number, link_expires_local,
                                            action_url, attachment=None, db=None, organization_id=None, sender=None):
    """A document the candidate only needs to read. `sender` (who issued it) signs it and receives the replies."""
    return send_approval_email(email, "candidate_document_available.html", {
        "subject": f"{_subject_safe(organization_name)} has sent you a document: {_subject_safe(document_label)}",
        "first_name": first_name, "organization_name": organization_name, "document_label": document_label,
        "document_number": document_number, "link_expires_local": link_expires_local, "action_url": action_url,
        **sender_context(sender),
    }, db=db, organization_id=organization_id, attachments=[attachment] if attachment else None)


def send_bank_details_changed_email(email, first_name, changed_at_local, db=None, organization_id=None):
    """Sent to the employee after any change of their bank details, so an unexpected change is noticed at once."""
    return send_approval_email(email, "bank_details_changed.html", {
        "subject": "Your bank details were changed. Was this you?",
        "first_name": first_name, "changed_at_local": changed_at_local, "action_url": _login_url(),
    }, db=db, organization_id=organization_id)

def send_leave_decision_needed_email(email, first_name, request_reference, action_url=None, db=None, organization_id=None):
    """Fast-track notice to the manager (bereavement): the reference only, never the type, dates or reason."""
    return send_approval_email(email, "leave_decision_needed.html", {
        "subject": f"Please decide leave request {request_reference} today",
        "first_name": first_name, "request_reference": request_reference, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_compensation_document_available_email(email, first_name, document_number, action_url=None, db=None, organization_id=None):
    """Compensation letters: no amounts, no title, only that a document is waiting in Zoiko HR."""
    return send_approval_email(email, "compensation_document_available.html", {
        "subject": "You have a new compensation document in Zoiko HR",
        "first_name": first_name, "document_number": document_number, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_reporting_line_changed_email(email, first_name, change_reference, action_url=None, db=None, organization_id=None):
    """To the old and new manager when a reporting line changes: the reference only, never the person's other details."""
    return send_approval_email(email, "reporting_line_changed.html", {
        "subject": f"A change to your team ({change_reference})",
        "first_name": first_name, "change_reference": change_reference, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_notice_email(email, first_name, subject, heading, message, action_url=None, action_label=None,
                               reason=None, badge_tone="info", db=None, organization_id=None,
                               template_body=None):
    """Documents module notices (ZHR-DOCS-ARCH-001): decisions, upload requests, reminders, expiry, escalations.
    `template_body` is an organization's own wording (notification_templates); the layout stays the platform's."""
    return send_approval_email(email, "document_notice.html", {
        "subject": subject, "first_name": first_name or "there", "heading": heading, "message": message,
        "reason": reason, "badge_tone": badge_tone,
        "action_url": action_url or _login_url(), "action_label": action_label or "Open Zoiko HR",
    }, db=db, organization_id=organization_id, template_body=template_body)


def send_documents_to_action_email(email, first_name, pending_count, action_url=None, db=None, organization_id=None):
    """Weekly nudge: how many documents wait for the person (a count only)."""
    return send_approval_email(email, "documents_to_action.html", {
        "subject": f"You have {pending_count} document{'s' if pending_count != 1 else ''} waiting for you",
        "first_name": first_name, "pending_count": pending_count, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_document_sign_code_email(email, first_name, document_number, code, ttl_minutes, db=None, organization_id=None):
    return send_approval_email(email, "document_sign_code.html", {
        "subject": f"Your signing code for document {document_number}",
        "first_name": first_name, "document_number": document_number, "code": code, "ttl_minutes": ttl_minutes,
    }, db=db, organization_id=organization_id)


def send_policy_published_email(email, first_name, policy_title, document_number, action_phrase, due_at_local=None,
                                action_url=None, db=None, organization_id=None):
    return send_approval_email(email, "policy_published.html", {
        "subject": (f"New policy to read: {policy_title}" if policy_title and policy_title != "a policy"
                    else "A new policy for you to read").replace("{", "(").replace("}", ")"),
        "first_name": first_name, "policy_title": policy_title, "document_number": document_number,
        "action_phrase": action_phrase, "due_at_local": due_at_local, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_template_variant_review_required_email(email, first_name, canonical_id, version, jurisdiction, author_name, step_label,
                                                action_url=None, db=None, organization_id=None):
    return send_approval_email(email, "template_variant_review_required.html", {
        "subject": f"{_subject_safe(author_name)} asked you to review template {canonical_id} (v{version})",
        "first_name": first_name, "canonical_id": canonical_id, "version": version, "jurisdiction": jurisdiction,
        "author_name": author_name, "step_label": step_label, "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_documents_expiry_digest_email(email, first_name, window_days, documents_count, uploads_count, templates_count,
                                       overdue_count, action_url=None, db=None, organization_id=None):
    return send_approval_email(email, "documents_expiry_digest.html", {
        "subject": f"Your weekly summary: what expires in the next {window_days} days",
        "first_name": first_name, "window_days": window_days, "documents_count": documents_count,
        "uploads_count": uploads_count, "templates_count": templates_count, "overdue_count": overdue_count,
        "action_url": action_url or _login_url(),
    }, db=db, organization_id=organization_id)


def send_plain_email(to_email: str, subject: str, body: str, db=None, organization_id=None):
    """Send a workflow-step message (written as plain text by the workflow author). It goes out in the shared
    Zoiko HR layout, so it carries the logo and footer like every other email; the text part stays plain.
    Returns (ok, error_message); an EmailDeliveryLog row is recorded either way."""
    smtp = _get_smtp_settings(db=db)
    if not (smtp.get("host") and smtp.get("from_email")):
        err = "SMTP is not configured."
        _log_email_delivery(to_email, "workflow_message.html", subject, "failed", err, organization_id, db=db)
        return False, err
    lines = [ln.strip() for ln in str(body or "").replace("\r\n", "\n").split("\n")]
    paragraphs = [ln for ln in lines if ln] or [""]
    errors: list = []
    ok = send_approval_email(
        to_email, "workflow_message.html",
        {"subject": subject, "preheader_text": paragraphs[0][:120], "paragraphs": paragraphs},
        db=db, organization_id=organization_id, error_out=errors,
    )
    if ok:
        return True, None
    return False, (errors[0] if errors else "Email could not be rendered or sent.")[:300]


def send_workflow_message(email: str, subject: str, body: str, db=None, organization_id=None):
    """Branded send used by workflow steps (see send_plain_email, which returns the error text)."""
    return send_plain_email(email, subject, body, db=db, organization_id=organization_id)[0]


def send_pricing_request_received(
    email: str,
    first_name: str,
    reference: str,
    plan_label: str,
    products: list,
    db=None,
) -> bool:
    """Confirmation to the person who asked for pricing."""
    return send_approval_email(email, "pricing_request_received.html", {
        "subject": f"We received your pricing request ({reference}) | Zoiko HR",
        "first_name": first_name,
        "reference": reference,
        "plan_label": plan_label,
        "products": ", ".join(products) if products else "All HR products",
        "support_email": "",
        "login_url": _login_url(),
    }, db=db)


def send_pricing_request_to_sales(
    email: str,
    reference: str,
    full_name: str,
    work_email: str,
    phone: str,
    company: str,
    job_title: str,
    country: str,
    company_size: str,
    plan_label: str,
    products: list,
    billing_preference: str,
    timeline: str,
    message: str,
    db=None,
) -> bool:
    """Tell the sales team about a new pricing request (one e-mail per recipient)."""
    return send_approval_email(email, "pricing_request_sales.html", {
        "subject": f"New pricing request {reference}: {company}",
        "reference": reference,
        "full_name": full_name,
        "work_email": work_email,
        "phone": phone or "Not given",
        "company": company,
        "job_title": job_title or "Not given",
        "country": country,
        "company_size": company_size,
        "plan_label": plan_label,
        "products": ", ".join(products) if products else "Not specified",
        "billing_preference": billing_preference or "Not specified",
        "timeline": timeline or "Not specified",
        "message": message or "No message.",
    }, db=db)


def send_demo_request_received(email: str, first_name: str, reference: str, when: str, demo_format: str, interests: list, db=None) -> bool:
    """Confirmation to the person who booked a demo."""
    return send_approval_email(email, "demo_request_received.html", {
        "subject": f"We received your demo request ({reference}) | Zoiko HR",
        "first_name": first_name,
        "reference": reference,
        "when": when,
        "demo_format": demo_format,
        "interests": ", ".join(interests) if interests else "A general overview",
        "login_url": _login_url(),
    }, db=db)


def send_demo_request_to_admins(
    email: str, reference: str, full_name: str, work_email: str, phone: str, company: str, job_title: str, country: str,
    company_size: str, interests: list, when: str, demo_format: str, message: str, db=None,
) -> bool:
    """Tell a super admin (or the sales inbox) about a new demo request."""
    return send_approval_email(email, "demo_request_admin.html", {
        "subject": f"New demo request {reference}: {company}",
        "reference": reference,
        "full_name": full_name,
        "work_email": work_email,
        "phone": phone or "Not given",
        "company": company,
        "job_title": job_title or "Not given",
        "country": country,
        "company_size": company_size,
        "interests": ", ".join(interests) if interests else "A general overview",
        "when": when,
        "demo_format": demo_format,
        "message": message or "No message.",
        "requests_url": _login_url().rsplit("/login", 1)[0] + "/super-admin/demo-requests",
    }, db=db)
