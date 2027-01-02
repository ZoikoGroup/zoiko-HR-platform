import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Column, Integer, String, Numeric, Boolean, Date, DateTime,
    Text, ForeignKey, UniqueConstraint, JSON, Index,
)
from sqlalchemy.orm import relationship, validates
from sqlalchemy.sql import func, false, true
from sqlalchemy.types import TypeDecorator, VARCHAR

from app.database import Base


class CaseInsensitiveEnum(TypeDecorator):
    impl = VARCHAR
    cache_ok = True

    def __init__(self, enum_class, *args, **kwargs):
        self.enum_class = enum_class
        self._value_to_enum = {e.value.lower(): e for e in enum_class}
        self._name_to_enum = {e.name.upper(): e for e in enum_class}
        super().__init__(*args, **kwargs)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, self.enum_class):
            return value.name
        if isinstance(value, str):
            try:
                return self.enum_class(value).name
            except ValueError:
                pass
            try:
                return self.enum_class[value.upper()].name
            except KeyError:
                pass
        raise ValueError(f"Invalid value for {self.enum_class.__name__}: {value}")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, self.enum_class):
            return value
        val_lower = value.lower()
        if val_lower in self._value_to_enum:
            return self._value_to_enum[val_lower]
        val_upper = value.upper()
        if val_upper in self._name_to_enum:
            return self._name_to_enum[val_upper]
        try:
            return self.enum_class(value)
        except ValueError:
            raise ValueError(f"Invalid enum value for {self.enum_class.__name__}: {value}")


class EmploymentType(str, enum.Enum):
    FULL_TIME  = "full_time"
    PART_TIME  = "part_time"
    CONTRACT   = "contract"
    INTERN     = "intern"
    PROBATION  = "probation"


class EmployeeStatus(str, enum.Enum):
    ACTIVE     = "active"
    INACTIVE   = "inactive"
    PENDING    = "pending"
    ON_LEAVE   = "on_leave"
    TERMINATED = "terminated"
    RESIGNED   = "resigned"
    DEACTIVATED = "deactivated"
    SUSPENDED  = "suspended"
    LOCKED     = "locked"
    ARCHIVED   = "archived"
    PASSWORD_RESET_REQUIRED = "password_reset_required"


class UserRole(str, enum.Enum):
    SUPER_ADMIN         = "super_admin"
    ADMIN               = "admin"
    HR_ADMIN            = "hr_admin"
    BILLING_ADMIN       = "billing_admin"
    MANAGER             = "manager"
    EMPLOYEE            = "employee"


class Gender(str, enum.Enum):
    MALE   = "male"
    FEMALE = "female"
    OTHER  = "other"


class SecurityActionPurpose(str, enum.Enum):
    INVITE       = "invite"
    RESET        = "reset"
    VERIFY_EMAIL = "verify_email"
    DOCUMENT_SIGN = "document_sign"      # candidate e-signature link for one generated document (doc_templates)
    ORG_REGISTRATION_OTP = "org_registration_otp"


class SecurityActionToken(Base):
    """Single-use, expiring token for org-admin account actions (invite setup,
    password reset). Only the SHA-256 hash of the token is stored — the raw
    token travels solely inside the emailed link.
    """
    __tablename__ = "security_action_tokens"
    __table_args__ = (
        Index("ix_security_action_tokens_token_hash", "token_hash"),
    )

    id              = Column(Integer, primary_key=True, index=True)
    email           = Column(String(255), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=True, index=True)
    purpose         = Column(CaseInsensitiveEnum(SecurityActionPurpose), nullable=False)
    token_hash      = Column(String(64), nullable=False)
    expires_at      = Column(DateTime, nullable=False)
    used_at         = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())
    # What the token is for when a purpose can have several live tokens per address (document_sign: "generated_document:<id>").
    reference       = Column(String(100), nullable=True, index=True)


class AuthSession(Base):
    """One signed-in session (app/core/privacy/sessions.py). Its id travels in both the access and the refresh token as
    `sid`, so ending the session (logout, a reused refresh token, a password or role change) stops both at once. The
    refresh token is rotated on every use: only `refresh_jti` is accepted, plus `previous_refresh_jti` for a few seconds
    after a rotation (two browser tabs refreshing together). No organization_id column on purpose: sessions are looked
    up by id before any tenant is known, and belong to the account, not to the tenant's data."""
    __tablename__ = "auth_sessions"

    id                   = Column(String(43), primary_key=True)
    employee_id          = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    refresh_jti          = Column(String(43), nullable=False)
    previous_refresh_jti = Column(String(43), nullable=True)
    rotated_at           = Column(DateTime, nullable=True)
    created_at           = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_used_at         = Column(DateTime, nullable=True)
    expires_at           = Column(DateTime, nullable=False)               # absolute end, however often it is refreshed
    revoked_at           = Column(DateTime, nullable=True, index=True)
    revoke_reason        = Column(String(40), nullable=True)
    ip_address           = Column(String(64), nullable=True)
    user_agent           = Column(String(255), nullable=True)


class AuthThrottle(Base):
    """Failed sign-in / code attempts per account (not per IP): app/core/privacy/throttle.py. `key` is e.g.
    "login:<normalised email>" or "otp:<normalised email>"; the address is stored hashed so the table holds no e-mail."""
    __tablename__ = "auth_throttles"

    key               = Column(String(80), primary_key=True)
    failures          = Column(Integer, nullable=False, default=0)
    window_started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    locked_until      = Column(DateTime, nullable=True)
    updated_at        = Column(DateTime, nullable=False, default=datetime.utcnow)


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("organization_id", "email", name="uq_employees_organization_email"),
    )

    id                  = Column(Integer, primary_key=True, index=True)
    email               = Column(String(255), nullable=False, index=True)
    hashed_password     = Column(String(255), nullable=False)
    employee_id         = Column(String(20), nullable=True, index=True)
    employee_code       = Column(String(20), unique=True, nullable=False)
    legacy_code         = Column(String(20), nullable=True)
    role                = Column(CaseInsensitiveEnum(UserRole), default=UserRole.EMPLOYEE, nullable=False)
    is_active           = Column(Boolean, default=True)
    first_name          = Column(String(100), nullable=False)
    last_name           = Column(String(100), nullable=False)
    phone               = Column(String(50), nullable=True)
    date_of_birth       = Column(Date, nullable=True)
    gender              = Column(CaseInsensitiveEnum(Gender), nullable=True)
    profile_picture     = Column(String(500), nullable=True)
    address             = Column(Text, nullable=True)
    job_title           = Column(String(200), nullable=False)
    employment_type     = Column(CaseInsensitiveEnum(EmploymentType), default=EmploymentType.FULL_TIME, nullable=False)
    status              = Column(CaseInsensitiveEnum(EmployeeStatus), default=EmployeeStatus.ACTIVE, nullable=False)
    date_of_joining     = Column(Date, nullable=False)
    basic_salary        = Column(Numeric(12, 2), nullable=True)
    department_id       = Column(Integer, ForeignKey("departments.id"), nullable=True)
    designation_id      = Column(Integer, ForeignKey("designations.id"), nullable=True)
    reporting_manager_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id"), nullable=True)
    work_email          = Column(String(255), nullable=True)
    personal_email      = Column(String(255), nullable=True)
    confirmation_date   = Column(Date, nullable=True)
    company             = Column(String(200), nullable=True)
    business_unit       = Column(String(200), nullable=True)
    division            = Column(String(200), nullable=True)
    team                = Column(String(200), nullable=True)     # the linked team's name (hr/org_structure.py)
    team_id             = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    ctc                 = Column(Numeric(12, 2), nullable=True)
    current_address     = Column(Text, nullable=True)
    permanent_address   = Column(Text, nullable=True)
    city                = Column(String(100), nullable=True)
    state               = Column(String(100), nullable=True)
    country             = Column(String(100), nullable=True)
    pincode             = Column(String(20), nullable=True)
    emergency_contacts  = Column(JSON, default=list, nullable=True)
    notification_preferences = Column(JSON, nullable=True)      # {email, sms, push}; None = never saved, defaults apply
    language            = Column(String(30), nullable=True)
    custom_fields       = Column(JSON, nullable=True)           # the organisation's own portal form fields (verified values)
    travel_preferences  = Column(JSON, nullable=True)           # {currency, per_diem, auto_notify}; None = never saved
    timezone            = Column(String(50), nullable=True)
    # Worker jurisdiction facts (doc_templates, ZHR-ELT-TPL-001 §4): where the person habitually works, not nationality.
    work_country        = Column(String(2), nullable=True)            # ISO 3166-1 alpha-2
    work_region         = Column(String(100), nullable=True)          # state / province name as in core/business_ids.REGIONS
    work_city           = Column(String(100), nullable=True)
    employing_entity_id = Column(Integer, ForeignKey("employer_entities.id"), nullable=True)
    worker_category     = Column(String(20), nullable=True)           # employee | intern | apprentice | contractor | casual
    contract_end_date   = Column(Date, nullable=True)
    # The person's own terms, copied from the accepted offer and editable by HR. The notice here wins over the company's rules.
    employment_type_key = Column(String(64), nullable=True)          # the organisation's own employment type (hr/employment_types.py)
    engagement_profile_slug = Column(String(60), nullable=True)      # the engagement profile agreed while hiring
    notice_period_value = Column(Integer, nullable=True)
    notice_period_unit  = Column(String(20), nullable=True)          # calendar_days | business_days | weeks | months
    created_at          = Column(DateTime, server_default=func.now())
    updated_at          = Column(DateTime, onupdate=func.now())
    created_by          = Column(Integer, ForeignKey("employees.id"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("employees.id"), nullable=True)

    # Session invalidation + forced change (ZHR-31). Tokens issued before
    # password_changed_at are rejected; must_change_password gates every route
    # except change-password until the user sets their own password.
    password_changed_at  = Column(DateTime, nullable=True)
    must_change_password = Column(Boolean, default=False, nullable=False, server_default=false())
    # False until the owner of the address has clicked the confirmation link we e-mailed. Accounts that existed before
    # this was introduced are treated as confirmed (the column defaults to true); every NEW account starts unconfirmed.
    email_verified       = Column(Boolean, default=True, nullable=False, server_default=true())
    email_verified_at    = Column(DateTime, nullable=True)
    # Second factor for PLATFORM accounts (ZHR-PRIV-001 B02). The secret is stored encrypted (core.crypto), never in clear.
    mfa_enabled          = Column(Boolean, default=False, nullable=False, server_default=false())
    mfa_secret           = Column(String(255), nullable=True)
    mfa_enrolled_at      = Column(DateTime, nullable=True)
    mfa_last_step        = Column(Integer, nullable=True)     # the last accepted time step: a code can be used once

    # departments.head_employee_id also links the two tables: say which column this relationship uses
    department     = relationship("Department", back_populates="employees", foreign_keys=[department_id])
    designation    = relationship("Designation", backref="employees", foreign_keys=[designation_id])
    reporting_manager = relationship("Employee", remote_side="Employee.id", foreign_keys=[reporting_manager_id], backref="reportees")
    organization   = relationship("Organization", back_populates="employees", foreign_keys=[organization_id])
    leave_requests = relationship("LeaveRequest", back_populates="employee", foreign_keys="LeaveRequest.employee_id")
    reviewed_leave_requests = relationship("LeaveRequest", back_populates="reviewer", foreign_keys="LeaveRequest.reviewed_by")
    learning_enrollments = relationship("LearningEnrollment", back_populates="employee")
    attendance_records = relationship("AttendanceRecord", back_populates="employee")
    assets = relationship("Asset", back_populates="employee")

    @validates("email")
    def _normalise_email(self, _key, value):
        """Every write stores the address trimmed and lower-cased (identity.normalize_email), so the per-organization unique
        key (organization_id, email) cannot be side-stepped by typing the same address in another case."""
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def full_name(self) -> str:
        # a missing first or last name must not print as "None" or leave a stray space
        return " ".join(part for part in (self.first_name, self.last_name) if part and str(part).strip()).strip()


def name_like(term: str):
    """Search condition: the last name, or first and last name together ("Kiran Shah"), matches `term` (an ILIKE pattern)."""
    from sqlalchemy import func, or_
    whole = func.coalesce(Employee.first_name, "") + " " + func.coalesce(Employee.last_name, "")
    return or_(Employee.last_name.ilike(term), whole.ilike(term))


# ── Phase 2 hot-path indexes (migration a2b3c4d5e6f7) ─────────────────────────
from sqlalchemy import Index as _Index  # noqa: E402

_Index("ix_employees_created_at", Employee.created_at)
_Index("ix_employees_org_created", Employee.organization_id, Employee.created_at)
_Index("ix_employees_department_id", Employee.department_id)
_Index("ix_employees_designation_id", Employee.designation_id)
_Index("ix_employees_reporting_manager_id", Employee.reporting_manager_id)

# ── E-mail identity (migration d1e2f3a4b5c6, docs/email-identity-per-organization.md) ──────────────────────────────────
# One address per organization ignoring case; platform accounts (no organization) unique among themselves. These are the
# race-proof guarantee; app/modules/employee/identity.py gives the friendly message before an insert ever gets here.
from sqlalchemy import func as _func, text as _text  # noqa: E402

_Index("uq_employees_org_lower_email", Employee.organization_id, _func.lower(Employee.email), unique=True,
       postgresql_where=_text("organization_id IS NOT NULL"), sqlite_where=_text("organization_id IS NOT NULL"))
_Index("uq_employees_platform_lower_email", _func.lower(Employee.email), unique=True,
       postgresql_where=_text("organization_id IS NULL"), sqlite_where=_text("organization_id IS NULL"))


# designations follow the employees' job titles (registers a session before_flush hook)
from app.modules.hr import designation_sync as _designation_sync  # noqa: E402,F401
# departments, teams, positions and managers: same organization only, no loops, names follow the record (after the hook above)
from app.modules.hr import org_structure as _org_structure  # noqa: E402,F401
