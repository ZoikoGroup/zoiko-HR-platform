import csv
import hashlib
import io
import logging
import os
import re
import secrets
import string
import tempfile
import threading
from datetime import date, datetime, timedelta
from typing import Optional, List
from decimal import Decimal

from sqlalchemy import and_, cast, extract, func, Integer, or_, text
from sqlalchemy.orm import Session, joinedload

from app.database import Base
from app.core.privacy import context as privacy_ctx
from app.modules.integrations.events import emit_event

logger = logging.getLogger("zoiko.employee.service")

from app.modules.employee.models import (
    name_like,
    Employee, EmploymentType, EmployeeStatus, UserRole, Gender,
    SecurityActionPurpose, SecurityActionToken,
)
from app.modules.employee.schema import (
    EmployeeCreate, EmployeeUpdate,
    UserCreateRequest, UserUpdateRequest,
    LoginRequest, RegisterRequest,
    ChangeManagerRequest, ConfirmProbationRequest,
    PromoteEmployeeRequest, TransferEmployeeRequest,
    ResignationRequest, ExitEmployeeRequest, EmployeeExportRequest,
    EmployeeCompensationCreate, EmployeeCompensationUpdate,
    EmployeeBenefitCreate,
)
from app.modules.hr.models import (
    Organization, OrganizationStatus, Department, Designation,
    EmployeeProfile, EmployeeReporting, EmployeeLifecycle, EmployeeHistory,
    EmployeeCompensation, EmployeeBenefit, Allowance, CompensationItem,
    Asset, LeaveRequest, LeaveBalance, AttendanceRecord, ShiftRoster,
    EssRequest, TravelRequest, TravelExpense, ComplianceRecord,
    PerformanceReview, PerformanceGoal, PerformanceKpi, PerformanceFeedback, Appraisal,
    LearningEnrollment, LearningCertification, LearningSkill, LearningQuizAttempt,
    LearningTrainingProgramAssignment, WfSuccession, HrDocument, DocumentAssignment,
    OnboardingNewHire,
    SalaryRevision, TravelApproval, TravelReceipt,
    RecruitmentInterviewFeedback, RecruitmentOfferApproval,
    Holiday, AssetMaintenanceRequest, AssetRequest, AssetReport, EngagementSurvey,
    OnboardingPreboardingTask, RecruitmentInterview, RecruitmentDocument,
    WfPlan, WfHeadcount, WfReport,
    LearningCourse, LearningPath, LearningAssessment, LearningTrainingProgram,
    LearningCalendarEvent, HrDocumentVersion, DocumentApprovalStep, DocumentApprovalLog,
)
from app.modules.super_admin.models import (
    AuditLog, Notification, SupportTicket, SecurityEvent, ApprovalHistory, LoginActivity,
)
from app.core.security import hash_password, verify_password, create_access_token
from app.core.exceptions import (
    NotFoundException, AlreadyExistsException,
    UnauthorizedException, BadRequestException, ZoikoException,
)


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER
# ═══════════════════════════════════════════════════════════════════════════════

def derive_employee_id_prefix(org_name: str) -> str:
    """Derive a 2-letter employee-ID prefix from an organization name.

    Rules:
    - Strip all non-alpha characters from org_name.
    - Take the first two letters, uppercased.
    - If fewer than 2 alpha chars exist, pad with 'X' (e.g. "A1" -> "AX").
    - If no alpha chars at all, fall back to "OR".
    """
    alpha_only = re.sub(r"[^A-Za-z]", "", org_name or "")
    if len(alpha_only) >= 2:
        return alpha_only[:2].upper()
    if len(alpha_only) == 1:
        return (alpha_only + "X").upper()
    return "OR"

# E-mail identity is scoped PER ORGANIZATION: the same address may hold one account in each organization. Uniqueness checks
# and sign-in resolution live in app/modules/employee/identity.py (shared with hr/service.py).
from app.modules.employee import identity  # noqa: E402



def _generate_employee_id(db: Session, organization_id: int) -> str:
    """Generate an org-scoped employee_id like ZO0001, AC0002, etc.

    Concurrency-safe via pg_advisory_xact_lock on (organization_id).
    Filters by LIKE '<prefix>%' so historical EMP####-style IDs are untouched.
    """
    from app.modules.hr.models import Organization

    db.execute(
        text("SELECT pg_advisory_xact_lock(:org_key)"),
        {"org_key": organization_id + 7000000},
    )

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    prefix = org.employee_id_prefix if org and org.employee_id_prefix else "OR"

    like_pattern = f"{prefix}%"
    max_seq = (
        db.query(Employee.employee_id)
        .filter(
            Employee.organization_id == organization_id,
            Employee.employee_id.isnot(None),
            Employee.employee_id.like(like_pattern),
        )
        .all()
    )

    existing_nums = []
    for (eid,) in max_seq:
        num_part = eid[len(prefix):]
        if num_part.isdigit():
            existing_nums.append(int(num_part))

    next_num = max(existing_nums) + 1 if existing_nums else 1
    return f"{prefix}{next_num:04d}"



def _generate_temp_password(length: int = 12) -> str:
    chars = string.ascii_letters + string.digits
    return ''.join(secrets.choice(chars) for _ in range(length))


def _role_to_default_title(role: UserRole) -> str:
    titles = {
        UserRole.SUPER_ADMIN: "Super Administrator",
        UserRole.ADMIN: "Organization Administrator",
        UserRole.HR_ADMIN: "HR Administrator",
        UserRole.BILLING_ADMIN: "Billing Administrator",
        UserRole.EMPLOYEE: "Employee",
    }
    return titles.get(role, "Employee")


def _full_name(employee) -> str:
    return f"{employee.first_name} {employee.last_name}".strip() or employee.email


# ── Organization activity recording (ZHR-36) ──────────────────────────────────
# Every employee mutation funnels through these two helpers so the Super Admin's
# Workflows page shows the same shape for every action: which organization, which
# actor and role, which employee, what changed, success or failure, when (UTC).
# `activity` is imported lazily inside the helpers: activity_service reads the
# super_admin models, and importing it at module scope would close a cycle.

def _activity_org_name(db: Session, organization_id: Optional[int]) -> Optional[str]:
    """Denormalised onto the event so the sentence survives an org rename."""
    if organization_id is None:
        return None
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return (org.organization_name or org.display_name or org.name) if org else None


def _resolve_actor(db: Session, actor):
    """Accepts an ORM row or a bare id, so call sites that only have an id still
    get a named actor and a role in the feed."""
    if actor is None or not isinstance(actor, int):
        return actor
    return db.query(Employee).filter(Employee.id == actor).first()


def _record(db: Session, action_type: str, actor, organization_id, *, commit: bool = True, **kwargs) -> None:
    from app.modules.super_admin import activity_service

    actor = _resolve_actor(db, actor)
    activity_service.record_activity(
        db,
        action_type=action_type,
        actor=actor,
        organization_id=organization_id,
        organization_name=_activity_org_name(db, organization_id),
        commit=commit,
        **kwargs,
    )


def _record_failure(action_type: str, db: Session, actor, organization_id, error,
                    **kwargs) -> None:
    """An action that was attempted and failed still belongs in the feed."""
    from app.modules.super_admin import activity_service

    activity_service.record_failure(
        db,
        action_type=action_type,
        actor=_resolve_actor(db, actor),
        organization_id=organization_id,
        error=error,
        **kwargs,
    )


def _employee_target(employee) -> dict:
    """Target bits for an employee row: name for the sentence, code for the label."""
    return {
        "target": employee,
        "target_name": _full_name(employee) if employee is not None else None,
        "entity_type": "Employee",
        "entity_id": getattr(employee, "id", None),
    }


def _record_employee_added(db: Session, actor, employee, organization_id) -> None:
    _record(db, "employee.added", actor, organization_id,
            **_employee_target(employee),
            changes=activity_diff_new(employee))


def activity_diff_new(employee) -> list:
    """A create event lists the fields it set, so the detail panel is not empty."""
    from app.modules.super_admin.activity_service import diff, json_safe

    # Table columns only: __dict__ also carries relationship collections, which
    # would lazy-load whole child tables just to describe one insert.
    return diff({}, {c.name: json_safe(getattr(employee, c.name, None))
                     for c in Employee.__table__.columns})


def _notify_email(sender_name: str, **kwargs) -> bool:
    """Best-effort outbound email — never blocks the underlying action."""
    try:
        from app.services import email_service
        sender_fn = getattr(email_service, sender_name)
        sender_fn(**kwargs)
        return True
    except Exception:
        logger.exception("Failed to send email via %s", sender_name)
        return False


def _notify_email_async(sender_name: str, **kwargs) -> None:
    """Fire-and-forget outbound email in a daemon thread. Never delays the HTTP
    response — SMTP connect/send timeouts (can be 10s+) previously blocked the
    reset-password and forgot-password endpoints, surfacing as browser
    "Failed to fetch" errors. The email service opens its own DB session(s), so
    the caller's request session is not touched from the thread."""

    def _run() -> None:
        try:
            from app.services import email_service
            getattr(email_service, sender_name)(**kwargs)
        except Exception:
            logger.exception("Failed to send async email via %s", sender_name)

    from app.core.privacy.jobs import run_in_thread          # the thread carries the caller's tenant context and correlation id
    run_in_thread(_run)


# ═══════════════════════════════════════════════════════════════════════════════
# SECURITY ACTION TOKENS (single-use, expiring)
# ═══════════════════════════════════════════════════════════════════════════════

TOKEN_TTL_HOURS = 24            # invitations
FIRST_PASSWORD_TTL_HOURS = 72   # the "Set your password" link of a new account: people are often added before a weekend
RESET_TOKEN_TTL_MINUTES = 60    # password-reset links (short-lived)
RESET_RESEND_COOLDOWN_SECONDS = 60   # at most one reset email per account per minute from the public form
RESET_RATE_LIMIT_PER_HOUR = 5   # admin-initiated resets per target user
TOKEN_TIMEZONE = "UTC"

INVALID_TOKEN_MESSAGE = "This link is invalid or has expired. Please request a new one."


def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _format_token_datetime(dt: datetime) -> str:
    return dt.strftime("%b %d, %Y at %I:%M %p")


# Employee BUG-5: security emails state the time in the reader's own zone ("Dec 10, 2026 at 03:20 PM Kolkata time
# (UTC+05:30)"), not UTC — a UTC time reads as "hours ago" and looks like someone else changed the password.
_COUNTRY_ZONES = {
    "india": "Asia/Kolkata", "in": "Asia/Kolkata", "ind": "Asia/Kolkata",
    "united kingdom": "Europe/London", "uk": "Europe/London", "gb": "Europe/London", "gbr": "Europe/London",
    "united arab emirates": "Asia/Dubai", "uae": "Asia/Dubai", "ae": "Asia/Dubai", "are": "Asia/Dubai",
    "singapore": "Asia/Singapore", "sg": "Asia/Singapore", "sgp": "Asia/Singapore",
    "australia": "Australia/Sydney", "au": "Australia/Sydney", "aus": "Australia/Sydney",
    "germany": "Europe/Berlin", "de": "Europe/Berlin", "deu": "Europe/Berlin",
    "united states": "America/New_York", "usa": "America/New_York", "us": "America/New_York",
    "canada": "America/Toronto", "ca": "America/Toronto", "can": "America/Toronto",
}


def _person_zone(db: Session, employee) -> str:
    """The IANA zone to show someone a time in: their own, else their organisation's, else its country's, else UTC."""
    from zoneinfo import ZoneInfo

    def ok(z):
        if not z:
            return None
        try:
            ZoneInfo(z)
            return z
        except Exception:
            return None

    zone = ok(getattr(employee, "timezone", None))
    org_id = getattr(employee, "organization_id", None)
    if not zone and org_id:
        try:
            from app.modules.hr.org_config_service import get_config_value
            zone = ok(get_config_value(db, org_id, "timezone"))
        except Exception:
            zone = None
        if not zone:
            from app.modules.hr.models import Organization
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if org is not None:
                stored = ok(getattr(org, "timezone", None))
                zone = stored if stored and stored not in ("UTC", "Etc/UTC") else None
                if not zone:
                    zone = _COUNTRY_ZONES.get(str(getattr(org, "country", "") or "").strip().lower())
    return zone or "UTC"


def _local_event_time(db: Session, employee, when_utc: Optional[datetime] = None) -> tuple:
    """(time text, zone text) for an email: ("Dec 10, 2026 at 03:20 PM", "Kolkata time (UTC+05:30)")."""
    from datetime import timezone as _tz
    from zoneinfo import ZoneInfo
    when_utc = when_utc or datetime.utcnow()
    zone = _person_zone(db, employee)
    local = when_utc.replace(tzinfo=_tz.utc).astimezone(ZoneInfo(zone))
    if zone in ("UTC", "Etc/UTC"):
        return _format_token_datetime(local), "UTC"
    minutes = int(local.utcoffset().total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    city = zone.split("/")[-1].replace("_", " ")
    return _format_token_datetime(local), f"{city} time (UTC{sign}{h:02d}:{m:02d})"


def _org_workspace_name(db: Session, organization_id) -> str:
    if not organization_id:
        return ""
    from app.modules.hr.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return (org.organization_name or org.display_name or "") if org else ""


_ANY_ORGANIZATION = object()


def _revoke_outstanding_tokens(db: Session, email: str, purpose, organization_id=_ANY_ORGANIZATION) -> int:
    """Marks outstanding tokens used. With organization_id, only that ONE account's tokens: an address can have an account in
    several organizations, and a new link for one of them must not cancel the others' links."""
    q = db.query(SecurityActionToken).filter(
        func.lower(SecurityActionToken.email) == identity.normalize_email(email),
        SecurityActionToken.purpose == purpose,
        SecurityActionToken.used_at.is_(None),
    )
    if organization_id is not _ANY_ORGANIZATION:
        q = q.filter(SecurityActionToken.organization_id.is_(None) if organization_id is None
                     else SecurityActionToken.organization_id == organization_id)
    return q.update({SecurityActionToken.used_at: datetime.utcnow()}, synchronize_session=False)


def _token_account(db: Session, email: str, organization_id) -> Optional[Employee]:
    """The ONE account a security token was issued for: its address in its organization (None: a platform account)."""
    return identity.account_in_organization(db, email, organization_id)


PASSWORD_POLICY_MESSAGE = "Password must be at least 8 characters and include a letter and a number."


def validate_password_policy(password: str) -> None:
    if (
        not password
        or len(password) < 8
        or not any(c.isalpha() for c in password)
        or not any(c.isdigit() for c in password)
    ):
        raise BadRequestException(PASSWORD_POLICY_MESSAGE)


def _send_email_sync(db: Session, sender_name: str, recipient: str, **kwargs) -> tuple[bool, Optional[str]]:
    """Send an email now and report the real outcome (ok, reason). Used where
    the caller must know whether the email went out."""
    from app.services import email_service

    try:
        ok = getattr(email_service, sender_name)(email=recipient, db=db, **kwargs)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Email send raised via %s", sender_name)
        return False, f"{type(exc).__name__}"
    if ok:
        return True, None
    from app.modules.super_admin.models import EmailDeliveryLog

    row = (
        db.query(EmailDeliveryLog)
        .filter(EmailDeliveryLog.recipient_email == recipient, EmailDeliveryLog.status != "sent")
        .order_by(EmailDeliveryLog.id.desc())
        .first()
    )
    reason = (row.error_message if row and row.error_message else "the mail server rejected or could not deliver it")
    return False, reason[:200]


def _issue_action_token(db: Session, email: str, organization_id, purpose, ttl_hours: Optional[int] = None) -> tuple[str, datetime]:
    """Create a single-use token row; returns (raw_token, expires_at). Only the
    SHA-256 hash is stored — the raw token is embedded in the emailed link."""
    raw_token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    if purpose == SecurityActionPurpose.RESET:
        expires_at = now + timedelta(minutes=RESET_TOKEN_TTL_MINUTES)
    elif purpose == SecurityActionPurpose.VERIFY_EMAIL:
        from app.config import settings as _s
        expires_at = now + timedelta(hours=max(int(_s.EMAIL_VERIFY_TTL_HOURS or 48), 1))
    else:
        expires_at = now + timedelta(hours=TOKEN_TTL_HOURS)
    if ttl_hours:
        expires_at = now + timedelta(hours=ttl_hours)
    # A new link supersedes every outstanding one for this account (address + organization) and purpose.
    _revoke_outstanding_tokens(db, email, purpose, organization_id)
    token = SecurityActionToken(
        email=email,
        organization_id=organization_id,
        purpose=purpose,
        token_hash=_token_hash(raw_token),
        expires_at=expires_at,
    )
    db.add(token)
    db.flush()
    return raw_token, expires_at


def _app_address() -> str:
    """Where emailed links open: the Zoiko HR app (FRONTEND_URL), or the production app when it is unset or points at
    another product. The pages there reach the API through the app's own configured address."""
    from app.config import settings
    from app.services.link_settings import is_other_product_host
    frontend = (settings.FRONTEND_URL or "").strip().rstrip("/")
    if not frontend or is_other_product_host(frontend):
        from app.services.email_service import PRODUCTION_APP_URL
        frontend = PRODUCTION_APP_URL           # a mistyped site address must not send people to another product
    return frontend


def _action_link(purpose, raw_token: str) -> str:
    """The link in a verify / reset / invitation email. All three open the app's own page. None depends on API_BASE_URL,
    which defaults to localhost and made emailed links dead on a server where nobody had set it (reset links: fixed
    earlier; invitation links: live report 2026-12-11, "Set up your account" opened http://localhost:8000)."""
    if purpose == SecurityActionPurpose.VERIFY_EMAIL:
        return f"{_app_address()}/verify-email?token={raw_token}"
    if purpose == SecurityActionPurpose.INVITE:
        return f"{_app_address()}/accept-invite?token={raw_token}"
    return f"{_app_address()}/reset-password?token={raw_token}"


def _consume_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    """Atomically consume a single-use action token.

    Single UPDATE...RETURNING statement — no SELECT-then-UPDATE window, so two
    concurrent requests can never both succeed. The purpose filter blocks
    cross-use (invite tokens cannot reset passwords and vice versa). Returns
    {"email": ..., "organization_id": ...} or None when the token is unknown,
    expired, already used, or for the wrong purpose.
    """
    row = db.execute(
        text(
            """
            UPDATE security_action_tokens
            SET used_at = CURRENT_TIMESTAMP
            WHERE token_hash = :hash
              AND purpose = :purpose
              AND used_at IS NULL
              AND expires_at > :now
            RETURNING email, organization_id
            """
        ),
        {"hash": _token_hash(raw_token), "purpose": purpose.name, "now": datetime.utcnow()},
    ).fetchone()
    if row is None:
        return None
    return {"email": row[0], "organization_id": row[1]}


@privacy_ctx.system_function(reason="an e-mailed link: the account its one-time token was issued for")
def validate_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    """Read-only validity check for the GET page. Returns a render context or
    None for EVERY invalid state (unknown, used, expired, wrong purpose) so the
    GET page cannot distinguish them.
    """
    row = db.execute(
        text(
            """
            SELECT email, organization_id, purpose, expires_at, used_at
            FROM security_action_tokens
            WHERE token_hash = :hash
            """
        ),
        {"hash": _token_hash(raw_token)},
    ).fetchone()
    if row is None:
        return None
    email, organization_id, purpose_stored, expires_at, used_at = row
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except ValueError:
            return None
    if (
        used_at is not None
        or purpose_stored != purpose.name
        or expires_at <= datetime.utcnow()
    ):
        return None
    employee = _token_account(db, email, organization_id)
    return {
        "token": raw_token,
        "email": email,
        "organization_id": organization_id,
        "first_name": (employee.first_name or "") if employee else "",
        "workspace_name": _org_workspace_name(db, organization_id),
    }


@privacy_ctx.system_function(reason="an e-mailed link: the account its one-time token was issued for")
def complete_action_token(db: Session, raw_token: str, purpose, new_password: str) -> dict:
    """Consume the token and set the new password in ONE transaction. Consuming
    first and only then mutating the employee means any failure rolls the used_at
    flag back with it. Raises BadRequestException (generic) for every invalid
    state — the same message whether the token never existed, expired, or was used.
    """
    validate_password_policy(new_password)
    consumed = _consume_action_token(db, raw_token, purpose)
    if consumed is None:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    employee = _token_account(db, consumed["email"], consumed["organization_id"])
    if not employee:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    employee.hashed_password = hash_password(new_password)
    employee.password_changed_at = datetime.utcnow()  # signs out every earlier session
    employee.must_change_password = False
    if not employee.email_verified:        # the link only ever went to this inbox, so using it proves the address is theirs
        employee.email_verified = True
        employee.email_verified_at = datetime.utcnow()
    db.commit()
    db.refresh(employee)

    _notify_email_async(
        "send_org_admin_password_changed_email",
        email=employee.email,
        first_name=employee.first_name or _full_name(employee),
        event_time_local=_local_event_time(db, employee)[0],
        timezone=_local_event_time(db, employee)[1],
        organization_id=employee.organization_id,
    )
    return {"message": "Password set successfully. You can now sign in."}


# ═══════════════════════════════════════════════════════════════════════════════
# EMAIL VERIFICATION: an account can be used only by someone who can open its inbox
# ═══════════════════════════════════════════════════════════════════════════════

EMAIL_NOT_VERIFIED_CODE = "EMAIL_NOT_VERIFIED"
VERIFY_LINK_INVALID_MESSAGE = "This confirmation link is invalid or has expired. Ask for a new one from the sign-in page."


def begin_email_verification(db: Session, employee: Employee) -> None:
    """Marks a NEW account's address as unconfirmed and e-mails the single-use confirmation link. Does nothing when
    verification is switched off (REQUIRE_EMAIL_VERIFICATION=false)."""
    from app.config import settings

    if not settings.REQUIRE_EMAIL_VERIFICATION:
        return
    employee.email_verified = False
    employee.email_verified_at = None
    raw_token, expires_at = _issue_action_token(db, employee.email, employee.organization_id, SecurityActionPurpose.VERIFY_EMAIL)
    db.commit()
    _notify_email_async(
        "send_email_verification",
        email=employee.email,
        first_name=employee.first_name or _full_name(employee),
        expires_at_local=_format_token_datetime(expires_at),
        timezone=TOKEN_TIMEZONE,
        action_url=_action_link(SecurityActionPurpose.VERIFY_EMAIL, raw_token),
        organization_id=employee.organization_id,
    )


def send_first_sign_in_email(db: Session, employee: Employee, temporary_password: str) -> None:
    """The one e-mail a person gets when an administrator adds (or imports) them with a generated password: a welcome with
    a single-use "Set your password" link. Using it proves the address is theirs, so no second confirmation e-mail is
    needed. Without it nobody could sign in unless the administrator passed the temporary password on by hand."""
    from app.config import settings
    set_password_url = expires_local = None
    try:
        if settings.REQUIRE_EMAIL_VERIFICATION:
            employee.email_verified = False
            employee.email_verified_at = None
        raw_token, expires_at = _issue_action_token(db, employee.email, employee.organization_id,
                                                    SecurityActionPurpose.INVITE, ttl_hours=FIRST_PASSWORD_TTL_HOURS)
        db.commit()
        set_password_url = _action_link(SecurityActionPurpose.INVITE, raw_token)
        when, zone = _local_event_time(db, employee, expires_at)
        expires_local = f"{when} {zone}"
    except Exception:
        db.rollback()
        logger.exception("could not create the set-password link for employee %s", employee.id)
    _notify_email(
        "send_employee_welcome_email",
        email=employee.email,
        employee_name=_full_name(employee),
        first_name=employee.first_name or _full_name(employee),
        workspace_name=_org_workspace_name(db, employee.organization_id),
        temporary_password=temporary_password,
        organization_id=employee.organization_id,
        db=db,
        set_password_url=set_password_url,
        set_password_expires=expires_local,
    )
    if set_password_url is None:
        begin_email_verification(db, employee)


@privacy_ctx.system_function(reason="an e-mailed link: the account its one-time token was issued for")
def verify_email(db: Session, raw_token: str) -> dict:
    """Consumes a confirmation link: the address is now confirmed and the person may sign in."""
    consumed = _consume_action_token(db, raw_token, SecurityActionPurpose.VERIFY_EMAIL)
    if consumed is None:
        raise BadRequestException(VERIFY_LINK_INVALID_MESSAGE)
    employee = _token_account(db, consumed["email"], consumed["organization_id"])
    if not employee:
        raise BadRequestException(VERIFY_LINK_INVALID_MESSAGE)
    employee.email_verified = True
    employee.email_verified_at = datetime.utcnow()
    db.commit()
    return {"message": "Your email address is confirmed. You can now sign in.", "email": employee.email}


@privacy_ctx.system_function(reason="verification e-mail: the accounts this address holds")
def resend_email_verification(db: Session, email: str) -> dict:
    """Sends a fresh confirmation link to an account that is still unconfirmed. The answer is the same for an unknown
    address, an already-confirmed one and an unconfirmed one, so it cannot be used to find out who has an account."""
    generic = {"message": "If that address belongs to an account that still needs confirming, a new confirmation link has been sent."}
    # One address can have an account in several organizations: each unconfirmed one gets its own link (bound to it).
    for employee in identity.sign_in_candidates(db, email):
        if employee.is_active and not employee.email_verified:
            begin_email_verification(db, employee)
    return generic


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

def _require_real_sign_in_address(email: str) -> None:
    """Only real email addresses may sign in: a placeholder (name@example.com, *.test, localhost...) or a throwaway-inbox
    address is refused with a plain reason. No network lookup here: it must not slow every sign-in. Switch off with
    EMAIL_REAL_ONLY=false."""
    from app.config import settings
    from app.core.email_quality import problem_with_domain

    if not getattr(settings, "EMAIL_REAL_ONLY", True):
        return
    problem = problem_with_domain((email or "").rsplit("@", 1)[-1])
    if problem:
        raise ZoikoException(400, "EMAIL_NOT_REAL", f"{problem} Only real email addresses can sign in.")


def login_employee(db: Session, data: LoginRequest) -> dict:
    """Password sign-in. One address can have an account in several organizations, each with its own password:

    * only the accounts whose own password matches are considered;
    * none: the generic "Invalid email or password." (which organizations exist is never revealed);
    * one: signed in, as always;
    * several: no tokens. The answer lists those organizations with a short-lived selection token, and
      POST /auth/login/select-organization finishes the sign-in for the one chosen. Naming the organization in the request
      (organization_id / organization_code) skips the choice."""
    from app.modules.support_login import service as support_login
    if support_login.is_support_username(str(data.email)):
        return support_login.sign_in(db, str(data.email), data.password)      # temporary read-only support sign-in
    _require_real_sign_in_address(str(data.email))

    # M5: no organization is known until the address and password are matched - the lookup reads across organizations,
    # and from the moment ONE account is resolved the request acts as that account (privacy_ctx.identified_as)
    # wrong passwords are counted per account (app/core/privacy/throttle.py), not only per IP
    from app.core.privacy import throttle
    with privacy_ctx.system_context(reason="sign-in: the accounts this address holds, in any organization"):
        throttle.check(db, "login", str(data.email))
        matches = identity.password_matches(db, data.email, data.password)
        if getattr(data, "organization_id", None) is not None or getattr(data, "organization_code", None):
            matches = identity.narrow_to_organization(db, matches, data.organization_id, data.organization_code)
        if not matches:
            throttle.record_failure(db, "login", str(data.email))
        else:
            throttle.record_success(db, "login", str(data.email))
        employee, choices = identity.resolve_sign_in(db, matches)
        if employee is None:
            return identity.selection_response(db, str(data.email), choices)
    privacy_ctx.identified_as(employee)
    return issue_login(db, employee, mfa_code=getattr(data, "mfa_code", None))


def login_selected_organization(db: Session, selection_token: str, organization_id: Optional[int],
                                mfa_code: Optional[str] = None) -> dict:
    """Second step of a sign-in whose address has accounts in several organizations: tokens for the ONE account chosen.
    Every rule of a normal sign-in still applies (issue_login), including the platform second factor."""
    with privacy_ctx.system_context(reason="sign-in: the account chosen from this address's organizations"):
        employee = identity.account_from_selection(db, selection_token, organization_id)
    privacy_ctx.identified_as(employee)
    result = issue_login(db, employee, mfa_code=mfa_code)          # MFA_REQUIRED etc. raise here: the token stays usable
    payload = identity.open_selection(selection_token)
    if not identity.spend_selection(payload["jti"], float(payload["exp"])):
        raise UnauthorizedException(identity.SELECTION_EXPIRED_MESSAGE)   # used at the same moment elsewhere: no tokens here
    return result


def issue_login(db: Session, employee: Employee, mfa_code: Optional[str] = None, mfa_verified_at: Optional[int] = None) -> dict:
    """Everything that must be true before someone may sign in (their organization, its evaluation, their account), then
    the tokens. Shared by the password sign-in and Sign in with Google, so both obey the same rules.

    Organization state comes from the cached org-access decision (app/core/org_access.py):
    one query for the employee, zero for the org on a cache hit."""
    from app.core import org_access
    from app.config import settings

    _require_real_sign_in_address(employee.email)       # an older account saved with a placeholder address can no longer sign in

    # Self-serve workspace registrations must prove the admin inbox before
    # activating the workspace. Employee accounts added by HR may sign in with
    # their issued credentials while their confirmation link remains available.
    if (settings.REQUIRE_EMAIL_VERIFICATION and not employee.email_verified
            and employee.organization_id is not None and employee.role == UserRole.ADMIN):
        raise ZoikoException(
            403,
            EMAIL_NOT_VERIFIED_CODE,
            "Please confirm your email address before signing in. Request a new confirmation link if needed.",
        )

    if employee.organization_id:
        oa = org_access.get_org_access(db, employee.organization_id)
        # A deleted organization is invisible to normal queries, so check it explicitly
        # and tell the user why, instead of a generic "invalid credentials".
        if oa.deleted:
            from app.modules.super_admin import organization_service
            raise UnauthorizedException(organization_service.DELETED_ORG_MESSAGE)

        if oa.status == "pending":
            raise UnauthorizedException(
                "Your organization registration is awaiting Super Admin approval. "
                "You will be able to sign in after approval."
            )
        elif oa.status == "rejected":
            reason = f" Reason: {oa.rejection_reason}" if oa.rejection_reason else ""
            raise UnauthorizedException(
                f"Your organization registration has been rejected.{reason}"
            )
        elif oa.status == "suspended":
            raise UnauthorizedException(
                "Your organization has been suspended. Please contact support."
            )
        elif oa.status == "deactivated":
            raise UnauthorizedException(
                "Your organization has been deactivated. Please contact support."
            )

        # Evaluation access gate: blocks login when the org's evaluation
        # was ended (manually or expired) and no paying subscription is
        # active — catches evaluations the super admin "End"-ed directly.
        if oa.status in ("active", "approved"):
            # An admin may still sign in to pay (Billing & Plan only); everyone else is told why access stopped.
            if org_access.billing_block_applies(oa, employee.role):
                raise UnauthorizedException(oa.evaluation_block_reason)

    if not employee.is_active:
        raise UnauthorizedException("Your account has been deactivated.")

    if employee.status == EmployeeStatus.DEACTIVATED:
        raise UnauthorizedException("Your account has been deactivated.")

    org_code = None
    if employee.organization_id:
        oa_code = org_access.get_org_access(db, employee.organization_id)
        org_code = oa_code.organization_code

    claims = {
        "sub":  employee.email,
        "role": employee.role.value,
        "id":   employee.id,
        "organization_id": employee.organization_id,
        "organization_code": org_code,
        "aud": "zoiko-hr",
    }
    access_ttl, refresh_ttl = None, timedelta(days=7)
    if employee.role == UserRole.SUPER_ADMIN:
        # A platform session (ZHR-PRIV-001 B02, B04): a second factor at sign-in, a short access token (the idle timeout: the client
        # must refresh to keep going), and a refresh token that cannot outlive the maximum session length.
        from app.config import settings as _s
        from app.core.privacy import mfa
        mfa_at = mfa_verified_at or mfa.gate_platform_sign_in(employee, mfa_code)
        if mfa_at:
            claims["mfa_at"] = mfa_at
            db.commit()                                              # the used time step is recorded before any token is handed out
        access_ttl = timedelta(minutes=max(int(_s.PLATFORM_IDLE_TIMEOUT_MINUTES), 1))
        refresh_ttl = timedelta(hours=max(int(_s.PLATFORM_SESSION_MAX_HOURS), 1))
    # Employee BUG-6: two-factor sign-in for organisation accounts was removed; only platform accounts (above) use one.

    # One session per sign-in (app/core/privacy/sessions.py): its id is in both tokens, so logout or a reused refresh
    # token ends both at once. The refresh token is single-use; /auth/refresh hands out the next one.
    from app.core.privacy import sessions as _sessions
    if employee.role == UserRole.SUPER_ADMIN:
        session_max = refresh_ttl                        # a platform session never outlives its maximum length
    else:
        refresh_ttl, session_max = _sessions.refresh_idle(), _sessions.session_max_age()
    session_row = _sessions.start_session(db, employee, max_age=session_max)
    db.commit()
    claims["sid"] = session_row.id
    token = create_access_token(data=claims, expires_delta=access_ttl)

    refresh_token = create_access_token(
        data={"sub": employee.email, "id": employee.id, "organization_id": employee.organization_id, "aud": "zoiko-hr",
              "typ": "refresh", "sid": session_row.id, "jti": session_row.refresh_jti},
        expires_delta=refresh_ttl,
    )

    # Serialize employee object using Pydantic schema
    from app.modules.employee.schema import EmployeeResponse
    emp_data = EmployeeResponse.model_validate(employee).model_dump()
    # The standalone HR platform exposes a single product module.
    emp_data["products"] = ["hr"]
    if employee.organization_id:
        from app.modules.hr.models import Organization
        from app.core import regions
        org = db.query(Organization).filter(Organization.id == employee.organization_id).first()
        if org:
            emp_data["organization_country"] = org.country
            effective_country = employee.country or employee.work_country or org.country
            emp_data["currency"] = org.currency or regions.currency_for(effective_country, "USD")
            if not emp_data.get("work_country") and effective_country:
                emp_data["work_country"] = regions.country_code(effective_country)
    employee_serialized = EmployeeResponse.model_validate(emp_data)

    return {
        "access_token": token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "employee": employee_serialized,
    }


# TODO: This function is duplicated in hr/service.py.  Changes here must be
# mirrored there, or the two copies should be consolidated into one.
REGISTRATION_OTP_TTL_MINUTES = 10


def generate_and_send_registration_otp(db: Session, registered_email: str, org_name: Optional[str] = None) -> dict:
    from app.core.email_quality import check_real_email
    clean_email = check_real_email(registered_email, label="Registered email").strip().lower()

    # Generate 6-digit cryptographically secure OTP
    otp = f"{secrets.randbelow(900000) + 100000:06d}"
    token_hash = _token_hash(f"{clean_email}:{otp}")
    now = datetime.utcnow()
    expires_at = now + timedelta(minutes=REGISTRATION_OTP_TTL_MINUTES)

    # Invalidate any existing unused OTPs for this email
    _revoke_outstanding_tokens(db, clean_email, SecurityActionPurpose.ORG_REGISTRATION_OTP)

    token = SecurityActionToken(
        email=clean_email,
        organization_id=None,
        purpose=SecurityActionPurpose.ORG_REGISTRATION_OTP,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(token)
    db.commit()

    # Dispatch email
    from app.services import email_service
    email_service.send_org_registration_otp_email(
        email=clean_email,
        org_name=org_name or "your organization",
        otp=otp,
        ttl_minutes=REGISTRATION_OTP_TTL_MINUTES,
        db=db,
    )

    return {
        "success": True,
        "message": f"Verification code sent to {clean_email}.",
        "expires_in_seconds": REGISTRATION_OTP_TTL_MINUTES * 60,
    }


def verify_registration_otp(db: Session, registered_email: str, otp: str, consume: bool = False) -> bool:
    if not registered_email or not otp:
        return False
    clean_email = registered_email.strip().lower()
    # a 6-digit code: wrong guesses are counted per address, and a locked address's code is voided (throttle.py)
    from app.core.privacy import throttle
    throttle.check(db, "otp", clean_email)
    ok = _verify_registration_otp(db, clean_email, otp, consume)
    if ok:
        throttle.record_success(db, "otp", clean_email)
    elif throttle.record_failure(db, "otp", clean_email):
        _revoke_outstanding_tokens(db, clean_email, SecurityActionPurpose.ORG_REGISTRATION_OTP)
        db.commit()
    return ok


def _verify_registration_otp(db: Session, clean_email: str, otp: str, consume: bool) -> bool:
    clean_otp = str(otp).strip()
    token_hash = _token_hash(f"{clean_email}:{clean_otp}")
    now = datetime.utcnow()

    if consume:
        row = db.execute(
            text(
                """
                UPDATE security_action_tokens
                SET used_at = :now
                WHERE token_hash = :hash
                  AND purpose = :purpose
                  AND email = :email
                  AND used_at IS NULL
                  AND expires_at > :now
                RETURNING id, email
                """
            ),
            {
                "hash": token_hash,
                "purpose": SecurityActionPurpose.ORG_REGISTRATION_OTP.name,
                "email": clean_email,
                "now": now,
            },
        ).fetchone()
        if row:
            db.commit()
            return True
        return False
    else:
        row = db.execute(
            text(
                """
                SELECT id FROM security_action_tokens
                WHERE token_hash = :hash
                  AND purpose = :purpose
                  AND email = :email
                  AND used_at IS NULL
                  AND expires_at > :now
                """
            ),
            {
                "hash": token_hash,
                "purpose": SecurityActionPurpose.ORG_REGISTRATION_OTP.name,
                "email": clean_email,
                "now": now,
            },
        ).fetchone()
        return row is not None


DEFAULT_EVALUATION_DAYS = 14


def register_enterprise(db: Session, data: RegisterRequest) -> dict:
    from app.modules.employee import google_auth

    google_proof_valid = bool(
        data.google_proof and google_auth.signup_proof_matches(data.google_proof, data.email)
    )
    google_confirms_registered_email = bool(
        google_proof_valid
        and data.registered_email
        and data.registered_email.strip().casefold() == data.email.strip().casefold()
    )

    if data.registered_email and not google_confirms_registered_email:
        if not data.otp or not str(data.otp).strip():
            raise BadRequestException("Verification code (OTP) is required for the organization's registered email.")
        if not verify_registration_otp(db, data.registered_email, data.otp, consume=True):
            raise BadRequestException("Invalid or expired verification code. Please check your code or request a new one.")

    # E-mail identity is per organization, and this organization is new, so an address already used in ANOTHER organization is
    # fine: this registration gets its own account (own password, role, status). Only a platform account's address is
    # refused, so a platform administrator's sign-in never becomes ambiguous. Checked BEFORE anything is written, so a refusal
    # can never leave an organization behind without its admin.
    from app.core.code_generation import generate_organization_code, generate_uuid, generate_employee_code

    # M5: until the organization exists the request has no organization: the address and the codes are checked across
    # every organization, the organization is created, and from then on the request acts as that new organization.
    with privacy_ctx.system_context(reason="registration: address and organization codes are unique across organizations"):
        identity.ensure_email_free(db, data.email, None)
        admin_email = identity.normalize_email(data.email)

        org_code = generate_organization_code(data.organization, db)
        org_uuid = generate_uuid()

        # Also ensure legacy `code` is set (backward compat)
        legacy_code = data.organization[:50].upper().replace(" ", "_")
        suffix = 1
        while db.query(Organization).filter(Organization.organization_code == legacy_code).execution_options(include_deleted=True).first():
            legacy_code = f"{data.organization[:45].upper().replace(' ', '_')}_{suffix}"
            suffix += 1

    from app.core.regions import currency_for, country_code as _cc
    _emp_work_country = _cc(data.country)

    org = Organization(
        name=data.organization,
        code=legacy_code,
        uuid=org_uuid,
        organization_code=org_code,
        organization_name=data.organization,
        status=OrganizationStatus.ACTIVE,
        is_active=True,
        address=data.address,
        city=data.city,
        state=data.state,
        country=data.country,
        currency=currency_for(data.country, "USD"),
        timezone=data.timezone or "UTC",
        industry=data.industry,
        org_type=data.org_type,
        phone=data.phone,
        tax_number=data.tax_number,
        registered_email=data.registered_email,
        employee_id_prefix=derive_employee_id_prefix(data.organization),
    )
    with privacy_ctx.system_context(reason="registration: the new organization is created before anyone can act for it"):
        db.add(org)
        db.commit()
        db.refresh(org)
    privacy_ctx.identified_as(organization_id=org.id)
    emit_event(db, "organization.created", {"id": org.id, "name": org.name, "code": org.organization_code}, org.id)
    from app.modules.hr.documents.hooks import on_organization_created   # document categories + automation rules
    on_organization_created(db, org.id)
    try:                                             # every organisation has its (empty) Company Profile in Settings
        from app.modules.hr import company_profile
        company_profile.ensure_profile(db, org.id)
    except Exception:
        db.rollback()
        logger.exception("company profile could not be created for new organisation %s", org.id)
    try:                                             # its onboarding documents start from its country's starter set
        from app.modules.hr import onboarding_starter_sets
        onboarding_starter_sets.mark_new_organisation(db, org.id, getattr(org, "country", None))
    except Exception:
        db.rollback()
        logger.exception("onboarding starter set could not be recorded for new organisation %s", org.id)

    dept_code = f"MGMT_{org.id}"
    dept_department_code = f"{org_code}DEP001"
    dept = Department(name="Management", code=dept_code, department_code=dept_department_code, description="Company management", organization_id=org.id)
    db.add(dept)
    db.commit()
    db.refresh(dept)

    name_parts = data.name.strip().split(" ", 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else "Admin"

    employee_code = generate_employee_code(db, organization_id=org.id)

    employee = Employee(
        email=admin_email,
        hashed_password=hash_password(data.password),
        role=UserRole.ADMIN,
        is_active=True,
        first_name=first_name,
        last_name=last_name,
        phone="",
        employee_code=employee_code,
        job_title="System Administrator",
        employment_type=EmploymentType.FULL_TIME,
        status=EmployeeStatus.ACTIVE,
        date_of_joining=date.today(),
        department_id=dept.id,
        organization_id=org.id,
        country=data.country,
        work_country=_emp_work_country,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    privacy_ctx.identified_as(employee)                # the new organization's first administrator
    if google_proof_valid:
        employee.email_verified = True             # Google has already confirmed this person controls the address
        employee.email_verified_at = datetime.utcnow()
        db.commit()
    else:
        begin_email_verification(db, employee)    # the new organization admin confirms the address before signing in

    from app.modules.billing import service as billing_service
    from app.modules.billing.models import DataClassification, BillingAuditAction

    evaluation = billing_service.start_evaluation(
        db,
        organization_id=org.id,
        evaluation_ends_at=datetime.utcnow() + timedelta(days=DEFAULT_EVALUATION_DAYS),
        approved_package_scope=data.plan_code,
        data_classification=DataClassification.SYNTHETIC,
        conversion_owner=data.email,
    )

    billing_service.log_billing_audit(
        db,
        actor=employee,
        organization_id=org.id,
        action=BillingAuditAction.EVALUATION_STARTED,
        entity_type="OrganizationEvaluation",
        entity_id=evaluation.id,
        before=None,
        after={
            "evaluation_ends_at": evaluation.evaluation_ends_at.isoformat(),
            "plan_code": data.plan_code,
        },
        reason="Self-serve registration",
    )

    from app.modules.super_admin.models import AuditLog, AuditAction, Notification
    audit = AuditLog(
        action=AuditAction.CREATE,
        entity_type="Organization",
        entity_id=org.id,
        performed_by=employee.id,
        performed_by_email=employee.email,
        details={
            "organization": org.name,
            "code": org.code,
            "status": org.status.value,
            "evaluation_id": evaluation.id,
            "plan_code": data.plan_code,
        },
    )
    db.add(audit)

    notification = Notification(
        title="New Organization Signed Up",
        message=f"Organization '{org.name}' signed up and started a {data.plan_code} evaluation. It is active immediately — no action needed.",
        notification_type="org_registration",
        priority="high",
        # Internal Super Admin event: target_org_id / target_user_id mean "the org this
        # is ABOUT", not recipients. "system" keeps it out of every recipient inbox
        # (the column default, "all", would broadcast it to the whole platform).
        target_type="system",
        target_org_id=org.id,
        target_user_id=employee.id,
    )
    db.add(notification)

    db.commit()

    # Send registration confirmation email (non-blocking)
    from app.services.email_service import send_registration_received
    try:
        send_registration_received(data.email, org.name, db=db, organization_id=org.id)
    except Exception as e:
        logger.warning(f"[email] Failed to send registration email to admin {data.email}: {e}")

    if data.registered_email and data.registered_email != data.email:
        try:
            send_registration_received(data.registered_email, org.name, db=db, organization_id=org.id)
        except Exception as e:
            logger.warning(f"[email] Failed to send registration email to {data.registered_email}: {e}")

    # Notify every Super Admin about the new organization (non-blocking)
    try:
        from app.services.email_service import send_new_organization_created
        from app.config import settings
        with privacy_ctx.system_context(reason="registration: the platform administrators to tell"):
            super_admins = db.query(Employee).filter(Employee.role == UserRole.SUPER_ADMIN).all()
        management_url = (
            f"{settings.FRONTEND_URL.rstrip('/')}/super-admin/organizations/{org.id}"
        )
        created_local, created_zone = _local_event_time(db, employee)     # the organization's own time, named by its zone
        for sa in super_admins:
            send_new_organization_created(
                email=sa.email,
                recipient_first_name=sa.first_name or "there",
                organization_name=org.name,
                created_at_local=created_local,
                timezone=created_zone,
                creator_name=_full_name(employee),
                management_url=management_url,
                db=db,
            )
    except Exception as e:
        logger.warning(f"[email] Failed to notify super admins about organization {org.name}: {e}")

    # Commercial quotation: email the registrant a quote for the selected
    # plan with an Accept/Reject link. Accepting notifies the registrant +
    # every Super Admin and sends an invoice (see quotation_service.py).
    # Never blocks registration itself — logs and continues on failure.
    from app.modules.billing import quotation_service
    quotation_service.create_and_send_quotation(
        db,
        organization=org,
        plan_code=data.plan_code,
        billing_cycle=data.billing_cycle,
        recipient_email=data.email,
        recipient_name=_full_name(employee),
    )

    return {
        "message": (
            "Evaluation workspace requested. It is not a paid subscription "
            "and will expire on the date shown unless approved and converted "
            "by your account team."
        ),
        "organization_id": org.id,
        "organization_name": org.name,
        "evaluation_ends_at": evaluation.evaluation_ends_at.isoformat(),
        "plan_code": data.plan_code,
    }


def change_password(
    db: Session,
    employee_id: int,
    current_password: str,
    new_password: str,
) -> dict:
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if not employee:
        raise NotFoundException("Employee", employee_id)

    if not verify_password(current_password, employee.hashed_password):
        raise UnauthorizedException("Current password is incorrect.")

    validate_password_policy(new_password)
    if verify_password(new_password, employee.hashed_password):
        raise BadRequestException("Your new password must be different from the current one.")

    employee.hashed_password = hash_password(new_password)
    employee.must_change_password = False
    db.commit()
    db.refresh(employee)

    if employee.role == UserRole.ADMIN:
        _notify_email(
            "send_org_admin_password_changed_email",
            email=employee.email,
            first_name=employee.first_name or _full_name(employee),
            event_time_local=_local_event_time(db, employee)[0],
            timezone=_local_event_time(db, employee)[1],
            organization_id=employee.organization_id,
            db=db,
        )

    return {"message": "Password changed successfully."}


# ═══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT SERVICE (Organization Admin)
# ═══════════════════════════════════════════════════════════════════════════════

def role_str(role) -> str:
    return getattr(role, "value", str(role))


_IMPORT_PLAIN_FIELDS = (
    "date_of_birth", "confirmation_date", "gender", "work_email", "personal_email", "company", "business_unit",
    "division", "team", "current_address", "permanent_address", "address", "city", "state", "country", "pincode",
    "basic_salary", "ctc",
)


def _clean(value):
    value = value.strip() if isinstance(value, str) else value
    return value if value not in ("", None) else None


def _team_for(db: Session, organization_id: int, name, department_id=None) -> Optional[int]:
    """The organization's team of that name, created when missing (as an import does for departments and positions)."""
    from app.modules.hr import org_structure
    from app.modules.hr.models import Team
    name = org_structure.clean(name)[:200]
    if not name:
        return None
    team = next((t for t in db.query(Team).filter(Team.organization_id == organization_id)
                 if org_structure.key(t.name) == org_structure.key(name)), None)
    if team is None:
        team = Team(organization_id=organization_id, name=name, department_id=department_id, is_active=True)
        db.add(team)
        db.flush()
    return team.id


def _import_style_fields(db: Session, data, organization_id, created_by=None) -> dict:
    """Employee columns for the extra fields a bulk import also accepts. Department and
    designation are matched by name (case-insensitive) within the organization and
    created when missing, exactly as the import does."""
    out = {}
    for name in _IMPORT_PLAIN_FIELDS:
        value = _clean(getattr(data, name, None))
        if value is not None:
            out[name] = value
    if data.confirmation_date is None:
        out.pop("confirmation_date", None)

    dept_name = _clean(data.department_name)
    if dept_name and organization_id:
        dept = db.query(Department).filter(Department.name.ilike(dept_name),
                                           Department.organization_id == organization_id).first()
        if dept is None:
            dept = Department(
                name=dept_name,
                code="DEPT" + hashlib.md5(f"{dept_name}_{organization_id}".encode()).hexdigest()[:6].upper(),
                description="Created when adding a user", organization_id=organization_id,
            )
            db.add(dept)
            db.flush()
        out["department_id"] = dept.id
    if out.get("team") and organization_id:
        out["team_id"] = _team_for(db, organization_id, out["team"], out.get("department_id"))
    desig_name = _clean(data.designation_name)
    if desig_name and organization_id:
        desig = db.query(Designation).filter(Designation.title.ilike(desig_name),
                                             Designation.organization_id == organization_id).first()
        if desig is None:
            desig = Designation(title=desig_name, department_name=dept_name, organization_id=organization_id,
                                source="user_form", created_by=created_by)
            db.add(desig)
            db.flush()
        out["designation_id"] = desig.id

    profile = {k: _clean(getattr(data, k, None)) for k in ("pan_number", "uan_number", "bank_account", "bank_ifsc")}
    out["_profile"] = {k: v for k, v in profile.items() if v}
    return out


def _person_snapshot(db: Session, user: Employee) -> dict:
    """The stored values of every field the person-field rules cover (employee columns and the statutory profile)."""
    from app.core import field_rules
    profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == user.id).first()
    snap = {}
    for field in field_rules.EMPLOYEE_FIELDS:
        if field in ("pan_number", "uan_number", "bank_account", "bank_ifsc"):
            snap[field] = getattr(profile, field, None) if profile is not None else None
        elif field == "department_name":
            snap[field] = getattr(getattr(user, "department", None), "name", None)
        elif field == "designation_name":
            snap[field] = getattr(getattr(user, "designation", None), "title", None)
        else:
            snap[field] = getattr(user, field, None)
    return snap


EARLIEST_JOINING_YEAR = 1950        # HR Admin BUG-8/9: no one joined in 1000 or 1800
JOINING_YEARS_AHEAD = 1             # an offer may start next year, not in 3000


def _employment_problems(data, stored_joining=None, stored=None) -> dict:
    """{field: message} for dates and amounts the text rules do not cover: a believable joining date, a confirmation
    date on or after joining (and within the same limits), and no negative pay. The same rules as the Add Employee forms."""
    from datetime import date as _date
    problems = {}
    today = _date.today()
    latest = _date(today.year + JOINING_YEARS_AHEAD, 12, 31)

    def _in_range(value, label):
        if value is None:
            return None
        if value.year < EARLIEST_JOINING_YEAR:
            return f"{label} cannot be before {EARLIEST_JOINING_YEAR}."
        if value > latest:
            return f"{label} cannot be after {latest.strftime('%d %b %Y')}."
        return None

    stored = stored or {}
    # an edit re-checks only what it changes, so an old record can still be saved
    changed = lambda f: getattr(data, f, None) != stored.get(f)
    joining = getattr(data, "date_of_joining", None) if changed("date_of_joining") else None
    confirmation = getattr(data, "confirmation_date", None) if changed("confirmation_date") else None
    if (msg := _in_range(joining, "Joining date")):
        problems["date_of_joining"] = msg
    if (msg := _in_range(confirmation, "Confirmation date")):
        problems["confirmation_date"] = msg
    start = joining or stored_joining
    if confirmation and start and "confirmation_date" not in problems and confirmation < start:
        problems["confirmation_date"] = "Confirmation date cannot be before the joining date."
    for field, label in (("basic_salary", "Basic salary"), ("ctc", "CTC")):
        value = getattr(data, field, None)
        if value is not None and changed(field) and value < 0:
            problems[field] = f"{label} cannot be negative."
    return problems


def _check_person_fields(data, previous: Optional[dict] = None, extra_errors: Optional[dict] = None,
                         stored_joining=None, stored_employment: Optional[dict] = None) -> None:
    """Runs the shared field rules (app/core/field_rules.py) over a create / update request, writes the cleaned values back
    (trimmed names, E.164 phone, canonical country, upper-case IDs) and answers 422 with one message per field (together
    with any `extra_errors` the caller found, so the person sees every problem at once)."""
    from app.core import field_rules
    values = {k: v for k, v in data.model_dump(exclude_unset=previous is not None).items()
              if k in field_rules.EMPLOYEE_FIELDS and v not in (None, "")}
    cleaned, errors = field_rules.validate_record(values, field_rules.EMPLOYEE_FIELDS, previous=previous, check_mail_domain=True)
    field_rules.raise_if_errors({**(extra_errors or {}), **_employment_problems(data, stored_joining, stored_employment), **errors})
    for field, value in cleaned.items():
        setattr(data, field, value)


def create_organization_user(
    db: Session,
    data: "UserCreateRequest",
    organization_id: int,
    created_by_id: int,
    actor=None,
) -> Employee:
    """Invite a user into an organization and record the invite for the feed."""
    _check_person_fields(data)                 # B16-B38: the same rules as the form, enforced even when the form is bypassed
    try:
        # unique within THIS organization only: the same person may also work in another organization
        identity.ensure_email_free(db, data.email, organization_id)

        temp_password = _generate_temp_password()
        role = data.role

        from app.core.code_generation import generate_employee_code
        new_employee_code = generate_employee_code(db, organization_id=organization_id)

        extra = _import_style_fields(db, data, organization_id, created_by=created_by_id)
        profile_fields = extra.pop("_profile", {})
        from app.modules.billing import country_policy
        country_policy.check_country(db, organization_id, extra.get("country"))
        status = EmployeeStatus(data.status) if data.status else EmployeeStatus.ACTIVE
        from app.modules.billing import seat_policy
        if seat_policy.occupies_seat(status, True):
            seat_policy.check_can_add(db, organization_id)
        employee = Employee(
            email=data.email,
            hashed_password=hash_password(temp_password),
            # the password was generated and e-mailed in clear text: it must be replaced at first sign-in
            must_change_password=True,
            employee_code=new_employee_code,
            # Platform-level users (Super Admin) have no organization, so no org-scoped employee ID.
            employee_id=_generate_employee_id(db, organization_id=organization_id) if organization_id else None,
            role=role,
            is_active=status != EmployeeStatus.INACTIVE,
            first_name=data.first_name,
            last_name=data.last_name,
            phone=data.phone or "",
            job_title=data.job_title or _role_to_default_title(role),
            employment_type=data.employment_type or EmploymentType.FULL_TIME,
            status=status,
            date_of_joining=data.date_of_joining or date.today(),
            organization_id=organization_id,
            created_by=created_by_id,
            **extra,
        )
        db.add(employee)
        db.flush()
        if profile_fields and organization_id:
            db.add(EmployeeProfile(employee_id=employee.id, organization_id=organization_id, **profile_fields))
        db.commit()
        db.refresh(employee)
        emit_event(db, "user.created", {"id": employee.id, "email": employee.email, "role": role_str(role)}, organization_id)
        from app.modules.hr.documents.hooks import on_employee_created
        on_employee_created(db, employee)
        _record(
            db, "employee.invited", actor or created_by_id, organization_id,
            entity_type="Employee", entity_id=employee.id,
            target_name=_full_name(employee), target_code=employee.employee_code,
            changes=[{"field": "role", "label": "Role", "before": None,
                      "after": role_str(role)},
                     {"field": "email", "label": "Email", "before": None,
                      "after": employee.email}],
            details={"invite_link_sent": role in (UserRole.ADMIN, UserRole.SUPER_ADMIN)},
        )

        if role in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
            raw_token, expires_at = _issue_action_token(db, employee.email, employee.organization_id,
                                                        SecurityActionPurpose.INVITE, ttl_hours=FIRST_PASSWORD_TTL_HOURS)
            db.commit()
            inviter = db.query(Employee).filter(Employee.id == created_by_id).first() if created_by_id else None
            inviter_name = _full_name(inviter) if inviter else ""
            _notify_email(
                "send_org_admin_invite_email",
                email=employee.email,
                first_name=employee.first_name or _full_name(employee),
                inviter_name=inviter_name,
                workspace_name=_org_workspace_name(db, employee.organization_id),
                expires_at_local=_format_token_datetime(expires_at),
                timezone=TOKEN_TIMEZONE,
                action_url=_action_link(SecurityActionPurpose.INVITE, raw_token),
                organization_id=employee.organization_id,
                db=db,
            )
        else:
            send_first_sign_in_email(db, employee, temp_password)

        return employee, temp_password
    except Exception as exc:
        if identity.is_duplicate_email_error(exc):          # a simultaneous add won the race: the database refused this one
            db.rollback()
            exc = identity.duplicate_email_exception(organization_id)
        _record_failure("employee.invited", db, actor or created_by_id,
                        organization_id, exc, target_name=data.email)
        if isinstance(exc, ZoikoException):
            raise exc
        raise


def get_organization_users(
    db: Session,
    organization_id: int,
    search: Optional[str] = None,
    role: Optional[UserRole] = None,
    status: Optional[str] = None,
    page: int = 1,
    per_page: int = 20,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(Employee).filter(Employee.organization_id == organization_id)

    if search:
        term = f"%{search}%"
        query = query.filter(
            (Employee.first_name.ilike(term)) |
            (name_like(term)) |
            (Employee.email.ilike(term)) |
            (Employee.employee_id.ilike(term)) |
            (Employee.employee_code.ilike(term))
        )

    if role:
        query = query.filter(Employee.role == role)

    if status:
        if status == "active":
            query = query.filter(Employee.is_active == True)
        elif status == "inactive":
            query = query.filter(Employee.is_active == False)

    total = query.count()
    users = query.options(joinedload(Employee.department), joinedload(Employee.designation)).order_by(Employee.created_at.desc()).offset(
        (page - 1) * per_page
    ).limit(per_page).all()

    return {"total": total, "page": page, "per_page": per_page, "items": users}


def get_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    query = db.query(Employee).filter(Employee.id == user_id)
    if not skip_org_filter:
        query = query.filter(Employee.organization_id == organization_id)
    user = query.first()
    if not user:
        raise NotFoundException("User", user_id)
    user._profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == user.id).first()
    return user


def update_organization_user(
    db: Session,
    user_id: int,
    data: "UserUpdateRequest",
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    old_role = user.role
    # B16-B38: only a value that is being changed is checked, so a record whose stored details predate these rules can
    # still have its other details saved.
    _check_person_fields(data, previous=_person_snapshot(db, user))
    update_data = data.model_dump(exclude_unset=True)

    # Simple account/employee columns handled directly.
    for field in ("first_name", "last_name", "phone", "role", "job_title", "is_active"):
        if field in update_data and update_data[field] is not None:
            setattr(user, field, update_data[field])

    if update_data.get("employment_type") is not None:
        user.employment_type = update_data["employment_type"]
    if update_data.get("status") is not None:
        user.status = EmployeeStatus(update_data["status"])
        user.is_active = user.status != EmployeeStatus.INACTIVE

    # Extra import-style fields (plain columns plus department/designation by name), same as create.
    extra = _import_style_fields(db, data, user.organization_id, created_by=updated_by_id)
    profile_fields = extra.pop("_profile", {})
    if extra.get("country"):
        from app.modules.billing import country_policy
        country_policy.check_country(db, user.organization_id, extra["country"], previous=user.country)
    for field, value in extra.items():
        setattr(user, field, value)

    if profile_fields:
        profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == user.id).first()
        if profile is None:
            profile = EmployeeProfile(
                employee_id=user.id,
                organization_id=user.organization_id,
                **profile_fields,
            )
            db.add(profile)
        else:
            for field, value in profile_fields.items():
                setattr(profile, field, value)

    user.updated_by = updated_by_id
    if "role" in update_data and user.role != old_role:
        from app.core.privacy.sessions import revoke_all_sessions
        revoke_all_sessions(user)            # ZHR-PRIV-001 B04: a changed role is a new session: tokens carrying the old role stop working
    db.commit()
    db.refresh(user)
    user._profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == user.id).first()

    if "role" in update_data and user.role != old_role:
        if old_role == UserRole.ADMIN or user.role == UserRole.ADMIN:
            _notify_email(
                "send_org_admin_access_changed_email",
                email=user.email,
                first_name=user.first_name or _full_name(user),
                workspace_name=_org_workspace_name(db, user.organization_id),
                effective_date_local=date.today().strftime("%b %d, %Y"),
                organization_id=user.organization_id,
                db=db,
            )

    return user


def deactivate_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    user.is_active = False
    user.status = EmployeeStatus.INACTIVE
    user.updated_by = updated_by_id
    from app.core.privacy.sessions import revoke_all_sessions
    revoke_all_sessions(user)            # ZHR-PRIV-001 B04: leaving or being locked out ends every session at once
    db.commit()
    db.refresh(user)

    if user.role == UserRole.ADMIN:
        _notify_email(
            "send_org_admin_access_removed_email",
            email=user.email,
            first_name=user.first_name or _full_name(user),
            workspace_name=_org_workspace_name(db, user.organization_id),
            effective_date_local=date.today().strftime("%b %d, %Y"),
            organization_id=organization_id,
            db=db,
        )
    else:
        _notify_email(
            "send_employee_account_status_email",
            email=user.email,
            employee_name=_full_name(user),
            status="deactivated",
            organization_id=organization_id,
            db=db,
        )

    return user


def activate_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    from app.modules.billing import seat_policy
    if not seat_policy.occupies_seat(user.status, user.is_active):
        seat_policy.check_can_add(db, user.organization_id)
    # A Pending account that has never had a working password (the account a new hire gets when they accept their offer)
    # is switched on here, by the admin, and only here: it gets its first temporary password and the welcome e-mail.
    status_value = getattr(user.status, "value", user.status)
    first_activation = status_value == EmployeeStatus.PENDING.value and not user.is_active and user.password_changed_at is None
    temp_password = None
    if first_activation:
        temp_password = _generate_temp_password()
        user.hashed_password = hash_password(temp_password)
        user.must_change_password = True
    user.is_active = True
    user.status = EmployeeStatus.ACTIVE
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)

    if first_activation:
        # The temporary password is never shown to anyone: the welcome e-mail carries a single-use "Set your password" link
        # (an invitation link, valid FIRST_PASSWORD_TTL_HOURS), so the new employee chooses their own and can sign in straight away.
        from app.modules.hr.service import _send_welcome_email
        set_password_url = expires_local = None
        try:
            raw_token, expires_at = _issue_action_token(db, user.email, user.organization_id,
                                                        SecurityActionPurpose.INVITE, ttl_hours=FIRST_PASSWORD_TTL_HOURS)
            db.commit()
            set_password_url = _action_link(SecurityActionPurpose.INVITE, raw_token)
            when, zone = _local_event_time(db, user, expires_at)
            expires_local = f"{when} {zone}"
        except Exception:
            db.rollback()
            logger.exception("could not create the set-password link for %s", user.id)
        _send_welcome_email(db, user, temp_password, set_password_url=set_password_url, set_password_expires=expires_local)
    elif user.role == UserRole.ADMIN:
        _notify_email(
            "send_org_admin_account_activated_email",
            email=user.email,
            first_name=user.first_name or _full_name(user),
            workspace_name=_org_workspace_name(db, user.organization_id),
            organization_id=organization_id,
            db=db,
        )
    else:
        _notify_email(
            "send_employee_account_status_email",
            email=user.email,
            employee_name=_full_name(user),
            status="activated",
            organization_id=organization_id,
            db=db,
        )

    return user


def suspend_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    user.is_active = False
    user.status = EmployeeStatus.SUSPENDED
    user.updated_by = updated_by_id
    from app.core.privacy.sessions import revoke_all_sessions
    revoke_all_sessions(user)            # ZHR-PRIV-001 B04: leaving or being locked out ends every session at once
    db.commit()
    db.refresh(user)

    if user.role == UserRole.ADMIN:
        _notify_email(
            "send_org_admin_account_locked_email",
            email=user.email,
            first_name=user.first_name or _full_name(user),
            organization_id=organization_id,
            db=db,
        )
    else:
        _notify_email(
            "send_employee_account_status_email",
            email=user.email,
            employee_name=_full_name(user),
            status="suspended",
            organization_id=organization_id,
            db=db,
        )

    return user


def archive_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    user.is_active = False
    user.status = EmployeeStatus.ARCHIVED
    user.updated_by = updated_by_id
    from app.core.privacy.sessions import revoke_all_sessions
    revoke_all_sessions(user)            # ZHR-PRIV-001 B04: leaving or being locked out ends every session at once
    db.commit()
    db.refresh(user)

    if user.role == UserRole.ADMIN:
        _notify_email(
            "send_org_admin_access_removed_email",
            email=user.email,
            first_name=user.first_name or _full_name(user),
            workspace_name=_org_workspace_name(db, user.organization_id),
            effective_date_local=date.today().strftime("%b %d, %Y"),
            organization_id=organization_id,
            db=db,
        )
    else:
        _notify_email(
            "send_employee_account_status_email",
            email=user.email,
            employee_name=_full_name(user),
            status="archived",
            organization_id=organization_id,
            db=db,
        )

    return user


@privacy_ctx.system_function(reason="forgot password: the accounts this address holds, in any organization")
def request_password_reset(db: Session, email: str) -> dict:
    """Public forgot-password flow for any active account (admin or employee).
    Issues a single-use RESET token and emails a link. Always returns the same
    generic message whether or not the email belongs to an active account —
    never discloses account existence (no user enumeration)."""
    generic_message = (
        "If an account exists for that email, a password reset link has been sent."
    )
    # Addresses are matched the way sign-in matches them: ignoring case and stray spaces. One address can have an account in
    # several organizations, each with its own password: each active account gets its OWN e-mail, naming its organization,
    # whose link resets that account only. Nothing resets every account at once.
    accounts = [e for e in identity.sign_in_candidates(db, email) if e.is_active]
    if not accounts:
        return {"message": generic_message}

    # A link was sent a moment ago (a double click, or an impatient second request): that link is still good, so do not
    # send another. This also stops the form being used to flood someone's inbox. Same answer either way.
    issued_after = datetime.utcnow() + timedelta(minutes=RESET_TOKEN_TTL_MINUTES) - timedelta(seconds=RESET_RESEND_COOLDOWN_SECONDS)
    for employee in accounts:
        recent = (
            db.query(SecurityActionToken.id)
            .filter(
                func.lower(SecurityActionToken.email) == identity.normalize_email(employee.email),
                SecurityActionToken.organization_id.is_(None) if employee.organization_id is None
                else SecurityActionToken.organization_id == employee.organization_id,
                SecurityActionToken.purpose == SecurityActionPurpose.RESET,
                SecurityActionToken.used_at.is_(None),
                SecurityActionToken.expires_at > issued_after,
            )
            .first()
        )
        if recent:
            continue

        raw_token, expires_at = _issue_action_token(
            db, employee.email, employee.organization_id, SecurityActionPurpose.RESET
        )
        db.commit()

        _notify_email_async(
            "send_org_admin_password_reset_email",
            email=employee.email,
            first_name=employee.first_name or _full_name(employee),
            expires_at_local=_format_token_datetime(expires_at),
            timezone=TOKEN_TIMEZONE,
            action_url=_action_link(SecurityActionPurpose.RESET, raw_token),
            organization_id=employee.organization_id,
            workspace_name=_org_workspace_name(db, employee.organization_id) if len(accounts) > 1 else None,
        )
    return {"message": generic_message}


def request_own_password_reset(db: Session, employee: Employee) -> dict:
    """A signed-in user who does not remember their current password asks for a reset link. The link goes only to the
    email address on their own account, so any role (including a plain employee) can use it."""
    if not employee.is_active:
        raise BadRequestException("This account is deactivated.")
    raw_token, expires_at = _issue_action_token(db, employee.email, employee.organization_id, SecurityActionPurpose.RESET)
    db.commit()
    # Employee QA BUG-77: sent now, not queued, so "sent" is only said once the mail server has accepted it.
    from app.services import email_service
    problems: list = []
    try:
        sent = email_service.send_org_admin_password_reset_email(
            email=employee.email,
            first_name=employee.first_name or _full_name(employee),
            expires_at_local=_format_token_datetime(expires_at),
            timezone=TOKEN_TIMEZONE,
            action_url=_action_link(SecurityActionPurpose.RESET, raw_token),
            organization_id=employee.organization_id,
            error_out=problems,
        )
    except Exception:
        logger.exception("Password reset email to employee %s failed", employee.id)
        sent = False
    if not sent:
        raise ZoikoException(503, "EMAIL_NOT_SENT", "We couldn't send the reset email just now. Please try again in a few minutes, "
                                                    "or ask your HR team to reset your password.")
    return {"message": "A password reset link has been sent to the email address on your account.", "email": _mask_email(employee.email)}


def _mask_email(email: str) -> str:
    name, _, domain = (email or "").partition("@")
    return f"{name[:2]}{'*' * max(len(name) - 2, 1)}@{domain}"


def hr_recipients(db: Session, employee: Employee) -> list[Employee]:
    """The active HR admins of the person's organization; if there are none, the organization admins."""
    base = db.query(Employee).filter(Employee.organization_id == employee.organization_id, Employee.is_active == True, Employee.id != employee.id)  # noqa: E712
    people = base.filter(Employee.role == UserRole.HR_ADMIN).all()
    return people or base.filter(Employee.role == UserRole.ADMIN).all()


def contact_hr(db: Session, employee: Employee, topic: str, message: str) -> dict:
    """Email an employee's message to their HR team, with the sender's name and address so HR can answer them."""
    recipients = hr_recipients(db, employee)
    if not recipients:
        raise BadRequestException("No HR contact is set up for your organization yet. Please speak to your manager.")
    name = _full_name(employee)
    subject = f"[Employee request] {topic} - {name}"
    body = (
        f"{name} ({employee.email}) sent a message to HR from the employee portal.\n"
        f"Topic: {topic}\n"
        f"Message:\n{message}\n"
        f"Reply to {employee.email} to answer them."
    )
    for person in recipients:
        _notify_email_async("send_plain_email", to_email=person.email, subject=subject, body=body, organization_id=employee.organization_id)
    return {"message": "Your message has been sent to the HR team.", "sent_to": len(recipients)}


def reset_user_password(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
    method: str = "link",
) -> tuple[Employee, Optional[str]]:
    """Admin-initiated password reset.

    method="link": single-use, 60-minute emailed link. If the email cannot be
        sent the token is revoked and a clear 502 is raised (no dangling link).
    method="temporary": a temporary password is set (returned once); the user
        must change it at next login.
    Either way every session issued before now is invalidated.
    Returns (user, temp_password_or_None).
    """
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)

    if user.id == updated_by_id:
        raise BadRequestException(
            "You cannot reset your own password here. Use your account settings to change it."
        )
    if method not in ("link", "temporary"):
        raise BadRequestException("Reset method must be 'link' or 'temporary'.")
    if not user.is_active:
        raise BadRequestException("This account is deactivated. Reactivate it before resetting the password.")

    # Per-user rate limit, counted from the audit trail of completed resets.
    from app.modules.super_admin.models import AuditAction, AuditLog

    recent = (
        db.query(AuditLog)
        .filter(
            AuditLog.action == AuditAction.PASSWORD_RESET,
            AuditLog.entity_type == "Employee",
            AuditLog.entity_id == user.id,
            AuditLog.created_at >= datetime.utcnow() - timedelta(hours=1),
        )
        .count()
    )
    if recent >= RESET_RATE_LIMIT_PER_HOUR:
        raise ZoikoException(
            429, "RATE_LIMITED",
            "Too many password resets for this user in the last hour. Please try again later.",
        )

    if method == "link":
        raw_token, expires_at = _issue_action_token(db, user.email, user.organization_id, SecurityActionPurpose.RESET)
        db.commit()
        ok, reason = _send_email_sync(
            db, "send_org_admin_password_reset_email", user.email,
            first_name=user.first_name or _full_name(user),
            expires_at_local=_format_token_datetime(expires_at),
            timezone=TOKEN_TIMEZONE,
            action_url=_action_link(SecurityActionPurpose.RESET, raw_token),
            organization_id=user.organization_id,
        )
        if not ok:
            _revoke_outstanding_tokens(db, user.email, SecurityActionPurpose.RESET, user.organization_id)
            db.commit()
            raise ZoikoException(502, "EMAIL_SEND_FAILED", f"Email could not be sent: {reason}")
        user.updated_by = updated_by_id
        user.password_changed_at = datetime.utcnow()  # end existing sessions now
        db.commit()
        return user, None

    temp_password = _generate_temp_password()
    _revoke_outstanding_tokens(db, user.email, SecurityActionPurpose.RESET, user.organization_id)
    user.hashed_password = hash_password(temp_password)
    user.must_change_password = True
    user.password_changed_at = datetime.utcnow()
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)
    return user, temp_password


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE CRUD
# ═══════════════════════════════════════════════════════════════════════════════

def create_employee(
    db: Session,
    data: EmployeeCreate,
    organization_id: Optional[int] = None,
    actor=None,
) -> Employee:
    """Create one employee and record the action for the platform activity feed.

    ``actor`` is the Employee who asked for it (the router passes
    ``current_user``); it is what the Super Admin's Workflows page shows, so an
    add is always attributable to a person and a role.
    """
    resolved_org_id = organization_id or (data.organization_id if hasattr(data, "organization_id") else None)
    _check_person_fields(data)                 # B16-B38: the shared field rules, whatever screen or API call sent it
    try:
        if not resolved_org_id:
            raise BadRequestException("organization_id is required to create an employee")
        # unique within THIS organization only: the same person may also work in another organization
        identity.ensure_email_free(db, data.email, resolved_org_id)

        if data.department_id:
            dept = db.query(Department).filter(Department.id == data.department_id,
                                               Department.organization_id == resolved_org_id).first()
            if not dept:
                raise NotFoundException("Department", data.department_id)

        from app.core.code_generation import generate_employee_code

        employee_data = data.model_dump(exclude={"password"})
        employee_data.pop("employee_id", None)
        employee_data.pop("organization_id", None)
        if not resolved_org_id:
            raise BadRequestException("organization_id is required to create an employee")
        from app.modules.billing import country_policy
        from app.modules.hr import employment_types
        if employee_data.get("employment_type_key"):
            employment_types.apply_to_record(db, resolved_org_id, employee_data)
        country_policy.check_country(db, resolved_org_id, employee_data.get("work_country") or employee_data.get("country"))
        from app.modules.billing import seat_policy
        if seat_policy.occupies_seat(employee_data.get("status"), employee_data.get("is_active")):
            seat_policy.check_can_add(db, resolved_org_id)
        generated = not data.password
        initial_password = data.password or _generate_temp_password()
        employee = Employee(
            **employee_data,
            hashed_password=hash_password(initial_password),
            must_change_password=True if generated else False,
            employee_code=generate_employee_code(db, organization_id=resolved_org_id),
            organization_id=resolved_org_id,
        )

        db.add(employee)
        db.commit()
        db.refresh(employee)
        emit_event(db, "user.created", {"id": employee.id, "email": employee.email, "role": role_str(employee.role)}, resolved_org_id)
        from app.modules.hr.documents.hooks import on_employee_created
        on_employee_created(db, employee)

        _record_employee_added(db, actor, employee, resolved_org_id)
        if generated:
            send_first_sign_in_email(db, employee, initial_password)
            employee.temporary_password = initial_password      # not stored: shown once in the reply to whoever added them
        else:
            begin_email_verification(db, employee)
            _notify_email(
                "send_employee_welcome_email",
                email=employee.email,
                employee_name=_full_name(employee),
                first_name=employee.first_name or _full_name(employee),
                workspace_name=_org_workspace_name(db, resolved_org_id),
                temporary_password=initial_password,
                organization_id=resolved_org_id,
                db=db,
            )

        return employee
    except Exception as exc:
        if identity.is_duplicate_email_error(exc):          # a simultaneous add won the race: the database refused this one
            db.rollback()
            exc = identity.duplicate_email_exception(resolved_org_id)
        attempted = f"{data.first_name} {data.last_name}".strip()
        _record_failure("employee.added", db, actor, resolved_org_id, exc,
                        target_name=attempted or None, entity_type="Employee")
        if isinstance(exc, ZoikoException):
            raise exc
        raise


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE IMPORT
# ═══════════════════════════════════════════════════════════════════════════════

_COLUMN_MAP = {
    "employee id": "employee_id",
    "employee_id": "employee_id",
    "employee code": "employee_code",
    "employee_code": "employee_code",
    "first name": "first_name",
    "first_name": "first_name",
    "last name": "last_name",
    "last_name": "last_name",
    "email": "email",
    "password": "password",
    "phone": "phone",
    "job title": "job_title",
    "job_title": "job_title",
    "department": "department_name",
    "designation": "designation_name",
    "reporting manager": "reporting_manager",
    "reporting_manager": "reporting_manager",
    "employment type": "employment_type",
    "employment_type": "employment_type",
    "status": "status",
    "date of joining": "date_of_joining",
    "date_of_joining": "date_of_joining",
    "date of birth": "date_of_birth",
    "date_of_birth": "date_of_birth",
    "gender": "gender",
    "basic salary": "basic_salary",
    "basic_salary": "basic_salary",
    "hra": "hra",
    "hra amount": "hra",
    "hra_amount": "hra",
    "ctc": "ctc",
    "work email": "work_email",
    "work_email": "work_email",
    "personal email": "personal_email",
    "personal_email": "personal_email",
    "confirmation date": "confirmation_date",
    "confirmation_date": "confirmation_date",
    "company": "company",
    "business unit": "business_unit",
    "business_unit": "business_unit",
    "division": "division",
    "team": "team",
    "current address": "current_address",
    "current_address": "current_address",
    "permanent address": "permanent_address",
    "permanent_address": "permanent_address",
    "city": "city",
    "state": "state",
    "country": "country",
    "pincode": "pincode",
    "address": "address",
    "pan number": "pan_number",
    "pan_number": "pan_number",
    "pan": "pan_number",
    "ssn": "pan_number",
    "social security number": "pan_number",
    "national insurance number": "pan_number",
    "sin": "pan_number",
    "tfn": "pan_number",
    "emirates id": "pan_number",
    "nric": "pan_number",
    "tax id": "pan_number",
    "tax identification number": "pan_number",
    "uan": "uan_number",
    "uan number": "uan_number",
    "uan_number": "uan_number",
    "state payroll id": "uan_number",
    "payroll reference": "uan_number",
    "super reference": "uan_number",
    "bank account number": "bank_account",
    "bank account": "bank_account",
    "bank_account": "bank_account",
    "bank_account_number": "bank_account",
    "iban": "bank_account",
    "ifsc code": "bank_ifsc",
    "ifsc_code": "bank_ifsc",
    "ifsc": "bank_ifsc",
    "routing number": "bank_ifsc",
    "routing_number": "bank_ifsc",
    "routing": "bank_ifsc",
    "sort code": "bank_ifsc",
    "sort_code": "bank_ifsc",
    "bsb": "bank_ifsc",
    "transit number": "bank_ifsc",
    "transit_number": "bank_ifsc",
    "bic": "bank_ifsc",
    "swift code": "bank_ifsc",
    "currency": "currency",
}

_DATE_FIELDS = {"date_of_joining", "date_of_birth", "confirmation_date"}
_DECIMAL_FIELDS = {"basic_salary", "ctc", "hra"}
_ENUM_FIELDS = {
    "employment_type": {"full_time", "part_time", "contract", "intern", "probation"},
    "status": {"active", "inactive", "pending", "on_leave", "terminated", "resigned", "deactivated", "suspended", "locked", "archived", "password_reset_required"},
    "gender": {"male", "female", "other"},
}
_REQUIRED_FIELDS = {"first_name", "last_name", "email", "job_title", "date_of_joining"}


# Other ways people head the same columns.
_HEADER_ALIASES = {
    "firstname": "first_name", "first": "first_name", "given name": "first_name", "forename": "first_name", "fname": "first_name",
    "lastname": "last_name", "last": "last_name", "surname": "last_name", "family name": "last_name", "lname": "last_name",
    "email address": "email", "e mail": "email", "email id": "email", "emailid": "email", "mail": "email", "official email": "email",
    "login email": "email", "email login": "email", "mail id": "email",
    "phone number": "phone", "mobile": "phone", "mobile number": "phone", "contact number": "phone", "contact": "phone", "telephone": "phone", "cell": "phone",
    "designation title": "job_title", "position": "job_title", "role": "job_title", "title": "job_title", "job role": "job_title", "jobtitle": "job_title",
    "joining date": "date_of_joining", "date joined": "date_of_joining", "doj": "date_of_joining", "join date": "date_of_joining", "hire date": "date_of_joining",
    "start date": "date_of_joining", "date of hire": "date_of_joining", "dateofjoining": "date_of_joining",
    "dob": "date_of_birth", "birth date": "date_of_birth", "birthday": "date_of_birth", "dateofbirth": "date_of_birth",
    "dept": "department_name", "department name": "department_name",
    "manager": "reporting_manager", "reporting to": "reporting_manager", "reports to": "reporting_manager", "line manager": "reporting_manager",
    "employee type": "employment_type", "type": "employment_type", "employment": "employment_type",
    "salary": "basic_salary", "basic": "basic_salary", "annual ctc": "ctc", "gender sex": "gender", "sex": "gender",
    "emp id": "employee_id", "empid": "employee_id", "employee no": "employee_id", "employee number": "employee_id", "emp code": "employee_code",
    "zip": "pincode", "zip code": "pincode", "postal code": "pincode", "pin code": "pincode", "pin": "pincode",
}


def _clean_header(h) -> str:
    """A column heading reduced to plain lower-case words: no *, no (hints), no [notes], no BOM, _ - . / read as spaces."""
    text = str(h if h is not None else "").replace("\ufeff", "").replace("\xa0", " ").lower()
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    text = re.sub(r"[*:#]", " ", text)
    text = re.sub(r"[_\-./]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_CLEAN_MAP = {_clean_header(k): v for k, v in _COLUMN_MAP.items()}
_CLEAN_MAP.update({_clean_header(k): v for k, v in _HEADER_ALIASES.items()})
from app.modules.employee import import_countries as _import_countries  # noqa: E402
_import_countries.register_headers(_clean_header, _CLEAN_MAP)
for _h in ("PIN Code", "ZIP Code", "Postcode", "Postal Code", "Eircode", "CEP"):
    _CLEAN_MAP.setdefault(_clean_header(_h), "pincode")
for _h in ("Province", "Emirate", "County", "Prefecture", "Region"):
    _CLEAN_MAP.setdefault(_clean_header(_h), "state")
_KNOWN_FIELDS = set(_CLEAN_MAP.values())


def _normalise_header(h) -> str:
    cleaned = _clean_header(h)
    return _CLEAN_MAP.get(cleaned, cleaned.replace(" ", "_"))


def _header_score(cells) -> int:
    """How many of a row's cells are headings the import knows (used to find the heading row)."""
    return len({_normalise_header(c) for c in cells if c is not None and str(c).strip()} & _KNOWN_FIELDS)


_REQUIRED_LABELS = {"first_name": "First Name", "last_name": "Last Name", "email": "Email", "job_title": "Job Title", "date_of_joining": "Date of Joining"}


def _parse_date(val, row_num: int, field: str, errors: list) -> Optional[date]:
    if not val or str(val).strip() == "":
        return None
    try:
        if isinstance(val, date):
            return val
        if isinstance(val, datetime):
            return val.date()
        cleaned = str(val).strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
        # Excel serial date number
        try:
            from datetime import timedelta as td
            serial = float(cleaned)
            if 1 <= serial <= 2958465:
                return datetime(1899, 12, 30) + td(days=int(serial))
        except (ValueError, TypeError):
            pass
        errors.append({"row": row_num, "employee_id": "", "email": "", "field": field, "error": f"Invalid date for {field}: {val}"})
    except Exception:
        errors.append({"row": row_num, "employee_id": "", "email": "", "field": field, "error": f"Invalid date for {field}: {val}"})
    return None


def _parse_decimal(val, row_num: int, field: str, errors: list):
    if val is None or str(val).strip() == "":
        return None
    try:
        return Decimal(str(val).replace(",", ""))
    except Exception:
        errors.append({"row": row_num, "employee_id": "", "email": "", "field": field, "error": f"Invalid number for {field}: {val}"})
    return None


def _friendly_db_error(exc: Exception) -> str:
    """One readable line for a failed row: no SQL, no driver names."""
    text = str(exc)
    low = text.lower()
    if "employees_employee_code_key" in low:
        return "The generated employee code was already taken. Please import again."
    if "employees_email" in low or "uq_employees_organization_email" in low or ("unique" in low and "email" in low):
        return identity.DUPLICATE_EMAIL_MESSAGE
    if "unique" in low or "duplicate key" in low:
        return "This row duplicates an existing record."
    text = text.split("[SQL")[0]
    text = re.sub(r"\(psycopg2[^)]*\)\s*", "", text)
    text = re.sub(r"\(sqlite3[^)]*\)\s*", "", text)
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Unexpected error")
    return first[:160]


def _parse_enum(val, field: str):
    if not val or str(val).strip() == "":
        return None
    cleaned = str(val).strip().lower().replace(" ", "_").replace("-", "_")
    allowed = _ENUM_FIELDS.get(field, set())
    if cleaned in allowed:
        return cleaned
    if not allowed:
        return val
    return None


def _country_codes_match(a, b) -> bool:
    from app.modules.billing.country_policy import code_of
    return code_of(a) is not None and code_of(a) == code_of(b)


# Import statuses that leave the person able to sign in (is_active follows them), and so take a plan seat.
_IMPORT_SIGN_IN_STATUSES = ("active", "pending", "on_leave", "password_reset_required")


def import_employees_from_file(
    db: Session,
    file_bytes: bytes,
    filename: str,
    organization_id: int,
    current_user_id: int,
    actor=None,
) -> dict:
    """Bulk-import employees and record ONE grouped activity event for the whole file.

    A 500-row import is one action by one person in one organization, so it is one
    event with success/failure counts — not 500 rows in the Super Admin's feed.
    """
    from app.modules.billing import seat_policy

    result = {
        "total_rows": 0,
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "departments_created": 0,
        "designations_created": 0,
        "errors": [],
    }

    try:
        rows = _parse_file(file_bytes, filename, result)
    except Exception as e:
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "file", "error": f"Failed to parse file: {e}"})
        return result

    if not rows:
        return result

    found = {_normalise_header(h) for h in result.pop("_headers", [])}
    absent = [f for f in ("first_name", "last_name", "email", "job_title", "date_of_joining") if f not in found]
    if absent:
        # not 20 identical row errors: the FILE has no such column, so say that once, and say what it does have
        names = [_REQUIRED_LABELS[f] for f in absent]
        shown = [h for h in (list(rows[0].keys()) if rows else []) if not h.startswith("__")][:12]
        result["skipped"] = len(rows)
        result["total_rows"] = len(rows)
        result["errors"].append({
            "row": 0, "employee_id": "", "email": "", "field": ", ".join(absent),
            "error": f"The file has no column for: {', '.join(names)}. Columns found: {', '.join(shown) or 'none'}. "
                     "Use the template headings: First Name, Last Name, Email, Job Title, Date of Joining (download the template on the import dialog).",
        })
        return result

    seen_emails = set()
    seen_import_ids = set()
    created_for_email = []
    manager_rows = []                            # [(row number, row)] naming a reporting manager, set once everyone exists
    # One query for the whole file: this organization's accounts by normalised address (per-organization identity: accounts
    # with the same address in OTHER organizations are separate and never matched here).
    org_accounts_by_email = {
        identity.normalize_email(e.email): e
        for e in db.query(Employee).filter(Employee.organization_id == organization_id).all()
    }

    # Use savepoints so individual row failures don't rollback valid rows
    for row_num, row in enumerate(rows, start=2):
        row_num = row.get("__row") or row_num          # the row number as it appears in the file
        norm = {}
        for k, v in row.items():
            if k == "__row":
                continue
            field = _normalise_header(k)
            norm[field] = v
        row_data = norm
        if str(row_data.get("reporting_manager") or "").strip():
            manager_rows.append((row_num, row_data))

        employee_id_val = str(row_data.get("employee_id", "")).strip() if row_data.get("employee_id") else ""
        email_val = str(row_data.get("email", "")).strip() if row_data.get("email") else ""

        # Validate required fields
        missing = [f for f in _REQUIRED_FIELDS if not row_data.get(f) or str(row_data.get(f, "")).strip() == ""]
        if missing:
            result["skipped"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": ", ".join(missing), "error": f"Missing required fields: {', '.join(missing)}"})
            continue

        # Validate email format
        email_val = str(row_data["email"]).strip()
        if not re.match(r"[^@]+@[^@]+\.[^@]+", email_val):
            result["skipped"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "email", "error": "Invalid email format"})
            continue
        from app.core.email_quality import check_real_email
        try:
            email_val = check_real_email(email_val) or email_val
            for contact in ("work_email", "personal_email"):
                if str(row_data.get(contact) or "").strip():
                    check_real_email(row_data.get(contact), label=contact.replace("_", " ").capitalize())
        except ValueError as exc:
            result["skipped"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "email", "error": str(exc)})
            continue

        # Check duplicate by email within the same org (tenant isolation), ignoring case and stray spaces
        email_val = identity.normalize_email(email_val)
        existing = org_accounts_by_email.get(email_val)

        # Check in-batch duplicates
        if email_val in seen_emails:
            result["skipped"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "email", "error": "Duplicate email within import file"})
            continue
        seen_emails.add(email_val)

        if employee_id_val and employee_id_val in seen_import_ids:
            result["skipped"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "employee_id", "error": "Duplicate employee ID within import file"})
            continue
        if employee_id_val:
            seen_import_ids.add(employee_id_val)

        # Parse fields
        payload = {
            "first_name": str(row_data.get("first_name") or "").strip(),
            "last_name": str(row_data.get("last_name") or "").strip(),
            "email": email_val,
            "phone": str(row_data.get("phone") or "").strip() or None,
            "job_title": str(row_data.get("job_title") or "").strip(),
            "work_email": str(row_data.get("work_email") or "").strip() or None,
            "personal_email": str(row_data.get("personal_email") or "").strip() or None,
            "company": str(row_data.get("company") or "").strip() or None,
            "business_unit": str(row_data.get("business_unit") or "").strip() or None,
            "division": str(row_data.get("division") or "").strip() or None,
            "team": str(row_data.get("team") or "").strip() or None,
            "current_address": str(row_data.get("current_address") or "").strip() or None,
            "permanent_address": str(row_data.get("permanent_address") or "").strip() or None,
            "city": str(row_data.get("city") or "").strip() or None,
            "state": str(row_data.get("state") or "").strip() or None,
            "country": str(row_data.get("country") or "").strip() or None,
            "pincode": str(row_data.get("pincode") or "").strip() or None,
            "address": str(row_data.get("address") or "").strip() or None,
        }

        # Date fields
        for f in _DATE_FIELDS:
            val = _parse_date(row_data.get(f), row_num, f, result["errors"])
            if val:
                payload[f] = val

        # Decimal fields
        for f in _DECIMAL_FIELDS:
            val = _parse_decimal(row_data.get(f), row_num, f, result["errors"])
            if val is not None:
                payload[f] = val

        # Employee profile fields (employee_profiles)
        profile_fields = {}
        for pf in ("pan_number", "uan_number", "bank_account", "bank_ifsc"):
            raw_val = row_data.get(pf)
            clean_val = str(raw_val).strip() if raw_val is not None else ""
            if clean_val:
                profile_fields[pf] = clean_val

        # HRA is an ANNUAL amount consumed downstream; keep it out of the Employee insert
        if "hra" in payload:
            payload.pop("hra")

        # B16-B38: the same field rules as the Add User form (app/core/field_rules.py). Updating an existing person checks
        # only the values that change, so older records still import. A row with no country follows the India template.
        from app.core import field_rules
        if isinstance(row_data.get("phone"), float) and row_data["phone"].is_integer():
            payload["phone"] = str(int(row_data["phone"]))          # a spreadsheet cell holding the number
        checked = {k: v for k, v in {**payload, **profile_fields}.items() if k in field_rules.EMPLOYEE_FIELDS and v not in (None, "")}
        checked.pop("email", None)                                   # the e-mail was checked above
        cleaned, field_errors = field_rules.validate_record(
            checked, field_rules.EMPLOYEE_FIELDS, country=payload.get("country") or (existing.country if existing else None) or "India",
            previous=_person_snapshot(db, existing) if existing else None)
        if field_errors:
            result["skipped"] += 1
            for f_name, message in field_errors.items():
                result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": f_name, "error": message})
            continue
        for f_name, value in cleaned.items():
            if f_name in profile_fields:
                profile_fields[f_name] = value
            else:
                payload[f_name] = value

        # Enum fields
        row_invalid = False
        # "Probation" is how sheets describe a new joiner's stage. It is not an account
        # status: they are active, on probation (and keep an explicit employment type).
        raw_status = str(row_data.get("status") or "").strip().lower().replace(" ", "_").replace("-", "_")
        if raw_status in ("probation", "on_probation"):
            row_data["status"] = "active"
            if not str(row_data.get("employment_type") or "").strip():
                row_data["employment_type"] = "probation"
        for f in ("employment_type", "status", "gender"):
            raw = row_data.get(f)
            parsed = _parse_enum(raw, f)
            if parsed:
                payload[f] = parsed
            elif raw and str(raw).strip():
                result["skipped"] += 1
                result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": f, "error": f"Invalid {f}: {raw}. Allowed: {', '.join(sorted(_ENUM_FIELDS.get(f, [])) + (['probation'] if f == 'status' else []))}"})
                row_invalid = True
                break
        if row_invalid:
            continue

        # The plan's countries: a row that would put someone in a country the plan does not cover is reported, not imported
        if payload.get("country") and not (existing and _country_codes_match(existing.country, payload["country"])):
            from app.modules.billing import country_policy
            refusal = country_policy.country_refusal(db, organization_id, payload["country"], what="Country")
            if refusal:
                result["skipped"] += 1
                result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "country", "error": refusal})
                continue

        # The plan's seats: a row that would add a person past the plan's user limit is reported, not imported
        # (is_active follows the status below, so a row takes a seat when its status is one that can sign in)
        if existing:
            _adds_seat = (payload.get("status") in _IMPORT_SIGN_IN_STATUSES
                          and not seat_policy.occupies_seat(existing.status, existing.is_active))
        else:
            _adds_seat = (payload.get("status") or "active") in _IMPORT_SIGN_IN_STATUSES
        if _adds_seat:
            refusal = seat_policy.seat_refusal(db, organization_id)
            if refusal:
                result["skipped"] += 1
                result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "status", "error": refusal})
                continue

        # Resolve department by name – auto-create if not found
        dept_name = str(row_data.get("department_name") or "").strip()
        if dept_name:
            dept = db.query(Department).filter(
                Department.name.ilike(dept_name),
                Department.organization_id == organization_id,
            ).first()
            if dept:
                payload["department_id"] = dept.id
            else:
                dept_code = "DEPT" + hashlib.md5(f"{dept_name}_{organization_id}".encode()).hexdigest()[:6].upper()
                dept = Department(
                    name=dept_name,
                    code=dept_code,
                    description="Auto-created from employee import",
                    organization_id=organization_id,
                )
                db.add(dept)
                db.flush()
                payload["department_id"] = dept.id
                result["departments_created"] += 1

        if payload.get("team"):
            payload["team_id"] = _team_for(db, organization_id, payload["team"], payload.get("department_id"))

        # Resolve designation by title – auto-create if not found
        designation_name = str(row_data.get("designation_name") or "").strip()
        if designation_name:
            desig = db.query(Designation).filter(
                Designation.title.ilike(designation_name),
                Designation.organization_id == organization_id,
            ).first()
            if desig:
                payload["designation_id"] = desig.id
            else:
                desig = Designation(
                    title=designation_name,
                    department_name=dept_name or None,
                    organization_id=organization_id,
                    source="import",
                    created_by=current_user_id,
                )
                db.add(desig)
                db.flush()
                payload["designation_id"] = desig.id
                result["designations_created"] += 1

        # Password
        password = str(row_data.get("password", "")).strip() if row_data.get("password") else None
        password_generated = not password
        if not password:
            password = _generate_temp_password()

        # Use savepoint per row so failures don't rollback valid rows
        try:
            with db.begin_nested():
                if existing:
                    for field, value in payload.items():
                        if value is not None:
                            setattr(existing, field, value)
                    if payload.get("status"):
                        # The status shown in User Management and the ability to sign in move together.
                        existing.is_active = payload["status"] in _IMPORT_SIGN_IN_STATUSES
                    existing.updated_by = current_user_id
                    employee = existing
                    result["updated"] += 1
                else:
                    from app.core.code_generation import generate_employee_code
                    emp_data = {k: v for k, v in payload.items() if v is not None}
                    employee = Employee(
                        **emp_data,
                        hashed_password=hash_password(password),
                        must_change_password=password_generated,
                        employee_code=generate_employee_code(db, organization_id=organization_id),
                        organization_id=organization_id,
                        role=UserRole.EMPLOYEE,
                        is_active=emp_data.get("status", "active") in _IMPORT_SIGN_IN_STATUSES,
                        created_by=current_user_id,
                    )
                    db.add(employee)
                    db.flush()
                    result["created"] += 1

                # Persist imported profile fields (employee_profiles)
                if profile_fields:
                    profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee.id).first()
                    if profile:
                        for field, value in profile_fields.items():
                            setattr(profile, field, value)
                    else:
                        db.add(EmployeeProfile(
                            employee_id=employee.id,
                            organization_id=organization_id,
                            **profile_fields,
                        ))

            if not existing:
                created_for_email.append({
                    "email": email_val,
                    "employee_name": f"{payload.get('first_name') or ''} {payload.get('last_name') or ''}".strip(),
                    "first_name": payload.get("first_name") or "",
                    "temporary_password": password,
                    "password_generated": password_generated,
                })
        except Exception as e:
            result["failed"] += 1
            result["errors"].append({"row": row_num, "employee_id": employee_id_val, "email": email_val, "field": "general", "error": f"{'Update' if existing else 'Create'} failed: {_friendly_db_error(e)}"})

        result["total_rows"] = row_num - 1

    _import_managers(db, organization_id, manager_rows, result)

    import_committed = True
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        import_committed = False
        result["failed"] = result["total_rows"]
        result["created"] = 0
        result["updated"] = 0
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "general", "error": f"Bulk commit failed: {str(e)[:300]}"})

    if import_committed:
        result["linked_onboarding"] = _link_imported_to_onboarding(db, organization_id, rows)
        workspace_name = _org_workspace_name(db, organization_id)
        wanted = {identity.normalize_email(item["email"]) for item in created_for_email}
        created_people = {
            identity.normalize_email(e.email): e
            for e in (db.query(Employee).filter(Employee.organization_id == organization_id,
                                                 func.lower(Employee.email).in_(wanted)).all() if wanted else [])
        }
        for item in created_for_email:
            new_person = created_people.get(identity.normalize_email(item["email"]))
            if new_person is not None and item.get("password_generated"):
                send_first_sign_in_email(db, new_person, item["temporary_password"])      # one e-mail: "Set your password"
                continue
            if new_person is not None:
                begin_email_verification(db, new_person)       # each imported person confirms their own address before signing in
            _notify_email(
                "send_employee_welcome_email",
                email=item["email"],
                employee_name=item["employee_name"] or item["email"],
                first_name=item.get("first_name") or item["employee_name"] or item["email"],
                workspace_name=workspace_name,
                temporary_password=item["temporary_password"],
                organization_id=organization_id,
                db=db,
            )

    result["total_rows"] = len(rows)

    # One grouped event for the whole file: what was imported, what failed, and
    # whether the transaction committed at all.
    _record_import_summary(db, actor, organization_id, result, filename, import_committed)
    return result


def _import_managers(db: Session, organization_id: int, rows, result: dict) -> None:
    """The import's "Reporting manager" column, read once everybody in the file exists, so a manager may be listed below
    their people. The manager is named by e-mail, employee code or full name; anything unclear is reported and left alone."""
    if not rows:
        return
    from app.modules.employee import ownership
    by_email, by_code, by_name = {}, {}, {}
    for e in db.query(Employee).filter(Employee.organization_id == organization_id).all():
        by_email[(e.email or "").lower()] = e
        if e.status in ownership.WORKING_STATUSES:
            by_code[(e.employee_code or "").lower()] = e
            by_name.setdefault(" ".join(_full_name(e).lower().split()), []).append(e)
    for row_num, row in rows:
        person = by_email.get(str(row.get("email") or "").strip().lower())
        if person is None:
            continue                                                    # the row itself was not imported, and says why
        text_ = " ".join(str(row["reporting_manager"]).split())
        same_name = by_name.get(text_.lower()) or []
        manager = by_email.get(text_.lower()) or by_code.get(text_.lower()) or (same_name[0] if len(same_name) == 1 else None)
        problem = None
        if manager is None or manager.status not in ownership.WORKING_STATUSES:
            problem = (f"{len(same_name)} people are called “{text_}”: use the manager's e-mail address." if len(same_name) > 1
                       else f"No current employee matches the reporting manager “{text_}”.")
        elif person.reporting_manager_id == manager.id:
            continue
        else:
            try:
                with db.begin_nested():
                    person.reporting_manager_id = manager.id
                    db.flush()
            except ZoikoException as exc:
                problem = exc.message
        if problem:
            result["errors"].append({"row": row_num, "employee_id": row.get("employee_id") or "", "email": person.email,
                                     "field": "reporting_manager", "error": problem + " The person was imported without this manager."})


def _link_imported_to_onboarding(db: Session, organization_id: int, rows) -> int:
    """People in the file who are being onboarded (added through Recruitment) are the same person: point their onboarding
    record at the imported employee, so completing onboarding later links to this account instead of making a second one."""
    try:
        from app.modules.hr.models import OnboardingNewHire, OnboardingActivity
        emails = set()
        for r in rows:                                  # raw file rows: the column is whatever the heading said ("Email", "E-mail"...)
            if isinstance(r, dict):
                for k, v in r.items():
                    if k != "__row" and _normalise_header(k) == "email" and v:
                        emails.add(str(v).strip().lower())
        emails.discard("")
        if not emails:
            return 0
        hires = db.query(OnboardingNewHire).filter(
            OnboardingNewHire.organization_id == organization_id, OnboardingNewHire.is_deleted == False,  # noqa: E712
            OnboardingNewHire.employee_id.is_(None), func.lower(OnboardingNewHire.email).in_(emails),
            OnboardingNewHire.status.notin_(["completed", "cancelled"])).all()
        linked = 0
        for hire in hires:
            emp = db.query(Employee).filter(func.lower(Employee.email) == hire.email.lower(),
                                            Employee.organization_id == organization_id).first()
            if emp is None:
                continue
            hire.employee_id = emp.id
            db.add(OnboardingActivity(onboarding_new_hire_id=hire.id, organization_id=organization_id, action="Linked to imported employee",
                                      description=f"{hire.candidate_name} was imported in User Management ({emp.employee_code}); "
                                                  "completing onboarding will use this employee account."))
            linked += 1
        db.commit()
        return linked
    except Exception:
        db.rollback()
        logger.warning("linking imported employees to onboarding failed", exc_info=True)
        return 0


def _record_import_summary(db: Session, actor, organization_id: int, result: dict,
                           filename: str, import_committed: bool) -> None:
    """One activity event summarising a bulk import, with success/failure counts."""
    succeeded = (result.get("created", 0) or 0) + (result.get("updated", 0) or 0)
    failed = result.get("failed", 0) or 0
    counts = {
        "total": result.get("total_rows", 0) or 0,
        "created": result.get("created", 0) or 0,
        "updated": result.get("updated", 0) or 0,
        "skipped": result.get("skipped", 0) or 0,
        "succeeded": succeeded,
        "failed": failed,
    }
    # Failed only when nothing landed. A partially successful import is a success
    # that reports its failures, so the feed does not show a red row for a file
    # that mostly worked.
    status = "success" if (import_committed and (succeeded > 0 or failed == 0)) else "failed"
    error = None if status == "success" else (
        result["errors"][0]["error"] if result.get("errors") else "Import failed")
    first_errors = [
        {"row": e.get("row"), "email": e.get("email"), "error": str(e.get("error"))[:200]}
        for e in (result.get("errors") or [])[:10]
    ]
    _record(
        db, "employee.bulk_imported", actor, organization_id,
        entity_type="Employee", entity_id=None,
        target_name=f"{counts['total']} rows from {filename}",
        counts=counts,
        status=status,
        error=error,
        details={
            "filename": filename,
            "departments_created": result.get("departments_created", 0),
            "designations_created": result.get("designations_created", 0),
            "committed": import_committed,
            "first_errors": first_errors,
        },
        commit=True,
    )


def _parse_file(file_bytes: bytes, filename: str, result: dict) -> list[dict]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext in ("xlsx", "xls"):
        return _parse_excel(file_bytes, result)
    elif ext == "csv":
        return _parse_csv(file_bytes, result)
    else:
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "file", "error": f"Unsupported file format: .{ext}. Use .xlsx, .xls, or .csv"})
        return []


def _parse_excel(file_bytes: bytes, result: dict) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = wb.active
    if ws is None:
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "file", "error": "Excel file has no sheets"})
        return []

    # the sheet (and the row in it) whose first rows look most like headings: a title row, notes or an instructions sheet
    # above the real column headings must not stop the import
    best = None
    for sheet in wb.worksheets:
        rows_all = list(sheet.iter_rows(values_only=True))
        for idx, candidate in enumerate(rows_all[:15]):
            score = _header_score(candidate)
            if best is None or score > best[0]:
                best = (score, sheet, rows_all, idx)
    if best is None or not best[2]:
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "file", "error": "Excel file is empty"})
        wb.close()
        return []
    _, ws, rows_all, header_idx = best
    headers = [str(c).strip() if c is not None and str(c).strip() else "" for c in rows_all[header_idx]]
    result["_headers"] = [h for h in headers if h]

    parsed = []
    for offset, row in enumerate(rows_all[header_idx + 1:], start=header_idx + 2):
        record = {}
        has_data = False
        for col_idx, val in enumerate(row):
            if col_idx < len(headers) and headers[col_idx]:
                record[headers[col_idx]] = val
                if val is not None and str(val).strip():
                    has_data = True
        if has_data:
            record["__row"] = offset                 # the row number as it appears in the spreadsheet
            parsed.append(record)

    wb.close()
    return parsed


def _parse_csv(file_bytes: bytes, result: dict) -> list[dict]:
    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = file_bytes.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows_all = list(csv.reader(io.StringIO(text), dialect))
    if not rows_all or not any(any(c.strip() for c in r) for r in rows_all):
        result["errors"].append({"row": 0, "employee_id": "", "email": "", "field": "file", "error": "CSV file has no headers"})
        return []
    header_idx = max(range(min(len(rows_all), 15)), key=lambda i: (_header_score(rows_all[i]), -i))
    headers = [c.strip() for c in rows_all[header_idx]]
    result["_headers"] = [h for h in headers if h]

    parsed = []
    for offset, row in enumerate(rows_all[header_idx + 1:], start=header_idx + 2):
        record = {headers[i]: (row[i].strip() if i < len(row) and row[i] else "") for i in range(len(headers)) if headers[i]}
        if any(v for v in record.values()):
            record["__row"] = offset
            parsed.append(record)

    return parsed


_POSTAL_HEADER = {"India": "PIN Code", "United States": "ZIP Code", "United Kingdom": "Postcode", "Canada": "Postal Code",
                  "Australia": "Postcode", "Ireland": "Eircode", "Brazil": "CEP", "New Zealand": "Postcode"}
_REGION_HEADER = {"India": "State", "United States": "State", "Canada": "Province", "Australia": "State",
                  "United Arab Emirates": "Emirate", "Ireland": "County", "Japan": "Prefecture", "China": "Province",
                  "United Kingdom": "County", "Italy": "Region", "Spain": "Province", "Netherlands": "Province"}


def _generate_import_template_bytes(country: str | None = None) -> dict:
    """Generate the sample import file (.xlsx).

    The identifier columns, address labels, currency and sample row follow the requested country (one of the 20 in
    import_countries.py: PAN/UAN/IFSC for India, SSN/Routing number for the US, Steuer-ID/SV-Nummer/IBAN/BIC for
    Germany, ...). No country keeps the original India template; any other country gets international headings.
    Every heading reads back into the right employee field on import. A second sheet explains each column.
    """
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from app.modules.employee import import_countries

    cfg = import_countries.for_country(country)
    ids = cfg["ids"]
    name = cfg["name"]
    first, last, phone = cfg["person"]
    basic, hra, ctc = cfg["money"]
    street, city, region, postal = cfg["place"]
    slug = (first or "alex").lower()
    postal_header = _POSTAL_HEADER.get(name, "Postal Code")
    region_header = _REGION_HEADER.get(name, "State")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Employee Import Template"

    headers = [
        "First Name", "Last Name", "Email", "Password",
        "Phone", "Job Title", "Department", "Designation", "Reporting Manager",
        "Employment Type", "Status", "Date of Joining", "Date of Birth",
        "Gender", "Basic Salary", "HRA", "CTC", "Currency", "Work Email", "Personal Email",
        "Company", "Division", "Team",
        "Current Address", "Permanent Address", "City", region_header, "Country",
        postal_header, ids["pan_number"][0], ids["uan_number"][0], ids["bank_account"][0], ids["bank_ifsc"][0],
    ]

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    sample = [
        first, last, f"{slug}.{(last or 'doe').lower().replace(' ', '')}@example.com", "Pass@1234",
        phone, "Software Engineer", "Engineering", "Software Engineer", None,      # no manager: the sample is alone in the file
        "Full Time", "Active", "2024-01-15", "1995-06-15",
        "Male", basic, hra, ctc, cfg["currency"], f"{slug}@company.com", f"{slug}@gmail.com",
        "ZoikoOne", "Engineering", "Frontend",
        street, street, city, region, name,
        postal, ids["pan_number"][2], ids["uan_number"][2], ids["bank_account"][2], ids["bank_ifsc"][2],
    ]

    for col_idx, val in enumerate(sample, start=1):
        ws.cell(row=2, column=col_idx, value=val)

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            if cell.value:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_len + 3, 40)

    # how to fill it in, for this country
    guide = wb.create_sheet("How to fill")
    guide.append(["Column", "What to enter"])
    for c in guide[1]:
        c.font = header_font
        c.fill = header_fill
    country_label = name or "the employee's country"
    rows = [
        ("Required", "First Name, Last Name, Email, Job Title and Date of Joining. Leave Password blank to email a temporary one."),
        ("Department, Designation, Team", "A name you already use on the Organization page is linked to it; a new name is added there."),
        ("Reporting Manager", "The manager's full name, email or employee code. They must already work here or be in this file."),
        ("Date of Joining / Date of Birth", "YYYY-MM-DD, e.g. 2024-01-15."),
        ("Basic Salary / HRA", "Monthly amounts in the currency below."),
        ("CTC", "Total yearly cost to company in the currency below."),
        ("Currency", f"{cfg['currency'] or 'ISO code, e.g. USD'}: salaries are shown in the currency of the employee's Country."),
        ("Country", f"{country_label}. It decides which currency and identifiers the employee's record uses."),
    ]
    for field in import_countries.FIELDS:
        header, label, example = ids[field]
        rows.append((header, f"{label}" + (f", e.g. {example}" if example else "") + "."))
    rows.append((postal_header, f"e.g. {postal}" if postal else "The postal code, if the country uses one."))
    for r in rows:
        guide.append(list(r))
    guide.column_dimensions["A"].width = 34
    guide.column_dimensions["B"].width = 100

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    wb.close()
    return buf.read()


def _employee_list_loads():
    """Relationships EmployeeResponse reads while serializing a list (department, designation, manager's name). All three
    are many-to-one, so joinedload keeps LIMIT/OFFSET exact and turns ~1 query per distinct related row into none."""
    return (joinedload(Employee.department), joinedload(Employee.designation), joinedload(Employee.reporting_manager))


def _employee_search_filter(search: str, *extra_columns):
    """Match a typed search the way people type it: every word must appear in the name, email, ID, code (or an extra
    column), so "siddartha a" finds Siddartha Arora — the whole text never has to sit inside one column."""
    columns = (Employee.first_name, Employee.last_name, Employee.email, Employee.employee_id, Employee.employee_code,
               *extra_columns)
    words = [w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for w in search.split()]
    return and_(*(or_(*(col.ilike(f"%{w}%", escape="\\") for col in columns)) for w in words))


def get_all_employees(
    db: Session,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    department_id: Optional[int] = None,
    status: Optional[EmployeeStatus] = None,
    organization_id: Optional[int] = None,
    visible_roles: Optional[list] = None,
    selectable_only: bool = False,
    include_serving_notice: bool = False,
) -> dict:
    """selectable_only: leave out offboarded people (left, or exit approved), as every picker must.
    include_serving_notice (HR Admin BUG-2): keep people whose exit is approved but who still work their notice — shift
    and roster pickers, since they still need a shift. People who have left stay out."""
    per_page = min(per_page, 100)
    query = db.query(Employee)

    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)

    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))

    if selectable_only and include_serving_notice:
        from app.modules.employee.ownership import WORKING_STATUSES
        query = query.filter(Employee.status.in_(list(WORKING_STATUSES)))
    elif selectable_only:
        from app.modules.employee.ownership import selectable_employee_criteria
        query = query.filter(*selectable_employee_criteria(db, organization_id))

    if search and search.strip():
        query = query.filter(_employee_search_filter(search))

    if department_id:
        query = query.filter(Employee.department_id == department_id)

    if status:
        query = query.filter(Employee.status == status)

    total = query.count()
    employees = query.options(*_employee_list_loads()).order_by(Employee.id).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "items":    employees,
    }


def get_employees(
    db: Session,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    department_id: Optional[int] = None,
    status: Optional[EmployeeStatus] = None,
    employment_type: Optional[EmploymentType] = None,
    organization_id: Optional[int] = None,
    visible_roles: Optional[list] = None,
    selectable_only: bool = False,
) -> dict:
    """selectable_only: a picker's list (offboarded people, who left or whose exit is approved, are left out). The
    Employees directory itself lists everyone, with their status."""
    per_page = min(per_page, 200)
    query = db.query(Employee)

    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)

    if selectable_only:
        from app.modules.employee.ownership import selectable_employee_criteria
        query = query.filter(*selectable_employee_criteria(db, organization_id))

    # Exclude administrative roles from employee listing if not explicitly provided
    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))
    else:
        query = query.filter(Employee.role == UserRole.EMPLOYEE)

    if search and search.strip():
        query = query.filter(_employee_search_filter(search, Employee.job_title))

    if department_id:
        query = query.filter(Employee.department_id == department_id)

    if status:
        query = query.filter(Employee.status == status)

    if employment_type:
        query = query.filter(Employee.employment_type == employment_type)

    total = query.count()
    employees = query.options(*_employee_list_loads()).order_by(Employee.id).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "items":    employees,
    }


def get_employee_by_id(db: Session, employee_id: int, organization_id: Optional[int] = None) -> Employee:
    query = db.query(Employee).filter(Employee.id == employee_id)
    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)
    employee = query.first()
    if not employee:
        raise NotFoundException("Employee", employee_id)
    return employee


def update_employee(
    db: Session,
    employee_id: int,
    data: EmployeeUpdate,
    organization_id: Optional[int] = None,
    actor=None,
    extra_errors: Optional[dict] = None,
) -> Employee:
    """Update an employee and record exactly which fields moved, and to what."""
    employee = get_employee_by_id(db, employee_id, organization_id)
    org_id = employee.organization_id
    # only changed values are re-checked (legacy-safe); `extra_errors` (e.g. the self-service checks) are reported with them
    _check_person_fields(data, previous=_person_snapshot(db, employee), extra_errors=extra_errors,
                         stored_joining=employee.date_of_joining,
                         stored_employment={f: getattr(employee, f, None)
                                            for f in ("date_of_joining", "confirmation_date", "basic_salary", "ctc")})
    try:
        if data.department_id:
            dept_query = db.query(Department).filter(Department.id == data.department_id)
            if organization_id:
                dept_query = dept_query.filter(Department.organization_id == organization_id)
            dept = dept_query.first()
            if not dept:
                raise NotFoundException("Department", data.department_id)
        if getattr(data, "designation_id", None):
            _designation_in_org(db, data.designation_id, org_id)

        update_data = data.model_dump(exclude_unset=True)
        from app.modules.billing import country_policy
        for key in ("work_country", "country"):
            if update_data.get(key):
                country_policy.check_country(db, org_id, update_data[key], previous=getattr(employee, key, None))
        from app.modules.super_admin.activity_service import changes_from, snapshot

        # a new position chosen without typing a new job title: the job title follows the position
        if update_data.get("designation_id") and update_data["designation_id"] != employee.designation_id \
                and update_data.get("job_title", employee.job_title) == employee.job_title:
            update_data["job_title"] = _designation_in_org(db, update_data["designation_id"], org_id).title
        from app.modules.hr import employment_types
        employment_types.apply_to_record(db, org_id, update_data, employee)
        before = snapshot(employee, update_data.keys())
        for field, value in update_data.items():
            setattr(employee, field, value)

        db.commit()
        db.refresh(employee)
        _record(
            db, "employee.updated", actor, org_id,
            **_employee_target(employee),
            changes=changes_from(before, update_data),
        )
        return employee
    except Exception as exc:
        _record_failure("employee.updated", db, actor, org_id, exc,
                        **_employee_target(employee))
        raise


def deactivate_employee(db: Session, employee_id: int, organization_id: Optional[int] = None,
                         actor=None) -> Employee:
    """Deactivate an employee and record the account-state change it caused."""
    employee = get_employee_by_id(db, employee_id, organization_id)
    org_id = employee.organization_id
    try:
        from app.modules.super_admin.activity_service import diff, json_safe

        before = {"status": json_safe(employee.status), "is_active": json_safe(employee.is_active)}
        employee.is_active = False
        employee.status = EmployeeStatus.TERMINATED
        from app.core.privacy.sessions import revoke_all_sessions
        revoke_all_sessions(employee)                         # joiner-mover-leaver: every session ends now

        event = EmployeeLifecycle(
            employee_id=employee_id,
            organization_id=employee.organization_id,
            event_type="exit",
            event_date=datetime.now().date(),
            status="completed",
            reason="Employee deactivated via admin action",
        )
        db.add(event)
        db.commit()
        db.refresh(employee)

        _record(
            db, "employee.deactivated", actor, org_id,
            **_employee_target(employee),
            changes=diff(before, {"status": json_safe(employee.status),
                                  "is_active": json_safe(employee.is_active)}),
        )
        _after_exit(db, employee, exit_type="termination", last_working_day=datetime.now().date(),
                    reason="Employee deactivated via admin action", actor=actor)

        _notify_email(
            "send_employee_account_status_email",
            email=employee.email,
            employee_name=_full_name(employee),
            status="deactivated",
            organization_id=employee.organization_id,
            db=db,
        )

        return employee
    except Exception as exc:
        _record_failure("employee.deactivated", db, actor, org_id, exc,
                        **_employee_target(employee))
        raise


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE DELETE (hybrid: active → deactivate, inactive → permanent delete)
# ═══════════════════════════════════════════════════════════════════════════════

def _soft_delete_employee_record(db: Session, employee_id: int) -> Employee:
    """Mark an employee as terminated without committing (for bulk operations)."""
    employee = get_employee_by_id(db, employee_id)
    employee.is_active = False
    employee.status = EmployeeStatus.TERMINATED
    event = EmployeeLifecycle(
        employee_id=employee_id,
        organization_id=employee.organization_id,
        event_type="exit",
        event_date=datetime.now().date(),
        status="completed",
        reason="Employee deactivated via admin action",
    )
    db.add(event)
    db.flush()
    return employee


# Hard-delete safety: FK columns that reference employees.id but must NOT be
# deleted (or nulled) when an employee is permanently removed. Rows matching a
# deleted employee in any of these tables block the deletion to protect
# platform audit / support history.
_EMPLOYEE_HARD_DELETE_PRESERVE = {
    ("super_admin_approval_history", "performed_by"),
    ("super_admin_support_tickets", "raised_by"),
}


def _hard_delete_employee(db: Session, employee_id: int) -> None:
    """Permanently remove an employee and every reference owned by them.

    Walks the SQLAlchemy metadata for every FK column pointing at employees.id:
      - NULLs nullable columns (audit/actor references are preserved),
      - DELETEs rows whose non-null FK belongs to the employee being removed,
      - BLOCKS the deletion if a protected audit reference still points at it.
    """
    preserved_hits = []
    for table in Base.metadata.tables.values():
        for column in table.columns:
            for fk in column.foreign_keys:
                if fk.column.table.name != "employees" or fk.column.name != "id":
                    continue
                key = (table.name, column.name)
                params = {"employee_id": employee_id}
                if key in _EMPLOYEE_HARD_DELETE_PRESERVE:
                    hit = db.execute(
                        text(f"SELECT 1 FROM {table.name} WHERE {column.name} = :employee_id LIMIT 1"),
                        params,
                    ).first()
                    if hit:
                        preserved_hits.append(key)
                elif column.nullable:
                    db.execute(
                        text(f"UPDATE {table.name} SET {column.name} = NULL WHERE {column.name} = :employee_id"),
                        params,
                    )
                else:
                    db.execute(
                        text(f"DELETE FROM {table.name} WHERE {column.name} = :employee_id"),
                        params,
                    )

    if preserved_hits:
        raise BadRequestException(
            f"Cannot permanently delete employee {employee_id}: protected audit reference(s) exist "
            f"({', '.join(f'{t}.{c}' for t, c in preserved_hits)})."
        )

    db.execute(text("DELETE FROM employees WHERE id = :employee_id"), {"employee_id": employee_id})


def delete_employee(
    db: Session,
    employee_id: int,
    organization_id: Optional[int] = None,
    current_user_id: Optional[int] = None,
    actor=None,
) -> dict:
    """Hybrid delete for a single employee, recorded for the activity feed.

    Mirrors the existing UI behavior: the trash action deactivates active
    employees and permanently removes already-inactive ones. Whichever branch
    runs, the event says which one it was — a deactivated employee is not
    reported as deleted.
    """
    employee = get_employee_by_id(db, employee_id, organization_id)
    org_id = employee.organization_id
    actor = actor or (db.query(Employee).filter(Employee.id == current_user_id).first()
                      if current_user_id else None)
    # Captured up front: the hard-delete branch removes the row with raw SQL, so
    # every attribute access on `employee` after the commit would try to reload a
    # row that no longer exists.
    target_name = _full_name(employee)
    target_code = employee.employee_code
    action = "deactivated" if employee.status == EmployeeStatus.ACTIVE else "deleted"
    try:
        if action == "deactivated":
            _soft_delete_employee_record(db, employee_id)
            db.commit()
            _notify_email(
                "send_employee_account_status_email",
                email=employee.email,
                employee_name=target_name,
                status="deactivated",
                organization_id=org_id,
                db=db,
            )
            _record(db, "employee.deactivated", actor, org_id,
                    target_name=target_name, target_code=target_code,
                    entity_type="Employee", entity_id=employee_id)
            return {
                "action": "deactivated",
                "message": f"Employee {employee_id} has been deactivated.",
            }
        _hard_delete_employee(db, employee_id)
        db.commit()
        _record(db, "employee.deleted", actor, org_id,
                target_name=target_name, target_code=target_code,
                entity_type="Employee", entity_id=employee_id)
        return {
            "action": "deleted",
            "message": f"Employee {employee_id} has been permanently deleted.",
        }
    except Exception as exc:
        _record_failure(
            "employee.deactivated" if action == "deactivated" else "employee.deleted",
            db, actor, org_id, exc,
            target_name=target_name, target_code=target_code,
            entity_type="Employee", entity_id=employee_id,
        )
        raise


def bulk_delete_employees(
    db: Session,
    employee_ids: List[int],
    organization_id: Optional[int] = None,
    current_user_id: Optional[int] = None,
    actor=None,
    action_type: str = "employee.bulk_removed",
    target_name: Optional[str] = None,
) -> dict:
    """Delete multiple employees and record ONE grouped activity event.

    Each row is processed in its own savepoint so a single failure does not
    roll back the rest. Active employees are deactivated; inactive ones are
    permanently removed. The event reports how many of each happened.
    """
    result = {
        "deactivated": 0,
        "deleted": 0,
        "failed": 0,
        "total": len(employee_ids),
        "errors": [],
    }
    deactivated_for_email = []
    for employee_id in employee_ids:
        try:
            with db.begin_nested():
                employee = db.query(Employee).filter(Employee.id == employee_id).first()
                if not employee:
                    raise NotFoundException("Employee", employee_id)
                if organization_id and employee.organization_id != organization_id:
                    raise BadRequestException(
                        f"Access denied: employee {employee_id} does not belong to this organization"
                    )
                if employee.status == EmployeeStatus.ACTIVE:
                    _soft_delete_employee_record(db, employee_id)
                    result["deactivated"] += 1
                    deactivated_for_email.append(employee)
                else:
                    _hard_delete_employee(db, employee_id)
                    result["deleted"] += 1
        except Exception as exc:
            result["failed"] += 1
            result["errors"].append({
                "employee_id": employee_id,
                "error": str(exc)[:300],
            })
    db.commit()
    for employee in deactivated_for_email:
        _notify_email(
            "send_employee_account_status_email",
            email=employee.email,
            employee_name=_full_name(employee),
            status="deactivated",
            organization_id=employee.organization_id,
            db=db,
        )
    _record_bulk_removal(db, actor or (db.query(Employee).filter(Employee.id == current_user_id).first()
                                       if current_user_id else None),
                         organization_id, result, action_type, target_name)
    return result


def _record_bulk_removal(db: Session, actor, organization_id, result: dict,
                         action_type: str, target_name: Optional[str]) -> None:
    counts = {
        "total": result.get("total", 0),
        "succeeded": (result.get("deactivated", 0) or 0) + (result.get("deleted", 0) or 0),
        "deactivated": result.get("deactivated", 0) or 0,
        "deleted": result.get("deleted", 0) or 0,
        "failed": result.get("failed", 0) or 0,
    }
    _record(
        db, action_type, actor, organization_id,
        entity_type="Employee", entity_id=None,
        target_name=target_name or f"{counts['total']} employees",
        counts=counts,
        status="success" if counts["failed"] == 0 or counts["succeeded"] > 0 else "failed",
        details={"first_errors": [
            {"employee_id": e.get("employee_id"), "error": str(e.get("error"))[:200]}
            for e in (result.get("errors") or [])[:10]
        ]},
        commit=True,
    )


def delete_all_employees(
    db: Session,
    organization_id: Optional[int] = None,
    current_user_id: Optional[int] = None,
    actor=None,
) -> dict:
    """Deactivate every active employee and permanently remove every inactive
    employee in the organization (excluding the current admin, to avoid
    self-deletion). One grouped event, distinct from a selected bulk delete."""
    query = db.query(Employee).filter(Employee.role == UserRole.EMPLOYEE)
    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)
    if current_user_id:
        query = query.filter(Employee.id != current_user_id)
    employee_ids = [row[0] for row in query.with_entities(Employee.id).all()]
    return bulk_delete_employees(
        db, employee_ids, organization_id=organization_id, current_user_id=current_user_id,
        actor=actor, action_type="employee.all_removed", target_name="all employees",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

def get_employee_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    base_filter = [Employee.organization_id == organization_id] if organization_id else []
    employee_filter = base_filter + [Employee.role == UserRole.EMPLOYEE]

    total = db.query(Employee).filter(*employee_filter).count()
    active = db.query(Employee).filter(*employee_filter, Employee.status == EmployeeStatus.ACTIVE).count()
    inactive = db.query(Employee).filter(*employee_filter, Employee.status != EmployeeStatus.ACTIVE).count()

    lc_filter = [EmployeeLifecycle.organization_id == organization_id] if organization_id else []
    probation = db.query(EmployeeLifecycle).filter(
        *lc_filter,
        EmployeeLifecycle.event_type == "probation_start",
        EmployeeLifecycle.status == "pending"
    ).count()

    from datetime import date as dt_date
    new_hires_this_month = db.query(Employee).filter(
        *employee_filter,
        extract("month", Employee.date_of_joining) == extract("month", dt_date.today()),
        extract("year", Employee.date_of_joining) == extract("year", dt_date.today())
    ).count()

    exits_this_month = db.query(Employee).filter(
        *employee_filter,
        extract("month", Employee.updated_at) == extract("month", dt_date.today()),
        extract("year", Employee.updated_at) == extract("year", dt_date.today()),
        Employee.status == EmployeeStatus.TERMINATED
    ).count()

    dept_breakdown = (
        db.query(Department.name, func.count(Employee.id))
        .join(Employee, Employee.department_id == Department.id, isouter=True)
        .filter(*employee_filter, Employee.status == EmployeeStatus.ACTIVE)
        .group_by(Department.name)
        .all()
    )

    designation_breakdown = (
        db.query(Employee.job_title, func.count(Employee.id))
        .filter(*employee_filter, Employee.status == EmployeeStatus.ACTIVE)
        .group_by(Employee.job_title)
        .all()
    )

    location_breakdown = (
        db.query(Employee.address, func.count(Employee.id))
        .filter(*employee_filter, Employee.status == EmployeeStatus.ACTIVE, Employee.address != None)
        .group_by(Employee.address)
        .all()
    )

    recent_lifecycle_events = []
    lifecycle_query = db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        EmployeeLifecycle.event_type, EmployeeLifecycle.event_date,
        EmployeeLifecycle.status
    ).join(
        EmployeeLifecycle, Employee.id == EmployeeLifecycle.employee_id
    ).filter(*lc_filter).order_by(
        EmployeeLifecycle.created_at.desc()
    ).limit(10)

    for emp_id, first_name, last_name, event_type, event_date, status in lifecycle_query.all():
        recent_lifecycle_events.append({
            "employee_id": emp_id,
            "employee_name": f"{first_name} {last_name}",
            "event_type": event_type,
            "event_date": event_date,
            "status": status,
        })

    upcoming_probation_end = []
    for emp_id, first_name, last_name, event_date in db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        EmployeeLifecycle.event_date
    ).join(
        EmployeeLifecycle, Employee.id == EmployeeLifecycle.employee_id
    ).filter(
        *lc_filter,
        EmployeeLifecycle.event_type == "probation_end",
        EmployeeLifecycle.status == "pending"
    ).order_by(EmployeeLifecycle.event_date).limit(5).all():
        upcoming_probation_end.append({
            "employee_id": emp_id,
            "employee_name": f"{first_name} {last_name}",
            "probation_end_date": event_date,
        })

    upcoming_confirmations = []
    for emp_id, first_name, last_name, event_date in db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        EmployeeLifecycle.event_date
    ).join(
        EmployeeLifecycle, Employee.id == EmployeeLifecycle.employee_id
    ).filter(
        *lc_filter,
        EmployeeLifecycle.event_type == "confirmation",
        EmployeeLifecycle.status == "pending"
    ).order_by(EmployeeLifecycle.event_date).limit(5).all():
        upcoming_confirmations.append({
            "employee_id": emp_id,
            "employee_name": f"{first_name} {last_name}",
            "confirmation_date": event_date,
        })

    upcoming_anniversaries = []
    for emp_id, first_name, last_name, joining_date in db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        Employee.date_of_joining
    ).filter(
        *base_filter,
        Employee.status == EmployeeStatus.ACTIVE,
        Employee.date_of_birth != None
    ).order_by(
        extract("month", Employee.date_of_birth),
        extract("day", Employee.date_of_birth)
    ).limit(5).all():
        today = dt_date.today()
        next_birthday = dt_date(today.year, joining_date.month, joining_date.day)
        if next_birthday < today:
            next_birthday = dt_date(today.year + 1, joining_date.month, joining_date.day)

        upcoming_anniversaries.append({
            "employee_id": emp_id,
            "employee_name": f"{first_name} {last_name}",
            "next_birthday": next_birthday,
            "join_date": joining_date,
        })

    return {
        "total_employees": total,
        "active_employees": active,
        "inactive_employees": inactive,
        "on_probation": probation,
        "new_hires_this_month": new_hires_this_month,
        "exits_this_month": exits_this_month,
        "department_distribution": [{"department": d, "count": c} for d, c in dept_breakdown],
        "designation_distribution": [{"designation": d, "count": c} for d, c in designation_breakdown],
        "location_distribution": [{"location": l, "count": c} for l, c in location_breakdown],
        "lifecycle_events": recent_lifecycle_events,
        "upcoming_probation_end": upcoming_probation_end,
        "upcoming_confirmations": upcoming_confirmations,
        "upcoming_anniversaries": upcoming_anniversaries,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE PROFILE
# ═══════════════════════════════════════════════════════════════════════════════

def get_employee_profile(db: Session, employee_id: int, **kwargs) -> EmployeeProfile:
    profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee_id).first()
    if not profile:
        raise NotFoundException("EmployeeProfile", employee_id)
    return profile


def create_employee_profile(db: Session, data) -> EmployeeProfile:
    profile = EmployeeProfile(**data.model_dump())
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def update_employee_profile(db: Session, employee_id: int, data, organization_id: Optional[int] = None,
                            actor=None) -> EmployeeProfile:
    """Update personal/bank/statutory details; recorded with sensitive values masked
    (bank account, IFSC, PAN, UAN never reach the activity feed)."""
    from app.modules.super_admin.activity_service import changes_from, snapshot

    profile = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee_id).first()
    update_data = data.model_dump(exclude_unset=True)
    before = snapshot(profile, update_data.keys()) if profile else {k: None for k in update_data}

    if not profile:
        profile = EmployeeProfile(
            employee_id=employee_id,
            organization_id=organization_id or 0,
            **update_data,
        )
        db.add(profile)
    else:
        for field, value in update_data.items():
            setattr(profile, field, value)

    db.commit()
    db.refresh(profile)
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if employee is not None:
        _record(db, "employee.updated", actor, employee.organization_id,
                **_employee_target(employee), changes=changes_from(before, update_data),
                details={"section": "profile"})
        bank_changed = any(k in update_data and before.get(k) != update_data[k] for k in ("bank_name", "bank_account", "bank_ifsc"))
        if bank_changed and any(update_data.get(k) for k in ("bank_name", "bank_account", "bank_ifsc")):
            # fraud protection: the employee is told about every change, and payroll waits for finance re-verification
            from app.modules.hr import onboarding_documents
            onboarding_documents.bank_change_requested(db, employee, actor)
    return profile


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE REPORTING
# ═══════════════════════════════════════════════════════════════════════════════

def get_employee_reporting(db: Session, employee_id: int) -> EmployeeReporting:
    reporting = db.query(EmployeeReporting).filter(EmployeeReporting.employee_id == employee_id).first()
    if not reporting:
        raise NotFoundException("EmployeeReporting", employee_id)
    return reporting


def create_employee_reporting(db: Session, data) -> EmployeeReporting:
    reporting = EmployeeReporting(**data.model_dump())
    db.add(reporting)
    db.commit()
    db.refresh(reporting)
    return reporting


def update_employee_reporting(db: Session, employee_id: int, data) -> EmployeeReporting:
    reporting = get_employee_reporting(db, employee_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(reporting, field, value)
    db.commit()
    db.refresh(reporting)
    return reporting


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE LIFECYCLE
# ═══════════════════════════════════════════════════════════════════════════════

def get_employee_lifecycle(db: Session, employee_id: Optional[int] = None, organization_id: Optional[int] = None) -> list[EmployeeLifecycle]:
    query = db.query(EmployeeLifecycle)
    if organization_id:
        query = query.filter(EmployeeLifecycle.organization_id == organization_id)
    if employee_id:
        query = query.filter(EmployeeLifecycle.employee_id == employee_id)
    return query.order_by(EmployeeLifecycle.event_date.desc()).all()


def create_employee_lifecycle_event(db: Session, data) -> EmployeeLifecycle:
    event = EmployeeLifecycle(**data.model_dump())
    db.add(event)
    db.commit()
    db.refresh(event)

    return event


def update_employee_lifecycle_event(db: Session, event_id: int, data) -> EmployeeLifecycle:
    event = db.query(EmployeeLifecycle).filter(EmployeeLifecycle.id == event_id).first()
    if not event:
        raise NotFoundException("EmployeeLifecycle", event_id)

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(event, field, value)

    db.commit()
    db.refresh(event)
    return event


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE HISTORY
# ═══════════════════════════════════════════════════════════════════════════════

def get_employee_history(db: Session, employee_id: int) -> list[EmployeeHistory]:
    return db.query(EmployeeHistory).filter(
        EmployeeHistory.employee_id == employee_id
    ).order_by(EmployeeHistory.created_at.desc()).all()


def create_employee_history_entry(
    db: Session,
    employee_id: int,
    field_name: str,
    old_value: str,
    new_value: str,
    changed_by: Optional[int] = None,
    change_reason: Optional[str] = None,
) -> EmployeeHistory:
    # organization_id is NOT NULL on employee_history: take it from the employee (it was never set before).
    organization_id = db.query(Employee.organization_id).filter(Employee.id == employee_id).scalar()
    history = EmployeeHistory(
        employee_id=employee_id,
        organization_id=organization_id,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        changed_by=changed_by,
        change_reason=change_reason,
    )
    db.add(history)
    db.commit()
    db.refresh(history)
    return history


# ═══════════════════════════════════════════════════════════════════════════════
# ORG CHART
# ═══════════════════════════════════════════════════════════════════════════════

def get_org_chart(db: Session, organization_id: int) -> dict:
    employees = db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        Employee.job_title, Employee.department_id, Employee.status, Employee.reporting_manager_id
    ).filter(
        Employee.organization_id == organization_id,
        Employee.status == EmployeeStatus.ACTIVE
    ).all()

    # the manager on the employee record: the reporting line approvals and reviews use
    report_map = {e.id: e.reporting_manager_id for e in employees}

    departments = db.query(
        Department.id, Department.name
    ).filter(
        Department.id.in_([e.department_id for e in employees if e.department_id])
    ).all()

    dept_map = {d.id: d.name for d in departments}

    employee_map = {}
    for emp in employees:
        employee_map[emp.id] = {
            "id": emp.id,
            "name": f"{emp.first_name} {emp.last_name}",
            "job_title": emp.job_title,
            "department": dept_map.get(emp.department_id) if emp.department_id else None,
            "manager_id": report_map.get(emp.id),
            "status": emp.status,
            "children": [],
        }

    reporting_structure = []
    for emp in employees:
        manager_id = report_map.get(emp.id)
        if manager_id and manager_id in employee_map:
            employee_map[emp.id]["manager_name"] = employee_map[manager_id]["name"]
            employee_map[manager_id]["children"].append(employee_map[emp.id])
        else:
            reporting_structure.append(employee_map[emp.id])

    return {
        "employees": list(employee_map.values()),
        "reporting_structure": reporting_structure,
        "departments": dept_map,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE LIFECYCLE OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def change_manager(db: Session, data: ChangeManagerRequest, organization_id: Optional[int] = None, actor=None) -> Employee:
    """Change the manager on the employee record, the one reporting line the chart, approvals and reviews all read."""
    from app.modules.employee import ownership
    employee = get_employee_by_id(db, data.employee_id, organization_id)
    manager = ownership.get_org_employee_or_404(db, employee.organization_id, data.new_manager_id)
    old = db.get(Employee, employee.reporting_manager_id) if employee.reporting_manager_id else None
    employee.reporting_manager_id = manager.id
    db.commit()
    create_employee_history_entry(db, employee.id, "reporting_manager_id", _full_name(old) if old else None, _full_name(manager),
                                  changed_by=getattr(actor, "id", None), change_reason=data.reason)
    db.refresh(employee)
    return employee


def confirm_probation(db: Session, data: ConfirmProbationRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    employee = get_employee_by_id(db, data.employee_id)

    employee.status = EmployeeStatus.ACTIVE
    employee.confirmation_date = data.confirmation_date

    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="confirmation",
        event_date=data.confirmation_date,
        status="completed",
        reason=data.notes,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    _notify_email(
        "send_employee_lifecycle_email",
        email=employee.email,
        employee_name=_full_name(employee),
        event_type="confirmation",
        effective_date=str(data.confirmation_date) if data.confirmation_date else "",
        details=data.notes or "",
        organization_id=employee.organization_id,
        db=db,
    )

    return event


def _designation_in_org(db: Session, designation_id: int, organization_id: int):
    from app.modules.hr.models import Designation
    desig = db.query(Designation).filter(Designation.id == designation_id, Designation.organization_id == organization_id).first()
    if desig is None:
        raise NotFoundException("Designation", designation_id)
    return desig


def promote_employee(db: Session, data: PromoteEmployeeRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    employee = get_employee_by_id(db, data.employee_id, organization_id)

    if data.new_designation_id:
        _designation_in_org(db, data.new_designation_id, employee.organization_id)
        employee.designation_id = data.new_designation_id
        employee.job_title = _designation_in_org(db, data.new_designation_id, employee.organization_id).title
    if data.new_salary:
        employee.basic_salary = data.new_salary

    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="promotion",
        event_date=data.effective_date,
        status="completed",
        new_value={"designation_id": data.new_designation_id, "salary": str(data.new_salary)},
        reason=data.reason,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    _notify_email(
        "send_employee_lifecycle_email",
        email=employee.email,
        employee_name=_full_name(employee),
        event_type="promotion",
        effective_date=str(data.effective_date) if data.effective_date else "",
        details=data.reason or "",
        organization_id=employee.organization_id,
        db=db,
    )

    return event


def transfer_employee(db: Session, data: TransferEmployeeRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    employee = get_employee_by_id(db, data.employee_id, organization_id)

    if data.new_department_id:
        employee.department_id = data.new_department_id
    if data.new_manager_id:
        employee.reporting_manager_id = data.new_manager_id

    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="transfer",
        event_date=data.effective_date,
        status="completed",
        new_value={
            "department_id": data.new_department_id,
            "manager_id": data.new_manager_id,
            "location": data.new_location,
        },
        reason=data.reason,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    _notify_email(
        "send_employee_lifecycle_email",
        email=employee.email,
        employee_name=_full_name(employee),
        event_type="transfer",
        effective_date=str(data.effective_date) if data.effective_date else "",
        details=data.reason or "",
        organization_id=employee.organization_id,
        db=db,
    )

    return event


def _after_exit(db: Session, employee: Employee, *, exit_type: str, last_working_day=None, reason=None, actor=None) -> None:
    """Everything every exit path must do after the account is closed: the documents module's exit handling (tasks
    cancelled, review locks released, employee.exited) and an Offboarding case for clearance, assets and settlement."""
    from app.modules.hr.documents.hooks import on_employee_exited
    on_employee_exited(db, employee, exit_date=last_working_day, exit_type=exit_type, last_working_day=last_working_day)
    from app.modules.hr.offboarding.service import record_immediate_exit
    record_immediate_exit(db, employee, exit_type=exit_type, last_working_day=last_working_day, reason=reason, actor=actor)


def resign_employee(db: Session, data: ResignationRequest, organization_id: Optional[int] = None,
                    actor=None) -> EmployeeLifecycle:
    from app.core.privacy.sessions import revoke_all_sessions
    employee = get_employee_by_id(db, data.employee_id, organization_id)

    employee.status = EmployeeStatus.RESIGNED
    employee.is_active = False
    revoke_all_sessions(employee)

    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="resignation",
        event_date=data.resignation_date,
        status="completed",
        new_value={
            "status": "resigned",
            "last_working_date": str(data.last_working_date),
        },
        reason=data.reason,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    _after_exit(db, employee, exit_type="resignation", last_working_day=data.last_working_date, reason=data.reason, actor=actor)

    _notify_email(
        "send_employee_lifecycle_email",
        email=employee.email,
        employee_name=_full_name(employee),
        event_type="resignation",
        effective_date=str(data.last_working_date) if data.last_working_date else "",
        details=data.reason or "",
        organization_id=employee.organization_id,
        db=db,
    )

    return event


def exit_employee(db: Session, data: ExitEmployeeRequest, organization_id: Optional[int] = None,
                  actor=None) -> EmployeeLifecycle:
    """The single implementation of an employee exit (hr.service.exit_employee delegates here)."""
    from app.core.privacy.sessions import revoke_all_sessions
    employee = get_employee_by_id(db, data.employee_id, organization_id)

    employee.status = EmployeeStatus.TERMINATED
    employee.is_active = False
    revoke_all_sessions(employee)

    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="exit",
        event_date=data.exit_date,
        status="completed",
        new_value={
            "status": data.exit_type,
            "final_settlement_date": str(data.final_settlement_date),
        },
        reason=data.reason,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    exit_type = {"voluntary": "resignation", "involuntary": "termination"}.get(str(data.exit_type or "").lower(),
                                                                                str(data.exit_type or "").lower())
    _after_exit(db, employee, exit_type=exit_type, last_working_day=data.exit_date, reason=data.reason, actor=actor)

    _notify_email(
        "send_employee_lifecycle_email",
        email=employee.email,
        employee_name=_full_name(employee),
        event_type="exit",
        effective_date=str(data.exit_date) if data.exit_date else "",
        details=data.reason or "",
        organization_id=employee.organization_id,
        db=db,
    )

    return event


def get_employee_reports(db: Session, filters: Optional[dict] = None, organization_id: Optional[int] = None) -> list:
    query = db.query(Employee)
    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)
    if filters:
        if "department_id" in filters:
            query = query.filter(Employee.department_id == filters["department_id"])
        if "status" in filters:
            query = query.filter(Employee.status == filters["status"])
        if "search" in filters:
            search_term = f"%{filters['search']}%"
            query = query.filter(
                (Employee.first_name.ilike(search_term)) |
                (name_like(search_term)) |
                (Employee.email.ilike(search_term)) |
                (Employee.employee_id.ilike(search_term)) |
                (Employee.employee_code.ilike(search_term))
            )

    return query.order_by(Employee.created_at.desc()).all()


def export_employee_reports(db: Session, data: EmployeeExportRequest, organization_id: Optional[int] = None) -> list:
    return get_employee_reports(db, data.filters, organization_id)


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE COMPENSATION & BENEFITS
# ═══════════════════════════════════════════════════════════════════════════════

def create_employee_compensation(db: Session, data: EmployeeCompensationCreate, org_id: int,
                                 actor=None) -> EmployeeCompensation:
    comp = EmployeeCompensation(**data.model_dump(), organization_id=org_id)
    db.add(comp)
    db.commit()
    db.refresh(comp)
    _record(
        db, "payroll.compensation_added", actor, org_id,
        entity_type="EmployeeCompensation", entity_id=comp.id,
        **_compensation_target(db, comp),
        changes=activity_diff_object(comp),
    )
    # The first compensation record produces the initial salary confirmation (HR-CMP-001, L2: a second person approves it).
    from app.modules.hr import compensation_documents
    compensation_documents.after_compensation_created(db, actor, comp)
    return comp

def get_employee_compensations(db: Session, org_id: int, employee_id: Optional[int] = None) -> list[EmployeeCompensation]:
    query = db.query(EmployeeCompensation).filter(EmployeeCompensation.organization_id == org_id)
    if employee_id:
        query = query.filter(EmployeeCompensation.employee_id == employee_id)
    return query.all()

def get_employee_compensation(db: Session, comp_id: int, org_id: int) -> EmployeeCompensation:
    comp = db.query(EmployeeCompensation).filter(EmployeeCompensation.id == comp_id, EmployeeCompensation.organization_id == org_id).first()
    if not comp:
        raise NotFoundException("EmployeeCompensation", comp_id)
    return comp

def update_employee_compensation(db: Session, comp_id: int, data: EmployeeCompensationUpdate,
                                 org_id: int, actor=None) -> EmployeeCompensation:
    comp = get_employee_compensation(db, comp_id, org_id)
    update_data = data.model_dump(exclude_unset=True)
    from app.modules.super_admin.activity_service import changes_from, snapshot

    before = snapshot(comp, update_data.keys())
    for key, value in update_data.items():
        setattr(comp, key, value)
    db.commit()
    db.refresh(comp)
    _record(
        db, "payroll.compensation_updated", actor, org_id,
        entity_type="EmployeeCompensation", entity_id=comp.id,
        **_compensation_target(db, comp),
        changes=changes_from(before, update_data),
    )
    return comp

def delete_employee_compensation(db: Session, comp_id: int, org_id: int, actor=None) -> None:
    comp = get_employee_compensation(db, comp_id, org_id)
    target = _compensation_target(db, comp)
    from app.modules.hr.models import SalaryRevision
    db.query(SalaryRevision).filter(SalaryRevision.employee_compensation_id == comp_id).delete()
    db.delete(comp)
    db.commit()
    _record(db, "payroll.compensation_deleted", actor, org_id,
            entity_type="EmployeeCompensation", entity_id=comp_id, **target)

def create_employee_benefit(db: Session, data: EmployeeBenefitCreate, org_id: int,
                            actor=None) -> EmployeeBenefit:
    emp_benefit = EmployeeBenefit(**data.model_dump(), organization_id=org_id)
    db.add(emp_benefit)
    db.commit()
    db.refresh(emp_benefit)
    _record(
        db, "payroll.benefit_added", actor, org_id,
        entity_type="EmployeeBenefit", entity_id=emp_benefit.id,
        **_employee_target_for(db, emp_benefit.employee_id),
        changes=activity_diff_object(emp_benefit),
    )
    return emp_benefit


def _compensation_target(db: Session, comp) -> dict:
    """A compensation row is about an employee, so the feed names that employee.

    Only the target bits are returned; the caller owns ``entity_type``/
    ``entity_id``, which must stay the compensation row, not the employee.
    """
    employee_id = getattr(comp, "employee_id", None)
    if employee_id:
        employee = db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is not None:
            return {"target_name": _full_name(employee),
                    "target_code": employee.employee_code}
    return {"target_name": f"compensation #{getattr(comp, 'id', '?')}"}


def _employee_target_for(db: Session, employee_id) -> dict:
    """Target bits only — the caller owns ``entity_type``/``entity_id``, which for
    a benefit is the benefit row, not the employee it belongs to."""
    if employee_id:
        employee = db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is not None:
            return {"target_name": _full_name(employee),
                    "target_code": employee.employee_code}
    return {"target_name": f"employee #{employee_id}"}


def activity_diff_object(row) -> list:
    """Fields set on a freshly created row, for the detail panel."""
    from app.modules.super_admin.activity_service import diff, json_safe

    return diff({}, {c.name: json_safe(getattr(row, c.name, None))
                     for c in row.__table__.columns})

def get_employee_benefits(db: Session, org_id: int) -> list[EmployeeBenefit]:
    return db.query(EmployeeBenefit).filter(EmployeeBenefit.organization_id == org_id).all()

def delete_employee_benefit(db: Session, emp_benefit_id: int, org_id: int, actor=None) -> None:
    emp_benefit = db.query(EmployeeBenefit).filter(EmployeeBenefit.id == emp_benefit_id, EmployeeBenefit.organization_id == org_id).first()
    if not emp_benefit:
        raise NotFoundException("EmployeeBenefit", emp_benefit_id)
    target = _employee_target_for(db, getattr(emp_benefit, "employee_id", None))
    db.delete(emp_benefit)
    db.commit()
    _record(db, "payroll.benefit_deleted", actor, org_id,
            entity_type="EmployeeBenefit", entity_id=emp_benefit_id, **target)


def bulk_hard_delete_employees(db: Session, employee_ids: list[int], organization_id: int = None,
                               actor=None) -> dict:
    deleted = []
    failed = []
    for eid in employee_ids:
        try:
            q = db.query(Employee).filter(Employee.id == eid)
            if organization_id is not None:
                q = q.filter(Employee.organization_id == organization_id)
            emp = q.first()
            if not emp:
                failed.append({"id": eid, "reason": "Not found"})
                continue
            hard_delete_employee(db, eid, organization_id)
            deleted.append(eid)
        except Exception as ex:
            db.rollback()
            failed.append({"id": eid, "reason": str(ex)})
    _record(
        db, "employee.permanently_deleted", actor, organization_id,
        entity_type="Employee", entity_id=None,
        target_name=f"{len(employee_ids)} employees",
        counts={"total": len(employee_ids), "succeeded": len(deleted),
                "deleted": len(deleted), "failed": len(failed)},
        status="success" if not failed or deleted else "failed",
        details={"deleted_ids": deleted[:50],
                 "first_errors": [{"id": f["id"], "error": str(f["reason"])[:200]}
                                  for f in failed[:10]]},
        commit=True,
    )
    return {"deleted": deleted, "failed": failed}


def _project_fk_values(db: Session, table, ref_col_name: str, marked_pks: set) -> set:
    """Map a parent table's marked primary keys onto the column an FK targets."""
    pk_cols = list(table.primary_key.columns)
    if len(pk_cols) == 1 and pk_cols[0].name == ref_col_name:
        return {pk for (pk,) in marked_pks}
    vals = [pk for (pk,) in marked_pks]
    if not vals:
        return set()
    rows = db.execute(table.select().where(pk_cols[0].in_(vals))).all()
    return {getattr(r, ref_col_name) for r in rows if getattr(r, ref_col_name) is not None}


def _purge_employee_residuals(db: Session, employee_id: int) -> list[str]:
    """Delete every remaining row that references an employee being removed.

    `hard_delete_employee` cleans up the HR-owned tables explicitly, but many
    other modules (billing, assistant/chat, super-admin, knowledge, documents)
    also hold foreign keys onto `employees.id`. Rather than enumerate them,
    walk the FK graph from the employee — following only NOT NULL edges, which
    are the ones that actually block a hard delete — and remove the closure.
    Nullable FKs anywhere in the schema are severed with an UPDATE, then the
    owned rows are deleted children-before-parents."""
    from app.database import Base
    from sqlalchemy import tuple_

    # Force-register every model module so the FK graph is complete.
    import app.modules.hr.models  # noqa: F401
    import app.modules.employee.models  # noqa: F401
    import app.modules.billing.models  # noqa: F401
    import app.modules.assistant.models  # noqa: F401
    from app.modules.super_admin import models as _sam  # noqa: F401
    from app.modules.super_admin import command_center_models as _ccm  # noqa: F401

    tables = list(Base.metadata.tables.values())
    marked: dict[str, set] = {"employees": {(employee_id,)}}

    # Mark owned descendants through NOT NULL FKs only. Nullable references are
    # passive (approved_by, created_by, ...) and must not pull in whole other
    # entities such as the organization.
    changed = True
    while changed:
        changed = False
        for child in tables:
            for fk in child.foreign_keys:
                if fk.parent.nullable:
                    continue
                parent = fk.column.table
                parent_vals = marked.get(parent.name)
                if not parent_vals:
                    continue
                projected = _project_fk_values(db, parent, fk.column.name, parent_vals)
                if not projected:
                    continue
                pk_cols = list(child.primary_key.columns)
                if len(pk_cols) != 1:
                    continue
                rows = db.execute(child.select().where(fk.parent.in_(projected))).all()
                bucket = marked.setdefault(child.name, set())
                for r in rows:
                    pk = (getattr(r, pk_cols[0].name),)
                    if pk not in bucket:
                        bucket.add(pk)
                        changed = True

    covered = {name for name, pks in marked.items() if pks}

    # Sever every nullable FK that points at a row we are about to delete.
    for child in tables:
        for fk in child.foreign_keys:
            if not fk.parent.nullable or fk.column.table.name not in covered:
                continue
            ref_vals = _project_fk_values(db, fk.column.table, fk.column.name, marked[fk.column.table.name])
            if not ref_vals:
                continue
            db.execute(
                child.update().where(fk.parent.in_(ref_vals)).values({fk.parent.name: None})
            )

    # Order the remaining deletes children-before-parents on NOT NULL FKs.
    child_map: dict[str, set] = {}
    for tname in covered:
        for fk in Base.metadata.tables[tname].foreign_keys:
            parent_name = fk.column.table.name
            if parent_name == tname or parent_name not in covered or fk.parent.nullable:
                continue
            child_map.setdefault(parent_name, set()).add(tname)

    remaining = set(covered)
    order: list[str] = []
    while remaining:
        ready = sorted(t for t in remaining if not (child_map.get(t, set()) & remaining))
        if not ready:
            raise RuntimeError(
                f"Circular NOT NULL foreign-key dependency prevents deletion of employee "
                f"{employee_id}: {sorted(remaining)}"
            )
        for tname in ready:
            order.append(tname)
            remaining.discard(tname)

    purged = []
    for tname in order:
        table = Base.metadata.tables[tname]
        pks = marked[tname]
        pk_cols = list(table.primary_key.columns)
        if len(pk_cols) == 1:
            db.execute(table.delete().where(pk_cols[0].in_([pk for (pk,) in pks])))
        else:
            db.execute(table.delete().where(tuple_(*pk_cols).in_(list(pks))))
        purged.append(tname)
    return purged


def hard_delete_employee(db: Session, employee_id: int, organization_id: int = None) -> None:
    q = db.query(Employee).filter(Employee.id == employee_id)
    if organization_id is not None:
        q = q.filter(Employee.organization_id == organization_id)
    employee = q.first()
    if not employee:
        raise NotFoundException("Employee", employee_id)

    # Generated-document evidence is under retention: the FK purge below would delete it. Deactivate such a person instead.
    from app.modules.doc_templates.retention import employee_document_references
    refs = employee_document_references(db, employee_id)
    if refs:
        from app.core.exceptions import BadRequestException
        raise BadRequestException(
            "This person cannot be permanently deleted because they appear in document records that must be kept ("
            + ", ".join(refs) + "). Deactivate the account instead.")

    # Reassign reportees to NULL
    rpt_q = db.query(Employee).filter(Employee.reporting_manager_id == employee_id)
    if organization_id is not None:
        rpt_q = rpt_q.filter(Employee.organization_id == organization_id)
    rpt_q.update({"reporting_manager_id": None}, synchronize_session=False)

    # Nullify self-referencing creator/updater FKs
    db.query(Employee).filter(
        Employee.created_by == employee_id,
    ).update({"created_by": None}, synchronize_session=False)
    db.query(Employee).filter(
        Employee.updated_by == employee_id,
    ).update({"updated_by": None}, synchronize_session=False)

    # Delete one-to-one profile/relationship records
    db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee_id).delete(synchronize_session=False)
    db.query(EmployeeReporting).filter(EmployeeReporting.employee_id == employee_id).delete(synchronize_session=False)
    db.query(EmployeeLifecycle).filter(EmployeeLifecycle.employee_id == employee_id).delete(synchronize_session=False)
    db.query(EmployeeHistory).filter(EmployeeHistory.employee_id == employee_id).delete(synchronize_session=False)

    # Nullify other employees' reporting records that reference this employee as manager
    db.query(EmployeeReporting).filter(
        EmployeeReporting.manager_id == employee_id,
    ).update({"manager_id": None}, synchronize_session=False)
    db.query(EmployeeReporting).filter(
        EmployeeReporting.dotted_manager_id == employee_id,
    ).update({"dotted_manager_id": None}, synchronize_session=False)

    # Delete salary revisions before compensation records
    # FK: salary_revisions.employee_compensation_id -> employee_compensations.id
    emp_comp_ids = [r[0] for r in db.query(EmployeeCompensation.id).filter(
        EmployeeCompensation.employee_id == employee_id
    ).all()]
    if emp_comp_ids:
        db.query(SalaryRevision).filter(
            SalaryRevision.employee_compensation_id.in_(emp_comp_ids)
        ).delete(synchronize_session=False)

    # Delete compensation & allowance records
    db.query(EmployeeCompensation).filter(EmployeeCompensation.employee_id == employee_id).delete(synchronize_session=False)
    db.query(EmployeeBenefit).filter(EmployeeBenefit.employee_id == employee_id).delete(synchronize_session=False)
    db.query(Allowance).filter(Allowance.employee_id == employee_id).delete(synchronize_session=False)
    db.query(CompensationItem).filter(CompensationItem.employee_id == employee_id).delete(synchronize_session=False)

    # Delete HR operational records
    db.query(LeaveRequest).filter(LeaveRequest.employee_id == employee_id).delete(synchronize_session=False)
    db.query(LeaveBalance).filter(LeaveBalance.employee_id == employee_id).delete(synchronize_session=False)
    db.query(AttendanceRecord).filter(AttendanceRecord.employee_id == employee_id).delete(synchronize_session=False)
    db.query(ShiftRoster).filter(ShiftRoster.employee_id == employee_id).delete(synchronize_session=False)
    db.query(EssRequest).filter(EssRequest.employee_id == employee_id).delete(synchronize_session=False)

    # Delete performance records
    db.query(PerformanceGoal).filter(PerformanceGoal.employee_id == employee_id).delete(synchronize_session=False)
    db.query(PerformanceKpi).filter(PerformanceKpi.employee_id == employee_id).delete(synchronize_session=False)
    db.query(PerformanceFeedback).filter(PerformanceFeedback.employee_id == employee_id).delete(synchronize_session=False)
    db.query(Appraisal).filter(Appraisal.employee_id == employee_id).delete(synchronize_session=False)
    db.query(PerformanceReview).filter(PerformanceReview.employee_id == employee_id).delete(synchronize_session=False)

    # Delete learning records
    db.query(LearningEnrollment).filter(LearningEnrollment.employee_id == employee_id).delete(synchronize_session=False)
    db.query(LearningCertification).filter(LearningCertification.employee_id == employee_id).delete(synchronize_session=False)
    db.query(LearningSkill).filter(LearningSkill.employee_id == employee_id).delete(synchronize_session=False)
    db.query(LearningQuizAttempt).filter(LearningQuizAttempt.employee_id == employee_id).delete(synchronize_session=False)
    db.query(LearningTrainingProgramAssignment).filter(LearningTrainingProgramAssignment.employee_id == employee_id).delete(synchronize_session=False)

    # Delete recruitment records where employee was interviewer or approver
    db.query(RecruitmentInterviewFeedback).filter(
        RecruitmentInterviewFeedback.interviewer_id == employee_id
    ).delete(synchronize_session=False)
    db.query(RecruitmentOfferApproval).filter(
        RecruitmentOfferApproval.approver_id == employee_id
    ).delete(synchronize_session=False)

    # Delete travel approvals linked to employee's requests and where employee is approver
    emp_request_ids = [r[0] for r in db.query(TravelRequest.id).filter(TravelRequest.employee_id == employee_id).all()]
    if emp_request_ids:
        db.query(TravelApproval).filter(TravelApproval.request_id.in_(emp_request_ids)).delete(synchronize_session=False)
    db.query(TravelApproval).filter(TravelApproval.approver_id == employee_id).delete(synchronize_session=False)

    # Delete travel receipts linked to employee's expenses
    emp_expense_ids = [r[0] for r in db.query(TravelExpense.id).filter(TravelExpense.employee_id == employee_id).all()]
    if emp_expense_ids:
        db.query(TravelReceipt).filter(TravelReceipt.expense_id.in_(emp_expense_ids)).delete(synchronize_session=False)

    # Delete travel expense & request records (expenses first, FK: travel_receipts.expense_id -> travel_expenses.id)
    db.query(TravelExpense).filter(TravelExpense.employee_id == employee_id).delete(synchronize_session=False)
    db.query(TravelRequest).filter(TravelRequest.employee_id == employee_id).delete(synchronize_session=False)
    db.query(WfSuccession).filter(WfSuccession.employee_id == employee_id).delete(synchronize_session=False)

    # Delete time & compliance records (HR-owned tables only)
    db.query(ComplianceRecord).filter(ComplianceRecord.employee_id == employee_id).delete(synchronize_session=False)

    # Nullify employee_id on records where it's nullable (prevents FK violations for other employees' records)
    db.query(Asset).filter(Asset.employee_id == employee_id).update({"employee_id": None}, synchronize_session=False)
    db.query(HrDocument).filter(HrDocument.employee_id == employee_id).update({"employee_id": None}, synchronize_session=False)
    db.query(HrDocument).filter(HrDocument.approved_by == employee_id).update({"approved_by": None}, synchronize_session=False)
    db.query(HrDocument).filter(HrDocument.uploaded_by == employee_id).update({"uploaded_by": None}, synchronize_session=False)
    db.query(DocumentAssignment).filter(DocumentAssignment.employee_id == employee_id).delete(synchronize_session=False)
    db.query(DocumentAssignment).filter(DocumentAssignment.assigned_by == employee_id).update({"assigned_by": None}, synchronize_session=False)
    db.query(OnboardingNewHire).filter(OnboardingNewHire.employee_id == employee_id).update({"employee_id": None}, synchronize_session=False)
    db.query(OnboardingNewHire).filter(OnboardingNewHire.manager_id == employee_id).update({"manager_id": None}, synchronize_session=False)
    db.query(OnboardingPreboardingTask).filter(OnboardingPreboardingTask.employee_id == employee_id).update({"employee_id": None}, synchronize_session=False)

    # Delete records that are intrinsically owned by this employee (NOT NULL FK — can't nullify)
    db.query(EngagementSurvey).filter(EngagementSurvey.employee_id == employee_id).delete(synchronize_session=False)
    db.query(SupportTicket).filter(SupportTicket.raised_by == employee_id).delete(synchronize_session=False)
    db.query(ApprovalHistory).filter(ApprovalHistory.performed_by == employee_id).delete(synchronize_session=False)

    # Nullify remaining nullable FKs to this employee across HR, assets, org, learning & workforce planning
    db.query(Organization).filter(Organization.approved_by == employee_id).update({"approved_by": None}, synchronize_session=False)
    db.query(Holiday).filter(Holiday.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LeaveRequest).filter(LeaveRequest.reviewed_by == employee_id).update({"reviewed_by": None}, synchronize_session=False)
    db.query(ShiftRoster).filter(ShiftRoster.assigned_by == employee_id).update({"assigned_by": None}, synchronize_session=False)
    db.query(AssetMaintenanceRequest).filter(AssetMaintenanceRequest.reported_by_id == employee_id).update({"reported_by_id": None}, synchronize_session=False)
    db.query(AssetMaintenanceRequest).filter(AssetMaintenanceRequest.resolved_by == employee_id).update({"resolved_by": None}, synchronize_session=False)
    db.query(AssetRequest).filter(AssetRequest.employee_id == employee_id).update({"employee_id": None}, synchronize_session=False)
    db.query(AssetRequest).filter(AssetRequest.approved_by == employee_id).update({"approved_by": None}, synchronize_session=False)
    db.query(AssetReport).filter(AssetReport.generated_by == employee_id).update({"generated_by": None}, synchronize_session=False)

    db.query(PerformanceReview).filter(PerformanceReview.reviewer_id == employee_id).update({"reviewer_id": None}, synchronize_session=False)
    db.query(PerformanceReview).filter(PerformanceReview.hr_reviewer_id == employee_id).update({"hr_reviewer_id": None}, synchronize_session=False)
    db.query(PerformanceReview).filter(PerformanceReview.admin_reviewer_id == employee_id).update({"admin_reviewer_id": None}, synchronize_session=False)
    db.query(PerformanceFeedback).filter(PerformanceFeedback.reviewer_id == employee_id).update({"reviewer_id": None}, synchronize_session=False)
    db.query(Appraisal).filter(Appraisal.reviewer_id == employee_id).update({"reviewer_id": None}, synchronize_session=False)
    db.query(Appraisal).filter(Appraisal.hr_reviewer_id == employee_id).update({"hr_reviewer_id": None}, synchronize_session=False)
    db.query(Appraisal).filter(Appraisal.admin_reviewer_id == employee_id).update({"admin_reviewer_id": None}, synchronize_session=False)

    db.query(RecruitmentInterview).filter(RecruitmentInterview.interviewer_id == employee_id).update({"interviewer_id": None}, synchronize_session=False)
    db.query(RecruitmentDocument).filter(RecruitmentDocument.uploaded_by == employee_id).update({"uploaded_by": None}, synchronize_session=False)
    db.query(TravelReceipt).filter(TravelReceipt.verified_by == employee_id).update({"verified_by": None}, synchronize_session=False)

    db.query(WfPlan).filter(WfPlan.owner_id == employee_id).update({"owner_id": None}, synchronize_session=False)
    db.query(WfPlan).filter(WfPlan.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(WfPlan).filter(WfPlan.updated_by == employee_id).update({"updated_by": None}, synchronize_session=False)
    db.query(WfHeadcount).filter(WfHeadcount.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(WfHeadcount).filter(WfHeadcount.updated_by == employee_id).update({"updated_by": None}, synchronize_session=False)
    db.query(WfSuccession).filter(WfSuccession.successor_employee_id == employee_id).update({"successor_employee_id": None}, synchronize_session=False)
    db.query(WfSuccession).filter(WfSuccession.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(WfSuccession).filter(WfSuccession.updated_by == employee_id).update({"updated_by": None}, synchronize_session=False)
    db.query(WfReport).filter(WfReport.generated_by == employee_id).update({"generated_by": None}, synchronize_session=False)

    db.query(LearningCourse).filter(LearningCourse.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LearningPath).filter(LearningPath.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LearningCertification).filter(LearningCertification.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LearningAssessment).filter(LearningAssessment.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LearningTrainingProgram).filter(LearningTrainingProgram.instructor_id == employee_id).update({"instructor_id": None}, synchronize_session=False)
    db.query(LearningTrainingProgram).filter(LearningTrainingProgram.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(LearningCalendarEvent).filter(LearningCalendarEvent.created_by == employee_id).update({"created_by": None}, synchronize_session=False)

    # Nullify FKs from OTHER employees' lifecycle/history/document records pointing at this employee
    db.query(EmployeeLifecycle).filter(EmployeeLifecycle.initiated_by == employee_id).update({"initiated_by": None}, synchronize_session=False)
    db.query(EmployeeLifecycle).filter(EmployeeLifecycle.approved_by == employee_id).update({"approved_by": None}, synchronize_session=False)
    db.query(EmployeeHistory).filter(EmployeeHistory.changed_by == employee_id).update({"changed_by": None}, synchronize_session=False)
    db.query(HrDocumentVersion).filter(HrDocumentVersion.uploaded_by == employee_id).update({"uploaded_by": None}, synchronize_session=False)
    db.query(DocumentApprovalStep).filter(DocumentApprovalStep.approved_by == employee_id).update({"approved_by": None}, synchronize_session=False)
    db.query(DocumentApprovalLog).filter(DocumentApprovalLog.performed_by == employee_id).update({"performed_by": None}, synchronize_session=False)

    # Nullify FKs in platform admin module
    db.query(AuditLog).filter(AuditLog.performed_by == employee_id).update({"performed_by": None}, synchronize_session=False)
    db.query(Notification).filter(Notification.target_user_id == employee_id).update({"target_user_id": None}, synchronize_session=False)
    db.query(Notification).filter(Notification.created_by == employee_id).update({"created_by": None}, synchronize_session=False)
    db.query(SupportTicket).filter(SupportTicket.assigned_to == employee_id).update({"assigned_to": None}, synchronize_session=False)
    db.query(SecurityEvent).filter(SecurityEvent.user_id == employee_id).update({"user_id": None}, synchronize_session=False)
    db.query(SecurityEvent).filter(SecurityEvent.resolved_by == employee_id).update({"resolved_by": None}, synchronize_session=False)
    db.query(LoginActivity).filter(LoginActivity.user_id == employee_id).update({"user_id": None}, synchronize_session=False)

    db.flush()
    _purge_employee_residuals(db, employee_id)
    db.query(Employee).filter(Employee.id == employee_id).delete()
    db.commit()
