"""
modules/hr/service.py
---------------------
Business logic layer. This is WHERE the actual work happens.
"""

import logging
import os
import re
from datetime import date, datetime, timedelta
from typing import List, Optional
from sqlalchemy import func, or_, case, and_, false
from app.core.pagination import legacy_list, list_or_page, page_of, wants_page
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

logger = logging.getLogger("zoiko")


from app.modules.hr.models import (
    Employee, Department, Organization, OrganizationStatus, EmployeeStatus, EmploymentType, UserRole,
    AttendanceRecord, LeaveRequest, LeaveTypeConfig, LeaveSetting, LeaveBalance,
    CompensationItem,
    PayGrade, CompensationBand, SalaryComponent, SalaryStructure,
    StructureComponent, EmployeeCompensation, SalaryRevision,
    Allowance, Benefit, EmployeeBenefit,
    ComplianceRecord, EngagementSurvey, EssRequest,
    OnboardingNewHire, OnboardingPreboardingTask, OnboardingDocument,
    OnboardingChecklist, OnboardingChecklistItem,
    OnboardingOrientation, OnboardingOrientationAttendee, OnboardingActivity,
    PerformanceReview,
    PerformanceGoal, PerformanceKpi, PerformanceFeedback, Appraisal,
    TravelRequest, WorkforcePlan,
    RequestStatus, LeaveType, AttendanceStatus,
    Designation,
    EmployeeProfile, EmployeeReporting, EmployeeLifecycle, EmployeeHistory,
    TravelApproval, TravelExpense, TravelReceipt, TravelPolicy, TravelSetting,
    HrDocument, HrDocumentStatus,
)
from app.modules.hr.schemas import (
    DepartmentCreate, DepartmentUpdate,
    LoginRequest, RegisterRequest,
    AttendanceCreate, LeaveRequestCreate, LeaveRequestUpdate,
    LeaveTypeConfigCreate, LeaveTypeConfigUpdate, LeaveTypeConfigResponse,
    LeaveSettingCreate, LeaveSettingUpdate, LeaveSettingResponse,
    LeaveBalanceResponse, LeaveBalanceUpdate,
    LeaveDashboardStats, LeaveCalendarEvent, LeaveStatisticsResponse,
    CompensationCreate,
    PayGradeCreate, PayGradeUpdate,
    CompensationBandCreate, CompensationBandUpdate,
    SalaryComponentCreate, SalaryComponentUpdate,
    SalaryStructureCreate, SalaryStructureUpdate,
    StructureComponentCreate, StructureComponentUpdate,
    EmployeeCompensationCreate, EmployeeCompensationUpdate,
    SalaryRevisionCreate, AllowanceCreate, AllowanceUpdate,
    BenefitCreate, BenefitUpdate, EmployeeBenefitCreate,
    ComplianceRecordCreate, EngagementSurveyCreate,
    EssRequestCreate,
    OnboardingNewHireCreate, OnboardingNewHireUpdate,
    OnboardingPreboardingTaskCreate, OnboardingPreboardingTaskUpdate,
    OnboardingDocumentCreate, OnboardingDocumentUpdate,
    OnboardingChecklistCreate, OnboardingChecklistUpdate, OnboardingChecklistAssignmentCreate,
    OnboardingOrientationCreate, OnboardingOrientationUpdate,
    OnboardingOrientationAttendeeCreate, OnboardingOrientationAttendeeUpdate,
    PerformanceReviewCreate, PerformanceReviewUpdate,
    PerformanceGoalCreate, PerformanceGoalUpdate,
    PerformanceKpiCreate, PerformanceKpiUpdate,
    PerformanceFeedbackCreate,
    AppraisalCreate, AppraisalUpdate,
    ApplicationCreate, ApplicationResponse,
    InterviewFeedbackCreate, InterviewFeedbackResponse,
    OfferApprovalCreate, OfferApprovalResponse,
    RecruitmentAnalyticsResponse,
    TravelRequestCreate, TravelRequestUpdate, TravelRequestResponse,
    TravelApprovalCreate, TravelApprovalUpdate, TravelApprovalResponse,
    TravelExpenseCreate, TravelExpenseUpdate, TravelExpenseResponse,
    TravelReceiptCreate, TravelReceiptResponse,
    TravelPolicyCreate, TravelPolicyUpdate, TravelPolicyResponse,
    TravelSettingUpdate, TravelSettingResponse,
    TravelDashboardStats,
    WorkforcePlanCreate,
    EmployeeProfileCreate, EmployeeProfileUpdate,
    EmployeeReportingCreate, EmployeeReportingUpdate,
    EmployeeLifecycleCreate, EmployeeLifecycleUpdate,
    ChangeManagerRequest, ConfirmProbationRequest,
    PromoteEmployeeRequest, TransferEmployeeRequest,
    ResignationRequest, ExitEmployeeRequest,
    EmployeeExportRequest,
    EmployeeCreate, EmployeeUpdate,
    DesignationCreate, DesignationUpdate
)
from app.core.security import hash_password, verify_password, create_access_token, decode_access_token
from app.core.code_generation import generate_employee_code
from app.modules.hr import file_storage
from app.core.exceptions import (
    NotFoundException, AlreadyExistsException,
    UnauthorizedException, BadRequestException
)
# Only what this module does not define itself. It used to import ~35 more names from employee/service.py and then define
# its own functions with the same names further down, so the imports were silently replaced: the definitions below are
# what runs (several delegate to employee/service.py; others are separate HR-side versions).
from app.modules.employee.service import register_enterprise, derive_employee_id_prefix
from typing import TYPE_CHECKING
if TYPE_CHECKING:  # names used only in quoted annotations below
    from app.modules.hr.schemas import (UserCreateRequest, UserUpdateRequest, DepartmentSettingsData,
                                        DesignationSettingsData)


# Predefined role-based permissions
# Must stay in sync with app.core.dependencies.ROLE_PERMISSIONS.
ROLE_PERMISSIONS = {
    "super_admin": [
        "all",
        "manage_platforms", "manage_organizations", "view_reports", "manage_users",
        "manage_billing", "view_billing", "manage_payment_methods",
        "manage_plan", "view_plan_usage",
        "request_refund", "manage_discounts", "manage_addons",
        "cancel_subscription",
        "view_invoices",
        "manage_workforce", "view_delinquency",
        "manage_modules",
        "manage_access",
    ],
    "admin": [
        "manage_organization", "manage_users", "view_payroll",
        "manage_hr", "manage_departments", "manage_employees",
        "manage_attendance", "manage_leave", "manage_assets",
        "manage_learning", "manage_performance", "manage_recruitment",
        "manage_ess", "manage_travel", "manage_compliance",
    ],
    "billing_admin": [
        "manage_billing", "view_billing", "manage_payment_methods",
        "manage_plan", "view_plan_usage",
        "request_refund", "manage_discounts", "manage_addons",
        "cancel_subscription",
        "view_invoices",
    ],
    "hr_admin": [
        "manage_hr", "manage_departments", "manage_employees",
        "manage_attendance", "manage_leave", "manage_assets",
        "manage_learning", "manage_performance", "manage_recruitment",
        "manage_ess", "manage_travel", "manage_compliance",
    ],
    "manager": ["view_subordinates", "approve_attendance", "approve_leave", "manage_performance"],
    "employee": ["view_profile", "request_leave", "clock_in_out", "view_assets", "ess"],
}

def login_employee(db: Session, data: LoginRequest) -> dict:
    """Kept for old imports. The one sign-in implementation is employee/service.py (per-organization identity: an address can
    have an account in several organizations, and the person chooses when more than one password matches)."""
    from app.modules.employee import service as employee_service
    return employee_service.login_employee(db, data)


# E-mail identity is scoped PER ORGANIZATION (app/modules/employee/identity.py, shared with employee/service.py). There is no
# cross-organization uniqueness check any more: the same address may hold one account in each organization.
from app.modules.employee.models import name_like  # noqa: E402
from app.modules.employee import identity  # noqa: E402
from app.modules.employee.ownership import filter_ids  # noqa: E402  (performance lists scoped to a team)





# ════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT SERVICE (Organization Admin)
# ════════════════════════════════════════════════════════════════════════════

def _generate_temp_password(length: int = 12) -> str:
    """Generate a cryptographically reasonable temporary password."""
    import secrets
    import string
    chars = string.ascii_letters + string.digits
    return ''.join(secrets.choice(chars) for _ in range(length))


def _send_welcome_email(db: Session, employee, temporary_password: str, set_password_url: Optional[str] = None,
                        set_password_expires: Optional[str] = None) -> None:
    """Best-effort welcome email on employee creation — never blocks the action."""
    try:
        from app.services.email_service import send_employee_welcome_email

        org = None
        if employee.organization_id:
            org = db.query(Organization).filter(Organization.id == employee.organization_id).first()
        workspace_name = (org.organization_name or org.display_name or "") if org else ""
        send_employee_welcome_email(
            email=employee.email,
            employee_name=f"{employee.first_name or ''} {employee.last_name or ''}".strip() or employee.email,
            first_name=employee.first_name or employee.email,
            workspace_name=workspace_name,
            temporary_password=temporary_password,
            organization_id=employee.organization_id,
            db=db,
            set_password_url=set_password_url,
            set_password_expires=set_password_expires,
        )
    except Exception as e:
        logger.warning(f"[email] Failed to send welcome email to {employee.email}: {e}")


def create_organization_user(
    db: Session,
    data: "UserCreateRequest",
    organization_id: int,
    created_by_id: int,
    target_org_id: Optional[int] = None,
) -> Employee:
    """Create a user within the caller's organization.
    
    Only Organization Admin and Super Admin can call this.
    organization_id is injected server-side from the JWT token.
    Super Admin can specify target_org_id to create user in a different organization.
    """
    target_org = target_org_id or organization_id
    identity.ensure_email_free(db, data.email, target_org)      # unique within the target organization only

    temp_password = _generate_temp_password()
    role = data.role

    new_employee_code = generate_employee_code(db, organization_id=target_org)

    employee = Employee(
        email=data.email,
        hashed_password=hash_password(temp_password),
        employee_code=new_employee_code,
        role=role,
        is_active=True,
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone or "",
        job_title=_role_to_default_title(role),
        employment_type=EmploymentType.FULL_TIME,
        status=EmployeeStatus.ACTIVE,
        date_of_joining=date.today(),
        organization_id=target_org,
        created_by=created_by_id,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)

    _send_welcome_email(db, employee, temp_password)

    return employee, temp_password


def _role_to_default_title(role: UserRole) -> str:
    titles = {
        UserRole.ADMIN: "Organization Administrator",
        UserRole.HR_ADMIN: "HR Administrator",
        UserRole.EMPLOYEE: "Employee",
        UserRole.SUPER_ADMIN: "Super Administrator",
    }
    return titles.get(role, "Employee")
def _normalize_role(role_input) -> UserRole:
    """Convert any role input (string or enum) to a proper UserRole enum value."""
    if isinstance(role_input, UserRole):
        return role_input
    
    if isinstance(role_input, str):
        normalized = UserRole(role_input.lower() if role_input.lower() in [v.lower() for v in UserRole] else role_input)
        return normalized
    
    raise ValueError(f"Invalid role: {role_input}")


def get_organization_users(
    db: Session,
    organization_id: int,
    search: Optional[str] = None,
    role: Optional[UserRole] = None,
    status: Optional[str] = None,
    page: int = 1,
    per_page: int = 20,
    visible_roles: Optional[list] = None,
) -> dict:
    """List users within an organization with optional filtering/pagination.

    Args:
        visible_roles: If provided, only return users whose role is in this list.
                       Used to restrict visibility (e.g. HR Admin cannot see Organization Admin).
    """
    per_page = min(per_page, 100)
    query = db.query(Employee).filter(Employee.organization_id == organization_id)

    # Role-based visibility filter: restrict which roles the caller can see
    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))

    if search:
        term = f"%{search}%"
        query = query.filter(
            (Employee.first_name.ilike(term)) |
            (name_like(term)) |
            (Employee.email.ilike(term)) |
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
    users = query.order_by(Employee.created_at.desc()).offset(
        (page - 1) * per_page
    ).limit(per_page).all()

    return {"total": total, "page": page, "per_page": per_page, "items": users}


def get_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    """Get a single user by ID within the given organization.
    
    If skip_org_filter is True (for Super Admin), organization_id filter is skipped.
    """
    query = db.query(Employee).filter(Employee.id == user_id)
    if not skip_org_filter:
        query = query.filter(Employee.organization_id == organization_id)
    user = query.first()
    if not user:
        raise NotFoundException("User", user_id)
    return user


def update_organization_user(
    db: Session,
    user_id: int,
    data: "UserUpdateRequest",
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    """Update a user within the given organization.
    
    If skip_org_filter is True (for Super Admin), organization_id filter is skipped.
    """
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(user, field, value)
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)
    return user


def deactivate_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    """Soft-delete (deactivate) a user.
    
    If skip_org_filter is True (for Super Admin), organization_id filter is skipped.
    """
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    user.is_active = False
    user.status = EmployeeStatus.DEACTIVATED
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)
    return user


def activate_organization_user(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> Employee:
    """Reactivate a deactivated user.
    
    If skip_org_filter is True (for Super Admin), organization_id filter is skipped.
    """
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    user.is_active = True
    user.status = EmployeeStatus.ACTIVE
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)
    return user


def reset_user_password(
    db: Session,
    user_id: int,
    organization_id: int,
    updated_by_id: int,
    skip_org_filter: bool = False,
) -> tuple[Employee, str]:
    """Reset user's password and return temporary password.
    
    If skip_org_filter is True (for Super Admin), organization_id filter is skipped.
    """
    user = get_organization_user(db, user_id, organization_id, skip_org_filter)
    temp_password = _generate_temp_password()
    user.hashed_password = hash_password(temp_password)
    user.updated_by = updated_by_id
    db.commit()
    db.refresh(user)
    return user, temp_password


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
    db.flush()
    db.refresh(user)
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
    db.flush()
    db.refresh(user)
    return user

# ════════════════════════════════════════════════════════════════════════════
# DEPARTMENT SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_department(db: Session, data: DepartmentCreate, organization_id: int) -> Department:
    existing = db.query(Department).filter(
        Department.name.ilike(data.name),
        Department.organization_id == organization_id
    ).first()
    if existing:
        raise AlreadyExistsException("Department", "name")

    existing_code = db.query(Department).filter(
        Department.code.ilike(data.code),
        Department.organization_id == organization_id
    ).first()
    if existing_code:
        raise AlreadyExistsException("Department", "code")

    from app.core.code_generation import generate_business_code
    dept_code = generate_business_code(db, organization_id, "DEP", Department, "department_code")

    values = data.model_dump()
    head_id = values.pop("head_employee_id", None)
    dept = Department(**values, organization_id=organization_id, department_code=dept_code)
    if head_id is not None:
        _set_department_head(db, dept, head_id, organization_id)
    db.add(dept)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AlreadyExistsException("Department", field="code")
    db.refresh(dept)
    return dept


def get_department_by_id(db: Session, dept_id: int, organization_id: int) -> Department:
    dept = db.query(Department).filter(
        Department.id == dept_id,
        Department.organization_id == organization_id
    ).first()
    if not dept:
        raise NotFoundException("Department", dept_id)
    return dept


def update_department(db: Session, dept_id: int, data: DepartmentUpdate, organization_id: int) -> Department:
    dept = get_department_by_id(db, dept_id, organization_id)
    update_data = data.model_dump(exclude_unset=True)
    
    if "name" in update_data:
        existing = db.query(Department).filter(
            Department.name.ilike(update_data["name"]),
            Department.id != dept_id,
            Department.organization_id == organization_id
        ).first()
        if existing:
            raise AlreadyExistsException("Department", "name")

    if "is_active" in update_data and update_data["is_active"] is None:
        update_data.pop("is_active")  # null means "leave as is", never a third state
    if "is_active" in update_data and update_data["is_active"] != bool(dept.is_active):
        _check_department_status_change(db, dept, update_data["is_active"], organization_id)

    if "head_employee_id" in update_data:
        head_id = update_data.pop("head_employee_id")
        if head_id is None:
            dept.head_employee_id = None
            if "head" not in update_data:
                dept.head = None
        else:
            _set_department_head(db, dept, head_id, organization_id)
            update_data.pop("head", None)                  # the person's name wins over typed text

    for field, value in update_data.items():
        setattr(dept, field, value)

    db.commit()
    db.refresh(dept)
    return dept


def _set_department_head(db: Session, dept: Department, employee_id: int, organization_id: int) -> None:
    """The head must be an active employee of the organization. With "allow cross-department heads" off, someone who
    already heads another active department is refused. `head` keeps the person's name for older screens."""
    person = (db.query(Employee).filter(Employee.id == employee_id, Employee.organization_id == organization_id,
                                        Employee.is_active.isnot(False)).first())
    if person is None:
        raise BadRequestException("The head of department must be an active employee of your organization.")
    if not get_department_settings(db, organization_id).allow_cross_heads:
        other = (db.query(Department).filter(Department.organization_id == organization_id, Department.head_employee_id == employee_id,
                                             Department.is_active.isnot(False), Department.id != (dept.id or 0)).first())
        if other is not None:
            raise BadRequestException(f"{person.first_name or person.email} already heads {other.name}. "
                                      "Allow cross-department heads in Department settings, or pick someone else.")
    dept.head_employee_id = person.id
    dept.head = (f"{person.first_name or ''} {person.last_name or ''}".strip() or person.email)[:100]


def _check_department_status_change(db: Session, dept: Department, make_active: bool, organization_id: int) -> None:
    """Switching a department off or on must not leave the org chart inconsistent."""
    if make_active:
        parent = dept.parent_id and db.query(Department).filter(
            Department.id == dept.parent_id, Department.organization_id == organization_id
        ).first()
        if parent is not None and not parent.is_active:
            raise BadRequestException(
                f"Cannot activate '{dept.name}' while its parent department '{parent.name}' is inactive. Activate the parent first."
            )
        return

    active_employees = db.query(Employee).filter(
        Employee.department_id == dept.id,
        Employee.organization_id == organization_id,
        Employee.status == EmployeeStatus.ACTIVE,
    ).count()
    if active_employees:
        raise BadRequestException(
            f"Cannot deactivate '{dept.name}'. It still has {active_employees} active employee(s); "
            "move them to another department first."
        )
    active_children = db.query(Department).filter(
        Department.parent_id == dept.id,
        Department.organization_id == organization_id,
        Department.is_active == True,  # noqa: E712
    ).count()
    if active_children:
        raise BadRequestException(
            f"Cannot deactivate '{dept.name}'. It has {active_children} active sub-department(s); deactivate or move them first."
        )


def delete_department(db: Session, dept_id: int, organization_id: int) -> None:
    dept = get_department_by_id(db, dept_id, organization_id)
    active_count = db.query(Employee).filter(
        Employee.department_id == dept_id,
        Employee.status == EmployeeStatus.ACTIVE
    ).count()

    if active_count > 0:
        raise BadRequestException(
            f"Cannot delete department '{dept.name}'. It still has {active_count} active employee(s)."
        )

    dept.is_active = False
    db.commit()


    # modules/hr/service.py

def get_all_departments(db: Session, organization_id: int, include_inactive: bool = False) -> List[dict]:
    query = db.query(Department).filter(Department.organization_id == organization_id)
    if not include_inactive:
        query = query.filter(Department.is_active == True)
    departments = query.all()

    # Active headcount for every listed department in one grouped query (was one COUNT per department).
    counts = {}
    dept_ids = [d.id for d in departments]
    if dept_ids:
        counts = dict(
            db.query(Employee.department_id, func.count(Employee.id))
            .filter(Employee.department_id.in_(dept_ids), Employee.status == EmployeeStatus.ACTIVE)
            .group_by(Employee.department_id)
            .all()
        )

    result = []
    for dept in departments:
        active_emp_count = counts.get(dept.id, 0)

        dept_dict = {
            "id": dept.id,
            "name": dept.name,
            "code": dept.code,
            "department_code": dept.department_code,
            "description": dept.description,
            "is_active": dept.is_active,
            "created_at": dept.created_at,
            "head": dept.head,
            "head_employee_id": dept.head_employee_id,
            "head_name": dept.head_name,
            "budget": dept.budget,
            "spent_budget": dept.spent_budget,
            "utilization": dept.utilization,
            "establishment_year": dept.establishment_year,
            "parent_id": dept.parent_id,
            "organization_id": dept.organization_id,
            "employee_count": active_emp_count
        }
        result.append(dept_dict)
        
    return result


# ════════════════════════════════════════════════════════════════════════════
# EMPLOYEE SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_employee(db: Session, data: EmployeeCreate, organization_id: Optional[int] = None) -> Employee:
    resolved_org_id = organization_id or data.organization_id
    if not resolved_org_id:
        raise BadRequestException("organization_id is required to create an employee")
    identity.ensure_email_free(db, data.email, resolved_org_id)  # unique within this organization only

    if data.department_id:
        get_department_by_id(db, data.department_id, organization_id)


    employee_data = data.model_dump(exclude={"password"})
    employee = Employee(
        **employee_data,
        hashed_password=hash_password(data.password),
        employee_code=generate_employee_code(db, organization_id=resolved_org_id),
        organization_id=resolved_org_id,
    )

    db.add(employee)
    db.commit()
    db.refresh(employee)

    from app.modules.hr.documents.hooks import on_employee_created   # onboarding document checklist
    on_employee_created(db, employee)

    _send_welcome_email(db, employee, data.password)

    return employee


def get_all_employees(
    db: Session,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    department_id: Optional[int] = None,
    status: Optional[EmployeeStatus] = None,
    organization_id: Optional[int] = None,
    visible_roles: Optional[list] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(Employee)

    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)

    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))

    if search:
        search_term = f"%{search}%"
        query = query.filter(
            (Employee.first_name.ilike(search_term)) |
            (name_like(search_term))  |
            (Employee.email.ilike(search_term))      |
            (Employee.employee_code.ilike(search_term))
        )

    if department_id:
        query = query.filter(Employee.department_id == department_id)

    if status:
        query = query.filter(Employee.status == status)

    total = query.count()
    employees = query.order_by(Employee.id).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "items":    employees,
    }


def get_employee_by_id(db: Session, employee_id: int, organization_id: int) -> Employee:
    employee = db.query(Employee).filter(
        Employee.id == employee_id,
        Employee.organization_id == organization_id,
    ).first()
    if not employee:
        raise NotFoundException("Employee", employee_id)
    return employee


def update_employee(db: Session, employee_id: int, data: EmployeeUpdate, organization_id: Optional[int] = None) -> Employee:
    employee = get_employee_by_id(db, employee_id, organization_id)

    if data.department_id:
        get_department_by_id(db, data.department_id, organization_id)

    update_data = data.model_dump(exclude_unset=True)
    before = (employee.department_id, getattr(employee, "designation_id", None), employee.role)
    for field, value in update_data.items():
        setattr(employee, field, value)

    db.commit()
    db.refresh(employee)
    after = (employee.department_id, getattr(employee, "designation_id", None), employee.role)
    if before != after:
        from app.modules.hr.documents.hooks import on_employee_role_changed
        on_employee_role_changed(db, employee, from_role=before[2], to_role=employee.role, from_department_id=before[0],
                                 from_designation_id=before[1])
    return employee


def deactivate_employee(db: Session, employee_id: int, organization_id: Optional[int] = None) -> Employee:
    employee = get_employee_by_id(db, employee_id, organization_id)
    employee.is_active = False
    employee.status    = EmployeeStatus.TERMINATED

    event = EmployeeLifecycle(
        employee_id=employee_id,
        organization_id=employee.organization_id,
        event_type="exit",
        event_date=datetime.now().date(),
        status="completed",
        reason="Employee deactivated via admin action",
    )
    from app.core.privacy.sessions import revoke_all_sessions
    revoke_all_sessions(employee)
    db.add(event)
    db.commit()
    db.refresh(employee)
    from app.modules.hr.documents.hooks import on_employee_exited
    on_employee_exited(db, employee, exit_date=event.event_date, exit_type="deactivated")
    from app.modules.hr.offboarding.service import record_immediate_exit
    record_immediate_exit(db, employee, exit_type="termination", last_working_day=event.event_date,
                          reason="Employee deactivated via admin action")
    return employee


def get_hr_dashboard_stats(db: Session, organization_id: Optional[int] = None) -> dict:
    # Headcount is the current workforce: everyone in the organization who is active, whatever
    # their role (admins and managers work here too, so excluding them showed 2/1-style mismatches
    # against pages that count the whole organization).
    workforce_filter = [Employee.is_active.is_(True), Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ON_LEAVE])]
    if organization_id:
        workforce_filter.append(Employee.organization_id == organization_id)

    total = db.query(Employee).filter(*workforce_filter).count()
    active = db.query(Employee).filter(*workforce_filter, Employee.status == EmployeeStatus.ACTIVE).count()

    dept_query = db.query(Department.name, func.count(Employee.id)).join(
        Employee, Employee.department_id == Department.id
    ).filter(*workforce_filter, Employee.status == EmployeeStatus.ACTIVE)
    if organization_id:
        dept_query = dept_query.filter(Department.organization_id == organization_id)
    dept_breakdown = dept_query.group_by(Department.name).all()

    from app.modules.hr.models import (
        RecruitmentRequisition, RecruitmentCandidate, RecruitmentApplication,
        RecruitmentCandidateStatus, RequisitionStatus,
    )

    org_scope = [AttendanceRecord.organization_id == organization_id] if organization_id else []
    present_statuses = [
        AttendanceStatus.PRESENT, AttendanceStatus.LATE, AttendanceStatus.REMOTE,
    ]
    attendance_today = db.query(func.count(AttendanceRecord.id)).filter(
        *org_scope,
        AttendanceRecord.date == date.today(),
        AttendanceRecord.status.in_(present_statuses),
    ).scalar() or 0

    present_recent = db.query(func.count(AttendanceRecord.id)).filter(
        *org_scope,
        AttendanceRecord.date >= date.today() - timedelta(days=13),
        AttendanceRecord.status.in_(present_statuses),
    ).scalar() or 0
    # weekdays only: counting weekends as absences showed a fully present team as about 70%
    weekdays = sum(1 for i in range(14) if (date.today() - timedelta(days=i)).weekday() < 5)
    average_attendance = min(100.0, round((present_recent / (active * weekdays)) * 100, 1)) if active and present_recent else None

    open_positions = _open_seats(db, organization_id)

    app_filter = [RecruitmentApplication.organization_id == organization_id] if organization_id else []
    total_applications = db.query(func.count(RecruitmentApplication.id)).filter(*app_filter).scalar() or 0

    hired_filter = [RecruitmentCandidate.status == RecruitmentCandidateStatus.HIRED]
    if organization_id:
        hired_filter.append(RecruitmentCandidate.organization_id == organization_id)
    total_hired = db.query(func.count(RecruitmentCandidate.id)).filter(*hired_filter).scalar() or 0

    doc_filter = [HrDocument.organization_id == organization_id] if organization_id else []
    total_docs = db.query(func.count(HrDocument.id)).filter(*doc_filter).scalar() or 0
    approved_docs = db.query(func.count(HrDocument.id)).filter(
        *doc_filter, HrDocument.status == HrDocumentStatus.APPROVED
    ).scalar() or 0
    compliance_score = round((approved_docs / total_docs) * 100, 1) if total_docs else None      # no documents: no score

    return {
        "total_employees": total,
        "active_employees": active,
        "department_distribution": {name: count for name, count in dept_breakdown},
        "department_count": len(dept_breakdown),
        "attendance_today": attendance_today,
        "average_attendance": average_attendance,
        "open_positions": open_positions,
        "total_applications": total_applications,
        "total_hired": total_hired,
        "recruitment_pipeline": {
            "applications": total_applications,
            "hired": total_hired,
        },
        "compliance_score": compliance_score,
    }


def _org_currency(db, organization_id):
    """Resolve the currency for an organization from its stored currency or country."""
    from app.core.regions import currency_for
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if not org:
        return "USD"
    return org.currency or currency_for(getattr(org, "country", None), "USD")


def get_organization_details(db: Session, organization_id: int) -> dict:
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if not org:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("Organization", organization_id)

    admin = db.query(Employee).filter(
        Employee.organization_id == organization_id,
        Employee.role == UserRole.ADMIN,
        Employee.is_active == True
    ).first()
    from app.modules.billing.models import OrganizationEvaluation
    active_evaluation = db.query(OrganizationEvaluation).filter(
        OrganizationEvaluation.organization_id == organization_id,
        OrganizationEvaluation.status == "active",
    ).first()

    from app.modules.billing import seat_policy
    seats = seat_policy.usage(db, organization_id)
    if seats["plan"] == "evaluation":
        subscription_plan = "EVALUATION"
    elif seats["plan"]:
        subscription_plan = seats["plan"].upper()
    elif active_evaluation and active_evaluation.approved_package_scope:
        subscription_plan = active_evaluation.approved_package_scope.upper()
    else:
        subscription_plan = "NO PLAN"
    subscription_status = "active"

    total_employees = db.query(Employee).filter(
        Employee.organization_id == organization_id,
        Employee.is_active.is_(True),
        Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ON_LEAVE]),
    ).count()

    active_employees = db.query(Employee).filter(
        Employee.organization_id == organization_id,
        Employee.is_active.is_(True),
        Employee.status == EmployeeStatus.ACTIVE
    ).count()

    hr_admins = db.query(Employee).filter(
        Employee.organization_id == organization_id,
        Employee.role == UserRole.HR_ADMIN,
        Employee.is_active == True
    ).count()

    return {
        "id": org.id,
        "uuid": org.uuid,
        "organization_code": org.organization_code,
        "organization_name": org.organization_name,
        "display_name": org.display_name,
        "language": org.language,
        "website": org.website,
        "logo_url": org.logo_url,
        "name": org.name,
        "code": org.code,
        "status": org.status,
        "is_active": org.is_active,
        "domain": org.domain,
        "address": org.address,
        "country": org.country,
        "state": org.state,
        "city": org.city,
        "timezone": org.timezone,
        "currency": org.currency,
        "industry": org.industry,
        "created_at": org.created_at,
        "updated_at": org.updated_at,
        "admin_name": admin.full_name if admin else None,
        "admin_email": admin.email if admin else None,
        "admin_phone": admin.phone if admin else None,
        "subscription_plan": subscription_plan,
        "subscription_status": subscription_status,
        "subscription_end_date": None,
        "max_users": seats["seat_limit"],          # None = unlimited
        "seats_used": seats["seats_used"],
        "seats_remaining": seats["seats_remaining"],
        "total_employees": total_employees,
        "active_employees": active_employees,
        "hr_admins": hr_admins,
        "evaluation_ends_at": active_evaluation.evaluation_ends_at.isoformat() if active_evaluation and active_evaluation.evaluation_ends_at else None,
    }


def update_organization(db: Session, organization_id: int, data) -> dict:
    """Update own organization details (org admin)."""
    from app.core.exceptions import BadRequestException

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if not org:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("Organization", organization_id)

    update_fields = data.model_dump(exclude_unset=True)
    if not update_fields:
        raise BadRequestException("No fields to update")
    if update_fields.get("country"):
        from app.modules.billing import country_policy
        country_policy.check_org_country_change(db, organization_id, update_fields["country"])
        # Auto-update currency to match the new country unless explicitly overridden
        if "currency" not in update_fields:
            from app.core.regions import currency_for
            update_fields["currency"] = currency_for(update_fields["country"], "USD")

    for field, value in update_fields.items():
        setattr(org, field, value)

    db.commit()
    db.refresh(org)
    return {"message": "Organization updated successfully."}


def _open_seats(db: Session, organization_id) -> int:
    """Seats still to fill across open requisitions: the same figure as the Recruitment dashboard."""
    from app.modules.hr.models import RecruitmentRequisition, RequisitionStatus
    q = db.query(RecruitmentRequisition.openings, RecruitmentRequisition.filled).filter(
        RecruitmentRequisition.status == RequisitionStatus.OPEN)
    if organization_id:
        q = q.filter(RecruitmentRequisition.organization_id == organization_id)
    return sum(max((openings or 0) - (filled or 0), 0) for openings, filled in q.all())


def get_org_admin_dashboard_stats(db: Session, organization_id: int) -> dict:
    from app.modules.hr.models import Asset
    from datetime import date
    today = date.today()
    base_filter = Employee.organization_id == organization_id

    # ── Q1: Employee aggregates (was 4 separate queries) ────────────────────
    # Headcount covers the whole active workforce whatever the role: admins and managers work
    # here too, so counting only role=employee showed "1 active of 2 total" on this very page.
    workforce_filter = [
        Employee.is_active.is_(True),
        Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ON_LEAVE]),
    ]
    emp_agg = db.query(
        func.count(Employee.id).label("total_employees"),
        func.sum(case(
            (and_(Employee.status == EmployeeStatus.ACTIVE, Employee.is_active.is_(True)), 1),
            else_=0,
        )).label("active_employees"),
        func.sum(case(
            (and_(Employee.role == UserRole.HR_ADMIN, Employee.is_active == True), 1),
            else_=0,
        )).label("hr_admins"),
        func.coalesce(func.sum(case(
            (and_(Employee.status == EmployeeStatus.ACTIVE, Employee.role == UserRole.EMPLOYEE), Employee.basic_salary),
        )), 0).label("monthly_payroll"),
    ).filter(base_filter, *workforce_filter).first()

    total_employees = emp_agg.total_employees or 0
    active_employees = emp_agg.active_employees or 0
    hr_admins = emp_agg.hr_admins or 0
    monthly_payroll = float(emp_agg.monthly_payroll or 0)

    # ── Q2: Department + headcount + payroll by dept (was 3 queries) ────────
    dept_data = db.query(
        Department.name,
        func.count(Employee.id).label("count"),
        func.coalesce(func.sum(case(
            (and_(Employee.status == EmployeeStatus.ACTIVE, Employee.role == UserRole.EMPLOYEE), Employee.basic_salary),
        )), 0).label("amount"),
    ).join(Employee, Employee.department_id == Department.id).filter(
        Department.organization_id == organization_id,
        Employee.organization_id == organization_id,
        Employee.is_active.is_(True),
        Employee.status == EmployeeStatus.ACTIVE,
    ).group_by(Department.name).all()

    total_dept_count = sum(r.count for r in dept_data) or 1
    department_headcount = [{"name": r.name, "count": r.count, "pct": round(r.count / total_dept_count * 100)} for r in dept_data]
    payroll_by_department = [{"dept": r.name, "amount": float(r.amount)} for r in dept_data]
    departments = db.query(Department).filter(
        Department.organization_id == organization_id,
        Department.is_active == True,
    ).count()

    # ── Q3: Designations count ─────────────────────────────────────────────
    designations = db.query(Designation).filter(
        Designation.organization_id == organization_id,
    ).count()

    # ── Q4: Leave counts (was 2 queries) ───────────────────────────────────
    leave_agg = db.query(
        func.sum(case(
            (LeaveRequest.status == RequestStatus.PENDING, 1),
            else_=0,
        )).label("pending_leave_requests"),
        func.sum(case(
            (and_(LeaveRequest.status == RequestStatus.PENDING, LeaveRequest.employee_id.isnot(None)), 1),
            else_=0,
        )).label("pending_approvals"),
    ).filter(LeaveRequest.organization_id == organization_id).first()

    pending_leave_requests = leave_agg.pending_leave_requests or 0
    pending_approvals = leave_agg.pending_approvals or 0

    # ── Q5: Assets count ───────────────────────────────────────────────────
    assets = db.query(Asset).filter(
        Asset.organization_id == organization_id,
        Asset.deleted_at == None,
    ).count()

    # ── Q6: Attendance counts (was 3 queries) ──────────────────────────────
    att_agg = db.query(
        func.sum(case(
            (AttendanceRecord.date == today, 1),
            else_=0,
        )).label("attendance_today"),
        func.count(AttendanceRecord.id).label("total_attendance_records"),
        func.sum(case(
            (AttendanceRecord.status.in_([AttendanceStatus.PRESENT, AttendanceStatus.REMOTE]), 1),
            else_=0,
        )).label("present_records"),
    ).filter(AttendanceRecord.organization_id == organization_id).first()

    attendance_today = att_agg.attendance_today or 0
    total_attendance_records = att_agg.total_attendance_records or 0
    present_records = att_agg.present_records or 0
    average_attendance = round(present_records / total_attendance_records * 100, 1) if total_attendance_records else None

    # ── Q7: Attendance trend (30 days) ─────────────────────────────────────
    trend_start = today - timedelta(days=29)
    trend_counts = dict(
        db.query(AttendanceRecord.date, func.count(AttendanceRecord.id))
        .filter(
            AttendanceRecord.organization_id == organization_id,
            AttendanceRecord.date >= trend_start,
            AttendanceRecord.date <= today,
            AttendanceRecord.status.in_([AttendanceStatus.PRESENT, AttendanceStatus.REMOTE, AttendanceStatus.HALF_DAY]),
        )
        .group_by(AttendanceRecord.date)
        .all()
    )
    attendance_trend = [
        {"day": (today - timedelta(days=i)).strftime("%b %d"), "present": trend_counts.get(today - timedelta(days=i), 0)}
        for i in range(29, -1, -1)
    ]

    # ── Q8: Recent leave requests ──────────────────────────────────────────
    status_map = {
        RequestStatus.PENDING: "Pending",
        RequestStatus.APPROVED: "Approved",
        RequestStatus.REJECTED: "Rejected",
        RequestStatus.CANCELLED: "Cancelled",
        RequestStatus.COMPLETED: "Done",
        RequestStatus.IN_PROGRESS: "In Review",
    }
    badge_map = {
        "Approved": "teal", "Done": "teal", "Rejected": "red",
        "Cancelled": "red", "Pending": "amber", "In Review": "red",
    }
    recent_leaves = db.query(LeaveRequest, Employee).join(
        Employee, LeaveRequest.employee_id == Employee.id
    ).filter(
        LeaveRequest.organization_id == organization_id,
    ).order_by(LeaveRequest.updated_at.desc()).limit(4).all()

    recent_approvals = []
    for lr, emp in recent_leaves:
        initials = (emp.first_name[0] if emp.first_name else "") + (emp.last_name[0] if emp.last_name else "")
        badge_label = status_map.get(lr.status, lr.status.value.capitalize())
        recent_approvals.append({
            "initials": initials.upper(),
            "name": emp.full_name,
            "meta": f"{lr.leave_type.value.capitalize()} leave · {badge_label.lower()}",
            "badge": badge_label,
            "badgeColor": badge_map.get(badge_label, "amber"),
        })

    # ── Q9: Recent employees ───────────────────────────────────────────────
    recent_emps = db.query(Employee, Department, Designation).outerjoin(
        Department, Employee.department_id == Department.id
    ).outerjoin(
        Designation, Employee.designation_id == Designation.id
    ).filter(
        Employee.organization_id == organization_id,
        Employee.role != UserRole.SUPER_ADMIN,
    ).order_by(Employee.created_at.desc()).limit(5).all()

    recent_employees = []
    for emp, dept, desig in recent_emps:
        initials = (emp.first_name[0] if emp.first_name else "") + (emp.last_name[0] if emp.last_name else "")
        status_dot = "teal" if emp.status == EmployeeStatus.ACTIVE else ("amber" if emp.status == EmployeeStatus.ON_LEAVE else "off")
        status_label = emp.status.value.replace("_", " ").title() if emp.status else "Active"
        recent_employees.append({
            "initials": initials.upper(),
            "name": emp.full_name,
            "dept": dept.name if dept else "—",
            "designation": desig.title if desig else emp.job_title,
            "status": status_label,
            "statusColor": status_dot,
        })

    # ── Q10: Tenure ────────────────────────────────────────────────────────
    joining_dates = db.query(Employee.date_of_joining).filter(
        Employee.organization_id == organization_id,
        Employee.date_of_joining.isnot(None),
        Employee.status == EmployeeStatus.ACTIVE,
    ).all()
    if joining_dates:
        total_years = sum((today - d[0]).days / 365.25 for d in joining_dates if d[0])
        average_tenure_years = round(total_years / len(joining_dates), 1)
    else:
        average_tenure_years = 0

    return {
        "active_employees": active_employees,
        "hr_admins": hr_admins,
        "departments": departments,
        "designations": designations,
        "pending_leave_requests": pending_leave_requests,
        "pending_approvals": pending_approvals,
        "monthly_payroll": monthly_payroll,
        "assets": assets,
        "attendance_today": attendance_today,
        "total_employees": total_employees,
        "attendance_trend": attendance_trend,
        "payroll_by_department": payroll_by_department,
        "department_headcount": department_headcount,
        "recent_approvals": recent_approvals,
        "recent_employees": recent_employees,
        "average_attendance": average_attendance,
        "average_tenure_years": average_tenure_years,
        "open_positions": _open_seats(db, organization_id),
        "currency": _org_currency(db, organization_id),
    }


def get_org_admin_detailed_metrics(db: Session, organization_id: int) -> dict:
    from app.modules.hr.models import Asset, AttendanceRecord, LeaveRequest, Department as HRDepartment
    from app.modules.employee.models import Employee, EmployeeStatus, UserRole
    from datetime import date, timedelta
    today = date.today()

    emp_base = db.query(Employee).filter(Employee.organization_id == organization_id)
    active_emps = emp_base.filter(Employee.status == EmployeeStatus.ACTIVE, Employee.role == UserRole.EMPLOYEE)

    employees_by_dept = db.query(
        Department.name, func.count(Employee.id).label("count")
    ).join(Employee, Employee.department_id == Department.id, isouter=True).filter(
        Department.organization_id == organization_id
    ).group_by(Department.name).order_by(func.count(Employee.id).desc()).all()

    total_emp = sum(r.count for r in employees_by_dept) or 1
    department_headcount_detail = [{"name": r.name, "count": r.count, "pct": round(r.count / total_emp * 100)} for r in employees_by_dept]

    employees_by_status = db.query(
        Employee.status, func.count(Employee.id).label("count")
    ).filter(
        Employee.organization_id == organization_id,
        Employee.role == UserRole.EMPLOYEE
    ).group_by(Employee.status).all()
    status_breakdown = {s.status.value: s.count for s in employees_by_status}

    employees_by_type = db.query(
        Employee.employment_type, func.count(Employee.id).label("count")
    ).filter(
        Employee.organization_id == organization_id,
        Employee.status == EmployeeStatus.ACTIVE,
        Employee.role == UserRole.EMPLOYEE
    ).group_by(Employee.employment_type).all()
    type_breakdown = {t.employment_type.value: t.count for t in employees_by_type}

    employees_by_designation = db.query(
        Designation.title, func.count(Employee.id).label("count")
    ).join(Employee, Employee.designation_id == Designation.id, isouter=True).filter(
        Designation.organization_id == organization_id
    ).group_by(Designation.title).order_by(func.count(Employee.id).desc()).all()
    designation_breakdown = [{"title": r.title, "count": r.count} for r in employees_by_designation if r.title]

    att_status_counts = db.query(
        AttendanceRecord.status, func.count(AttendanceRecord.id).label("count")
    ).filter(
        AttendanceRecord.organization_id == organization_id,
        AttendanceRecord.date == today
    ).group_by(AttendanceRecord.status).all()
    attendance_today_breakdown = {s.status.value: s.count for s in att_status_counts}

    avg_hours = db.query(
        func.avg(
            func.extract("epoch", AttendanceRecord.check_out - AttendanceRecord.check_in) / 3600
        )
    ).filter(
        AttendanceRecord.organization_id == organization_id,
        AttendanceRecord.date == today,
        AttendanceRecord.check_in.isnot(None),
        AttendanceRecord.check_out.isnot(None),
    ).scalar() or 0.0

    week_ago = today - timedelta(days=7)
    weekly_attendance = db.query(func.count(AttendanceRecord.id)).filter(
        AttendanceRecord.organization_id == organization_id,
        AttendanceRecord.date >= week_ago,
        AttendanceRecord.date <= today,
        AttendanceRecord.status.in_([AttendanceStatus.PRESENT, AttendanceStatus.REMOTE, AttendanceStatus.HALF_DAY])
    ).scalar() or 0
    weekly_total = db.query(func.count(AttendanceRecord.id)).filter(
        AttendanceRecord.organization_id == organization_id,
        AttendanceRecord.date >= week_ago,
        AttendanceRecord.date <= today,
    ).scalar() or 1
    weekly_attendance_rate = round(weekly_attendance / weekly_total * 100, 1) if weekly_total else 0

    leaves_by_type = db.query(
        LeaveRequest.leave_type, func.count(LeaveRequest.id).label("count")
    ).filter(
        LeaveRequest.organization_id == organization_id,
        LeaveRequest.status == RequestStatus.PENDING
    ).group_by(LeaveRequest.leave_type).all()
    pending_leaves_by_type = [{"type": lt.leave_type.value, "count": lt.count} for lt in leaves_by_type]

    leaves_this_month = db.query(func.count(LeaveRequest.id)).filter(
        LeaveRequest.organization_id == organization_id,
        func.extract("month", LeaveRequest.start_date) == today.month,
        func.extract("year", LeaveRequest.start_date) == today.year,
    ).scalar() or 0

    payroll_by_dept = db.query(
        Department.name,
        func.coalesce(func.sum(Employee.basic_salary), 0).label("total"),
        func.count(Employee.id).label("headcount"),
        func.coalesce(func.avg(Employee.basic_salary), 0).label("average")
    ).join(Employee, Employee.department_id == Department.id).filter(
        Department.organization_id == organization_id,
        Employee.organization_id == organization_id,
        Employee.status == EmployeeStatus.ACTIVE,
        Employee.role == UserRole.EMPLOYEE
    ).group_by(Department.name).order_by(func.sum(Employee.basic_salary).desc()).all()
    total_payroll = sum(float(r.total) for r in payroll_by_dept)
    payroll_department_detail = [{
        "name": r.name,
        "total": float(r.total),
        "headcount": r.headcount,
        "average": round(float(r.average), 2),
        "pct": round(float(r.total) / total_payroll * 100, 1) if total_payroll else 0
    } for r in payroll_by_dept]

    assets = db.query(Asset).filter(
        Asset.organization_id == organization_id,
        Asset.deleted_at == None
    )
    total_assets = assets.count()
    assets_by_status = db.query(
        Asset.status, func.count(Asset.id).label("count")
    ).filter(
        Asset.organization_id == organization_id,
        Asset.deleted_at == None
    ).group_by(Asset.status).all()
    asset_status_breakdown = {s.status.value: s.count for s in assets_by_status} if assets_by_status else {}
    assigned_assets = db.query(func.count(Asset.id)).filter(
        Asset.organization_id == organization_id,
        Asset.employee_id.isnot(None),
        Asset.deleted_at == None
    ).scalar() or 0

    dept_managers = db.query(
        Department.name,
        func.count(Employee.id).label("count")
    ).join(Employee, Employee.department_id == Department.id).filter(
        Department.organization_id == organization_id,
        Employee.role.in_([UserRole.MANAGER, UserRole.HR_ADMIN]),
        Employee.is_active == True
    ).group_by(Department.name).all()
    dept_manager_map = {r.name: r.count for r in dept_managers}

    departments_detail = db.query(Department).filter(
        Department.organization_id == organization_id,
        Department.is_active == True
    ).all()
    department_details = [{
        "name": d.name,
        "headcount": next((r.count for r in employees_by_dept if r.name == d.name), 0),
        "managers": dept_manager_map.get(d.name, 0),
        "budget": float(d.budget) if d.budget else 0,
    } for d in departments_detail]

    new_hires_30 = emp_base.filter(
        Employee.date_of_joining >= today - timedelta(days=30),
        Employee.role == UserRole.EMPLOYEE
    ).count()

    total_hr_admins = db.query(func.count(Employee.id)).filter(
        Employee.organization_id == organization_id,
        Employee.role == UserRole.HR_ADMIN,
        Employee.is_active == True
    ).scalar() or 0

    return {
        "employee_metrics": {
            "total": emp_base.filter(Employee.role == UserRole.EMPLOYEE).count(),
            "active": active_emps.count(),
            "inactive": status_breakdown.get("inactive", 0),
            "on_leave": status_breakdown.get("on_leave", 0),
            "terminated": status_breakdown.get("terminated", 0) + status_breakdown.get("resigned", 0),
            "hr_admins": total_hr_admins,
            "status_breakdown": status_breakdown,
            "type_breakdown": type_breakdown,
        },
        "department_metrics": {
            "total": len(departments_detail),
            "details": department_details,
            "headcount_by_dept": department_headcount_detail,
        },
        "designation_breakdown": designation_breakdown,
        "attendance_metrics": {
            "today_breakdown": attendance_today_breakdown,
            "avg_working_hours": round(float(avg_hours), 2),
            "weekly_attendance_rate": weekly_attendance_rate,
            "average_attendance": round(
                (db.query(func.count(AttendanceRecord.id)).filter(
                    AttendanceRecord.organization_id == organization_id,
                    AttendanceRecord.status.in_([AttendanceStatus.PRESENT, AttendanceStatus.REMOTE])
                ).scalar() or 0) / (db.query(func.count(AttendanceRecord.id)).filter(
                    AttendanceRecord.organization_id == organization_id
                ).scalar() or 1) * 100, 1
            ),
        },
        "leave_metrics": {
            "pending_count": sum(r.count for r in leaves_by_type),
            "pending_by_type": pending_leaves_by_type,
            "this_month_count": leaves_this_month,
        },
        "payroll_metrics": {
            "total_monthly": float(sum(float(r.total) for r in payroll_by_dept)),
            "by_department": payroll_department_detail,
        },
        "asset_metrics": {
            "total": total_assets,
            "assigned": assigned_assets,
            "unassigned": total_assets - assigned_assets,
            "by_status": asset_status_breakdown,
        },
        "new_hires_30d": new_hires_30,
        "open_positions": 0,
        "currency": _org_currency(db, organization_id),
    }


def get_engagement_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import EngagementSurvey
    query = db.query(EngagementSurvey)
    if organization_id:
        query = query.filter(EngagementSurvey.organization_id == organization_id)
    total = query.count()
    avg_score = query.with_entities(func.avg(EngagementSurvey.score)).scalar() or 0
    return {
        "engagement_score": round(float(avg_score), 1),
        "active_surveys": total,
        "participation_rate": 0,
    }


def get_compensation_dashboard(db: Session, org_id: int) -> dict:
    from app.modules.hr.models import (
        PayGrade, CompensationBand, SalaryComponent, SalaryStructure,
        EmployeeCompensation, Allowance, Benefit, EmployeeBenefit,
        SalaryRevision,
    )
    return {
        "total_pay_grades": db.query(PayGrade).filter(PayGrade.organization_id == org_id).count(),
        "total_bands": db.query(CompensationBand).filter(CompensationBand.organization_id == org_id).count(),
        "total_components": db.query(SalaryComponent).filter(SalaryComponent.organization_id == org_id).count(),
        "total_structures": db.query(SalaryStructure).filter(SalaryStructure.organization_id == org_id).count(),
        "total_assignments": db.query(EmployeeCompensation).filter(EmployeeCompensation.organization_id == org_id).count(),
        "total_revisions": db.query(SalaryRevision).filter(SalaryRevision.organization_id == org_id).count(),
        "total_allowances": db.query(Allowance).filter(Allowance.organization_id == org_id).count(),
        "total_benefits": db.query(Benefit).filter(Benefit.organization_id == org_id).count(),
        "total_enrollments": db.query(EmployeeBenefit).filter(EmployeeBenefit.organization_id == org_id).count(),
    }


# ════════════════════════════════════════════════════════════════════════════
# ATTENDANCE SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_attendance_record(db: Session, data: AttendanceCreate, organization_id: Optional[int] = None) -> AttendanceRecord:
    record = AttendanceRecord(**data.model_dump())
    if organization_id:
        record.organization_id = organization_id
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_attendance_records(db: Session, employee_id: Optional[int] = None, organization_id: Optional[int] = None) -> list[AttendanceRecord]:
    query = db.query(AttendanceRecord)
    if organization_id:
        query = query.filter(AttendanceRecord.organization_id == organization_id)
    if employee_id:
        query = query.filter(AttendanceRecord.employee_id == employee_id)
    return query.order_by(AttendanceRecord.date.desc()).all()


# ════════════════════════════════════════════════════════════════════════════
# LEAVE SERVICE
# ════════════════════════════════════════════════════════════════════════════

def _compute_leave_days(start_date: date, end_date: date) -> int:
    return (end_date - start_date).days + 1

# ── Organization activity recording (ZHR-36) ──────────────────────────────────
# Lazy import: activity_service reads the super_admin models, which must not be
# pulled in at hr.service import time.

def _activity_record(db: Session, action_type: str, actor, organization_id, **kwargs) -> None:
    from app.modules.super_admin import activity_service

    organization_name = None
    if organization_id is not None:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        organization_name = (org.organization_name or org.display_name or org.name) if org else None
    activity_service.record_activity(
        db, action_type=action_type, actor=actor, organization_id=organization_id,
        organization_name=organization_name, **kwargs,
    )


def _actor_of(db: Session, actor):
    """Accept an Employee row, an id, or nothing."""
    if actor is None or isinstance(actor, Employee):
        return actor
    return db.query(Employee).filter(Employee.id == actor).first()


def _org_label(db: Session, org_id: int) -> str:
    org = db.query(Organization).filter(Organization.id == org_id).first()
    return (org.organization_name or org.display_name or org.name) if org else f"Organization {org_id}"


def _leave_target(db: Session, record) -> dict:
    employee = db.query(Employee).filter(Employee.id == record.employee_id).first()
    if employee is None:
        return {"target_name": f"leave request LV-{record.organization_id}-{record.id:04d}"}
    name = f"{employee.first_name} {employee.last_name}".strip() or employee.email
    return {"target_name": name,
            "target_code": f"LV-{record.organization_id}-{record.id:04d}"}


# ── Leave Requests ─────────────────────────────────────────────────────────

_NO_BALANCE_TYPES = (LeaveType.UNPAID, LeaveType.WORK_FROM_HOME)


def _year_balance(db: Session, employee_id: int, org_id: int, leave_type, year: int) -> Optional[LeaveBalance]:
    """The employee's balance of this leave type for that year. A leave in a year whose balance HR has not set up yet
    (typically next January) is held to that year's allowance: the leave policy's days for the type, else last year's
    total. The returned balance is not saved yet (id is None); the caller adds it when the leave is booked.
    None only when the employee has never had a balance of this type and the leave policy gives no days for it, so the
    approver decides, as before."""
    found = db.query(LeaveBalance).filter(
        LeaveBalance.employee_id == employee_id, LeaveBalance.organization_id == org_id,
        LeaveBalance.leave_type == leave_type, LeaveBalance.year == year,
    ).first()
    if found:
        return found
    code = getattr(leave_type, "value", leave_type)
    cfg = db.query(LeaveTypeConfig).filter(LeaveTypeConfig.organization_id == org_id,
                                           LeaveTypeConfig.code == code).first()
    earlier = db.query(LeaveBalance).filter(
        LeaveBalance.employee_id == employee_id, LeaveBalance.organization_id == org_id,
        LeaveBalance.leave_type == leave_type, LeaveBalance.year < year,
    ).order_by(LeaveBalance.year.desc()).first()
    if earlier is None and (cfg is None or not cfg.default_days_per_year):
        return None
    total = cfg.default_days_per_year if cfg is not None else earlier.total_days
    return LeaveBalance(employee_id=employee_id, organization_id=org_id, leave_type=earlier.leave_type if earlier is not None else leave_type,
                        total_days=total or 0, used_days=0, pending_days=0, year=year)


def check_leave_application(db: Session, data: LeaveRequestCreate, org_id: int) -> int:
    """Refuses an application that cannot be right (dates, reason, an employee outside the organization, clashes with
    another request, more days than are left) with a message the person can act on; returns the number of days."""
    if data.employee_id is None or not db.query(Employee.id).filter(Employee.id == data.employee_id, Employee.organization_id == org_id).first():
        raise BadRequestException("The employee for this leave request was not found in this organization.")
    if data.end_date < data.start_date:
        raise BadRequestException("The end date cannot be before the start date.")
    if data.start_date < date.today():
        raise BadRequestException("Leave cannot start in the past. Choose today or a later date.")
    from app.modules.hr import leave_documents
    if leave_documents.reason_required(data.leave_type) and len((data.reason or "").strip()) < 10:
        raise BadRequestException("Give a reason of at least 10 characters.")
    from app.modules.hr import leave_policy
    days = leave_policy.leave_days(db, org_id, data.start_date, data.end_date)   # weekends / holidays out when the policy says so
    if (data.end_date - data.start_date).days + 1 > 365:
        raise BadRequestException("A single leave request cannot be longer than a year.")
    # the leave type's rules from the organisation's leave policy: offered, notice, longest stretch, eligibility
    leave_policy.check_application(db, org_id, db.query(Employee).filter(Employee.id == data.employee_id).first(),
                                   data.leave_type, data.start_date, days)

    clash = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == data.employee_id,
        LeaveRequest.organization_id == org_id,
        LeaveRequest.status.in_([RequestStatus.PENDING, RequestStatus.IN_PROGRESS, RequestStatus.APPROVED]),
        LeaveRequest.start_date <= data.end_date,
        LeaveRequest.end_date >= data.start_date,
    ).first()
    if clash:
        raise BadRequestException(
            f"You already have a {clash.status.value} {clash.leave_type.value.replace('_', ' ')} request from "
            f"{clash.start_date.strftime('%d %b %Y')} to {clash.end_date.strftime('%d %b %Y')} that overlaps these dates."
        )

    if data.leave_type not in _NO_BALANCE_TYPES:
        balance = _year_balance(db, data.employee_id, org_id, data.leave_type, data.start_date.year)
        if balance:
            left = (balance.total_days or 0) - (balance.used_days or 0) - (balance.pending_days or 0)
            if days > left:
                label = data.leave_type.value.replace("_", " ")
                raise BadRequestException(f"You asked for {days} day(s) of {label} leave but only {max(left, 0)} day(s) are left for {data.start_date.year}.")
    return days


def create_leave_request(db: Session, data: LeaveRequestCreate, org_id: int, actor=None) -> LeaveRequest:
    from app.modules.hr import leave_policy
    days = leave_policy.leave_days(db, org_id, data.start_date, data.end_date)
    record = LeaveRequest(
        employee_id=data.employee_id,
        organization_id=org_id,
        leave_type=data.leave_type,
        start_date=data.start_date,
        end_date=data.end_date,
        days=days,
        reason=data.reason,
        status=RequestStatus.PENDING,
        handover_note=(getattr(data, "handover_note", None) or "").strip() or None,
        details=getattr(data, "details", None) or None,
    )
    from app.modules.hr import leave_documents
    leave_documents.protect_reason(record)      # a sickness reason never reaches the plain column
    db.add(record)
    db.commit()
    db.refresh(record)

    balance = _year_balance(db, data.employee_id, org_id, data.leave_type, data.start_date.year)
    if balance:
        if balance.id is None:          # first leave of a new year: that year's balance starts now
            db.add(balance)
        balance.pending_days = (balance.pending_days or 0) + days
        db.commit()

    _activity_record(
        db, "leave.requested", _actor_of(db, actor), org_id,
        entity_type="LeaveRequest", entity_id=record.id,
        **_leave_target(db, record),
        changes=[
            {"field": "leave_type", "label": "Leave type", "before": None, "after": data.leave_type},
            {"field": "days", "label": "Days", "before": None, "after": days},
            {"field": "status", "label": "Status", "before": None, "after": "pending"},
        ],
        commit=True,
    )
    from app.modules.hr import leave_notifications
    leave_notifications.leave_submitted(db, record)        # A5: the approver(s) hear about it in-app

    # Notify the employee that their leave request was submitted (non-blocking)
    try:
        from app.services.email_service import send_leave_request_submitted
        from app.config import settings
        employee = db.query(Employee).filter(Employee.id == record.employee_id).first()
        if employee:
            send_leave_request_submitted(
                email=employee.email,
                first_name=employee.first_name or "there",
                request_reference=f"LV-{org_id}-{record.id:04d}",
                leave_period_display=(
                    f"{record.start_date.strftime('%b %d, %Y')} – {record.end_date.strftime('%b %d, %Y')}"
                ),
                leave_request_url=f"{settings.FRONTEND_URL.rstrip('/')}/employee/leaves",
                db=db,
                organization_id=org_id,
            )
    except Exception as e:
        logger.warning(f"[email] Failed to notify employee about leave request {record.id}: {e}")

    leave_documents.after_created(db, record, _actor_of(db, actor))
    return record


def _reviewer_label(person) -> Optional[str]:
    """The name to show for whoever decided a request: full name, else first name, else their email."""
    if person is None:
        return None
    return person.full_name or (person.first_name or "").strip() or person.email or None


def get_leave_requests(
    db: Session,
    org_id: int,
    employee_id: Optional[int] = None,
    status: Optional[RequestStatus] = None,
    leave_type: Optional[LeaveType] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[int] = None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
    search: Optional[str] = None,
    department_name: Optional[str] = None,
    decided: Optional[bool] = None,
    employee_ids: Optional[list[int]] = None,
):
    """Leave requests, newest first: a plain list (capped) without page/per_page, else a page dict.

    search matches employee name, employee code or department name; department_name is an exact department name;
    decided=True keeps only approved/rejected requests."""
    query = (
        db.query(
            LeaveRequest,
            Employee.employee_code,
            Employee.first_name,
            Employee.last_name,
            Department.name.label("department_name"),
            Employee.id.label("emp_id"),
        )
        .join(Employee, LeaveRequest.employee_id == Employee.id)
        .outerjoin(Department, Employee.department_id == Department.id)
        .filter(LeaveRequest.organization_id == org_id)
    )

    if employee_ids is not None:                 # who the caller may see; an empty list matches nothing
        query = query.filter(LeaveRequest.employee_id.in_(list(employee_ids)))
    if employee_id:
        query = query.filter(LeaveRequest.employee_id == employee_id)
    if status:
        query = query.filter(LeaveRequest.status == status)
    if leave_type:
        query = query.filter(LeaveRequest.leave_type == leave_type)
    if start_date:
        query = query.filter(LeaveRequest.start_date >= start_date)
    if end_date:
        query = query.filter(LeaveRequest.end_date <= end_date)
    if department_id:
        query = query.filter(Employee.department_id == department_id)
    if department_name:
        query = query.filter(Department.name == department_name)
    if decided:
        query = query.filter(LeaveRequest.status.in_([RequestStatus.APPROVED, RequestStatus.REJECTED]))
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(or_(
            Employee.first_name.ilike(term), name_like(term), Employee.employee_code.ilike(term),
            (Employee.first_name + " " + Employee.last_name).ilike(term), Department.name.ilike(term),
        ))

    # created_at has second precision, so two requests applied in the same second tie;
    # the id tiebreak keeps the newest request first (ZHR-93).
    ordered = query.order_by(LeaveRequest.created_at.desc(), LeaveRequest.id.desc())
    paged = page_of(ordered, page, per_page) if wants_page(page, per_page) else None
    results = paged["items"] if paged else legacy_list(ordered, "/hr/leaves")

    reviewers = _rows_by_id(db, Employee, [row[0].reviewed_by for row in results])
    leave_requests = []
    for row in results:
        lr = row[0]
        employee_code = row[1]
        first_name = row[2]
        last_name = row[3]
        department_name = row[4]

        reviewer_name = _reviewer_label(reviewers.get(lr.reviewed_by)) if lr.reviewed_by else None
        decided = lr.status in (RequestStatus.APPROVED, RequestStatus.REJECTED)
        if decided and not reviewer_name:
            reviewer_name = "HR team"      # decided, but the deciding account is gone or was never recorded

        leave_requests.append({
            "id": lr.id,
            "employee_id": lr.employee_id,
            "employee_code": employee_code,
            "employee_name": f"{first_name} {last_name}",
            "department": department_name or "-",
            "organization_id": lr.organization_id,
            "leave_type": lr.leave_type,
            "start_date": lr.start_date,
            "end_date": lr.end_date,
            "days": lr.days,
            "reason": lr.reason,
            "status": lr.status,
            "reviewed_by": lr.reviewed_by,
            "reviewed_at": lr.reviewed_at,
            "approved_by": reviewer_name or "-",
            "reviewer_name": reviewer_name,
            "approval_date": lr.reviewed_at,
            "approval_comments": lr.decision_reason or "-",
            "decision_reason": lr.decision_reason,
            "has_sensitive_reason": bool(lr.reason_encrypted),
            "document_id": lr.document_id,
            "created_at": lr.created_at,
            "updated_at": lr.updated_at,
        })

    if paged:
        return {**paged, "items": leave_requests}
    return leave_requests


def get_leave_request(db: Session, leave_id: int, org_id: int) -> LeaveRequest:
    record = db.query(LeaveRequest).filter(
        LeaveRequest.id == leave_id,
        LeaveRequest.organization_id == org_id,
    ).first()
    if not record:
        raise NotFoundException("LeaveRequest", leave_id)
    return record


def update_leave_request(db: Session, leave_id: int, data: LeaveRequestUpdate, org_id: int, actor=None) -> LeaveRequest:
    from app.modules.super_admin.activity_service import changes_from, snapshot

    record = get_leave_request(db, leave_id, org_id)
    update_data = data.model_dump(exclude_unset=True)
    moved = False
    if "start_date" in update_data or "end_date" in update_data:
        start = update_data.get("start_date") or record.start_date
        end = update_data.get("end_date") or record.end_date
        update_data["start_date"], update_data["end_date"] = start, end
        _check_leave_move(db, record, start, end)              # leave calendar "Edit" (bug 27)
        moved = (start, end) != (record.start_date, record.end_date)
        from app.modules.hr import leave_policy
        update_data["days"] = leave_policy.leave_days(db, org_id, start, end)
    from app.modules.hr import leave_documents
    previous_status = getattr(record.status, "value", record.status)
    decision = update_data.get("status") if update_data.get("status") in (RequestStatus.APPROVED, RequestStatus.REJECTED) else None
    if decision is not None:
        leave_documents.record_decision(db, record, getattr(actor, "id", None), decision,
                                        update_data.pop("decision_reason", None) or record.decision_reason,
                                        update_data.pop("alternative_dates", None))
    before = snapshot(record, update_data.keys())
    old_range = (record.start_date, record.end_date)
    for key, value in update_data.items():
        setattr(record, key, value)
    if "status" in update_data:
        record.reviewed_at = datetime.utcnow()
        if getattr(actor, "id", None) is not None and update_data["status"] in (RequestStatus.APPROVED, RequestStatus.REJECTED):
            record.reviewed_by = actor.id
    db.commit()
    db.refresh(record)
    if {"status", "start_date", "end_date"} & set(update_data):
        _refresh_attendance_for_leave(db, record, old_range, "Leave updated: day recalculated.")
    if decision is not None:
        leave_documents.after_decided(db, record, actor)
    _activity_record(
        db, "leave.updated", _actor_of(db, actor), record.organization_id,
        entity_type="LeaveRequest", entity_id=record.id, **_leave_target(db, record),
        changes=changes_from(before, update_data),
    )
    from app.modules.hr import leave_notifications
    if decision is not None:
        # BUG-29: only a real transition notifies again. Editing an already approved/rejected leave (its dates, say)
        # used to send a second "Leave approved" notification for the same decision.
        if previous_status != getattr(decision, "value", decision):
            leave_notifications.leave_decided(db, record)      # A5
    elif update_data.get("status") == RequestStatus.CANCELLED and before.get("status") != RequestStatus.CANCELLED:
        leave_notifications.leave_cancelled(db, record)
    if moved and record.status != RequestStatus.CANCELLED:       # HR moved the leave: the person is told the new dates
        from app.modules.hr.hr_notifications import notify_employee
        notify_employee(db, record.organization_id, record.employee_id, "leave.rescheduled",
                        title=leave_notifications.period_label(record.start_date, record.end_date), link="/employee/leaves/history")
    return record


def _check_leave_move(db: Session, record: LeaveRequest, start, end) -> None:
    """New dates for a leave must make sense: the end not before the start, the leave still standing (a rejected or
    cancelled one is applied for again instead), and no overlap with another pending or approved leave of the same person."""
    if end < start:
        raise BadRequestException("The end date cannot be before the start date.")
    if record.status in (RequestStatus.REJECTED, RequestStatus.CANCELLED):
        raise BadRequestException("A rejected or cancelled leave cannot be moved. The employee can apply again.")
    clash = (db.query(LeaveRequest)
             .filter(LeaveRequest.employee_id == record.employee_id, LeaveRequest.id != record.id,
                     LeaveRequest.organization_id == record.organization_id,
                     LeaveRequest.status.in_([RequestStatus.PENDING, RequestStatus.IN_PROGRESS, RequestStatus.APPROVED]),
                     LeaveRequest.start_date <= end, LeaveRequest.end_date >= start)
             .first())
    if clash is not None:
        raise BadRequestException(f"These dates overlap another leave of this employee ({clash.start_date:%d %b %Y} – "
                                  f"{clash.end_date:%d %b %Y}). Choose other dates.")


def delete_leave_request(db: Session, leave_id: int, org_id: int, actor=None) -> None:
    record = get_leave_request(db, leave_id, org_id)
    target = _leave_target(db, record)  # read before the row is gone
    record_id, record_org = record.id, record.organization_id
    leave_days = (record.organization_id, record.employee_id, record.start_date, record.end_date)
    _release_pending_days(db, record)
    db.delete(record)
    db.commit()
    from app.modules.hr.attendance.leave_sync import refresh_days_for_leave
    refresh_days_for_leave(db, *leave_days, why="Leave deleted: day recalculated.")
    _activity_record(
        db, "leave.deleted", _actor_of(db, actor), record_org,
        entity_type="LeaveRequest", entity_id=record_id, **target,
    )


_OPEN_LEAVE = (RequestStatus.PENDING, RequestStatus.IN_PROGRESS)


def _refresh_attendance_for_leave(db: Session, record: LeaveRequest, old_range, why: str) -> None:
    """My Attendance plan B6: stored attendance days covered by the leave (and by its old dates, if they moved) follow
    the decision. Never raises."""
    from app.modules.hr.attendance.leave_sync import refresh_days_for_leave
    ranges = {(record.start_date, record.end_date)}
    if old_range and all(old_range):
        ranges.add(tuple(old_range))
    for start, end in ranges:
        refresh_days_for_leave(db, record.organization_id, record.employee_id, start, end, why=why)


def _release_pending_days(db: Session, record: LeaveRequest) -> None:
    """Gives back the days a still-open request was holding."""
    if record.status not in _OPEN_LEAVE:
        return
    balance = db.query(LeaveBalance).filter(
        LeaveBalance.employee_id == record.employee_id, LeaveBalance.organization_id == record.organization_id,
        LeaveBalance.leave_type == record.leave_type, LeaveBalance.year == record.start_date.year,
    ).first()
    if balance:
        balance.pending_days = max((balance.pending_days or 0) - (record.days or 0), 0)


def withdraw_leave_request(db: Session, record: LeaveRequest, actor=None) -> LeaveRequest:
    """The employee takes back a request that nobody has decided yet; its days go back to the balance."""
    if record.status not in _OPEN_LEAVE:
        raise BadRequestException(f"This request is already {getattr(record.status, 'value', record.status)} and can no longer be changed.")
    _release_pending_days(db, record)
    record.status = RequestStatus.CANCELLED
    db.commit()
    db.refresh(record)
    _activity_record(
        db, "leave.updated", _actor_of(db, actor), record.organization_id,
        entity_type="LeaveRequest", entity_id=record.id, **_leave_target(db, record),
        changes=[{"field": "status", "label": "Status", "before": "pending", "after": "cancelled"}],
    )
    from app.modules.hr import leave_notifications
    leave_notifications.leave_cancelled(db, record)         # A5: the approver(s) no longer need to act
    return record


def review_leave_request(db: Session, leave_id: int, data: LeaveRequestUpdate, org_id: int, reviewer_id: int) -> LeaveRequest:
    record = get_leave_request(db, leave_id, org_id)
    before_status = getattr(record.status, "value", record.status)
    update_data = data.model_dump(exclude_unset=True)
    from app.modules.hr import leave_documents
    if "status" in update_data:
        if update_data["status"] not in (RequestStatus.APPROVED, RequestStatus.REJECTED):
            raise BadRequestException("A review can only approve or reject a request.")
        if record.status not in _OPEN_LEAVE:
            raise BadRequestException(f"This request is already {before_status}; it has been decided and cannot be decided again.")
        # a reviewer's `reason` is the decision reason: the employee's own reason is never overwritten by a review
        leave_documents.record_decision(db, record, reviewer_id, update_data["status"],
                                        update_data.get("decision_reason") or update_data.get("reason"),
                                        update_data.get("alternative_dates"))
        record.status = update_data["status"]
        record.reviewed_by = reviewer_id
        record.reviewed_at = datetime.utcnow()
    elif "reason" in update_data and record.leave_type not in leave_documents.SENSITIVE_TYPES:
        record.reason = update_data["reason"]
    db.commit()
    db.refresh(record)

    if record.status in (RequestStatus.APPROVED, RequestStatus.REJECTED):
        balance = db.query(LeaveBalance).filter(
            LeaveBalance.employee_id == record.employee_id,
            LeaveBalance.organization_id == record.organization_id,
            LeaveBalance.leave_type == record.leave_type,
            LeaveBalance.year == record.start_date.year,
        ).first()
        if balance and record.status == RequestStatus.APPROVED:
            balance.pending_days = max((balance.pending_days or 0) - record.days, 0)
            balance.used_days += record.days
        elif balance and record.status == RequestStatus.REJECTED:
            balance.pending_days = max((balance.pending_days or 0) - record.days, 0)
        db.commit()
        approved = record.status == RequestStatus.APPROVED
        if approved:
            _refresh_attendance_for_leave(db, record, None, "Leave approved: day recalculated.")
        _activity_record(
            db, "leave.approved" if approved else "leave.rejected", _actor_of(db, reviewer_id), record.organization_id,
            entity_type="LeaveRequest", entity_id=record.id, **_leave_target(db, record),
            changes=[{"field": "status", "label": "Status", "before": before_status,
                      "after": getattr(record.status, "value", record.status)}],
        )

    # Notify the employee about the review decision (non-blocking)
    if record.status in (RequestStatus.APPROVED, RequestStatus.REJECTED):
        try:
            from app.services.email_service import send_leave_approved, send_leave_rejected
            from app.config import settings
            employee = db.query(Employee).filter(Employee.id == record.employee_id).first()
            org = db.query(Organization).filter(Organization.id == record.organization_id).first()
            if employee:
                if record.status == RequestStatus.APPROVED:
                    send_leave_approved(
                        email=employee.email,
                        first_name=employee.first_name or "there",
                        request_reference=f"LV-{record.organization_id}-{record.id:04d}",
                        leave_period_display=(
                            f"{record.start_date.strftime('%b %d, %Y')} – {record.end_date.strftime('%b %d, %Y')}"
                        ),
                        leave_request_url=f"{settings.FRONTEND_URL.rstrip('/')}/employee/leaves?request={record.id}",
                        workspace_name=(org.organization_name or org.display_name or "Your workspace") if org else "Your workspace",
                        db=db,
                        organization_id=record.organization_id,
                    )
                else:
                    send_leave_rejected(
                        email=employee.email,
                        first_name=employee.first_name or "there",
                        request_reference=f"LV-{record.organization_id}-{record.id:04d}",
                        leave_request_url=f"{settings.FRONTEND_URL.rstrip('/')}/employee/leaves?request={record.id}",
                        db=db,
                        organization_id=record.organization_id,
                    )
        except Exception as e:
            logger.warning(f"[email] Failed to notify employee about reviewed leave request {record.id}: {e}")

    if "status" in update_data:
        leave_documents.after_decided(db, record, _actor_of(db, reviewer_id))
        from app.modules.hr import leave_notifications
        leave_notifications.leave_decided(db, record)      # A5: the requester hears about it in-app
    return record


# ── Leave Type Configs ─────────────────────────────────────────────────────

def create_leave_type_config(db: Session, data: LeaveTypeConfigCreate, org_id: int, actor=None) -> LeaveTypeConfig:
    raw = data.model_dump()
    raw["code"] = raw["code"].strip().lower()
    existing = db.query(LeaveTypeConfig).filter(
        LeaveTypeConfig.organization_id == org_id,
        LeaveTypeConfig.code == raw["code"],
    ).first()
    if existing:
        raise AlreadyExistsException("LeaveTypeConfig", field=f"code '{raw['code']}'")
    record = LeaveTypeConfig(organization_id=org_id, **raw)
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AlreadyExistsException("LeaveTypeConfig", field=f"code '{raw['code']}'")
    db.refresh(record)
    _activity_record(
        db, "leave.type_created", _actor_of(db, actor), org_id,
        entity_type="LeaveTypeConfig", entity_id=record.id, target_name=record.name, target_code=record.code,
        changes=[{"field": "default_days_per_year", "label": "Days per year", "before": None,
                  "after": record.default_days_per_year}],
    )
    return record


def get_leave_type_configs(db: Session, org_id: int) -> list[LeaveTypeConfig]:
    return db.query(LeaveTypeConfig).filter(
        LeaveTypeConfig.organization_id == org_id,
    ).order_by(LeaveTypeConfig.code).all()


def get_leave_type_config(db: Session, config_id: int, org_id: int) -> LeaveTypeConfig:
    record = db.query(LeaveTypeConfig).filter(
        LeaveTypeConfig.id == config_id,
        LeaveTypeConfig.organization_id == org_id,
    ).first()
    if not record:
        raise NotFoundException("LeaveTypeConfig", config_id)
    return record


def update_leave_type_config(db: Session, config_id: int, data: LeaveTypeConfigUpdate, org_id: int, actor=None) -> LeaveTypeConfig:
    from app.modules.super_admin.activity_service import changes_from, snapshot

    record = get_leave_type_config(db, config_id, org_id)
    update_data = data.model_dump(exclude_unset=True)
    before = snapshot(record, update_data.keys())
    for key, value in update_data.items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    _activity_record(
        db, "leave.type_updated", _actor_of(db, actor), org_id,
        entity_type="LeaveTypeConfig", entity_id=record.id, target_name=record.name, target_code=record.code,
        changes=changes_from(before, update_data),
    )
    return record


def delete_leave_type_config(db: Session, config_id: int, org_id: int, actor=None) -> None:
    record = get_leave_type_config(db, config_id, org_id)
    name, code, record_id = record.name, record.code, record.id
    db.delete(record)
    db.commit()
    _activity_record(
        db, "leave.type_deleted", _actor_of(db, actor), org_id,
        entity_type="LeaveTypeConfig", entity_id=record_id, target_name=name, target_code=code,
    )


# ── Leave Settings ─────────────────────────────────────────────────────────

def get_leave_settings(db: Session, org_id: int) -> LeaveSetting:
    record = db.query(LeaveSetting).filter(
        LeaveSetting.organization_id == org_id,
    ).first()
    if not record:
        record = LeaveSetting(organization_id=org_id)
        db.add(record)
        db.commit()
        db.refresh(record)
    return record


def update_leave_settings(db: Session, org_id: int, data: LeaveSettingUpdate, actor=None) -> LeaveSetting:
    from app.modules.super_admin.activity_service import changes_from, snapshot

    record = get_leave_settings(db, org_id)
    update_data = data.model_dump(exclude_unset=True)
    before = snapshot(record, update_data.keys())
    for key, value in update_data.items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    _activity_record(
        db, "leave.settings_updated", _actor_of(db, actor), org_id,
        entity_type="LeaveSetting", entity_id=record.id, target_name=_org_label(db, org_id),
        changes=changes_from(before, update_data),
    )
    return record


def reset_leave_settings(db: Session, org_id: int, actor=None) -> None:
    record = db.query(LeaveSetting).filter(
        LeaveSetting.organization_id == org_id,
    ).first()
    if record:
        record_id = record.id
        db.delete(record)
        db.commit()
        _activity_record(
            db, "leave.settings_updated", _actor_of(db, actor), org_id,
            entity_type="LeaveSetting", entity_id=record_id, target_name=_org_label(db, org_id),
            details={"reset_to_defaults": True},
        )


# ── Leave Balances ─────────────────────────────────────────────────────────

def get_leave_balances(db: Session, org_id: int, employee_id: Optional[int] = None,
                       employee_ids: Optional[list[int]] = None) -> list[LeaveBalance]:
    from app.modules.hr import leave_policy
    leave_policy.ensure_balances(db, org_id, employee_ids if employee_id is None else [employee_id])
    query = db.query(LeaveBalance).filter(LeaveBalance.organization_id == org_id)
    if employee_ids is not None:
        query = query.filter(LeaveBalance.employee_id.in_(list(employee_ids)))
    if employee_id:
        query = query.filter(LeaveBalance.employee_id == employee_id)
    return query.order_by(LeaveBalance.employee_id, LeaveBalance.leave_type).all()


def init_leave_balance(db: Session, employee_id: int, org_id: int, year: int) -> None:
    configs = get_leave_type_configs(db, org_id)
    for config in configs:
        existing = db.query(LeaveBalance).filter(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.organization_id == org_id,
            LeaveBalance.leave_type == config.code,
            LeaveBalance.year == year,
        ).first()
        if not existing:
            balance = LeaveBalance(
                employee_id=employee_id,
                organization_id=org_id,
                leave_type=config.code,
                total_days=config.default_days_per_year,
                used_days=0,
                pending_days=0,
                year=year,
            )
            db.add(balance)
    db.commit()


def update_leave_balance(db: Session, balance_id: int, data: LeaveBalanceUpdate, org_id: int) -> LeaveBalance:
    record = db.query(LeaveBalance).filter(
        LeaveBalance.id == balance_id,
        LeaveBalance.organization_id == org_id,
    ).first()
    if not record:
        raise NotFoundException("LeaveBalance", balance_id)
    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    return record


# ── Leave Dashboard / Calendar ─────────────────────────────────────────────

def get_leave_dashboard(db: Session, org_id: int, visible_roles: Optional[list] = None,
                        employee_ids: Optional[set] = None) -> LeaveDashboardStats:
    """employee_ids: only these people are counted (None = the whole organization)."""
    mine = [] if employee_ids is None else [LeaveRequest.employee_id.in_(list(employee_ids))]
    base = db.query(LeaveRequest).filter(LeaveRequest.organization_id == org_id, *mine)
    total = base.count()
    pending = base.filter(LeaveRequest.status == RequestStatus.PENDING).count()
    approved = base.filter(LeaveRequest.status == RequestStatus.APPROVED).count()
    rejected = base.filter(LeaveRequest.status == RequestStatus.REJECTED).count()
    # Work From Home is a working arrangement, not time off: it is counted on its own and never
    # in the leave-days totals or in "on leave today".
    not_wfh = LeaveRequest.leave_type != LeaveType.WORK_FROM_HOME
    days_approved = db.query(func.coalesce(func.sum(LeaveRequest.days), 0)).filter(
        LeaveRequest.organization_id == org_id,
        LeaveRequest.status == RequestStatus.APPROVED,
        not_wfh, *mine,
    ).scalar()
    days_pending = db.query(func.coalesce(func.sum(LeaveRequest.days), 0)).filter(
        LeaveRequest.organization_id == org_id,
        LeaveRequest.status == RequestStatus.PENDING,
        not_wfh, *mine,
    ).scalar()
    emp_filters = [Employee.organization_id == org_id, Employee.status == EmployeeStatus.ACTIVE]
    if employee_ids is not None:
        emp_filters.append(Employee.id.in_(list(employee_ids)))
    if visible_roles:
        emp_filters.append(Employee.role.in_(visible_roles))
    employee_count = db.query(func.count(Employee.id)).filter(*emp_filters).scalar()
    today = date.today()
    covering_today = [
        LeaveRequest.organization_id == org_id,
        LeaveRequest.status == RequestStatus.APPROVED,
        LeaveRequest.start_date <= today,
        LeaveRequest.end_date >= today,
        *mine,
    ]
    # People, not requests: someone with two overlapping approvals is still one person.
    on_leave_today = db.query(func.count(func.distinct(LeaveRequest.employee_id))).filter(*covering_today, not_wfh).scalar()
    wfh_today = db.query(func.count(func.distinct(LeaveRequest.employee_id))).filter(
        *covering_today, LeaveRequest.leave_type == LeaveType.WORK_FROM_HOME).scalar()

    return LeaveDashboardStats(
        total_requests=total,
        pending_requests=pending,
        approved_requests=approved,
        rejected_requests=rejected,
        total_days_taken=days_approved,
        pending_days_taken=days_pending,
        approved_days_taken=days_approved,
        employee_count=employee_count,
        on_leave_today=on_leave_today,
        wfh=wfh_today,
    )


def get_leave_calendar(db: Session, org_id: int, year: Optional[int] = None, month: Optional[int] = None,
                       visible_ids: Optional[set] = None) -> list[LeaveCalendarEvent]:
    """visible_ids: whose leave the caller may see in full (None = everyone). For other colleagues the calendar only says
    that they are away: the kind of leave (sick, maternity ...) and requests still waiting are not shown."""
    query = db.query(LeaveRequest).filter(
        LeaveRequest.organization_id == org_id,
        LeaveRequest.status.in_([RequestStatus.APPROVED, RequestStatus.PENDING]),
    )
    # every leave that touches the period, so one running across a month (or year) end shows in both months
    if year:
        import calendar as _cal
        if month:
            first, last = date(year, month, 1), date(year, month, _cal.monthrange(year, month)[1])
        else:
            first, last = date(year, 1, 1), date(year, 12, 31)
        query = query.filter(LeaveRequest.start_date <= last, LeaveRequest.end_date >= first)
    elif month:
        query = query.filter(func.extract("month", LeaveRequest.start_date) == month)
    records = query.order_by(LeaveRequest.start_date).all()
    if visible_ids is not None:
        records = [r for r in records if r.employee_id in visible_ids or r.status == RequestStatus.APPROVED]

    people = _rows_by_id(db, Employee, [r.employee_id for r in records], Employee.organization_id == org_id)
    events = []
    for r in records:
        emp = people.get(r.employee_id)
        events.append(LeaveCalendarEvent(
            id=r.id,
            employee_id=r.employee_id,
            employee_name=emp.full_name if emp else "",
            leave_type=r.leave_type if visible_ids is None or r.employee_id in visible_ids else None,
            start_date=r.start_date,
            end_date=r.end_date,
            days=r.days,
            status=r.status,
        ))
    return events


def get_leave_statistics(db: Session, org_id: int, employee_ids: Optional[set] = None) -> LeaveStatisticsResponse:
    """employee_ids: only these people are counted (None = the whole organization)."""
    mine = [] if employee_ids is None else [LeaveRequest.employee_id.in_(list(employee_ids))]
    staff = [] if employee_ids is None else [Employee.id.in_(list(employee_ids))]
    total_employees = db.query(func.count(Employee.id)).filter(
        Employee.organization_id == org_id, *staff,
        Employee.status == EmployeeStatus.ACTIVE,
    ).scalar()
    total_requests = db.query(func.count(LeaveRequest.id)).filter(
        LeaveRequest.organization_id == org_id, *mine,
    ).scalar()
    approved_count = db.query(func.count(LeaveRequest.id)).filter(
        LeaveRequest.organization_id == org_id, *mine,
        LeaveRequest.status == RequestStatus.APPROVED,
    ).scalar()
    pending_count = db.query(func.count(LeaveRequest.id)).filter(
        LeaveRequest.organization_id == org_id, *mine,
        LeaveRequest.status == RequestStatus.PENDING,
    ).scalar()
    rejected_count = db.query(func.count(LeaveRequest.id)).filter(
        LeaveRequest.organization_id == org_id, *mine,
        LeaveRequest.status == RequestStatus.REJECTED,
    ).scalar()
    approval_rate = (approved_count / total_requests * 100) if total_requests else 0.0
    total_days = db.query(func.coalesce(func.sum(LeaveRequest.days), 0)).filter(
        LeaveRequest.organization_id == org_id, *mine,
        LeaveRequest.status == RequestStatus.APPROVED,
    ).scalar()
    avg_days = (total_days / approved_count) if approved_count else 0.0

    type_breakdown = db.query(
        LeaveRequest.leave_type,
        func.count(LeaveRequest.id).label("count"),
        func.coalesce(func.sum(LeaveRequest.days), 0).label("days"),
    ).filter(
        LeaveRequest.organization_id == org_id, *mine,
    ).group_by(LeaveRequest.leave_type).all()

    monthly = db.query(
        func.extract("year", LeaveRequest.created_at).label("yr"),
        func.extract("month", LeaveRequest.created_at).label("mo"),
        LeaveRequest.status.label("status"),
        func.count(LeaveRequest.id).label("count"),
    ).filter(
        LeaveRequest.organization_id == org_id, *mine,
    ).group_by("yr", "mo", LeaveRequest.status).order_by("yr", "mo").all()

    # BUG-28: the report's bars and its Rejected card need the per-status split, not just a monthly total.
    # Months with no requests are filled in by the report itself, so only months that exist are returned.
    by_month: dict[tuple[int, int], dict] = {}
    for row in monthly:
        key = (int(row.yr), int(row.mo))
        entry = by_month.setdefault(key, {"year": key[0], "month": key[1], "count": 0,
                                          "approved": 0, "pending": 0, "rejected": 0})
        entry["count"] += row.count
        status = getattr(row.status, "value", row.status)
        if status in ("approved", "pending", "rejected"):
            entry[status] += row.count
    monthly_trend = [by_month[key] for key in sorted(by_month)]

    return LeaveStatisticsResponse(
        total_employees=total_employees,
        total_requests=total_requests,
        approved_requests=approved_count,
        pending_requests=pending_count,
        rejected_requests=rejected_count,
        approval_rate=round(approval_rate, 2),
        average_days_per_request=round(avg_days, 2),
        leave_type_breakdown=[{"type": t.leave_type.value, "count": t.count, "days": t.days} for t in type_breakdown],
        monthly_trend=monthly_trend,
    )


# ════════════════════════════════════════════════════════════════════════════
# COMPENSATION SERVICE
# ════════════════════════════════════════════════════════════════════════════

# ── Pay Grades ──────────────────────────────────────────────────────────────

def _check_pay_range(low, high) -> None:
    if low is not None and low < 0:
        raise BadRequestException("The minimum salary cannot be negative.")
    if low is not None and high is not None and high < low:
        raise BadRequestException("The maximum salary cannot be lower than the minimum.")


def create_pay_grade(db: Session, data: PayGradeCreate, org_id: int) -> PayGrade:
    _check_pay_range(data.min_salary, data.max_salary)
    grade = PayGrade(**data.model_dump(), organization_id=org_id)
    db.add(grade)
    db.commit()
    db.refresh(grade)
    return grade

def get_pay_grades(db: Session, org_id: int) -> list[PayGrade]:
    return db.query(PayGrade).filter(PayGrade.organization_id == org_id).all()

def update_pay_grade(db: Session, grade_id: int, data: PayGradeUpdate, org_id: int) -> PayGrade:
    grade = db.query(PayGrade).filter(PayGrade.id == grade_id, PayGrade.organization_id == org_id).first()
    if not grade:
        raise NotFoundException("PayGrade", grade_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(grade, key, value)
    _check_pay_range(grade.min_salary, grade.max_salary)
    db.commit()
    db.refresh(grade)
    return grade

def delete_pay_grade(db: Session, grade_id: int, org_id: int) -> None:
    grade = db.query(PayGrade).filter(PayGrade.id == grade_id, PayGrade.organization_id == org_id).first()
    if not grade:
        raise NotFoundException("PayGrade", grade_id)
    db.delete(grade)
    db.commit()

# ── Compensation Bands ──────────────────────────────────────────────────────

def create_compensation_band(db: Session, data: CompensationBandCreate, org_id: int) -> CompensationBand:
    _check_pay_range(data.min_salary, data.max_salary)
    band = CompensationBand(**data.model_dump(), organization_id=org_id)
    db.add(band)
    db.commit()
    db.refresh(band)
    return band

def get_compensation_bands(db: Session, org_id: int) -> list[CompensationBand]:
    return db.query(CompensationBand).filter(CompensationBand.organization_id == org_id).all()

def update_compensation_band(db: Session, band_id: int, data: CompensationBandUpdate, org_id: int) -> CompensationBand:
    band = db.query(CompensationBand).filter(CompensationBand.id == band_id, CompensationBand.organization_id == org_id).first()
    if not band:
        raise NotFoundException("CompensationBand", band_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(band, key, value)
    _check_pay_range(band.min_salary, band.max_salary)
    db.commit()
    db.refresh(band)
    return band

def delete_compensation_band(db: Session, band_id: int, org_id: int) -> None:
    band = db.query(CompensationBand).filter(CompensationBand.id == band_id, CompensationBand.organization_id == org_id).first()
    if not band:
        raise NotFoundException("CompensationBand", band_id)
    db.delete(band)
    db.commit()

# ── Salary Components ──────────────────────────────────────────────────────

def _check_component_name(db: Session, org_id: int, name: str, exclude_id=None) -> None:
    q = db.query(SalaryComponent.id).filter(SalaryComponent.organization_id == org_id, func.lower(SalaryComponent.name) == name.lower())
    if exclude_id:
        q = q.filter(SalaryComponent.id != exclude_id)
    if q.first():
        raise BadRequestException(f"A salary component named '{name}' already exists. Use a different name or edit that component.")


def create_salary_component(db: Session, data: SalaryComponentCreate, org_id: int) -> SalaryComponent:
    _check_component_name(db, org_id, data.name)
    comp = SalaryComponent(**data.model_dump(), organization_id=org_id)
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp

def get_salary_components(db: Session, org_id: int) -> list[SalaryComponent]:
    return db.query(SalaryComponent).filter(SalaryComponent.organization_id == org_id).order_by(SalaryComponent.name).all()

def update_salary_component(db: Session, comp_id: int, data: SalaryComponentUpdate, org_id: int) -> SalaryComponent:
    comp = db.query(SalaryComponent).filter(SalaryComponent.id == comp_id, SalaryComponent.organization_id == org_id).first()
    if not comp:
        raise NotFoundException("SalaryComponent", comp_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("is_taxable") is None:
        changes.pop("is_taxable", None)
    if changes.get("name") and changes["name"].lower() != (comp.name or "").lower():
        _check_component_name(db, org_id, changes["name"], exclude_id=comp.id)
    for key, value in changes.items():
        setattr(comp, key, value)
    db.commit()
    db.refresh(comp)
    return comp

def delete_salary_component(db: Session, comp_id: int, org_id: int) -> None:
    comp = db.query(SalaryComponent).filter(SalaryComponent.id == comp_id, SalaryComponent.organization_id == org_id).first()
    if not comp:
        raise NotFoundException("SalaryComponent", comp_id)
    used = db.query(StructureComponent.id).filter(StructureComponent.component_id == comp.id).count()
    if used:
        raise BadRequestException(f"This component is used in {used} salary structure{'s' if used != 1 else ''}, so it cannot be deleted. Remove it from those structures first.")
    db.delete(comp)
    db.commit()

# ── Salary Structures ──────────────────────────────────────────────────────

def create_salary_structure(db: Session, data: SalaryStructureCreate, org_id: int) -> SalaryStructure:
    struct = SalaryStructure(**data.model_dump(), organization_id=org_id)
    db.add(struct)
    db.commit()
    db.refresh(struct)
    return struct

def get_salary_structures(db: Session, org_id: int) -> list[SalaryStructure]:
    return db.query(SalaryStructure).filter(SalaryStructure.organization_id == org_id).all()

def update_salary_structure(db: Session, struct_id: int, data: SalaryStructureUpdate, org_id: int) -> SalaryStructure:
    struct = db.query(SalaryStructure).filter(SalaryStructure.id == struct_id, SalaryStructure.organization_id == org_id).first()
    if not struct:
        raise NotFoundException("SalaryStructure", struct_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(struct, key, value)
    db.commit()
    db.refresh(struct)
    return struct

def delete_salary_structure(db: Session, struct_id: int, org_id: int) -> None:
    struct = db.query(SalaryStructure).filter(SalaryStructure.id == struct_id, SalaryStructure.organization_id == org_id).first()
    if not struct:
        raise NotFoundException("SalaryStructure", struct_id)
    db.delete(struct)
    db.commit()

# ── Structure Components ───────────────────────────────────────────────────

def _own_structure(db: Session, structure_id: int, org_id: int) -> SalaryStructure:
    struct = db.query(SalaryStructure).filter(SalaryStructure.id == structure_id, SalaryStructure.organization_id == org_id).first()
    if not struct:
        raise NotFoundException("SalaryStructure", structure_id)
    return struct


def _structure_component_view(db: Session, rows) -> list:
    """The rows with the component's name, type and default amount alongside (one query for the lot)."""
    rows = list(rows)
    comps = _rows_by_id(db, SalaryComponent, [r.component_id for r in rows])
    for r in rows:
        c = comps.get(r.component_id)
        r.component_name = c.name if c else None
        r.component_type = c.component_type if c else None
        r.default_amount = c.default_amount if c else None
    return rows


def create_structure_component(db: Session, data: StructureComponentCreate, org_id: int, structure_id: Optional[int] = None) -> StructureComponent:
    structure_id = structure_id or data.structure_id
    _own_structure(db, structure_id, org_id)
    comp = db.query(SalaryComponent).filter(SalaryComponent.id == data.component_id, SalaryComponent.organization_id == org_id).first()
    if not comp:
        raise BadRequestException("Choose a salary component from your organization's list.")
    if db.query(StructureComponent.id).filter(StructureComponent.structure_id == structure_id, StructureComponent.component_id == comp.id).first():
        raise BadRequestException(f"{comp.name} is already part of this salary structure. Change its amount instead of adding it again.")
    struct_comp = StructureComponent(structure_id=structure_id, component_id=comp.id, amount_or_formula=data.amount_or_formula)
    db.add(struct_comp)
    db.commit()
    db.refresh(struct_comp)
    return _structure_component_view(db, [struct_comp])[0]

def get_structure_components(db: Session, structure_id: int, org_id: int) -> list[StructureComponent]:
    _own_structure(db, structure_id, org_id)
    rows = db.query(StructureComponent).filter(StructureComponent.structure_id == structure_id).order_by(StructureComponent.id).all()
    return _structure_component_view(db, rows)

def update_structure_component(db: Session, structure_id: int, struct_comp_id: int, data: StructureComponentUpdate, org_id: int) -> StructureComponent:
    _own_structure(db, structure_id, org_id)
    row = db.query(StructureComponent).filter(StructureComponent.id == struct_comp_id, StructureComponent.structure_id == structure_id).first()
    if not row:
        raise NotFoundException("StructureComponent", struct_comp_id)
    row.amount_or_formula = data.amount_or_formula
    db.commit()
    db.refresh(row)
    return _structure_component_view(db, [row])[0]

def delete_structure_component(db: Session, struct_comp_id: int, org_id: int, structure_id: Optional[int] = None) -> None:
    struct_comp = db.query(StructureComponent).filter(StructureComponent.id == struct_comp_id).first()
    if not struct_comp or (structure_id is not None and struct_comp.structure_id != structure_id):
        raise NotFoundException("StructureComponent", struct_comp_id)
    _own_structure(db, struct_comp.structure_id, org_id)
    db.delete(struct_comp)
    db.commit()


# ── Employee Compensation ───────────────────────────────────────────────────

def create_employee_compensation(db: Session, data: EmployeeCompensationCreate, org_id: int) -> EmployeeCompensation:
    comp = EmployeeCompensation(**data.model_dump(), organization_id=org_id)
    db.add(comp)
    db.commit()
    db.refresh(comp)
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

def update_employee_compensation(db: Session, comp_id: int, data: EmployeeCompensationUpdate, org_id: int) -> EmployeeCompensation:
    comp = db.query(EmployeeCompensation).filter(EmployeeCompensation.id == comp_id, EmployeeCompensation.organization_id == org_id).first()
    if not comp:
        raise NotFoundException("EmployeeCompensation", comp_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(comp, key, value)
    db.commit()
    db.refresh(comp)
    return comp

def delete_employee_compensation(db: Session, comp_id: int, org_id: int) -> None:
    comp = db.query(EmployeeCompensation).filter(EmployeeCompensation.id == comp_id, EmployeeCompensation.organization_id == org_id).first()
    if not comp:
        raise NotFoundException("EmployeeCompensation", comp_id)
    db.query(SalaryRevision).filter(SalaryRevision.employee_compensation_id == comp_id).delete()
    db.delete(comp)
    db.commit()

# ── Salary Revisions ────────────────────────────────────────────────────────

def create_salary_revision(db: Session, data: SalaryRevisionCreate, org_id: int) -> SalaryRevision:
    emp_comp = db.query(EmployeeCompensation).filter(EmployeeCompensation.id == data.employee_compensation_id, EmployeeCompensation.organization_id == org_id).first()
    if not emp_comp:
        raise NotFoundException("EmployeeCompensation", data.employee_compensation_id)
    # A revision recorded here is a DRAFT: it reaches the employee (HR-CMP-005) and payroll only after an approver who is not
    # the requester approves it (compensation_documents).
    revision = SalaryRevision(**data.model_dump(), organization_id=org_id, employee_id=emp_comp.employee_id,
                              currency=emp_comp.currency, status="DRAFT", revision_type="annual_review")
    db.add(revision)
    db.commit()
    db.refresh(revision)
    return revision

def get_salary_revisions(db: Session, org_id: int, page: Optional[int] = None, per_page: Optional[int] = None):
    return list_or_page(db.query(SalaryRevision).filter(SalaryRevision.organization_id == org_id), page, per_page, label="/hr/compensation/revisions")


def update_salary_revision(db: Session, revision_id: int, data, org_id: int) -> SalaryRevision:
    revision = db.query(SalaryRevision).filter(
        SalaryRevision.id == revision_id,
        SalaryRevision.organization_id == org_id,
    ).first()
    if not revision:
        raise NotFoundException("SalaryRevision", revision_id)
    if revision.status not in (None, "DRAFT", "REJECTED"):
        raise BadRequestException("This revision is waiting for approval or has been approved; it can no longer be edited.")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(revision, key, value)
    db.commit()
    db.refresh(revision)
    return revision


def delete_salary_revision(db: Session, revision_id: int, org_id: int) -> None:
    revision = db.query(SalaryRevision).filter(
        SalaryRevision.id == revision_id,
        SalaryRevision.organization_id == org_id,
    ).first()
    if not revision:
        raise NotFoundException("SalaryRevision", revision_id)
    db.delete(revision)
    db.commit()


# ── Allowances ─────────────────────────────────────────────────────────────

def _employee_names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    out = {}
    for e in db.query(Employee).filter(Employee.id.in_(ids)).all():
        out[e.id] = (f"{e.first_name or ''} {e.last_name or ''}".strip()) or e.email
    return out


def _allowance_view(allowance: Allowance, names: dict) -> dict:
    return {
        "id": allowance.id, "employee_id": allowance.employee_id, "employee_name": names.get(allowance.employee_id),
        "allowance_type": allowance.allowance_type, "amount": allowance.amount, "effective_date": allowance.effective_date,
        "created_at": allowance.created_at, "updated_at": allowance.updated_at,
    }


def _require_employee(db: Session, employee_id: int, org_id: int) -> None:
    """The employee has to exist in THIS organization: a typed-in number that matches nobody, or somebody else's
    employee, is refused instead of creating an allowance for no one."""
    found = db.query(Employee.id).filter(Employee.id == employee_id, Employee.organization_id == org_id).first()
    if not found:
        raise BadRequestException("The selected employee was not found in this organization. Choose an employee from the list.")


def _check_allowance_duplicate(db: Session, org_id: int, employee_id: int, allowance_type: str, effective_date, exclude_id=None) -> None:
    q = db.query(Allowance.id).filter(
        Allowance.organization_id == org_id, Allowance.employee_id == employee_id,
        func.lower(Allowance.allowance_type) == allowance_type.lower(), Allowance.effective_date == effective_date,
    )
    if exclude_id:
        q = q.filter(Allowance.id != exclude_id)
    if q.first():
        raise BadRequestException(f"This employee already has a {allowance_type} allowance effective {effective_date}. Edit that one instead.")


def create_allowance(db: Session, data: AllowanceCreate, org_id: int) -> dict:
    _require_employee(db, data.employee_id, org_id)
    _check_allowance_duplicate(db, org_id, data.employee_id, data.allowance_type, data.effective_date)
    allowance = Allowance(**data.model_dump(), organization_id=org_id)
    db.add(allowance)
    db.commit()
    db.refresh(allowance)
    return _allowance_view(allowance, _employee_names(db, [allowance.employee_id]))

def get_allowances(db: Session, org_id: int) -> list[dict]:
    rows = db.query(Allowance).filter(Allowance.organization_id == org_id).order_by(Allowance.effective_date.desc(), Allowance.id.desc()).all()
    names = _employee_names(db, [r.employee_id for r in rows])
    return [_allowance_view(r, names) for r in rows]

def update_allowance(db: Session, allowance_id: int, data: AllowanceUpdate, org_id: int) -> dict:
    allowance = db.query(Allowance).filter(Allowance.id == allowance_id, Allowance.organization_id == org_id).first()
    if not allowance:
        raise NotFoundException("Allowance", allowance_id)
    changes = data.model_dump(exclude_unset=True)
    if "employee_id" in changes and changes["employee_id"] != allowance.employee_id:
        _require_employee(db, changes["employee_id"], org_id)
    if {"employee_id", "allowance_type", "effective_date"} & set(changes):
        _check_allowance_duplicate(
            db, org_id, changes.get("employee_id", allowance.employee_id), changes.get("allowance_type", allowance.allowance_type),
            changes.get("effective_date", allowance.effective_date), exclude_id=allowance.id,
        )
    for key, value in changes.items():
        setattr(allowance, key, value)
    db.commit()
    db.refresh(allowance)
    return _allowance_view(allowance, _employee_names(db, [allowance.employee_id]))

def delete_allowance(db: Session, allowance_id: int, org_id: int) -> None:
    allowance = db.query(Allowance).filter(Allowance.id == allowance_id, Allowance.organization_id == org_id).first()
    if not allowance:
        raise NotFoundException("Allowance", allowance_id)
    db.delete(allowance)
    db.commit()

# ── Benefits ───────────────────────────────────────────────────────────────

def create_benefit(db: Session, data: BenefitCreate, org_id: int) -> Benefit:
    benefit = Benefit(**data.model_dump(), organization_id=org_id)
    db.add(benefit)
    db.commit()
    db.refresh(benefit)
    return benefit

def get_benefits(db: Session, org_id: int) -> list[Benefit]:
    return db.query(Benefit).filter(Benefit.organization_id == org_id).all()

def update_benefit(db: Session, benefit_id: int, data: BenefitUpdate, org_id: int) -> Benefit:
    benefit = db.query(Benefit).filter(Benefit.id == benefit_id, Benefit.organization_id == org_id).first()
    if not benefit:
        raise NotFoundException("Benefit", benefit_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(benefit, key, value)
    db.commit()
    db.refresh(benefit)
    return benefit

def delete_benefit(db: Session, benefit_id: int, org_id: int) -> None:
    benefit = db.query(Benefit).filter(Benefit.id == benefit_id, Benefit.organization_id == org_id).first()
    if not benefit:
        raise NotFoundException("Benefit", benefit_id)
    db.delete(benefit)
    db.commit()

# ── Employee Benefits ───────────────────────────────────────────────────────

def create_employee_benefit(db: Session, data: EmployeeBenefitCreate, org_id: int) -> EmployeeBenefit:
    emp_benefit = EmployeeBenefit(**data.model_dump(), organization_id=org_id)
    db.add(emp_benefit)
    db.commit()
    db.refresh(emp_benefit)
    return emp_benefit

def get_employee_benefits(db: Session, org_id: int) -> list[EmployeeBenefit]:
    return db.query(EmployeeBenefit).filter(EmployeeBenefit.organization_id == org_id).all()

def delete_employee_benefit(db: Session, emp_benefit_id: int, org_id: int) -> None:
    emp_benefit = db.query(EmployeeBenefit).filter(EmployeeBenefit.id == emp_benefit_id, EmployeeBenefit.organization_id == org_id).first()
    if not emp_benefit:
        raise NotFoundException("EmployeeBenefit", emp_benefit_id)
    db.delete(emp_benefit)
    db.commit()


def create_compensation_item(db: Session, data: CompensationCreate) -> CompensationItem:
    item = CompensationItem(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def get_compensation_items(db: Session, employee_id: Optional[int] = None) -> list[CompensationItem]:
    query = db.query(CompensationItem)
    if employee_id:
        query = query.filter(CompensationItem.employee_id == employee_id)
    return query.order_by(CompensationItem.created_at.desc()).all()


# ════════════════════════════════════════════════════════════════════════════
# COMPLIANCE RECORD SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_compliance_record(db: Session, data: ComplianceRecordCreate, organization_id: int) -> ComplianceRecord:
    record = ComplianceRecord(**data.model_dump())
    record.organization_id = organization_id
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_compliance_records(db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None) -> list[ComplianceRecord]:
    query = db.query(ComplianceRecord)
    if organization_id:
        query = query.filter(ComplianceRecord.organization_id == organization_id)
    if employee_id:
        query = query.filter(ComplianceRecord.employee_id == employee_id)
    return query.order_by(ComplianceRecord.created_at.desc()).all()


def get_compliance_reports(db: Session = None) -> list[dict]:
    return []


def get_compliance_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import ComplianceViolation, Audit, RequestStatus
    base_records = db.query(ComplianceRecord)
    base_violations = db.query(ComplianceViolation).filter(*_org_scope(ComplianceViolation, organization_id))
    base_audits = db.query(Audit).filter(*_org_scope(Audit, organization_id))
    if organization_id:
        base_records = base_records.filter(ComplianceRecord.organization_id == organization_id)
    total_policies = base_records.with_entities(ComplianceRecord.policy_name).distinct().count()
    pending = base_records.filter(ComplianceRecord.status == RequestStatus.PENDING).count()
    open_violations = base_violations.filter(ComplianceViolation.status.in_(["investigating", "open"])).count()
    completed_audits = base_audits.filter(Audit.status == "completed").count()
    return {
        "stats": {
            "totalPolicies": total_policies,
            "pendingAcknowledgment": pending,
            "openViolations": open_violations,
            "completedAudits": completed_audits,
        }
    }


# ── Audits ──────────────────────────────────────────────────────────

def _org_scope(model, organization_id):
    """Filter for an organization's own rows. organization_id None = platform super admin (no filter)."""
    return [model.organization_id == organization_id] if organization_id is not None else []


def get_audits(db: Session, status: Optional[str] = None, organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    from app.modules.hr.models import Audit
    q = db.query(Audit).filter(*_org_scope(Audit, organization_id))
    if status:
        q = q.filter(Audit.status == status)
    return list_or_page(q.order_by(Audit.created_at.desc()), page, per_page,
                        label="compliance:Audit", serialize=lambda r: {"id": r.id, "title": r.title, "auditor": r.auditor, "score": r.score, "status": r.status, "created_at": r.created_at})


def create_audit(db: Session, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import Audit
    payload = data.model_dump()
    payload["organization_id"] = organization_id
    audit = Audit(**payload)
    db.add(audit)
    db.commit()
    db.refresh(audit)
    return {"id": audit.id, "title": audit.title, "auditor": audit.auditor, "score": audit.score, "status": audit.status, "created_at": audit.created_at}


def get_audit_by_id(db: Session, audit_id: int, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import Audit
    from app.core.exceptions import NotFoundException
    r = db.query(Audit).filter(*_org_scope(Audit, organization_id)).filter(Audit.id == audit_id).first()
    if not r:
        raise NotFoundException("Audit", audit_id)
    return {"id": r.id, "title": r.title, "auditor": r.auditor, "score": r.score, "status": r.status, "created_at": r.created_at}


def update_audit(db: Session, audit_id: int, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import Audit
    from app.core.exceptions import NotFoundException
    r = db.query(Audit).filter(*_org_scope(Audit, organization_id)).filter(Audit.id == audit_id).first()
    if not r:
        raise NotFoundException("Audit", audit_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(r, field, value)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "title": r.title, "auditor": r.auditor, "score": r.score, "status": r.status, "created_at": r.created_at}


def delete_audit(db: Session, audit_id: int, organization_id: Optional[int] = None) -> None:
    from app.modules.hr.models import Audit
    from app.core.exceptions import NotFoundException
    r = db.query(Audit).filter(*_org_scope(Audit, organization_id)).filter(Audit.id == audit_id).first()
    if not r:
        raise NotFoundException("Audit", audit_id)
    db.delete(r)
    db.commit()


# ── Regulatory Requirements ─────────────────────────────────────────

def get_regulatory_requirements(db: Session, organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    from app.modules.hr.models import RegulatoryRequirement
    q = db.query(RegulatoryRequirement).filter(*_org_scope(RegulatoryRequirement, organization_id))
    return list_or_page(q.order_by(RegulatoryRequirement.created_at.desc()), page, per_page,
                        label="compliance:RegulatoryRequirement", serialize=lambda r: {"id": r.id, "name": r.name, "jurisdiction": r.jurisdiction, "category": r.category, "status": r.status})


def create_regulatory_requirement(db: Session, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import RegulatoryRequirement
    payload = data.model_dump()
    payload["organization_id"] = organization_id
    r = RegulatoryRequirement(**payload)
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "name": r.name, "jurisdiction": r.jurisdiction, "category": r.category, "status": r.status}


# ── Risk Assessments ────────────────────────────────────────────────

def get_risk_assessments(db: Session, status: Optional[str] = None, organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    from app.modules.hr.models import RiskAssessment
    q = db.query(RiskAssessment).filter(*_org_scope(RiskAssessment, organization_id))
    if status:
        q = q.filter(RiskAssessment.status == status)
    return list_or_page(q.order_by(RiskAssessment.created_at.desc()), page, per_page,
                        label="compliance:RiskAssessment", serialize=lambda r: {"id": r.id, "title": r.title, "category": r.category, "risk_score": r.risk_score, "mitigation_strategy": r.mitigation_strategy, "mitigation": r.mitigation_strategy, "status": r.status})


def create_risk_assessment(db: Session, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import RiskAssessment
    payload = data.model_dump()
    payload["organization_id"] = organization_id
    r = RiskAssessment(**payload)
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "title": r.title, "category": r.category, "risk_score": r.risk_score, "mitigation_strategy": r.mitigation_strategy, "mitigation": r.mitigation_strategy, "status": r.status}


def get_risk_assessment_by_id(db: Session, risk_id: int, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import RiskAssessment
    from app.core.exceptions import NotFoundException
    r = db.query(RiskAssessment).filter(*_org_scope(RiskAssessment, organization_id)).filter(RiskAssessment.id == risk_id).first()
    if not r:
        raise NotFoundException("RiskAssessment", risk_id)
    return {"id": r.id, "title": r.title, "category": r.category, "risk_score": r.risk_score, "mitigation_strategy": r.mitigation_strategy, "mitigation": r.mitigation_strategy, "status": r.status}


def update_risk_assessment(db: Session, risk_id: int, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import RiskAssessment
    from app.core.exceptions import NotFoundException
    r = db.query(RiskAssessment).filter(*_org_scope(RiskAssessment, organization_id)).filter(RiskAssessment.id == risk_id).first()
    if not r:
        raise NotFoundException("RiskAssessment", risk_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(r, field, value)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "title": r.title, "category": r.category, "risk_score": r.risk_score, "mitigation_strategy": r.mitigation_strategy, "mitigation": r.mitigation_strategy, "status": r.status}


def delete_risk_assessment(db: Session, risk_id: int, organization_id: Optional[int] = None) -> None:
    from app.modules.hr.models import RiskAssessment
    from app.core.exceptions import NotFoundException
    r = db.query(RiskAssessment).filter(*_org_scope(RiskAssessment, organization_id)).filter(RiskAssessment.id == risk_id).first()
    if not r:
        raise NotFoundException("RiskAssessment", risk_id)
    db.delete(r)
    db.commit()


# ── Compliance Violations ───────────────────────────────────────────

def get_compliance_violations(
    db: Session,
    status: Optional[str] = None,
    severity: Optional[str] = None,
    organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    from app.modules.hr.models import ComplianceViolation
    q = db.query(ComplianceViolation).filter(*_org_scope(ComplianceViolation, organization_id))
    if status:
        q = q.filter(ComplianceViolation.status == status)
    if severity:
        q = q.filter(ComplianceViolation.severity == severity)
    return list_or_page(q.order_by(ComplianceViolation.created_at.desc()), page, per_page,
                        label="compliance:ComplianceViolation", serialize=lambda r: {
            "id": r.id, "title": r.title, "violation": r.violation, "policy": r.policy,
            "employee": r.employee, "reported_by": r.reported_by, "severity": r.severity,
            "status": r.status, "date": r.date, "created_at": r.created_at,
        })


def create_compliance_violation(db: Session, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import ComplianceViolation
    payload = data.model_dump()
    payload["organization_id"] = organization_id
    r = ComplianceViolation(**payload)
    db.add(r)
    db.commit()
    db.refresh(r)
    return {
        "id": r.id, "title": r.title, "violation": r.violation, "policy": r.policy,
        "employee": r.employee, "reported_by": r.reported_by, "severity": r.severity,
        "status": r.status, "date": r.date, "created_at": r.created_at,
    }


def get_compliance_violation_by_id(db: Session, violation_id: int, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import ComplianceViolation
    from app.core.exceptions import NotFoundException
    r = db.query(ComplianceViolation).filter(*_org_scope(ComplianceViolation, organization_id)).filter(ComplianceViolation.id == violation_id).first()
    if not r:
        raise NotFoundException("ComplianceViolation", violation_id)
    return {
        "id": r.id, "title": r.title, "violation": r.violation, "policy": r.policy,
        "employee": r.employee, "reported_by": r.reported_by, "severity": r.severity,
        "status": r.status, "date": r.date, "created_at": r.created_at,
    }


def update_compliance_violation(db: Session, violation_id: int, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import ComplianceViolation
    from app.core.exceptions import NotFoundException
    r = db.query(ComplianceViolation).filter(*_org_scope(ComplianceViolation, organization_id)).filter(ComplianceViolation.id == violation_id).first()
    if not r:
        raise NotFoundException("ComplianceViolation", violation_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(r, field, value)
    db.commit()
    db.refresh(r)
    return {
        "id": r.id, "title": r.title, "violation": r.violation, "policy": r.policy,
        "employee": r.employee, "reported_by": r.reported_by, "severity": r.severity,
        "status": r.status, "date": r.date, "created_at": r.created_at,
    }


def delete_compliance_violation(db: Session, violation_id: int, organization_id: Optional[int] = None) -> None:
    from app.modules.hr.models import ComplianceViolation
    from app.core.exceptions import NotFoundException
    r = db.query(ComplianceViolation).filter(*_org_scope(ComplianceViolation, organization_id)).filter(ComplianceViolation.id == violation_id).first()
    if not r:
        raise NotFoundException("ComplianceViolation", violation_id)
    db.delete(r)
    db.commit()


# ── Corrective Actions ──────────────────────────────────────────────

def get_corrective_actions(
    db: Session,
    violation_id: Optional[int] = None,
    assigned_to: Optional[str] = None,
    organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    from app.modules.hr.models import CorrectiveAction
    q = db.query(CorrectiveAction).filter(*_org_scope(CorrectiveAction, organization_id))
    if violation_id:
        q = q.filter(CorrectiveAction.violation_id == violation_id)
    if assigned_to:
        q = q.filter(CorrectiveAction.assigned_to == assigned_to)
    return list_or_page(q.order_by(CorrectiveAction.created_at.desc()), page, per_page,
                        label="compliance:CorrectiveAction", serialize=lambda r: {"id": r.id, "title": r.title, "violation_id": r.violation_id, "assigned_to": r.assigned_to,
         "status": r.status, "deadline": r.deadline})


def create_corrective_action(db: Session, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import CorrectiveAction
    payload = data.model_dump()
    payload["organization_id"] = organization_id
    r = CorrectiveAction(**payload)
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "title": r.title, "violation_id": r.violation_id, "assigned_to": r.assigned_to,
            "status": r.status, "deadline": r.deadline}


def get_corrective_action_by_id(db: Session, action_id: int, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import CorrectiveAction
    from app.core.exceptions import NotFoundException
    r = db.query(CorrectiveAction).filter(*_org_scope(CorrectiveAction, organization_id)).filter(CorrectiveAction.id == action_id).first()
    if not r:
        raise NotFoundException("CorrectiveAction", action_id)
    return {"id": r.id, "title": r.title, "violation_id": r.violation_id, "assigned_to": r.assigned_to,
            "status": r.status, "deadline": r.deadline}


def update_corrective_action(db: Session, action_id: int, data, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import CorrectiveAction
    from app.core.exceptions import NotFoundException
    r = db.query(CorrectiveAction).filter(*_org_scope(CorrectiveAction, organization_id)).filter(CorrectiveAction.id == action_id).first()
    if not r:
        raise NotFoundException("CorrectiveAction", action_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(r, field, value)
    db.commit()
    db.refresh(r)
    return {"id": r.id, "title": r.title, "violation_id": r.violation_id, "assigned_to": r.assigned_to,
            "status": r.status, "deadline": r.deadline}


def delete_corrective_action(db: Session, action_id: int, organization_id: Optional[int] = None) -> None:
    from app.modules.hr.models import CorrectiveAction
    from app.core.exceptions import NotFoundException
    r = db.query(CorrectiveAction).filter(*_org_scope(CorrectiveAction, organization_id)).filter(CorrectiveAction.id == action_id).first()
    if not r:
        raise NotFoundException("CorrectiveAction", action_id)
    db.delete(r)
    db.commit()


# ════════════════════════════════════════════════════════════════════════════
# ENGAGEMENT SURVEY SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_engagement_survey(db: Session, data: EngagementSurveyCreate, organization_id: int) -> EngagementSurvey:
    survey = EngagementSurvey(**data.model_dump())
    survey.organization_id = organization_id
    db.add(survey)
    db.commit()
    db.refresh(survey)
    return survey


def get_engagement_surveys(db: Session, organization_id: Optional[int] = None, employee_ids: Optional[list[int]] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    query = db.query(EngagementSurvey)
    if organization_id:
        query = query.filter(EngagementSurvey.organization_id == organization_id)
    if employee_ids is not None:
        query = query.filter(EngagementSurvey.employee_id.in_(employee_ids))
    return list_or_page(query.order_by(EngagementSurvey.created_at.desc()), page, per_page, label="/hr/engagement")


# ════════════════════════════════════════════════════════════════════════════
# ESS REQUEST SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_ess_request(db: Session, data: EssRequestCreate, organization_id: int) -> EssRequest:
    request = EssRequest(**data.model_dump())
    request.organization_id = organization_id
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


def get_ess_requests(db: Session, organization_id: Optional[int] = None, employee_ids: Optional[list[int]] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    query = db.query(EssRequest)
    if organization_id:
        query = query.filter(EssRequest.organization_id == organization_id)
    if employee_ids is not None:
        query = query.filter(EssRequest.employee_id.in_(employee_ids))
    return list_or_page(query.order_by(EssRequest.created_at.desc()), page, per_page, label="/hr/ess")


def update_ess_request(db: Session, request_id: int, data, organization_id: int) -> EssRequest:
    req = db.query(EssRequest).filter(EssRequest.id == request_id, EssRequest.organization_id == organization_id).first()
    if not req:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("EssRequest", request_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(req, field, value)
    db.commit()
    db.refresh(req)
    return req


def delete_ess_request(db: Session, request_id: int, organization_id: int, owner_id: Optional[int] = None) -> None:
    """owner_id: the request must belong to this person (None = HR, any request)."""
    req = db.query(EssRequest).filter(EssRequest.id == request_id, EssRequest.organization_id == organization_id).first()
    if not req or (owner_id is not None and req.employee_id != owner_id):
        from app.core.exceptions import NotFoundException
        raise NotFoundException("EssRequest", request_id)
    db.delete(req)
    db.commit()


# Helper to log activity
def log_onboarding_activity(db: Session, new_hire_id: Optional[int], action: str, description: str, organization_id: Optional[int] = None):
    activity = OnboardingActivity(
        onboarding_new_hire_id=new_hire_id,
        action=action,
        description=description,
        organization_id=organization_id
    )
    db.add(activity)
    db.commit()

# DASHBOARD & ANALYTICS
_ONBOARDING_NOT_STARTED = ("offer_sent", "offer_accepted", "pre_joining")


def _last_months(count: int = 12, today: Optional[date] = None) -> list[str]:
    """The last `count` calendar months ending with the current one, as 'YYYY-MM', oldest first."""
    today = today or date.today()
    year, month = today.year, today.month
    out = []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(out))


def get_onboarding_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    live = db.query(OnboardingNewHire).filter(OnboardingNewHire.is_deleted == False)
    if organization_id:
        live = live.filter(OnboardingNewHire.organization_id == organization_id)

    # every figure below counts the same people: the organization's new hires that have not been deleted
    status_rows = live.with_entities(OnboardingNewHire.status, func.count(OnboardingNewHire.id)).group_by(OnboardingNewHire.status).all()
    by_status = {(st or ""): n for st, n in status_rows}
    total = sum(by_status.values())
    completed = by_status.get("completed", 0)
    cancelled = by_status.get("cancelled", 0)
    in_progress = by_status.get("in_progress", 0)
    not_started = sum(by_status.get(k, 0) for k in _ONBOARDING_NOT_STARTED)
    pending = not_started + in_progress

    # documents and checklist items count only for people still being onboarded (not deleted, completed or cancelled)
    active_hire_ids = live.filter(OnboardingNewHire.status.notin_(["completed", "cancelled"])).with_entities(OnboardingNewHire.id)
    docs_q = db.query(OnboardingDocument).filter(OnboardingDocument.status.in_(["pending", "requested", "rejected"]),
                                                 OnboardingDocument.is_deleted == False,
                                                 OnboardingDocument.onboarding_new_hire_id.in_(active_hire_ids))
    checklists_q = (db.query(OnboardingChecklistItem)
                    .join(OnboardingChecklist, OnboardingChecklistItem.checklist_id == OnboardingChecklist.id)
                    .filter(OnboardingChecklistItem.completed == False, OnboardingChecklistItem.is_deleted == False,
                            OnboardingChecklist.is_deleted == False,
                            OnboardingChecklist.onboarding_new_hire_id.in_(active_hire_ids)))
    orientations_q = db.query(OnboardingOrientation).filter(OnboardingOrientation.status == "scheduled", OnboardingOrientation.is_deleted == False,
                                                            OnboardingOrientation.date >= date.today())
    recent_q = db.query(OnboardingActivity)
    if organization_id:
        docs_q = docs_q.filter(OnboardingDocument.organization_id == organization_id)
        checklists_q = checklists_q.filter(OnboardingChecklist.organization_id == organization_id)
        orientations_q = orientations_q.filter(OnboardingOrientation.organization_id == organization_id)
        recent_q = recent_q.filter(OnboardingActivity.organization_id == organization_id)

    # joining trend: hires by the month they join, for the last 12 months (months with nobody show 0)
    months = _last_months(12)
    first_day = date(int(months[0][:4]), int(months[0][5:]), 1)
    counts = {m: 0 for m in months}
    for (joining,) in live.filter(OnboardingNewHire.joining_date >= first_day, OnboardingNewHire.status != "cancelled").with_entities(OnboardingNewHire.joining_date).all():
        key = f"{joining.year:04d}-{joining.month:02d}"
        if key in counts:
            counts[key] += 1

    # department split: hires without a department are counted as Unassigned, so the bars add up to the total
    dept_rows = (
        live.outerjoin(Department, OnboardingNewHire.department_id == Department.id)
        .with_entities(Department.name, func.count(OnboardingNewHire.id))
        .group_by(Department.name).all()
    )
    deptwise = sorted(((name or "Unassigned", n) for name, n in dept_rows), key=lambda r: (-r[1], r[0]))

    upcoming_q = live.filter(OnboardingNewHire.joining_date >= date.today(), OnboardingNewHire.status.notin_(["cancelled", "completed"]))
    upcoming_total = upcoming_q.count()
    upcoming = (
        upcoming_q.options(joinedload(OnboardingNewHire.department))          # read per joiner below; was one query each
        .order_by(OnboardingNewHire.joining_date).limit(10).all()
    )
    recent = recent_q.order_by(OnboardingActivity.created_at.desc()).limit(10).all()

    return {
        "totalNewHires": total,
        "pendingOnboarding": pending,
        "completedOnboarding": completed,
        "documentsPending": docs_q.count(),
        "checklistsPending": checklists_q.count(),
        "assetsPending": None,
        "orientationPending": orientations_q.count(),
        "trainingPending": None,
        "monthlyJoiningTrend": [{"month": m, "count": counts[m]} for m in months],
        "departmentWise": [{"department": name, "count": n} for name, n in deptwise],
        "completionStatus": {
            "total": total,
            "completed": completed,
            "in_progress": in_progress,
            "not_started": not_started,
            "cancelled": cancelled,
            "pending": pending,
        },
        "upcomingJoinersTotal": upcoming_total,
        "upcomingJoiners": [{"id": r.id, "name": r.candidate_name, "position": r.position, "department": r.department.name if r.department else None, "joining_date": str(r.joining_date) if r.joining_date else None, "status": r.status} for r in upcoming],
        "recentActivities": [{"id": a.id, "action": a.action, "description": a.description, "timestamp": str(a.created_at) if a.created_at else None} for a in recent],
    }


def get_onboarding_analytics(db: Session, organization_id: Optional[int] = None) -> dict:
    dashboard_data = get_onboarding_dashboard(db, organization_id)
    total = dashboard_data["totalNewHires"] - dashboard_data["completionStatus"]["cancelled"]
    completed = dashboard_data["completedOnboarding"]
    completion_rate = (completed / total * 100) if total > 0 else 0.0
    done = db.query(OnboardingNewHire.joining_date, OnboardingNewHire.completed_at).filter(
        OnboardingNewHire.organization_id == organization_id, OnboardingNewHire.is_deleted == False,
        OnboardingNewHire.completed_at.isnot(None), OnboardingNewHire.joining_date.isnot(None)).all()
    spans = [max((c.date() - j).days, 0) for j, c in done]
    by_status = dashboard_data["completionStatus"]
    return {
        "totalNewHires": total,
        "completionRate": round(completion_rate, 2),
        "avgDaysToOnboard": round(sum(spans) / len(spans), 1) if spans else 0.0,
        "statusDistribution": [
            {"status": "Not started", "count": by_status["not_started"]},
            {"status": "In progress", "count": by_status["in_progress"]},
            {"status": "Completed", "count": completed},
        ],
        "departmentDistribution": dashboard_data["departmentWise"],
    }


# NEW HIRES SERVICE
def get_new_hires(db: Session, organization_id: Optional[int] = None, search: Optional[str] = None, status: Optional[str] = None, page: Optional[int] = None, per_page: Optional[int] = None, accepted_offer_only: bool = False):
    query = db.query(OnboardingNewHire).filter(OnboardingNewHire.is_deleted == False)
    if organization_id:
        query = query.filter(OnboardingNewHire.organization_id == organization_id)
    if accepted_offer_only:
        from app.modules.hr.models import RecruitmentCandidate, RecruitmentOffer, OfferStatus
        accepted_candidate_emails = db.query(func.lower(RecruitmentCandidate.email)).join(
            RecruitmentOffer, RecruitmentOffer.candidate_id == RecruitmentCandidate.id
        ).filter(RecruitmentOffer.status == OfferStatus.ACCEPTED)
        if organization_id:
            accepted_candidate_emails = accepted_candidate_emails.filter(
                RecruitmentCandidate.organization_id == organization_id,
                RecruitmentOffer.organization_id == organization_id,
            )
        query = query.filter(func.lower(OnboardingNewHire.email).in_(accepted_candidate_emails))
    if status:
        query = query.filter(OnboardingNewHire.status == status)
    if search:
        query = query.filter(
            (OnboardingNewHire.candidate_name.ilike(f"%{search}%")) |
            (OnboardingNewHire.email.ilike(f"%{search}%")) |
            (OnboardingNewHire.position.ilike(f"%{search}%"))
        )
    return list_or_page(query.order_by(OnboardingNewHire.created_at.desc()), page, per_page, label="/hr/onboarding/new-hires")

def get_new_hire_by_id(db: Session, new_hire_id: int, organization_id: Optional[int] = None) -> OnboardingNewHire:
    query = db.query(OnboardingNewHire).filter(OnboardingNewHire.id == new_hire_id, OnboardingNewHire.is_deleted == False)
    if organization_id:
        query = query.filter(OnboardingNewHire.organization_id == organization_id)
    new_hire = query.first()
    if not new_hire:
        raise NotFoundException("OnboardingNewHire", new_hire_id)
    return new_hire

def _check_hire_links(db: Session, values: dict, organization_id: int) -> None:
    """Department and manager must belong to this organization."""
    from app.modules.employee.models import Employee as EmpModel
    if values.get("department_id"):
        if not db.query(Department.id).filter(Department.id == values["department_id"], Department.organization_id == organization_id).first():
            raise BadRequestException("The selected department was not found.")
    if values.get("manager_id"):
        if not db.query(EmpModel.id).filter(EmpModel.id == values["manager_id"], EmpModel.organization_id == organization_id,
                                            EmpModel.is_active.is_(True)).first():
            raise BadRequestException("The selected manager was not found.")


def _check_hire_email(db: Session, email, organization_id: int, *, confirmed: bool, exclude_id: Optional[int] = None) -> None:
    """One e-mail, one onboarding (HR Admin BUG-24). An e-mail in an onboarding that is still open is refused; one from a
    finished or cancelled onboarding (someone coming back) needs HR's confirmation."""
    from fastapi import HTTPException
    q = db.query(OnboardingNewHire).filter(func.lower(func.trim(OnboardingNewHire.email)) == str(email or "").strip().lower(),
                                           OnboardingNewHire.organization_id == organization_id,
                                           OnboardingNewHire.is_deleted == False)  # noqa: E712
    if exclude_id:
        q = q.filter(OnboardingNewHire.id != exclude_id)
    rows = q.order_by(OnboardingNewHire.id.desc()).all()
    current = next((r for r in rows if r.status not in ("completed", "cancelled")), None)
    if current is not None:
        raise HTTPException(400, {"code": "EMAIL_IN_USE", "field": "email", "message": (
            f"This email is already used by {current.candidate_name}, who is being onboarded. Enter a different email.")})
    if rows and not confirmed:
        state = "completed onboarding" if rows[0].status == "completed" else "had their onboarding cancelled"
        raise HTTPException(409, {"code": "EMAIL_USED_BEFORE", "message": (
            f"This email belongs to {rows[0].candidate_name}, who {state}.")})


def create_new_hire(db: Session, data: OnboardingNewHireCreate, organization_id: int) -> OnboardingNewHire:
    values = data.model_dump(exclude={"tenant_id", "start_onboarding", "allow_same_email"})
    _check_hire_links(db, values, organization_id)
    _check_hire_email(db, values["email"], organization_id, confirmed=data.allow_same_email)
    new_hire = OnboardingNewHire(**values)
    new_hire.organization_id = organization_id
    db.add(new_hire)
    db.commit()
    db.refresh(new_hire)
    log_onboarding_activity(db, new_hire.id, "Create New Hire", f"New hire record created for {new_hire.candidate_name}.", organization_id)
    if data.start_onboarding:
        from app.modules.hr import onboarding_flow
        onboarding_flow.start_onboarding(db, new_hire)
        db.refresh(new_hire)
    return new_hire


def _employment_type_for(new_hire: OnboardingNewHire, EmploymentType):
    """The employment type of the accepted offer (an intern stays an intern), else full time."""
    wanted = (new_hire.employment_type or "").upper()
    aliases = {"FREELANCE": "CONTRACT", "INTERNSHIP": "INTERN"}
    wanted = aliases.get(wanted, wanted)
    for member in EmploymentType:
        if member.name == wanted or str(member.value).upper() == wanted:
            return member
    return EmploymentType.FULL_TIME


def _profile_fields(new_hire: OnboardingNewHire) -> dict:
    """What the new hire entered on their pre-onboarding page, in the employee record's own fields."""
    d = new_hire.profile_details or {}
    out = {}
    if d.get("address"):
        out["current_address"] = d["address"]
    for key in ("city", "state", "country"):
        if d.get(key):
            out[key] = d[key]
    if d.get("postal_code"):
        out["pincode"] = d["postal_code"]
    if d.get("emergency_contact_name") or d.get("emergency_contact_phone"):
        # the ESS shape (core/identity_formats): onboarding used to write {name, relation, phone}, which the ESS page cannot read
        out["emergency_contacts"] = [{"name": d.get("emergency_contact_name"), "relationship": d.get("emergency_contact_relation") or "",
                                      "primaryPhone": d.get("emergency_contact_phone") or "", "alternatePhone": "", "address": "",
                                      "isPrimary": True}]
    verified = d.get("verified") or {}                      # values HR verified from the structured new-starter forms
    for key in ("first_name", "last_name", "personal_email", "phone", "current_address", "city", "state", "country", "pincode",
                "language", "emergency_contacts"):
        if verified.get(key):
            out[key] = verified[key]
    if verified.get("date_of_birth"):
        try:
            out["date_of_birth"] = date.fromisoformat(str(verified["date_of_birth"])[:10])
        except ValueError:
            pass
    return out


_ANNUAL_FACTOR = {"annual": 1, "monthly": 12, "weekly": 52, "hourly": 2080}


def _offer_pay_fields(db: Session, new_hire: OnboardingNewHire) -> dict:
    """What the accepted offer says about pay, in the fields an employee import row fills: `country` (the work country,
    which decides the currency salaries are shown in, as in User Management) and `ctc` (annualised). Empty when the
    hire did not come through an offer."""
    from app.core import regions
    from app.modules.hr.models import Organization, RecruitmentCandidate, RecruitmentOffer, OfferStatus
    cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.onboarding_new_hire_id == new_hire.id).first()
    offer = None
    if cand is not None:
        offer = (db.query(RecruitmentOffer)
                 .filter(RecruitmentOffer.candidate_id == cand.id, RecruitmentOffer.status == OfferStatus.ACCEPTED)
                 .order_by(RecruitmentOffer.updated_at.desc(), RecruitmentOffer.id.desc()).first())
    out = {}
    code = (offer.work_country if offer is not None else None) or regions.country_code((new_hire.profile_details or {}).get("country"))
    if not code:
        org = db.query(Organization).filter(Organization.id == new_hire.organization_id).first()
        code = regions.country_code(org.country) if org is not None else None
    if code and regions.country_name(code):
        out["country"] = regions.country_name(code)
    if offer is not None and offer.salary is not None and (offer.pay_period or "annual") in _ANNUAL_FACTOR:
        out["ctc"] = round(float(offer.salary) * _ANNUAL_FACTOR[offer.pay_period or "annual"], 2)
    if offer is not None and offer.currency and code and regions.currency_for(code) != offer.currency.upper():
        out["_currency_note"] = (f"The offer was in {offer.currency.upper()} but salaries for {out.get('country', code)} are shown in "
                                 f"{regions.currency_for(code)}; check the employee's CTC.")
    return out


def _hire_accepted_offer(db: Session, new_hire):
    from app.modules.hr.models import OfferStatus, RecruitmentCandidate, RecruitmentOffer
    cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.onboarding_new_hire_id == new_hire.id).first()
    if cand is None:
        return None
    return (db.query(RecruitmentOffer).filter(RecruitmentOffer.candidate_id == cand.id, RecruitmentOffer.status == OfferStatus.ACCEPTED)
            .order_by(RecruitmentOffer.id.desc()).first())


# the person's own terms: what HR typed on the employee record is kept when onboarding completes
OWN_TERM_FIELDS = ("engagement_profile_slug", "notice_period_value", "notice_period_unit")


def _hire_own_terms(db: Session, new_hire) -> dict:
    """The employee category and notice period agreed while hiring: HR's choice for the documents or the offer type, and the
    notice written on the accepted offer. Empty when nothing was agreed, so the company's rules keep applying."""
    from app.modules.hr import onboarding_package
    offer = _hire_accepted_offer(db, new_hire)
    eng, source = onboarding_package.engagement_with_source(db, new_hire)
    days = getattr(offer, "notice_period_days", None)
    return {"engagement_profile_slug": (eng or {}).get("slug") if source in ("chosen", "offer") else None,
            "notice_period_value": days, "notice_period_unit": "calendar_days" if days is not None else None}


def _hire_entity(db: Session, new_hire, organization_id: int):
    """The employer entity of the accepted offer, else the organization's default entity."""
    offer = _hire_accepted_offer(db, new_hire)
    if offer is not None and offer.employer_entity_id:
        return offer.employer_entity_id
    from app.modules.doc_templates.preflight import default_entity
    e = default_entity(db, organization_id)
    return e.id if e is not None else None


def _hire_employee_fields(db: Session, new_hire: OnboardingNewHire, organization_id: int) -> dict:
    """The employee record's fields for a new hire: the candidate and accepted offer (name, position, department, manager,
    start date, work country, pay) plus anything the hire entered or HR verified during onboarding."""
    from app.modules.employee.models import EmploymentType

    pay = _offer_pay_fields(db, new_hire)
    pay.pop("_currency_note", None)
    name_parts = (new_hire.candidate_name or "").strip().split(" ", 1)
    first_name = name_parts[0] if name_parts and name_parts[0] else "Unknown"
    last_name = name_parts[1] if len(name_parts) > 1 else "Unknown"
    profile = {**_profile_fields(new_hire), **pay}         # the offer's work country and CTC win over the typed address country
    # names and phone the new hire verified on the structured new-starter form win over the name typed on the offer
    first_name = profile.pop("first_name", None) or first_name
    last_name = profile.pop("last_name", None) or last_name
    phone = profile.pop("phone", None) or new_hire.phone or ""
    return {
        "first_name": first_name, "last_name": last_name, "phone": phone,
        "job_title": new_hire.position or "Employee",
        "employment_type": _employment_type_for(new_hire, EmploymentType),
        "date_of_joining": new_hire.joining_date or date.today(),
        "department_id": new_hire.department_id,
        "reporting_manager_id": new_hire.manager_id,
        # jurisdiction facts captured while hiring (doc_templates): where the person will work, never guessed
        "work_country": new_hire.work_country,
        "work_region": new_hire.work_region,
        "employing_entity_id": _hire_entity(db, new_hire, organization_id),
        **_hire_own_terms(db, new_hire),
        **profile,
    }


def _status_of(employee) -> str:
    return getattr(employee.status, "value", employee.status)


def _is_pending_hire_account(employee) -> bool:
    """An account created when the offer was accepted and not activated yet: Pending and disabled, so it holds no seat and
    cannot sign in."""
    from app.modules.employee.models import EmployeeStatus
    return _status_of(employee) == EmployeeStatus.PENDING.value and not employee.is_active


def _hire_account(db: Session, new_hire: OnboardingNewHire, organization_id: int):
    """The employee in this organization with the hire's e-mail, if any."""
    from app.modules.employee.models import Employee as EmpModel
    return db.query(EmpModel).filter(func.lower(EmpModel.email) == (new_hire.email or "").strip().lower(),
                                     EmpModel.organization_id == organization_id).first()


def create_pending_employee_for_hire(db: Session, new_hire: OnboardingNewHire, organization_id: int):
    """When the candidate accepts their offer, their employee account is created at once from the candidate and offer
    details, so HR sees them in User Management. It stays Pending: it takes no seat and cannot sign in until an admin
    activates it in User Management, which sends the welcome e-mail with the first temporary password.

    Best effort: accepting the offer never fails because of this. Returns the employee, or None when none was created."""
    from app.modules.employee.models import Employee as EmpModel, EmployeeStatus, UserRole
    from app.core.security import hash_password
    import secrets

    if new_hire is None or not (new_hire.email or "").strip() or new_hire.employee_id:
        return None
    try:
        # Only THIS organization matters: an account with the same address in another organization is a separate account,
        # so the hire still gets a normal account here.
        existing = _hire_account(db, new_hire, organization_id)
        if existing is not None:
            if _status_of(existing) == EmployeeStatus.ARCHIVED.value and not existing.is_active:
                existing.status = EmployeeStatus.PENDING             # a cancelled hire was reopened
                db.commit()
                return existing
            return None                                     # already an employee here: completing onboarding links it
        fields = _hire_employee_fields(db, new_hire, organization_id)
        with db.begin_nested():
            employee = EmpModel(
                email=identity.normalize_email(new_hire.email),
                hashed_password=hash_password(secrets.token_urlsafe(32)),   # never sent; replaced when the account is activated
                employee_code=generate_employee_code(db, organization_id=organization_id),
                role=UserRole.EMPLOYEE, status=EmployeeStatus.PENDING, is_active=False,
                organization_id=organization_id, **fields,
            )
            db.add(employee)
            db.flush()
        db.commit()
        db.refresh(employee)
        log_onboarding_activity(db, new_hire.id, "Employee Account Created",
                                f"Pending employee account created for {new_hire.candidate_name} (code: {employee.employee_code}) "
                                "when the offer was accepted. An admin activates it in User Management.", organization_id)
        return employee
    except Exception:
        db.rollback()
        logger.exception("pending employee account for new hire %s could not be created", getattr(new_hire, "id", None))
        return None


def archive_pending_employee_for_hire(db: Session, new_hire: OnboardingNewHire, organization_id: int) -> None:
    """The hire was cancelled or deleted before joining: the pending account created at offer acceptance is archived."""
    from app.modules.employee.models import EmployeeStatus
    if new_hire is None or not new_hire.email or new_hire.employee_id:
        return
    try:
        emp = _hire_account(db, new_hire, organization_id)
        if emp is not None and _status_of(emp) == EmployeeStatus.PENDING.value and not emp.is_active:
            emp.status = EmployeeStatus.ARCHIVED
            db.commit()
            log_onboarding_activity(db, new_hire.id, "Employee Account Archived",
                                    f"The pending employee account of {new_hire.candidate_name} was archived.", organization_id)
    except Exception:
        db.rollback()
        logger.exception("pending employee account for new hire %s could not be archived", getattr(new_hire, "id", None))


def _move_pending_account_email(db: Session, new_hire: OnboardingNewHire, old_email: Optional[str], organization_id: int) -> None:
    """HR corrected the hire's e-mail: the pending account created at offer acceptance follows it (when the new address is
    free), so completing onboarding activates that account instead of creating a second one."""
    from app.modules.employee.models import Employee as EmpModel
    if not old_email or new_hire.employee_id:
        return
    try:
        emp = db.query(EmpModel).filter(func.lower(EmpModel.email) == old_email.strip().lower(),
                                        EmpModel.organization_id == organization_id).first()
        if emp is None or not _is_pending_hire_account(emp):
            return
        if identity.account_in_organization(db, new_hire.email, organization_id, exclude_id=emp.id) is not None:
            return                                          # the new address is already taken in THIS organization
        emp.email = identity.normalize_email(new_hire.email)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("pending account e-mail for new hire %s could not be updated", new_hire.id)


def _create_employee_from_onboarding(db: Session, new_hire: OnboardingNewHire, organization_id: int) -> tuple["Employee", Optional[str]]:
    """Link (or create) the Employee record for an OnboardingNewHire when onboarding completes. It never switches an
    account on: an admin activates it in User Management, which sends the first temporary password and the welcome e-mail.

    - The pending account created when the offer was accepted is linked and its details are refreshed from onboarding.
    - Any other employee with the same e-mail in the SAME organization is linked instead of creating a duplicate.
    - Otherwise a Pending account is created.

    Returns (employee, temp_password); temp_password is always None now (no credentials are issued here).
    """
    from app.modules.employee.models import Employee as EmpModel, EmployeeStatus, UserRole
    from app.core.security import hash_password
    import secrets

    existing = _hire_account(db, new_hire, organization_id)
    note = _offer_pay_fields(db, new_hire).get("_currency_note")
    if note:
        log_onboarding_activity(db, new_hire.id, "Check pay currency", note, organization_id)
    fields = _hire_employee_fields(db, new_hire, organization_id)

    if existing is not None and _is_pending_hire_account(existing):
        from app.modules.hr.models import EmployeeHistory
        edited = {f for (f,) in db.query(EmployeeHistory.field_name).filter(
            EmployeeHistory.employee_id == existing.id, EmployeeHistory.field_name.in_(OWN_TERM_FIELDS)).all()}
        if edited & {"notice_period_value", "notice_period_unit"}:
            edited |= {"notice_period_value", "notice_period_unit"}
        for field, value in fields.items():
            if value not in (None, "") and field not in edited:
                setattr(existing, field, value)
        new_hire.employee_id = existing.id
        db.commit()
        db.refresh(existing)
        return existing, None

    if existing is not None:
        # already an employee (e.g. added by an employee import): link, and fill pay, country and own terms only where empty
        for field in ("country", "ctc", *OWN_TERM_FIELDS):
            if field in fields and getattr(existing, field, None) in (None, ""):
                setattr(existing, field, fields[field])
        new_hire.employee_id = existing.id
        db.commit()
        return existing, None

    emp_code = generate_employee_code(db, organization_id=organization_id)
    employee = EmpModel(
        email=new_hire.email,
        hashed_password=hash_password(secrets.token_urlsafe(32)),   # never sent; replaced when an admin activates the account
        employee_code=emp_code,
        role=UserRole.EMPLOYEE,
        status=EmployeeStatus.PENDING,
        is_active=False,
        organization_id=organization_id,
        **fields,
    )
    db.add(employee)
    db.flush()
    employee.employee_code = emp_code
    db.commit()
    db.refresh(employee)

    new_hire.employee_id = employee.id
    db.commit()
    return employee, None


def update_new_hire(db: Session, new_hire_id: int, data: OnboardingNewHireUpdate, organization_id: int, actor=None) -> dict:
    from app.modules.hr import onboarding_flow
    new_hire = get_new_hire_by_id(db, new_hire_id, organization_id)
    previous_status = new_hire.status

    update_data = data.model_dump(exclude_unset=True, exclude={"tenant_id", "force_complete", "force_reason", "allow_same_email"})
    for required in ("candidate_name", "email", "position", "status", "joining_status"):
        if required in update_data and update_data[required] is None:
            update_data.pop(required)
    onboarding_flow.check_status_transition(previous_status, update_data.get("status"))
    if previous_status == "completed" and update_data:
        raise BadRequestException("Onboarding is completed; edit the employee record instead.")
    _check_hire_links(db, update_data, organization_id)
    completing = update_data.get("status") == "completed" and previous_status != "completed"
    skipped: list = []                                 # what a forced completion went past (recorded below)
    if completing:
        blockers = onboarding_flow.completion_blockers(db, new_hire)
        if blockers and not data.force_complete:
            raise BadRequestException("Onboarding cannot be completed yet: " + "; ".join(blockers) + ".")
        if blockers:
            if not (data.force_reason or "").strip():
                from fastapi import HTTPException
                raise HTTPException(422, {"code": "FORCE_REASON_REQUIRED",
                                          "message": "Give a reason for completing onboarding with these items still open: "
                                                     + "; ".join(blockers) + "."})
            skipped = blockers
    restore = {f: getattr(new_hire, f) for f in set(update_data) | {"completed_at", "joining_status", "portal_token_hash",
                                                                     "portal_token_enc"} if hasattr(new_hire, f)}
    if "email" in update_data and str(update_data["email"]).lower() != str(new_hire.email or "").lower():
        _check_hire_email(db, update_data["email"], organization_id, confirmed=data.allow_same_email, exclude_id=new_hire.id)
        new_hire.email_status = None                   # a new address has not bounced
    for field, value in update_data.items():
        setattr(new_hire, field, value)
    if completing:
        new_hire.completed_at = datetime.utcnow()
        new_hire.joining_status = "joined"
        new_hire.portal_token_hash = None              # the pre-onboarding link stops working
        new_hire.portal_token_enc = None
    db.commit()
    db.refresh(new_hire)

    temp_password = None
    if completing and not new_hire.employee_id:
        try:
            employee, temp_password = _create_employee_from_onboarding(db, new_hire, organization_id)
        except Exception:
            # the employee account could not be created (seat limit, duplicate e-mail ...): put the hire back exactly as it
            # was, so HR can fix the cause and complete again instead of being left with a "completed" hire and no account
            db.rollback()
            hire = get_new_hire_by_id(db, new_hire_id, organization_id)
            for field, value in restore.items():
                setattr(hire, field, value)
            db.commit()
            raise
        new_hire = get_new_hire_by_id(db, new_hire_id, organization_id)
        log_onboarding_activity(
            db, new_hire.id, "Employee Created",
            f"Employee record ready for {new_hire.candidate_name} (code: {employee.employee_code}). It stays Pending until "
            "an admin activates it in User Management.",
            organization_id,
        )
        if skipped:                                    # a forced completion is never mistaken for a normal one
            who = " ".join(x for x in (getattr(actor, "first_name", None), getattr(actor, "last_name", None)) if x) or "An admin"
            log_onboarding_activity(
                db, new_hire.id, "Onboarding completed with open items",
                f"{who} completed onboarding for {new_hire.candidate_name} with items still open ({'; '.join(skipped)}). "
                f"Reason: {data.force_reason.strip()}", organization_id)
            logger.warning("onboarding of new hire %s force-completed by %s with open items: %s", new_hire.id,
                           getattr(actor, "id", None), skipped)
        onboarding_flow.notify_completed(db, new_hire, employee)
        try:
            from app.modules.hr import onboarding_package
            onboarding_package.link_documents_to_employee(db, new_hire, employee)   # their signed documents, in self-service
        except Exception:
            db.rollback()
            logger.exception("linking onboarding documents to employee %s failed", employee.id)
        try:
            from app.modules.hr import onboarding_documents
            onboarding_documents.on_onboarding_completed(db, new_hire, employee, actor)   # HR-ONB-004/-022, -020, -010/-011
        except Exception:
            db.rollback()
            logger.exception("completion records (HR-ONB-004/-020/-010) for new hire %s could not be created", new_hire.id)
            try:
                log_onboarding_activity(db, new_hire.id, "Completion records not created",
                                        "Onboarding is complete, but its completion records could not be created. "
                                        "Ask support to check the server log.", organization_id)
            except Exception:
                db.rollback()
    if update_data.get("email") and (restore.get("email") or "").strip().lower() != str(update_data["email"]).strip().lower():
        _move_pending_account_email(db, new_hire, restore.get("email"), organization_id)
    if update_data.get("status") == "cancelled" and previous_status != "cancelled":
        archive_pending_employee_for_hire(db, new_hire, organization_id)
    elif previous_status == "cancelled" and update_data.get("status") in onboarding_flow.ACTIVE_STATUSES:
        create_pending_employee_for_hire(db, new_hire, organization_id)          # reopened: restore the pending account
    if completing:
        pass                                            # the account and its records were created above
    elif update_data.get("status") and update_data["status"] != previous_status:
        log_onboarding_activity(db, new_hire.id, "Status Changed",
                                f"{new_hire.candidate_name}: {previous_status.replace('_', ' ')} -> {new_hire.status.replace('_', ' ')}.", organization_id)
    else:
        log_onboarding_activity(db, new_hire.id, "Update New Hire", f"Updated details for {new_hire.candidate_name}.", organization_id)

    return {"new_hire": new_hire, "temp_password": temp_password}


def delete_new_hire(db: Session, new_hire_id: int, organization_id: int) -> None:
    new_hire = get_new_hire_by_id(db, new_hire_id, organization_id)
    if new_hire.status == "completed":
        raise BadRequestException("A completed onboarding cannot be deleted: the employee account exists. Deactivate the employee instead.")
    archive_pending_employee_for_hire(db, new_hire, organization_id)
    new_hire.is_deleted = True
    new_hire.portal_token_hash = None
    new_hire.portal_token_enc = None
    for model in (OnboardingPreboardingTask, OnboardingDocument, OnboardingChecklist, OnboardingOrientationAttendee):
        db.query(model).filter(model.onboarding_new_hire_id == new_hire.id).update({"is_deleted": True}, synchronize_session=False)
    db.commit()
    log_onboarding_activity(db, new_hire.id, "Delete New Hire", f"Soft deleted new hire record of {new_hire.candidate_name}.", organization_id)


def get_preboarding_tasks(db: Session, organization_id: Optional[int] = None, new_hire_id: Optional[int] = None, employee_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    query = db.query(OnboardingPreboardingTask).filter(OnboardingPreboardingTask.is_deleted == False)
    if organization_id:
        query = query.filter(OnboardingPreboardingTask.organization_id == organization_id)
    if new_hire_id:
        query = query.filter(OnboardingPreboardingTask.onboarding_new_hire_id == new_hire_id)
    if employee_id:
        query = query.filter(OnboardingPreboardingTask.employee_id == employee_id)
    return list_or_page(query.order_by(OnboardingPreboardingTask.created_at.desc()), page, per_page, label="/onboarding/preboarding-tasks")

def create_preboarding_task(db: Session, data: OnboardingPreboardingTaskCreate, organization_id: int) -> OnboardingPreboardingTask:
    if not data.onboarding_new_hire_id:
        raise BadRequestException("Choose the new hire this task is for.")
    get_new_hire_by_id(db, data.onboarding_new_hire_id, organization_id)              # must be this organization's
    task = OnboardingPreboardingTask(**data.model_dump(exclude={"tenant_id", "employee_id"}))
    task.organization_id = organization_id
    db.add(task)
    db.commit()
    db.refresh(task)
    log_onboarding_activity(db, task.onboarding_new_hire_id, "Create Task", f"Task '{task.title}' created.", organization_id)
    return task

def update_preboarding_task(db: Session, task_id: int, data: OnboardingPreboardingTaskUpdate, organization_id: int) -> OnboardingPreboardingTask:
    task = db.query(OnboardingPreboardingTask).filter(OnboardingPreboardingTask.id == task_id, OnboardingPreboardingTask.is_deleted == False, OnboardingPreboardingTask.organization_id == organization_id).first()
    if not task:
        raise NotFoundException("OnboardingPreboardingTask", task_id)
    update_data = data.model_dump(exclude_unset=True)
    if "completed" in update_data and update_data["completed"] and not task.completed:
        task.completed_at = datetime.utcnow()
    for field, value in update_data.items():
        setattr(task, field, value)
    db.commit()
    db.refresh(task)
    return task

def delete_preboarding_task(db: Session, task_id: int, organization_id: int) -> None:
    task = db.query(OnboardingPreboardingTask).filter(OnboardingPreboardingTask.id == task_id, OnboardingPreboardingTask.is_deleted == False, OnboardingPreboardingTask.organization_id == organization_id).first()
    if not task:
        raise NotFoundException("OnboardingPreboardingTask", task_id)
    task.is_deleted = True
    db.commit()



# CHECKLISTS SERVICE
def get_checklists(db: Session, organization_id: Optional[int] = None, is_template: bool = True, new_hire_id: Optional[int] = None, category: Optional[str] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    query = db.query(OnboardingChecklist).filter(OnboardingChecklist.is_deleted == False)
    if organization_id:
        query = query.filter(OnboardingChecklist.organization_id == organization_id)
    if is_template:
        query = query.filter(OnboardingChecklist.onboarding_new_hire_id == None)
    else:
        query = query.filter(OnboardingChecklist.onboarding_new_hire_id != None)
        if new_hire_id:
            query = query.filter(OnboardingChecklist.onboarding_new_hire_id == new_hire_id)
    if category:
        query = query.filter(OnboardingChecklist.category == category)
    order_col = OnboardingChecklist.created_at.desc() if is_template else OnboardingChecklist.id.asc()
    # items and their owners in two batched queries, not one query per checklist and per item (was ~450 queries / 3 s
    # for 150 hires; every query is a network round trip to the database in production)
    from sqlalchemy.orm import selectinload
    query = query.options(selectinload(OnboardingChecklist.items).selectinload(OnboardingChecklistItem.assignee))
    return list_or_page(query.order_by(order_col), page, per_page, label="/onboarding/checklist-assignments")

def _check_assignees(db: Session, items, organization_id: int) -> None:
    from app.modules.employee.models import Employee as EmpModel
    ids = {getattr(i, "assignee_employee_id", None) if not isinstance(i, dict) else i.get("assignee_employee_id") for i in items or []}
    ids.discard(None)
    if ids:
        found = {i for (i,) in db.query(EmpModel.id).filter(EmpModel.id.in_(ids), EmpModel.organization_id == organization_id).all()}
        if found != ids:
            raise BadRequestException("A task owner was not found in this organization.")


def _due_for(item_due, offset, joining_date):
    if offset is not None and joining_date:
        return joining_date + timedelta(days=offset)
    return item_due


def _recompute_checklist_status(checklist: OnboardingChecklist) -> None:
    live = [i for i in checklist.items if not i.is_deleted]
    if not live or checklist.onboarding_new_hire_id is None:
        return
    done = sum(1 for i in live if i.completed)
    checklist.status = "completed" if done == len(live) else ("in_progress" if done else "pending")


def create_checklist(db: Session, data: OnboardingChecklistCreate, organization_id: int) -> OnboardingChecklist:
    if data.onboarding_new_hire_id:
        get_new_hire_by_id(db, data.onboarding_new_hire_id, organization_id)
    _check_assignees(db, data.items, organization_id)
    checklist = OnboardingChecklist(
        onboarding_new_hire_id=data.onboarding_new_hire_id,
        name=data.name,
        description=data.description,
        category=data.category or "HR",
        organization_id=organization_id
    )
    db.add(checklist)
    db.commit()
    db.refresh(checklist)

    if data.items:
        for item_data in data.items:
            db.add(OnboardingChecklistItem(
                checklist_id=checklist.id,
                title=item_data.title,
                description=item_data.description,
                due_date=item_data.due_date,
                due_offset_days=item_data.due_offset_days,
                assignee_employee_id=item_data.assignee_employee_id,
                organization_id=organization_id,
            ))
        db.commit()
        db.refresh(checklist)
        assignees = sorted({i.assignee_employee_id for i in data.items if i.assignee_employee_id})
        if assignees and data.onboarding_new_hire_id:
            from app.modules.hr.hr_notifications import notify_employee
            notify_employee(db, organization_id, assignees, "onboarding.tasks_assigned",
                            link="/zoiko-hr/onboarding/checklists")           # A5

    return checklist


def update_checklist(db: Session, checklist_id: int, data: OnboardingChecklistUpdate, organization_id: int, template: Optional[bool] = None) -> OnboardingChecklist:
    q = db.query(OnboardingChecklist).filter(OnboardingChecklist.id == checklist_id, OnboardingChecklist.is_deleted == False, OnboardingChecklist.organization_id == organization_id)
    if template is True:
        q = q.filter(OnboardingChecklist.onboarding_new_hire_id == None)
    elif template is False:
        q = q.filter(OnboardingChecklist.onboarding_new_hire_id != None)
    checklist = q.first()
    if not checklist:
        raise NotFoundException("OnboardingChecklist", checklist_id)
    update_data = data.model_dump(exclude_unset=True, exclude={"items", "tenant_id"})
    for required in ("name", "category", "status"):
        if required in update_data and update_data[required] is None:
            update_data.pop(required)
    for field, value in update_data.items():
        setattr(checklist, field, value)
    db.commit()
    db.refresh(checklist)
    return checklist


def update_checklist_items(db: Session, checklist_id: int, items_data: list[dict], organization_id: int) -> OnboardingChecklist:
    """Update items in place by id (ids and completion times survive), add new ones, and remove the ones left out."""
    checklist = db.query(OnboardingChecklist).filter(OnboardingChecklist.id == checklist_id, OnboardingChecklist.is_deleted == False, OnboardingChecklist.organization_id == organization_id).first()
    if not checklist:
        raise NotFoundException("OnboardingChecklist", checklist_id)
    _check_assignees(db, items_data, organization_id)
    hire = checklist.new_hire
    existing = {i.id: i for i in checklist.items if not i.is_deleted}
    keep, newly_assigned = set(), []
    now = datetime.utcnow()
    for data in items_data:
        item = existing.get(data.get("id")) if data.get("id") else None
        if item is None:
            item = OnboardingChecklistItem(checklist_id=checklist_id, organization_id=organization_id, completed=False)
            db.add(item)
        before_assignee = item.assignee_employee_id
        item.title = data.get("title")
        item.description = data.get("description")
        item.due_offset_days = data.get("due_offset_days")
        item.assignee_employee_id = data.get("assignee_employee_id")
        item.due_date = _due_for(data.get("due_date"), item.due_offset_days, hire.joining_date if hire else None) if hire else data.get("due_date")
        completed = bool(data.get("completed", False)) if hire else False          # templates have nothing to complete
        if completed and not item.completed:
            item.completed_at = now
        elif not completed:
            item.completed_at = None
        item.completed = completed
        if hire and item.assignee_employee_id and item.assignee_employee_id != before_assignee and not completed:
            newly_assigned.append(item)
        if item.id:
            keep.add(item.id)
    for item_id, item in existing.items():
        if item_id not in keep:
            item.is_deleted = True
    db.flush()
    db.refresh(checklist)
    _recompute_checklist_status(checklist)
    db.commit()
    db.refresh(checklist)
    if hire and newly_assigned:
        from app.modules.hr import onboarding_flow
        onboarding_flow.notify_task_assignees(db, hire, newly_assigned)
    return checklist


def delete_checklist(db: Session, checklist_id: int, organization_id: int) -> None:
    checklist = db.query(OnboardingChecklist).filter(OnboardingChecklist.id == checklist_id, OnboardingChecklist.is_deleted == False, OnboardingChecklist.organization_id == organization_id).first()
    if not checklist:
        raise NotFoundException("OnboardingChecklist", checklist_id)
    checklist.is_deleted = True
    db.commit()
    if checklist.onboarding_new_hire_id is None:               # a template: it also leaves "Assign automatically"
        from app.modules.hr import onboarding_flow
        if onboarding_flow.prune_stale_settings(db, organization_id):
            db.commit()

def assign_checklist_template(db: Session, new_hire_id: int, template_id: int, organization_id: int) -> OnboardingChecklist:
    template = db.query(OnboardingChecklist).filter(OnboardingChecklist.id == template_id, OnboardingChecklist.is_deleted == False,
                                                    OnboardingChecklist.organization_id == organization_id,
                                                    OnboardingChecklist.onboarding_new_hire_id == None).first()
    if not template:
        raise NotFoundException("OnboardingChecklistTemplate", template_id)

    new_hire = get_new_hire_by_id(db, new_hire_id, organization_id)
    if new_hire.status in ("completed", "cancelled"):
        raise BadRequestException(f"Onboarding for {new_hire.candidate_name} is {new_hire.status}.")
    already = db.query(OnboardingChecklist.id).filter(OnboardingChecklist.onboarding_new_hire_id == new_hire_id,
                                                      OnboardingChecklist.template_id == template_id,
                                                      OnboardingChecklist.is_deleted == False).first()
    if already:
        raise BadRequestException(f"'{template.name}' is already assigned to {new_hire.candidate_name}.")

    checklist = OnboardingChecklist(
        onboarding_new_hire_id=new_hire_id,
        template_id=template_id,
        name=template.name,
        description=template.description,
        category=template.category,
        status="pending",
        organization_id=organization_id
    )
    db.add(checklist)
    db.commit()
    db.refresh(checklist)

    created = []
    for item in template.items:
        if item.is_deleted:
            continue
        db_item = OnboardingChecklistItem(
            checklist_id=checklist.id,
            title=item.title,
            description=item.description,
            completed=False,
            due_offset_days=item.due_offset_days,
            due_date=_due_for(item.due_date, item.due_offset_days, new_hire.joining_date),
            assignee_employee_id=item.assignee_employee_id,
            organization_id=organization_id
        )
        db.add(db_item)
        created.append(db_item)
    db.commit()
    db.refresh(checklist)

    log_onboarding_activity(db, new_hire_id, "Assign Checklist", f"Checklist template '{template.name}' assigned to {new_hire.candidate_name}.", organization_id)
    from app.modules.hr import onboarding_flow
    onboarding_flow.notify_task_assignees(db, new_hire, created)
    return checklist


# ORIENTATION SERVICE
def get_orientations(db: Session, organization_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None):
    query = db.query(OnboardingOrientation).filter(OnboardingOrientation.is_deleted == False)
    if organization_id:
        query = query.filter(OnboardingOrientation.organization_id == organization_id)
    return list_or_page(query.order_by(OnboardingOrientation.date.desc()), page, per_page, label="/onboarding/orientation-sessions")

def _check_orientation_date(new_date) -> None:
    """A session cannot be put on a day that has already passed (one day of grace covers time zones)."""
    if new_date is not None and new_date < date.today() - timedelta(days=1):
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail=[{"loc": ["body", "date"], "msg": "Value error, Choose today or a later date.", "type": "value_error"}])


def create_orientation(db: Session, data: OnboardingOrientationCreate, organization_id: int) -> OnboardingOrientation:
    _check_orientation_date(data.date)
    session = OnboardingOrientation(**data.model_dump(exclude={"tenant_id"}))
    if not session.status:
        session.status = "scheduled"
    session.organization_id = organization_id
    db.add(session)
    db.commit()
    db.refresh(session)
    return session

def update_orientation(db: Session, session_id: int, data: OnboardingOrientationUpdate, organization_id: int) -> OnboardingOrientation:
    session = db.query(OnboardingOrientation).filter(OnboardingOrientation.id == session_id, OnboardingOrientation.is_deleted == False, OnboardingOrientation.organization_id == organization_id).first()
    if not session:
        raise NotFoundException("OnboardingOrientation", session_id)
    update_data = data.model_dump(exclude_unset=True)
    update_data.pop("tenant_id", None)
    for required in ("title", "date", "status"):
        if update_data.get(required) is None:
            update_data.pop(required, None)
    if "date" in update_data and update_data["date"] != session.date:
        _check_orientation_date(update_data["date"])      # only a changed date is checked: an old session stays editable
    if update_data.get("status") == "completed" and (update_data.get("date") or session.date) > date.today():
        raise BadRequestException("A session in the future cannot be marked completed.")
    watched = ("date", "time", "location", "meeting_link")
    before = {f: getattr(session, f) for f in watched}
    previous_status = session.status
    for field, value in update_data.items():
        setattr(session, field, value)
    db.commit()
    db.refresh(session)
    from app.modules.hr import onboarding_flow
    if session.status == "cancelled" and previous_status != "cancelled":
        onboarding_flow.notify_orientation(db, session, "cancelled")
    elif session.status == "scheduled" and (previous_status == "cancelled" or any(getattr(session, f) != before[f] for f in watched)):
        onboarding_flow.notify_orientation(db, session, "invite" if previous_status == "cancelled" else "updated")
    return session


def delete_orientation(db: Session, session_id: int, organization_id: int) -> None:
    session = db.query(OnboardingOrientation).filter(OnboardingOrientation.id == session_id, OnboardingOrientation.is_deleted == False, OnboardingOrientation.organization_id == organization_id).first()
    if not session:
        raise NotFoundException("OnboardingOrientation", session_id)
    session.is_deleted = True
    db.commit()

# ORIENTATION ATTENDEES SERVICE
def get_orientation_attendees(db: Session, organization_id: Optional[int] = None, session_id: Optional[int] = None, new_hire_id: Optional[int] = None) -> list[OnboardingOrientationAttendee]:
    query = (db.query(OnboardingOrientationAttendee)
             .join(OnboardingOrientation, OnboardingOrientationAttendee.session_id == OnboardingOrientation.id)
             .filter(OnboardingOrientationAttendee.is_deleted == False, OnboardingOrientation.is_deleted == False))
    if organization_id:
        query = query.filter(OnboardingOrientationAttendee.organization_id == organization_id)
    if session_id:
        query = query.filter(OnboardingOrientationAttendee.session_id == session_id)
    if new_hire_id:
        query = query.filter(OnboardingOrientationAttendee.onboarding_new_hire_id == new_hire_id)
    return query.all()


def add_orientation_attendee(db: Session, data: OnboardingOrientationAttendeeCreate, organization_id: Optional[int] = None) -> OnboardingOrientationAttendee:
    session = db.query(OnboardingOrientation).filter(OnboardingOrientation.id == data.session_id, OnboardingOrientation.is_deleted == False,
                                                     OnboardingOrientation.organization_id == organization_id).first()
    if not session:
        raise NotFoundException("OnboardingOrientation", data.session_id)
    if session.status != "scheduled":
        raise BadRequestException(f"This session is {session.status}; add people to a scheduled session.")
    new_hire = get_new_hire_by_id(db, data.onboarding_record_id, organization_id)
    if new_hire.status in ("completed", "cancelled"):
        raise BadRequestException(f"Onboarding for {new_hire.candidate_name} is {new_hire.status}.")

    existing = db.query(OnboardingOrientationAttendee).filter(
        OnboardingOrientationAttendee.session_id == data.session_id,
        OnboardingOrientationAttendee.onboarding_new_hire_id == data.onboarding_record_id,
        OnboardingOrientationAttendee.is_deleted == False
    ).first()
    if existing:
        return existing

    attendee = OnboardingOrientationAttendee(
        session_id=data.session_id,
        onboarding_new_hire_id=data.onboarding_record_id,
        status="pending",
        organization_id=organization_id,
    )
    db.add(attendee)
    db.commit()
    db.refresh(attendee)

    log_onboarding_activity(db, data.onboarding_record_id, "Add Orientation Attendee", f"Added to orientation session '{session.title}'.", organization_id)
    if data.notify:
        from app.modules.hr import onboarding_flow
        onboarding_flow.notify_orientation(db, session, "invite", hires=[new_hire])
    return attendee


def update_orientation_attendee(db: Session, attendee_id: int, data: OnboardingOrientationAttendeeUpdate, organization_id: Optional[int] = None) -> OnboardingOrientationAttendee:
    query = db.query(OnboardingOrientationAttendee).filter(
        OnboardingOrientationAttendee.id == attendee_id,
        OnboardingOrientationAttendee.is_deleted == False,
    )
    if organization_id is not None:
        query = query.filter(OnboardingOrientationAttendee.organization_id == organization_id)
    attendee = query.first()
    if not attendee:
        raise NotFoundException("OnboardingOrientationAttendee", attendee_id)
    session = attendee.session
    if data.status in ("attended", "absent") and session is not None:
        if session.status == "cancelled":
            raise BadRequestException("The session was cancelled; attendance cannot be recorded.")
        if session.date > date.today():
            raise BadRequestException("Attendance can be recorded on or after the session date.")
    attendee.status = data.status
    db.commit()
    db.refresh(attendee)
    return attendee


def remove_orientation_attendee(db: Session, attendee_id: int, organization_id: Optional[int] = None) -> None:
    query = db.query(OnboardingOrientationAttendee).filter(
        OnboardingOrientationAttendee.id == attendee_id,
        OnboardingOrientationAttendee.is_deleted == False,
    )
    if organization_id is not None:
        query = query.filter(OnboardingOrientationAttendee.organization_id == organization_id)
    attendee = query.first()
    if not attendee:
        raise NotFoundException("OnboardingOrientationAttendee", attendee_id)
    attendee.is_deleted = True
    db.commit()


def get_onboarding_activities(db: Session, limit: int = 50, organization_id: Optional[int] = None) -> list[OnboardingActivity]:
    query = db.query(OnboardingActivity)
    if organization_id is not None:
        query = query.filter(OnboardingActivity.organization_id == organization_id)
    return query.order_by(OnboardingActivity.created_at.desc()).limit(limit).all()


# ════════════════════════════════════════════════════════════════════════════
# ONBOARDING DOCUMENTS SERVICE
# ════════════════════════════════════════════════════════════════════════════

_ONBOARDING_DOC_UPLOAD_DIR = os.environ.get(
    "ONBOARDING_DOC_UPLOAD_DIR",
    os.path.join(os.environ.get("UPLOAD_BASE_DIR", "/tmp/uploads"), "onboarding_documents"),
)


def get_onboarding_documents(
    db: Session,
    onboarding_record_id: Optional[int] = None,
    category: Optional[str] = None,
    organization_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list:
    """Every onboarding document (uploads, structured forms, package documents) with the hire's name, position, mode,
    submission and review details. Needs review (pending) first, then the newest submission."""
    query = db.query(OnboardingDocument).filter(OnboardingDocument.is_deleted == False)
    if organization_id is not None:
        query = query.filter(OnboardingDocument.organization_id == organization_id)
    if onboarding_record_id:
        query = query.filter(OnboardingDocument.onboarding_new_hire_id == onboarding_record_id)
    if category:
        query = query.filter(OnboardingDocument.category == category)
    if status:
        query = query.filter(OnboardingDocument.status == status)
    docs = query.order_by(OnboardingDocument.created_at.desc()).all()
    from app.modules.hr import onboarding_submissions as S
    from app.modules.hr.onboarding_package import values_cache
    names = S._employee_names(db, [d.reviewed_by for d in docs])
    with values_cache(db):
        items = [_onboarding_doc_to_dict(doc, names=names) for doc in docs]
    return S.sort_for_review(items)


def _onboarding_doc_to_dict(doc: OnboardingDocument, names: Optional[dict] = None) -> dict:
    # the file is served by an authenticated route (there is no public mount), so the page fetches it with its token
    file_url = f"/hr/onboarding/documents/{doc.id}/file" if (doc.file_path or doc.document_id) else None   # issued docs: document store
    from app.modules.hr.onboarding_package import mode_of
    package_mode = mode_of(doc)
    requires_signature = package_mode == "SIGN" or (package_mode is None and bool(doc.document_id))
    signing_status = None
    if doc.document_id:
        try:
            gen = getattr(doc, "document", None)
            if gen is not None:
                signing_status = gen.status
        except Exception:
            pass

    return {
        "id": doc.id,
        "onboarding_new_hire_id": doc.onboarding_new_hire_id,
        "title": doc.title,
        "category": doc.category,
        "document_id": doc.document_id,
        "requires_signature": requires_signature,
        "package_mode": package_mode,
        "signing_status": signing_status or ("EXECUTED" if doc.status == "approved" and requires_signature else None),
        "file_path": doc.file_path,
        "file_url": file_url,
        "status": doc.status,
        "rejection_reason": doc.rejection_reason,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
        **_submission_extras(doc, names),
    }


def _submission_extras(doc: OnboardingDocument, names: Optional[dict]) -> dict:
    from sqlalchemy.orm import object_session
    from app.modules.hr import onboarding_submissions as S
    db = object_session(doc)
    if db is None:
        return {}
    return S.list_item_extras(db, doc, names)


def create_onboarding_document(
    db: Session,
    title: str,
    category: str,
    file_path: str,
    onboarding_new_hire_id: Optional[int] = None,
    organization_id: Optional[int] = None,
) -> dict:
    doc = OnboardingDocument(
        title=title,
        category=category,
        file_path=file_path,
        onboarding_new_hire_id=onboarding_new_hire_id,
        status="pending",
        submitted_at=datetime.utcnow(),
    )
    if organization_id is not None:
        doc.organization_id = organization_id
    db.add(doc)
    db.commit()
    db.refresh(doc)

    if onboarding_new_hire_id:
        log_onboarding_activity(db, onboarding_new_hire_id, "Document Uploaded", f"'{doc.title}' uploaded by HR.", organization_id)
        _sync_document_checklist(db, doc.new_hire)
    return _onboarding_doc_to_dict(doc)


def update_onboarding_document(db: Session, document_id: int, data, organization_id: Optional[int] = None, actor=None) -> dict:
    query = db.query(OnboardingDocument).filter(
        OnboardingDocument.id == document_id,
        OnboardingDocument.is_deleted == False,
    )
    if organization_id is not None:
        query = query.filter(OnboardingDocument.organization_id == organization_id)
    doc = query.first()
    if not doc:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("OnboardingDocument", document_id)
    update_data = data.model_dump(exclude_unset=True)
    update_data.pop("tenant_id", None)
    for required in ("title", "category", "status"):
        if update_data.get(required) is None:
            update_data.pop(required, None)
    if update_data.get("status") == "rejected" and not (update_data.get("rejection_reason") or doc.rejection_reason):
        raise BadRequestException("Enter a reason for rejecting this document.")
    if update_data.get("status") in ("approved", "pending"):
        update_data["rejection_reason"] = None          # a reason only belongs to a rejection
    if update_data.get("status") == "approved" and not doc.file_path:
        raise BadRequestException("Nothing has been uploaded for this document yet.")
    from app.modules.hr.onboarding_package import mode_of
    from app.modules.hr import onboarding_submissions as S
    package_mode = mode_of(doc)
    new_status = update_data.get("status")
    if new_status in ("approved", "rejected") and new_status != doc.status and (
            S.kind_of(doc) == "form" or (actor is not None and package_mode not in ("SIGN", "ACKNOWLEDGE", "INFO", "VOLUNTARY"))):
        # a review decision: one path (history, reviewer, structured form verify / return, checklist)
        for field in ("title", "category"):
            if field in update_data:
                setattr(doc, field, update_data[field])
        S.review(db, actor, doc, "approve" if new_status == "approved" else "reject",
                 update_data.get("rejection_reason") or doc.rejection_reason)
        db.refresh(doc)
        return _onboarding_doc_to_dict(doc)
    if "status" in update_data and update_data["status"] != doc.status and package_mode in ("SIGN", "ACKNOWLEDGE", "INFO", "VOLUNTARY"):
        # these package documents change state only through the new hire's signature or acknowledgement
        raise BadRequestException({"SIGN": "This agreement is completed by the new hire's electronic signature.",
                                   "ACKNOWLEDGE": "This document is completed when the new hire acknowledges receipt."}
                                  .get(package_mode, "This document needs no review."))
    newly_rejected = update_data.get("status") == "rejected" and doc.status != "rejected"
    for field, value in update_data.items():
        setattr(doc, field, value)
    db.commit()
    db.refresh(doc)
    if newly_rejected and doc.new_hire is not None:
        from app.modules.hr import onboarding_flow, onboarding_package_forms
        if package_mode == "COMPLETE" and doc.category:   # an online form goes back to the new hire with their answers kept
            onboarding_package_forms.returned(db, doc.new_hire, doc.category, doc.rejection_reason)
        online = package_mode == "COMPLETE" and bool(doc.category)
        reason = doc.rejection_reason
        note = (("Returned for a correction: " if online else "Please send a new copy: ") + reason) if reason else \
            ("Returned for a correction" if online else "Please send a new copy")
        onboarding_flow.notify_document_request(db, doc.new_hire, [{"title": doc.title, "note": note,
                                                                    "action": "correct" if online else "upload"}])
    _sync_document_checklist(db, doc.new_hire)
    return _onboarding_doc_to_dict(doc)


def _sync_document_checklist(db: Session, hire) -> None:
    """Keep the new hire's 'Onboarding Documents & Agreements' checklist in step with every document change."""
    if hire is None:
        return
    try:
        from app.modules.hr import onboarding_package
        onboarding_package.sync_onboarding_document_checklist(db, hire)
    except Exception:
        db.rollback()
        import logging
        logging.getLogger("zoiko.onboarding").exception("document checklist sync failed for new hire %s", hire.id)


def delete_onboarding_document(db: Session, document_id: int, organization_id: Optional[int] = None) -> None:
    query = db.query(OnboardingDocument).filter(
        OnboardingDocument.id == document_id,
        OnboardingDocument.is_deleted == False,
    )
    if organization_id is not None:
        query = query.filter(OnboardingDocument.organization_id == organization_id)
    doc = query.first()
    if not doc:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("OnboardingDocument", document_id)
    doc.is_deleted = True
    if doc.document_id:      # an unsigned package agreement: its e-mailed signing link must stop working
        from app.modules.doc_templates import signing
        from app.modules.doc_templates.models import GeneratedDocument
        gen = db.get(GeneratedDocument, doc.document_id)
        if gen is not None and gen.status == "ISSUED":
            signing.revoke_candidate_tokens(db, gen)
    db.commit()
    _sync_document_checklist(db, doc.new_hire)


def get_onboarding_document_by_id(db: Session, document_id: int, organization_id: Optional[int] = None) -> dict:
    query = db.query(OnboardingDocument).filter(
        OnboardingDocument.id == document_id,
        OnboardingDocument.is_deleted == False,
    )
    if organization_id is not None:
        query = query.filter(OnboardingDocument.organization_id == organization_id)
    doc = query.first()
    if not doc:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("OnboardingDocument", document_id)
    return _onboarding_doc_to_dict(doc)


# ════════════════════════════════════════════════════════════════════════════
# PERFORMANCE REVIEW SERVICE
# ════════════════════════════════════════════════════════════════════════════

def get_performance_dashboard(db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None,
        employee_ids: Optional[list[int]] = None) -> dict:
    from app.modules.hr.models import (
        PerformanceReview, PerformanceGoal, PerformanceFeedback,
        Appraisal, RequestStatus, GoalStatus
    )
    query_review = db.query(PerformanceReview)
    query_goal = db.query(PerformanceGoal)
    query_feedback = db.query(PerformanceFeedback)
    query_appraisal = db.query(Appraisal)

    if organization_id:
        query_review = query_review.filter(PerformanceReview.organization_id == organization_id)
        query_goal = query_goal.filter(PerformanceGoal.organization_id == organization_id)
        query_feedback = query_feedback.filter(PerformanceFeedback.organization_id == organization_id)
        query_appraisal = query_appraisal.filter(Appraisal.organization_id == organization_id)

    if employee_id:
        query_review = query_review.filter(PerformanceReview.employee_id == employee_id)
        query_goal = query_goal.filter(PerformanceGoal.employee_id == employee_id)
        query_feedback = query_feedback.filter(PerformanceFeedback.employee_id == employee_id)
        query_appraisal = query_appraisal.filter(Appraisal.employee_id == employee_id)

    if employee_ids is not None:                                   # a manager's team (performance_access)
        query_review = filter_ids(query_review, PerformanceReview.employee_id, employee_ids)
        query_goal = filter_ids(query_goal, PerformanceGoal.employee_id, employee_ids)
        query_feedback = filter_ids(query_feedback, PerformanceFeedback.employee_id, employee_ids)
        query_appraisal = filter_ids(query_appraisal, Appraisal.employee_id, employee_ids)
    total_reviews = query_review.count()
    pending_reviews = query_review.filter(PerformanceReview.status == RequestStatus.PENDING).count()
    in_progress_reviews = query_review.filter(PerformanceReview.status == RequestStatus.IN_PROGRESS).count()
    completed_reviews = query_review.filter(PerformanceReview.status.in_([RequestStatus.APPROVED, RequestStatus.COMPLETED])).count()
    total_goals = query_goal.count()
    completed_goals = query_goal.filter(PerformanceGoal.status == GoalStatus.COMPLETED).count()
    total_feedback = query_feedback.count()
    total_appraisals = query_appraisal.count()
    pending_appraisals = query_appraisal.filter(Appraisal.status == "draft").count()
    return {
        "total_reviews": total_reviews,
        "pending_reviews": pending_reviews,
        "in_progress_reviews": in_progress_reviews,
        "completed_reviews": completed_reviews,
        "total_goals": total_goals,
        "completed_goals": completed_goals,
        "total_feedback": total_feedback,
        "total_appraisals": total_appraisals,
        "pending_appraisals": pending_appraisals,
    }


def create_performance_goal(db: Session, data: PerformanceGoalCreate, organization_id: int) -> PerformanceGoal:
    goal = PerformanceGoal(**data.model_dump(), organization_id=organization_id)
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return goal


def get_performance_goals(db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None,
        employee_ids: Optional[list[int]] = None):
    q = db.query(PerformanceGoal)
    if organization_id:
        q = q.filter(PerformanceGoal.organization_id == organization_id)
    if employee_id:
        q = q.filter(PerformanceGoal.employee_id == employee_id)
    q = filter_ids(q, PerformanceGoal.employee_id, employee_ids)
    return list_or_page(q.order_by(PerformanceGoal.created_at.desc()), page, per_page, label="/hr/performance/goals")


def get_performance_goal(db: Session, goal_id: int, organization_id: Optional[int] = None) -> PerformanceGoal:
    q = db.query(PerformanceGoal).filter(PerformanceGoal.id == goal_id)
    if organization_id:
        q = q.filter(PerformanceGoal.organization_id == organization_id)
    goal = q.first()
    if not goal:
        raise NotFoundException("PerformanceGoal", goal_id)
    return goal


def update_performance_goal(db: Session, goal_id: int, data: PerformanceGoalUpdate, organization_id: int) -> PerformanceGoal:
    goal = get_performance_goal(db, goal_id, organization_id)
    for key, val in data.model_dump(exclude_unset=True).items():
        setattr(goal, key, val)
    db.commit()
    db.refresh(goal)
    return goal


def delete_performance_goal(db: Session, goal_id: int, organization_id: int) -> None:
    goal = get_performance_goal(db, goal_id, organization_id)
    db.delete(goal)
    db.commit()


def create_performance_kpi(db: Session, data: PerformanceKpiCreate, organization_id: int) -> PerformanceKpi:
    kpi = PerformanceKpi(**data.model_dump(), organization_id=organization_id)
    db.add(kpi)
    db.commit()
    db.refresh(kpi)
    return kpi


def get_performance_kpis(db: Session, organization_id: Optional[int] = None, goal_id: Optional[int] = None, employee_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None,
        employee_ids: Optional[list[int]] = None):
    q = db.query(PerformanceKpi)
    if organization_id:
        q = q.filter(PerformanceKpi.organization_id == organization_id)
    if goal_id:
        q = q.filter(PerformanceKpi.goal_id == goal_id)
    if employee_id:
        q = q.filter(PerformanceKpi.employee_id == employee_id)
    q = filter_ids(q, PerformanceKpi.employee_id, employee_ids)
    return list_or_page(q.order_by(PerformanceKpi.created_at.desc()), page, per_page, label="/hr/performance/kpis")


def get_performance_kpi(db: Session, kpi_id: int, organization_id: Optional[int] = None) -> PerformanceKpi:
    q = db.query(PerformanceKpi).filter(PerformanceKpi.id == kpi_id)
    if organization_id:
        q = q.filter(PerformanceKpi.organization_id == organization_id)
    kpi = q.first()
    if not kpi:
        raise NotFoundException("PerformanceKpi", kpi_id)
    return kpi


def update_performance_kpi(db: Session, kpi_id: int, data: PerformanceKpiUpdate, organization_id: int) -> PerformanceKpi:
    kpi = get_performance_kpi(db, kpi_id, organization_id)
    for key, val in data.model_dump(exclude_unset=True).items():
        setattr(kpi, key, val)
    db.commit()
    db.refresh(kpi)
    return kpi


def delete_performance_kpi(db: Session, kpi_id: int, organization_id: int) -> None:
    kpi = get_performance_kpi(db, kpi_id, organization_id)
    db.delete(kpi)
    db.commit()


def create_performance_feedback(db: Session, data: PerformanceFeedbackCreate, organization_id: Optional[int] = None) -> PerformanceFeedback:
    fb = PerformanceFeedback(**data.model_dump(), organization_id=organization_id)
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb


def get_performance_feedback(
    db: Session,
    organization_id: Optional[int] = None,
    employee_id: Optional[int] = None,
    reviewer_id: Optional[int] = None,
    review_id: Optional[int] = None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
    employee_ids: Optional[list[int]] = None,
    or_reviewer_id: Optional[int] = None,
):
    q = db.query(PerformanceFeedback)
    if employee_ids is not None:                    # feedback about the people the caller may see, or written by the caller
        cond = PerformanceFeedback.employee_id.in_(employee_ids or [0])
        q = q.filter(or_(cond, PerformanceFeedback.reviewer_id == or_reviewer_id) if or_reviewer_id else cond)
    if organization_id:
        q = q.filter(PerformanceFeedback.organization_id == organization_id)
    if employee_id:
        q = q.filter(PerformanceFeedback.employee_id == employee_id)
    if reviewer_id:
        q = q.filter(PerformanceFeedback.reviewer_id == reviewer_id)
    if review_id:
        q = q.filter(PerformanceFeedback.review_id == review_id)
    return list_or_page(q.order_by(PerformanceFeedback.submitted_at.desc()), page, per_page, label="/hr/performance/feedback")


def delete_performance_feedback(db: Session, fb_id: int, organization_id: Optional[int] = None) -> None:
    q = db.query(PerformanceFeedback).filter(PerformanceFeedback.id == fb_id)
    if organization_id:
        q = q.filter(PerformanceFeedback.organization_id == organization_id)
    fb = q.first()
    if not fb:
        raise NotFoundException("PerformanceFeedback", fb_id)
    db.delete(fb)
    db.commit()


def _check_appraisal(db: Session, organization_id: Optional[int], employee_id, reviewer_id, hr_reviewer_id, admin_reviewer_id, cycle, exclude_id=None) -> None:
    _check_review_people(db, organization_id, employee=employee_id, reviewer=reviewer_id, hr_reviewer=hr_reviewer_id, admin_reviewer=admin_reviewer_id)
    if reviewer_id is not None and reviewer_id == employee_id:
        raise BadRequestException("An employee cannot be their own manager reviewer. Pick a different reviewer.")
    if cycle:
        dup = db.query(Appraisal.id).filter(Appraisal.employee_id == employee_id, func.lower(Appraisal.cycle) == cycle.lower())
        if organization_id:
            dup = dup.filter(Appraisal.organization_id == organization_id)
        if exclude_id:
            dup = dup.filter(Appraisal.id != exclude_id)
        if dup.first():
            raise BadRequestException(f"This employee already has an appraisal for {cycle}.")


def create_appraisal(db: Session, data: AppraisalCreate, organization_id: Optional[int] = None) -> Appraisal:
    _check_appraisal(db, organization_id, data.employee_id, data.reviewer_id, data.hr_reviewer_id, data.admin_reviewer_id, data.cycle)
    appraisal = Appraisal(**data.model_dump(), organization_id=organization_id)
    db.add(appraisal)
    db.commit()
    db.refresh(appraisal)
    return appraisal


def get_appraisals(db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None, page: Optional[int] = None, per_page: Optional[int] = None,
        employee_ids: Optional[list[int]] = None):
    q = db.query(Appraisal)
    if organization_id:
        q = q.filter(Appraisal.organization_id == organization_id)
    if employee_id:
        q = q.filter(Appraisal.employee_id == employee_id)
    q = filter_ids(q, Appraisal.employee_id, employee_ids)
    return list_or_page(q.order_by(Appraisal.created_at.desc()), page, per_page, label="/hr/performance/appraisals")


def get_appraisal(db: Session, appraisal_id: int, organization_id: Optional[int] = None) -> Appraisal:
    q = db.query(Appraisal).filter(Appraisal.id == appraisal_id)
    if organization_id:
        q = q.filter(Appraisal.organization_id == organization_id)
    a = q.first()
    if not a:
        raise NotFoundException("Appraisal", appraisal_id)
    return a


def update_appraisal(db: Session, appraisal_id: int, data: AppraisalUpdate, organization_id: Optional[int] = None) -> Appraisal:
    a = get_appraisal(db, appraisal_id, organization_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("cycle") is None:
        changes.pop("cycle", None)
    if changes.get("status") is None:
        changes.pop("status", None)
    if changes.get("employee_id") is None:
        changes.pop("employee_id", None)
    if {"employee_id", "reviewer_id", "hr_reviewer_id", "admin_reviewer_id", "cycle"} & set(changes):
        _check_appraisal(
            db, organization_id,
            changes.get("employee_id", a.employee_id), changes.get("reviewer_id", a.reviewer_id),
            changes.get("hr_reviewer_id", a.hr_reviewer_id), changes.get("admin_reviewer_id", a.admin_reviewer_id),
            changes.get("cycle", a.cycle), exclude_id=a.id,
        )
    if changes.get("status") in ("approved", "rejected") and str(getattr(a.status, "value", a.status)) != changes["status"]:
        changes["reviewed_at"] = datetime.utcnow()
    for key, val in changes.items():
        setattr(a, key, val)
    db.commit()
    db.refresh(a)
    return a


def delete_appraisal(db: Session, appraisal_id: int, organization_id: Optional[int] = None) -> None:
    a = get_appraisal(db, appraisal_id, organization_id)
    db.delete(a)
    db.commit()


def get_performance_analytics(db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None,
        employee_ids: Optional[list[int]] = None) -> dict:
    from app.modules.hr.models import (
        PerformanceReview, PerformanceGoal, PerformanceFeedback,
        Appraisal, RequestStatus, GoalStatus
    )
    base_reviews = db.query(PerformanceReview)
    base_goals = db.query(PerformanceGoal)
    base_feedback = db.query(PerformanceFeedback)
    base_appraisals = db.query(Appraisal)
    if organization_id:
        base_reviews = base_reviews.filter(PerformanceReview.organization_id == organization_id)
        base_goals = base_goals.filter(PerformanceGoal.organization_id == organization_id)
        base_feedback = base_feedback.filter(PerformanceFeedback.organization_id == organization_id)
        base_appraisals = base_appraisals.filter(Appraisal.organization_id == organization_id)
    if employee_id:
        base_reviews = base_reviews.filter(PerformanceReview.employee_id == employee_id)
        base_goals = base_goals.filter(PerformanceGoal.employee_id == employee_id)
        base_feedback = base_feedback.filter(PerformanceFeedback.employee_id == employee_id)
        base_appraisals = base_appraisals.filter(Appraisal.employee_id == employee_id)
    if employee_ids is not None:                                   # a manager's team (performance_access)
        base_reviews = filter_ids(base_reviews, PerformanceReview.employee_id, employee_ids)
        base_goals = filter_ids(base_goals, PerformanceGoal.employee_id, employee_ids)
        base_feedback = filter_ids(base_feedback, PerformanceFeedback.employee_id, employee_ids)
        base_appraisals = filter_ids(base_appraisals, Appraisal.employee_id, employee_ids)
    total_reviews = base_reviews.count()
    completed_reviews = base_reviews.filter(PerformanceReview.status.in_([RequestStatus.COMPLETED, RequestStatus.APPROVED])).count()
    # Scores are out of 5. Anything outside 1-5 (entered before the form checked it) is left out of the averages
    # rather than dragging them past the scale, and is counted so it can be pointed out and corrected.
    valid_ratings = base_reviews.filter(PerformanceReview.rating >= 1, PerformanceReview.rating <= 5)
    avg_rating = valid_ratings.with_entities(func.avg(PerformanceReview.rating)).scalar()
    rated_reviews = valid_ratings.count()
    total_goals = base_goals.count()
    completed_goals = base_goals.filter(PerformanceGoal.status == GoalStatus.COMPLETED).count()
    total_feedback = base_feedback.count()
    total_appraisals = base_appraisals.count()
    scored = base_appraisals.filter(Appraisal.final_score.isnot(None))
    valid_scores = scored.filter(Appraisal.final_score >= 0, Appraisal.final_score <= 5)
    avg_final_score = valid_scores.with_entities(func.avg(Appraisal.final_score)).scalar()
    appraisals_scored = valid_scores.count()
    appraisals_out_of_range = scored.count() - appraisals_scored
    return {
        "avg_performance_score": round(float(avg_rating) * 20, 1) if avg_rating is not None else None,
        "goal_completion_rate": round((completed_goals / total_goals * 100) if total_goals else 0, 1),
        "review_completion_rate": round((completed_reviews / total_reviews * 100) if total_reviews else 0, 1),
        "avg_rating": round(float(avg_rating), 2) if avg_rating is not None else None,
        "rated_reviews": rated_reviews,
        "feedback_count": total_feedback,
        "avg_appraisal_score": round(float(avg_final_score), 2) if avg_final_score is not None else None,
        "appraisals_scored": appraisals_scored,
        "appraisals_out_of_range": appraisals_out_of_range,
        "total_reviews": total_reviews,
        "completed_reviews": completed_reviews,
        "pending_reviews": total_reviews - completed_reviews,
        "total_goals": total_goals,
        "completed_goals": completed_goals,
        "total_appraisals": total_appraisals,
    }


def _check_review_people(db: Session, organization_id: Optional[int], **people) -> None:
    """Everyone named on a review must be an employee of this organization."""
    for label, emp_id in people.items():
        if emp_id is None:
            continue
        q = db.query(Employee.id).filter(Employee.id == emp_id)
        if organization_id:
            q = q.filter(Employee.organization_id == organization_id)
        if not q.first():
            raise BadRequestException(f"The selected {label.replace('_', ' ')} is not an employee of this organization.")


def _check_review_fields(db: Session, organization_id: Optional[int], employee_id, reviewer_id, hr_reviewer_id, admin_reviewer_id, cycle, exclude_id=None) -> None:
    _check_review_people(db, organization_id, employee=employee_id, reviewer=reviewer_id, hr_reviewer=hr_reviewer_id, admin_reviewer=admin_reviewer_id)
    if reviewer_id is not None and reviewer_id == employee_id:
        raise BadRequestException("An employee cannot be their own manager reviewer. Pick a different reviewer.")
    dup = db.query(PerformanceReview.id).filter(
        PerformanceReview.employee_id == employee_id, func.lower(PerformanceReview.cycle) == cycle.lower(),
    )
    if organization_id:
        dup = dup.filter(PerformanceReview.organization_id == organization_id)
    if exclude_id:
        dup = dup.filter(PerformanceReview.id != exclude_id)
    if dup.first():
        raise BadRequestException(f"This employee already has a review for '{cycle}'.")


def create_performance_review(db: Session, data: PerformanceReviewCreate, organization_id: Optional[int] = None) -> PerformanceReview:
    _check_review_fields(db, organization_id, data.employee_id, data.reviewer_id, data.hr_reviewer_id, data.admin_reviewer_id, data.cycle)
    review = PerformanceReview(**data.model_dump(), organization_id=organization_id)
    db.add(review)
    db.commit()
    db.refresh(review)

    try:
        from app.services.email_service import send_performance_review_assigned_email
        emp = db.query(Employee).filter(Employee.id == review.employee_id).first()
        if emp and emp.email:
            send_performance_review_assigned_email(
                email=emp.email,
                first_name=emp.first_name or "Employee",
                cycle_name=review.cycle,
                due_at_local="As scheduled",
                db=db,
                organization_id=organization_id,
            )
    except Exception as e:
        logger.warning(f"[email] Failed to send performance review assigned email: {e}")

    return review


def get_performance_reviews(
    db: Session, organization_id: Optional[int] = None, employee_id: Optional[int] = None, involved_id: Optional[int] = None,
    page: Optional[int] = None, per_page: Optional[int] = None,
):
    """involved_id limits the list to reviews where that person is the employee or one of the reviewers."""
    query = db.query(PerformanceReview)
    if organization_id:
        query = query.filter(PerformanceReview.organization_id == organization_id)
    if employee_id:
        query = query.filter(PerformanceReview.employee_id == employee_id)
    if involved_id:
        query = query.filter(or_(
            PerformanceReview.employee_id == involved_id, PerformanceReview.reviewer_id == involved_id,
            PerformanceReview.hr_reviewer_id == involved_id, PerformanceReview.admin_reviewer_id == involved_id,
        ))
    return list_or_page(query.order_by(PerformanceReview.created_at.desc(), PerformanceReview.id.desc()), page, per_page, label="/hr/performance")


def get_performance_review(db: Session, review_id: int, organization_id: Optional[int] = None) -> PerformanceReview:
    q = db.query(PerformanceReview).filter(PerformanceReview.id == review_id)
    if organization_id:
        q = q.filter(PerformanceReview.organization_id == organization_id)
    review = q.first()
    if not review:
        raise NotFoundException("PerformanceReview", review_id)
    return review


def update_performance_review(db: Session, review_id: int, data: PerformanceReviewUpdate, organization_id: Optional[int] = None) -> PerformanceReview:
    review = get_performance_review(db, review_id, organization_id)
    changes = data.model_dump(exclude_unset=True)
    for required in ("employee_id", "cycle", "rating"):
        if required in changes and changes[required] is None:
            raise BadRequestException(f"{required.replace('_', ' ').capitalize()} cannot be empty.")
    merged = {k: changes.get(k, getattr(review, k)) for k in ("employee_id", "reviewer_id", "hr_reviewer_id", "admin_reviewer_id", "cycle")}
    # Only what the admin actually changed is checked. A review that already exists (an older one, or one made before
    # these rules) must stay editable: saving a comment or a status never fails over data that was not touched.
    moved = {k for k in merged if k in changes and changes[k] != getattr(review, k)}
    people = {"employee": "employee_id", "reviewer": "reviewer_id", "hr_reviewer": "hr_reviewer_id", "admin_reviewer": "admin_reviewer_id"}
    _check_review_people(db, organization_id, **{label: merged[col] for label, col in people.items() if col in moved})
    if {"employee_id", "reviewer_id"} & moved and merged["reviewer_id"] is not None and merged["reviewer_id"] == merged["employee_id"]:
        raise BadRequestException("An employee cannot be their own manager reviewer. Pick a different reviewer.")
    if {"employee_id", "cycle"} & moved:
        dup = db.query(PerformanceReview.id).filter(
            PerformanceReview.employee_id == merged["employee_id"], func.lower(PerformanceReview.cycle) == merged["cycle"].lower(),
            PerformanceReview.id != review.id,
        )
        if organization_id:
            dup = dup.filter(PerformanceReview.organization_id == organization_id)
        if dup.first():
            raise BadRequestException(f"This employee already has a review for '{merged['cycle']}'.")

    was_status = review.status
    for key, val in changes.items():
        setattr(review, key, val)
    if review.status in (RequestStatus.COMPLETED, RequestStatus.APPROVED):
        review.reviewed_at = review.reviewed_at or datetime.utcnow()
    else:
        review.reviewed_at = None
    db.commit()
    db.refresh(review)

    # tell the employee once, when their review is completed (not on every edit or status click)
    if review.status == RequestStatus.COMPLETED and was_status != RequestStatus.COMPLETED:
        try:
            from app.services.email_service import send_performance_review_submitted_email
            emp = db.query(Employee).filter(Employee.id == review.employee_id).first()
            if emp and emp.email:
                send_performance_review_submitted_email(
                    email=emp.email,
                    first_name=emp.first_name or "Employee",
                    cycle_name=review.cycle,
                    db=db,
                    organization_id=organization_id,
                )
        except Exception as e:
            logger.warning(f"[email] Failed to send performance review submitted email: {e}")

    return review


def delete_performance_review(db: Session, review_id: int, organization_id: Optional[int] = None) -> None:
    review = get_performance_review(db, review_id, organization_id)
    db.delete(review)
    db.commit()


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL REQUEST SERVICE
# ════════════════════════════════════════════════════════════════════════════

def _name_travel_rows(db: Session, rows) -> list:
    """Puts the staff member's name on each travel request / expense, so a page never has to show 'Unknown'.
    The name is looked up from the employee the row points at (one query for the whole list)."""
    rows = [r for r in rows if r is not None]
    ids = {r.employee_id for r in rows if getattr(r, "employee_id", None)}
    ids |= {r.first_approver_id for r in rows if getattr(r, "first_approver_id", None)}
    names = {}
    if ids:
        for e in db.query(Employee).filter(Employee.id.in_(ids)).all():
            names[e.id] = (f"{e.first_name or ''} {e.last_name or ''}".strip()) or e.email
    for r in rows:
        r.employee_name = names.get(getattr(r, "employee_id", None))
        if isinstance(r, TravelExpense):          # audit T16: who gave the first of two approvals
            r.first_approver_name = names.get(r.first_approver_id)
            r.awaiting_second_approval = bool(r.first_approver_id) and r.status == RequestStatus.IN_PROGRESS
    return rows


def mark_first_approver(rows, user_id: int) -> list:
    """Tells the caller which claims they gave the first approval to, so the page can hide their Approve button (T16)."""
    for r in (rows if isinstance(rows, list) else [rows]):
        if isinstance(r, TravelExpense):
            r.first_approved_by_me = bool(r.first_approver_id) and r.first_approver_id == user_id
    return rows


PAST_TRAVEL_MESSAGE = "Travel dates cannot be in the past. Choose today or a later date."


def check_travel_dates(start: Optional[date], end: Optional[date], *, allow_past: bool) -> None:
    """Dates of a travel request. Everyone: the trip cannot end before it starts. Employees raising their own request
    (allow_past=False): it cannot start in the past either."""
    if start and end and end < start:
        raise BadRequestException("The return date cannot be before the departure date.")
    if not allow_past:
        if start and start < date.today():
            raise BadRequestException(PAST_TRAVEL_MESSAGE)
        if end and end < date.today():
            raise BadRequestException(PAST_TRAVEL_MESSAGE)


def check_trip_length(db: Session, organization_id: int, start: Optional[date], end: Optional[date]) -> None:
    """Travel settings, maximum trip duration (audit T5): a trip may last at most that many days, first and last day
    included."""
    if not (start and end) or end < start:
        return
    limit = get_travel_settings(db, organization_id).max_trip_duration
    days = (end - start).days + 1
    if limit and days > int(limit):
        raise BadRequestException(f"This trip is {days} days long; the travel policy allows at most {int(limit)} days. "
                                  "Shorten the trip or ask an admin to change the maximum trip duration.")


# Which status a trip may move to from its current one (audit T3). A decision is made once; a rejected, cancelled or
# completed trip is final.
TRIP_TRANSITIONS = {
    RequestStatus.PENDING:     {RequestStatus.APPROVED, RequestStatus.REJECTED, RequestStatus.CANCELLED},
    RequestStatus.IN_PROGRESS: {RequestStatus.APPROVED, RequestStatus.REJECTED, RequestStatus.CANCELLED},
    RequestStatus.APPROVED:    {RequestStatus.CANCELLED, RequestStatus.COMPLETED},
    RequestStatus.REJECTED:    set(),
    RequestStatus.CANCELLED:   set(),
    RequestStatus.COMPLETED:   set(),
}
FINAL_TRIP_STATES = {RequestStatus.REJECTED, RequestStatus.CANCELLED, RequestStatus.COMPLETED}


def _trip_conflict(message: str):
    from app.core.exceptions import ZoikoException
    return ZoikoException(409, "CONFLICT", message)


def _status_label(status) -> str:
    return getattr(status, "value", status) or "unknown"


def check_trip_change(db: Session, request: TravelRequest, changes: dict) -> None:
    """The rules every change to a trip follows, whoever makes it (audit T3):
      - the status moves only along TRIP_TRANSITIONS (409 otherwise); sending the current status again changes nothing;
      - a rejected, cancelled or completed trip cannot be edited (409);
      - edited dates are checked: the trip cannot end before it starts, nor last longer than the policy allows (400)."""
    current = request.status or RequestStatus.PENDING
    new = changes.get("status")
    if new is not None and new != current and new not in TRIP_TRANSITIONS.get(current, set()):
        raise _trip_conflict(f"A {_status_label(current)} trip cannot be changed to {_status_label(new)}.")
    edits = {k for k in changes if k != "status"}
    if edits and current in FINAL_TRIP_STATES:
        raise _trip_conflict(f"This trip is {_status_label(current)}; it can no longer be changed.")
    if "start_date" in changes or "end_date" in changes:
        start = changes.get("start_date", request.start_date)
        end = changes.get("end_date", request.end_date)
        check_travel_dates(start, end, allow_past=True)
        check_trip_length(db, request.organization_id, start, end)


def create_travel_request(db: Session, data: TravelRequestCreate, organization_id: int) -> TravelRequest:
    if data.employee_id is not None:
        from app.modules.employee.ownership import get_org_employee_or_404
        get_org_employee_or_404(db, organization_id, data.employee_id)        # this organization, still working here
    if data.start_date and data.end_date and data.end_date < data.start_date:
        raise BadRequestException("The return date cannot be before the departure date.")
    check_trip_length(db, organization_id, data.start_date, data.end_date)
    request = TravelRequest(**data.model_dump(), organization_id=organization_id)
    db.add(request)
    db.commit()
    db.refresh(request)
    _name_travel_rows(db, [request])
    return request


def get_travel_requests(
    db: Session,
    organization_id: int,
    employee_id: Optional[int] = None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
    search: Optional[str] = None,
    status: Optional[RequestStatus] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    employee_ids: Optional[list[int]] = None,
):
    from app.modules.employee.ownership import filter_ids
    query = db.query(TravelRequest).filter(TravelRequest.organization_id == organization_id)
    query = filter_ids(query, TravelRequest.employee_id, employee_ids)    # who the caller may see (None = everyone)

    if employee_id:
        query = query.filter(TravelRequest.employee_id == employee_id)
    if status:
        query = query.filter(TravelRequest.status == status)
    if start_date:
        query = query.filter(TravelRequest.start_date >= start_date)
    if end_date:
        query = query.filter(TravelRequest.end_date <= end_date)
    if search and search.strip():
        search_term = f"%{search.strip()}%"
        people = db.query(Employee.id).filter(
            Employee.organization_id == organization_id,
            or_(Employee.first_name.ilike(search_term), name_like(search_term), Employee.email.ilike(search_term),
                (func.coalesce(Employee.first_name, "") + " " + func.coalesce(Employee.last_name, "")).ilike(search_term)),
        )
        query = query.filter(
            (TravelRequest.destination.ilike(search_term)) |
            (TravelRequest.purpose.ilike(search_term)) |
            (TravelRequest.employee_id.in_(people))
        )

    # no page / per_page sent: the plain list (capped), as before; otherwise {items, total, page, per_page} (audit T6)
    result = list_or_page(query.order_by(TravelRequest.created_at.desc(), TravelRequest.id.desc()), page, per_page,
                          label="/hr/travel")
    _name_travel_rows(db, result["items"] if isinstance(result, dict) else result)
    return result


def get_travel_request(db: Session, request_id: int, organization_id: Optional[int] = None) -> TravelRequest:
    query = db.query(TravelRequest).filter(TravelRequest.id == request_id)
    if organization_id is not None:
        query = query.filter(TravelRequest.organization_id == organization_id)
    request = query.first()
    if not request:
        raise NotFoundException("TravelRequest", request_id)
    _name_travel_rows(db, [request])
    return request


def update_travel_request(db: Session, request_id: int, data: TravelRequestUpdate, organization_id: Optional[int] = None) -> TravelRequest:
    request = get_travel_request(db, request_id, organization_id)
    before_status = request.status
    update_data = data.model_dump(exclude_unset=True)
    check_trip_change(db, request, update_data)
    for field, value in update_data.items():
        setattr(request, field, value)
    if request.status != before_status and request.status == RequestStatus.APPROVED:
        request.approved_at = datetime.utcnow()
    db.commit()
    db.refresh(request)
    if request.status != before_status and request.status in (RequestStatus.APPROVED, RequestStatus.REJECTED):
        from app.modules.hr.hr_notifications import notify_employee
        notify_employee(db, request.organization_id, request.employee_id,
                        "travel.approved" if request.status == RequestStatus.APPROVED else "travel.rejected",
                        link="/employee/travel/requests")                      # A5
    _name_travel_rows(db, [request])
    return request


def delete_travel_request(db: Session, request_id: int, organization_id: Optional[int] = None) -> None:
    request = get_travel_request(db, request_id, organization_id)
    # a trip with expense claims is not deleted: the claims would lose their trip without anyone noticing (audit T13)
    claims = db.query(TravelExpense.id).filter(TravelExpense.request_id == request.id).order_by(TravelExpense.id).all()
    if claims:
        refs = ", ".join(f"EXP-{c.id:05d}" for c in claims[:10]) + (f" and {len(claims) - 10} more" if len(claims) > 10 else "")
        raise _trip_conflict(f"This trip has {len(claims)} expense claim{'s' if len(claims) != 1 else ''} ({refs}), so it cannot "
                             "be deleted. Cancel the trip instead; its claims stay on record.")
    db.delete(request)
    db.commit()


def cancel_travel_request(db: Session, request_id: int) -> TravelRequest:
    request = get_travel_request(db, request_id)
    if request.status == RequestStatus.COMPLETED or request.status == RequestStatus.CANCELLED:
        raise BadRequestException(f"Cannot cancel travel request with status: {request.status}")
    request.status = RequestStatus.CANCELLED
    db.commit()
    db.refresh(request)
    return request


def get_travel_request_expenses(db: Session, request_id: int) -> list[TravelExpense]:
    return db.query(TravelExpense).filter(TravelExpense.request_id == request_id).all()


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL APPROVAL SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_travel_approval(db: Session, data: TravelApprovalCreate, organization_id: int) -> TravelApproval:
    approval = TravelApproval(**data.model_dump(), organization_id=organization_id)
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return approval


def get_travel_approvals(
    db: Session,
    organization_id: int,
    request_id: Optional[int] = None,
    approver_id: Optional[int] = None,
    status: Optional[RequestStatus] = None,
    page: int = 1,
    per_page: int = 20,
) -> dict:
    query = db.query(TravelApproval).filter(TravelApproval.organization_id == organization_id)
    
    if request_id:
        query = query.filter(TravelApproval.request_id == request_id)
    if approver_id:
        query = query.filter(TravelApproval.approver_id == approver_id)
    if status:
        query = query.filter(TravelApproval.status == status)
    
    total = query.count()
    approvals = query.order_by(TravelApproval.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    
    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "items": approvals,
    }


def update_travel_approval(db: Session, approval_id: int, data: TravelApprovalUpdate) -> TravelApproval:
    approval = db.query(TravelApproval).filter(TravelApproval.id == approval_id).first()
    if not approval:
        raise NotFoundException("TravelApproval", approval_id)
    
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(approval, field, value)
    
    newly_approved = None
    if "status" in update_data and update_data["status"] == RequestStatus.APPROVED:
        approval.approved_at = datetime.utcnow()
        # Update the travel request status
        request = approval.request
        newly_approved = request if request.status != RequestStatus.APPROVED else None
        request.status = RequestStatus.APPROVED
        request.approved_at = datetime.utcnow()
    
    db.commit()
    db.refresh(approval)
    if newly_approved is not None:
        from app.modules.hr.hr_notifications import notify_employee
        notify_employee(db, newly_approved.organization_id, newly_approved.employee_id, "travel.approved",
                        link="/employee/travel/requests")                      # A5
    return approval


def get_travel_approval_history(db: Session, request_id: int) -> list[TravelApproval]:
    return db.query(TravelApproval).filter(
        TravelApproval.request_id == request_id
    ).order_by(TravelApproval.created_at.desc()).all()


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL EXPENSE SERVICE
# ════════════════════════════════════════════════════════════════════════════

def check_expense_trip(db: Session, data, organization_id: int) -> None:
    """The claimant must work in this organization, and a claim that names a trip must name one of their own trips here."""
    from app.modules.employee.ownership import get_org_employee_or_404
    get_org_employee_or_404(db, organization_id, data.employee_id)            # also when no trip is named (audit T4)
    if getattr(data, "request_id", None) is None:
        return
    trip = db.query(TravelRequest).filter(TravelRequest.id == data.request_id, TravelRequest.organization_id == organization_id,
                                          TravelRequest.employee_id == data.employee_id).first()
    if not trip:
        raise BadRequestException("Choose one of your own trips for this claim, or leave the trip empty.")
    if trip.status in (RequestStatus.REJECTED, RequestStatus.CANCELLED):
        raise BadRequestException("This trip was rejected or cancelled, so expenses cannot be claimed against it.")


def check_expense_limit(db: Session, data, organization_id: int) -> None:
    """Refuse a claim above the organization's expense limit (Travel › Settings "expense limit per day", or a stricter
    active travel policy's daily allowance). A claim on a trip may use the limit for every day of that trip, less what is
    already claimed on it (rejected and cancelled claims do not count); a claim without a trip gets one day's limit."""
    from decimal import Decimal
    from app.modules.hr.compensation_documents import _limit
    limit = _limit(db, organization_id)
    if limit is None or data.amount is None:
        return
    amount = Decimal(str(data.amount))
    currency = (getattr(data, "currency", None) or "").upper()
    days, already = 1, Decimal(0)
    trip_id = getattr(data, "request_id", None)
    if trip_id is not None:
        trip = db.query(TravelRequest).filter(TravelRequest.id == trip_id, TravelRequest.organization_id == organization_id).first()
        if trip is not None and trip.start_date and trip.end_date:
            days = max((trip.end_date - trip.start_date).days + 1, 1)
        claimed = db.query(func.coalesce(func.sum(TravelExpense.amount), 0)).filter(
            TravelExpense.request_id == trip_id, TravelExpense.organization_id == organization_id,
            TravelExpense.status.notin_([RequestStatus.REJECTED, RequestStatus.CANCELLED])).scalar()
        already = Decimal(str(claimed or 0))
    allowed = limit * days - already
    if amount <= allowed:
        return
    money = lambda v: f"{currency + ' ' if currency else ''}{v:,.2f}"           # noqa: E731
    if trip_id is not None:
        detail = (f"The expense limit is {money(limit)} per day, so this {days}-day trip allows {money(limit * days)}"
                  + (f", and {money(already)} is already claimed on it" if already else "")
                  + f". You can claim up to {money(max(allowed, Decimal(0)))}.")
    else:
        detail = f"The expense limit is {money(limit)} per day. Enter {money(limit)} or less, or claim it against your trip."
    raise BadRequestException(f"The amount is over your organization's expense limit. {detail}")


def create_travel_expense(db: Session, data: TravelExpenseCreate, organization_id: int) -> TravelExpense:
    expense = TravelExpense(**data.model_dump(), organization_id=organization_id)
    # the daily expense limit flags a claim for the reviewer straight away (audit T5); it does not block it
    from app.modules.hr.compensation_documents import _within_policy
    expense.within_policy = _within_policy(db, expense)
    db.add(expense)
    db.commit()
    db.refresh(expense)
    _name_travel_rows(db, [expense])
    return expense


def get_travel_expenses(
    db: Session,
    organization_id: int,
    request_id: Optional[int] = None,
    employee_id: Optional[int] = None,
    status: Optional[RequestStatus] = None,
    expense_type: Optional[str] = None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
    search: Optional[str] = None,
    employee_ids: Optional[list[int]] = None,
):
    from app.modules.employee.ownership import filter_ids
    query = db.query(TravelExpense).filter(TravelExpense.organization_id == organization_id)
    query = filter_ids(query, TravelExpense.employee_id, employee_ids)    # who the caller may see (None = everyone)

    if request_id:
        query = query.filter(TravelExpense.request_id == request_id)
    if employee_id:
        query = query.filter(TravelExpense.employee_id == employee_id)
    if status:
        query = query.filter(TravelExpense.status == status)
    if expense_type:
        query = query.filter(TravelExpense.expense_type == expense_type)
    if search and search.strip():
        search_term = f"%{search.strip()}%"
        query = query.filter(
            (TravelExpense.expense_type.ilike(search_term)) |
            (TravelExpense.description.ilike(search_term))
        )

    # no page / per_page sent: the plain list (capped), as before; otherwise one page plus the totals of every matching
    # claim, worked out here rather than from the rows the browser happens to hold (audit T6)
    ordered = query.order_by(TravelExpense.created_at.desc(), TravelExpense.id.desc())
    if not wants_page(page, per_page):
        rows = legacy_list(ordered, "/hr/travel-expenses")
        _name_travel_rows(db, rows)
        return rows
    result = page_of(ordered, page, per_page)
    _name_travel_rows(db, result["items"])
    result["totals"] = travel_expense_totals(db, query)
    return result


_CLAIM_STATES = {
    "total_claimed": (RequestStatus.PENDING, RequestStatus.IN_PROGRESS, RequestStatus.APPROVED, RequestStatus.COMPLETED),
    "approved": (RequestStatus.APPROVED, RequestStatus.COMPLETED),
    "pending": (RequestStatus.PENDING, RequestStatus.IN_PROGRESS),
    "rejected": (RequestStatus.REJECTED,),
    "reimbursed": (RequestStatus.COMPLETED,),
}


def _currency_lines(sums: dict) -> list:
    return [{"currency": c, "amount": a} for c, a in sorted(sums.items(), key=lambda kv: (-kv[1], kv[0]))]


def travel_expense_totals(db: Session, query) -> dict:
    """Totals of the claims `query` matches, per state and currency (a claim with no currency counts as INR, as the pages
    show it), and per category. One GROUP BY; amounts are never added across currencies (audit T6 / T9)."""
    from decimal import Decimal
    currency = func.coalesce(TravelExpense.currency, "INR")
    rows = (query.order_by(None)
            .with_entities(TravelExpense.status, currency, TravelExpense.expense_type,
                           func.coalesce(func.sum(TravelExpense.amount), 0))
            .group_by(TravelExpense.status, currency, TravelExpense.expense_type).all())
    states = {k: {} for k in _CLAIM_STATES}
    categories = {}
    for status, cur, category, amount in rows:
        amount = Decimal(str(amount or 0))
        cur = (cur or "INR").upper()
        for key, members in _CLAIM_STATES.items():
            if status in members:
                states[key][cur] = states[key].get(cur, Decimal(0)) + amount
        if status not in (RequestStatus.REJECTED, RequestStatus.CANCELLED):
            k = (category or "Other", cur)
            categories[k] = categories.get(k, Decimal(0)) + amount
    out = {k: _currency_lines(v) for k, v in states.items()}
    out["categories"] = [{"label": label, "currency": cur, "amount": a}
                         for (label, cur), a in sorted(categories.items(), key=lambda kv: (-kv[1], kv[0]))]
    return out


def get_travel_expense(db: Session, expense_id: int) -> TravelExpense:
    expense = db.query(TravelExpense).filter(TravelExpense.id == expense_id).first()
    if not expense:
        raise NotFoundException("TravelExpense", expense_id)
    return expense


def update_travel_expense(db: Session, expense_id: int, data: TravelExpenseUpdate) -> TravelExpense:
    expense = get_travel_expense(db, expense_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(expense, field, value)
    db.commit()
    db.refresh(expense)
    _name_travel_rows(db, [expense])
    return expense


def review_travel_expense(db: Session, expense_id: int, organization_id: int, status: RequestStatus, reviewer_id: Optional[int] = None) -> TravelExpense:
    """HR decides a claim: pending -> approved or rejected, and an approved claim can then be marked reimbursed (completed).
    A decision is made once; the claim must belong to the caller's organization."""
    expense = db.query(TravelExpense).filter(TravelExpense.id == expense_id, TravelExpense.organization_id == organization_id).first()
    if not expense:
        raise NotFoundException("TravelExpense", expense_id)
    current = expense.status
    if status in (RequestStatus.APPROVED, RequestStatus.REJECTED):
        if current not in (RequestStatus.PENDING, RequestStatus.IN_PROGRESS):
            raise BadRequestException(f"This claim is already {getattr(current, 'value', current)}; it has been decided and cannot be decided again.")
        if status == RequestStatus.APPROVED and expense.request_id is not None:
            # the trip may have been rejected or cancelled after the claim was filed (audit T12); refusing is still allowed
            trip = db.query(TravelRequest).filter(TravelRequest.id == expense.request_id).first()
            if trip is not None and trip.status in (RequestStatus.REJECTED, RequestStatus.CANCELLED):
                raise _trip_conflict(f"The trip for this claim (TRV-{trip.id:05d}) was {_status_label(trip.status)}, so the claim "
                                     "cannot be approved. Reject it instead.")
        # one decision path: the claimant can never decide their own claim, large claims need a second approver,
        # and the decision record (HR-CMP-024) is produced
        from app.modules.hr import compensation_documents
        reviewer = db.query(Employee).filter(Employee.id == reviewer_id).first() if reviewer_id else None
        if reviewer is None:
            raise BadRequestException("The reviewer could not be identified.")
        expense = compensation_documents.decide_expense(db, reviewer, expense, approve=status == RequestStatus.APPROVED,
                                                        require_reason=False)
        _name_travel_rows(db, [expense])
        return expense
    elif status == RequestStatus.COMPLETED:
        if current != RequestStatus.APPROVED:
            raise BadRequestException("Only an approved claim can be marked as reimbursed.")
        expense.status = status
        expense.reimbursed_at = datetime.utcnow()
    else:
        raise BadRequestException("A claim can be approved, rejected, or marked as reimbursed.")
    db.commit()
    db.refresh(expense)
    from app.modules.hr.hr_notifications import notify_employee
    notify_employee(db, expense.organization_id, expense.employee_id, "expense.reimbursed", link="/employee/travel/expenses")  # A5
    _name_travel_rows(db, [expense])
    return expense


def delete_travel_expense(db: Session, expense_id: int) -> None:
    expense = get_travel_expense(db, expense_id)
    db.delete(expense)
    db.commit()


def approve_travel_expense(db: Session, expense_id: int, approver_id: int, comments: Optional[str] = None) -> TravelExpense:
    expense = get_travel_expense(db, expense_id)
    if approver_id == expense.employee_id:
        raise BadRequestException("You cannot approve your own claim.")
    expense.status = RequestStatus.APPROVED
    expense.approved_at = datetime.utcnow()
    if comments:
        expense.description = f"{expense.description or ''} - Approved by {approver_id}: {comments}".strip(" - ")
    db.commit()
    db.refresh(expense)
    from app.modules.hr.hr_notifications import notify_employee
    notify_employee(db, expense.organization_id, expense.employee_id, "expense.approved", link="/employee/travel/expenses")  # A5
    return expense


def reimburse_travel_expense(db: Session, expense_id: int, approver_id: int, comments: Optional[str] = None) -> TravelExpense:
    expense = get_travel_expense(db, expense_id)
    if expense.status != RequestStatus.APPROVED:
        raise BadRequestException("Only approved expenses can be reimbursed")
    expense.status = RequestStatus.COMPLETED
    expense.reimbursed_at = datetime.utcnow()
    if comments:
        expense.description = f"{expense.description or ''} - Reimbursed by {approver_id}: {comments}".strip(" - ")
    db.commit()
    db.refresh(expense)
    from app.modules.hr.hr_notifications import notify_employee
    notify_employee(db, expense.organization_id, expense.employee_id, "expense.reimbursed", link="/employee/travel/expenses")  # A5
    return expense


def get_travel_expense_summary(db: Session, org_id: int) -> dict:
    from sqlalchemy import func
    
    total_expenses = db.query(func.coalesce(func.sum(TravelExpense.amount), 0)).filter(
        TravelExpense.status.in_([RequestStatus.APPROVED, RequestStatus.COMPLETED])
    ).scalar()
    
    pending_expenses = db.query(func.coalesce(func.sum(TravelExpense.amount), 0)).filter(
        TravelExpense.status == RequestStatus.PENDING
    ).scalar()
    
    rejected_expenses = db.query(func.coalesce(func.sum(TravelExpense.amount), 0)).filter(
        TravelExpense.status == RequestStatus.REJECTED
    ).scalar()
    
    expenses_by_type = db.query(
        TravelExpense.expense_type,
        func.count(TravelExpense.id),
        func.coalesce(func.sum(TravelExpense.amount), 0)
    ).group_by(TravelExpense.expense_type).all()
    
    return {
        "total_expenses": total_expenses or 0,
        "pending_expenses": pending_expenses or 0,
        "rejected_expenses": rejected_expenses or 0,
        "expenses_by_type": [
            {
                "type": expense_type,
                "count": count,
                "total_amount": total_amount or 0
            }
            for expense_type, count, total_amount in expenses_by_type
        ]
    }


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL RECEIPT SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_travel_receipt(db: Session, data: TravelReceiptCreate) -> TravelReceipt:
    receipt = TravelReceipt(**data.model_dump())
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return receipt


def get_travel_receipts(db: Session, expense_id: Optional[int] = None) -> list[TravelReceipt]:
    query = db.query(TravelReceipt)
    if expense_id:
        query = query.filter(TravelReceipt.expense_id == expense_id)
    return query.order_by(TravelReceipt.uploaded_at.desc()).all()


def verify_travel_receipt(db: Session, receipt_id: int, verified_by: int, comments: Optional[str] = None) -> TravelReceipt:
    receipt = db.query(TravelReceipt).filter(TravelReceipt.id == receipt_id).first()
    if not receipt:
        raise NotFoundException("TravelReceipt", receipt_id)
    
    receipt.verified = True
    receipt.verified_at = datetime.utcnow()
    if comments:
        receipt.notes = f"{receipt.notes or ''} - Verified by {verified_by}: {comments}".strip(" - ")
    
    db.commit()
    db.refresh(receipt)
    return receipt


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL POLICY SERVICE
# ════════════════════════════════════════════════════════════════════════════

def get_travel_policies(db: Session, is_active: Optional[bool] = None) -> list[TravelPolicy]:
    query = db.query(TravelPolicy)
    if is_active is not None:
        query = query.filter(TravelPolicy.is_active == is_active)
    return query.order_by(TravelPolicy.policy_name).all()


def get_travel_policy(db: Session, policy_id: int) -> TravelPolicy:
    policy = db.query(TravelPolicy).filter(TravelPolicy.id == policy_id).first()
    if not policy:
        raise NotFoundException("TravelPolicy", policy_id)
    return policy


def create_travel_policy(db: Session, data: TravelPolicyCreate) -> TravelPolicy:
    policy = TravelPolicy(**data.model_dump())
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


def update_travel_policy(db: Session, policy_id: int, data: TravelPolicyUpdate) -> TravelPolicy:
    policy = get_travel_policy(db, policy_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(policy, field, value)
    db.commit()
    db.refresh(policy)
    return policy


# ════════════════════════════════════════════════════════════════════════════
# TRAVEL SETTINGS SERVICE
# ════════════════════════════════════════════════════════════════════════════

# A sensible starting limit per day in the organization's own currency (500 rupees or yen a day would flag every claim).
_DAILY_TRAVEL_LIMIT = {"INR": 10000, "PKR": 30000, "BDT": 12000, "LKR": 40000, "NPR": 15000, "JPY": 30000, "KRW": 300000,
                       "PHP": 10000, "THB": 8000, "IDR": 3000000, "VND": 5000000, "KES": 25000, "NGN": 200000, "ZAR": 5000,
                       "AED": 1500, "SAR": 1500, "QAR": 1500, "MXN": 5000, "BRL": 1500}


def get_travel_settings(db: Session, organization_id: int) -> TravelSetting:
    settings = db.query(TravelSetting).filter(
        TravelSetting.organization_id == organization_id
    ).first()
    if not settings:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        settings = TravelSetting(organization_id=organization_id,
                                 expense_limit_per_day=_DAILY_TRAVEL_LIMIT.get((getattr(org, "currency", None) or "").upper(), 500))
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def update_travel_settings(db: Session, organization_id: int, data: TravelSettingUpdate) -> TravelSetting:
    settings = get_travel_settings(db, organization_id)
    update_data = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    for field, value in update_data.items():
        setattr(settings, field, value)
    db.commit()
    db.refresh(settings)
    return settings


def get_travel_dashboard_stats(db: Session, organization_id: int) -> dict:
    from sqlalchemy import func
    
    total_requests = db.query(func.count(TravelRequest.id)).filter(
        TravelRequest.organization_id == organization_id
    ).scalar()
    
    pending_requests = db.query(func.count(TravelRequest.id)).filter(
        TravelRequest.organization_id == organization_id,
        TravelRequest.status == RequestStatus.PENDING
    ).scalar()
    
    approved_requests = db.query(func.count(TravelRequest.id)).filter(
        TravelRequest.organization_id == organization_id,
        TravelRequest.status == RequestStatus.APPROVED
    ).scalar()
    
    # every claim of this organization, with or without a trip, filtered on the claim's own organization, and totals
    # kept per currency (audit T9)
    totals = travel_expense_totals(db, db.query(TravelExpense).filter(TravelExpense.organization_id == organization_id))
    approved = totals["approved"]

    return {
        "total_requests": total_requests or 0,
        "pending_requests": pending_requests or 0,
        "approved_requests": approved_requests or 0,
        # legacy single figure: only filled in when every approved claim is in one currency
        "total_expenses": approved[0]["amount"] if len(approved) == 1 else 0,
        "approved_expenses_by_currency": approved,
        "reimbursed_expenses_by_currency": totals["reimbursed"],
        "expenses_by_category": totals["categories"],
    }


# ════════════════════════════════════════════════════════════════════════════
# WORKFORCE PLANNING SERVICE
# ════════════════════════════════════════════════════════════════════════════

def create_workforce_plan(db: Session, data: WorkforcePlanCreate, organization_id: Optional[int] = None) -> WorkforcePlan:
    plan = WorkforcePlan(**data.model_dump())
    if organization_id is not None:
        plan.organization_id = organization_id
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def get_workforce_plans(db: Session, organization_id: Optional[int] = None) -> list[WorkforcePlan]:
    query = db.query(WorkforcePlan)
    if organization_id is not None:
        query = query.filter(WorkforcePlan.organization_id == organization_id)
    return query.order_by(WorkforcePlan.year.desc()).all()


def get_workforce_summary(db: Session, organization_id: int) -> dict:
    base_filter = [Employee.organization_id == organization_id]
    total = db.query(Employee).filter(*base_filter).count()
    active = db.query(Employee).filter(*base_filter, Employee.status == EmployeeStatus.ACTIVE).count()

    dept_breakdown = (
        db.query(Department.name, func.count(Employee.id))
        .join(Employee, Employee.department_id == Department.id, isouter=True)
        .filter(*base_filter)
        .group_by(Department.name)
        .all()
    )

    return {
        "total_headcount": total,
        "active_employees": active,
        "department_breakdown": [{"department": d, "count": c} for d, c in dept_breakdown],
        "yearly_trend": [],
        "turnover_rate": None,
    }


# ════════════════════════════════════════════════════════════════════════════════
# EMPLOYEE MANAGEMENT SERVICE
# ════════════════════════════════════════════════════════════════════════════════

def get_employee_dashboard(db: Session, organization_id: Optional[int] = None, visible_roles: Optional[list] = None) -> dict:
    base_filter = [Employee.organization_id == organization_id] if organization_id else []
    if visible_roles:
        base_filter.append(Employee.role.in_(visible_roles))

    total = db.query(Employee).filter(*base_filter).count()
    active = db.query(Employee).filter(*base_filter, Employee.status == EmployeeStatus.ACTIVE).count()
    inactive = db.query(Employee).filter(*base_filter, Employee.status != EmployeeStatus.ACTIVE).count()
    
    lc_filter = [EmployeeLifecycle.organization_id == organization_id] if organization_id else []
    probation = db.query(EmployeeLifecycle).filter(
        *lc_filter,
        EmployeeLifecycle.event_type == "probation_start",
        EmployeeLifecycle.status == "pending"
    ).count()
    
    from datetime import date
    from sqlalchemy import extract
    new_hires_this_month = db.query(Employee).filter(
        *base_filter,
        extract("month", Employee.date_of_joining) == extract("month", date.today()),
        extract("year", Employee.date_of_joining) == extract("year", date.today())
    ).count()
    
    exits_this_month = db.query(Employee).filter(
        *base_filter,
        extract("month", Employee.updated_at) == extract("month", date.today()),
        extract("year", Employee.updated_at) == extract("year", date.today()),
        Employee.status == EmployeeStatus.TERMINATED
    ).count()

    dept_breakdown = (
        db.query(Department.name, func.count(Employee.id))
        .join(Employee, Employee.department_id == Department.id, isouter=True)
        .filter(*base_filter, Employee.status == EmployeeStatus.ACTIVE)
        .group_by(Department.name)
        .all()
    )
    
    designation_breakdown = (
        db.query(Employee.job_title, func.count(Employee.id))
        .filter(*base_filter, Employee.status == EmployeeStatus.ACTIVE)
        .group_by(Employee.job_title)
        .all()
    )
    
    location_breakdown = (
        db.query(Employee.address, func.count(Employee.id))
        .filter(*base_filter, Employee.status == EmployeeStatus.ACTIVE, Employee.address != None)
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
            "status": status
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
            "probation_end_date": event_date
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
            "confirmation_date": event_date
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
        from datetime import datetime
        today = datetime.now().date()
        next_birthday = datetime(today.year, joining_date.month, joining_date.day).date()
        if next_birthday < today:
            next_birthday = datetime(today.year + 1, joining_date.month, joining_date.day).date()
        
        upcoming_anniversaries.append({
            "employee_id": emp_id,
            "employee_name": f"{first_name} {last_name}",
            "next_birthday": next_birthday,
            "join_date": joining_date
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
) -> dict:
    per_page = min(per_page, 200)
    query = db.query(Employee)

    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)

    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))

    if search:
        search_term = f"%{search}%"
        query = query.filter(
            (Employee.first_name.ilike(search_term)) |
            (name_like(search_term))  |
            (Employee.email.ilike(search_term))      |
            (Employee.employee_code.ilike(search_term)) |
            (Employee.job_title.ilike(search_term))
        )

    if department_id:
        query = query.filter(Employee.department_id == department_id)

    if status:
        query = query.filter(Employee.status == status)

    if employment_type:
        query = query.filter(Employee.employment_type == employment_type)

    total = query.count()
    employees = query.order_by(Employee.id).offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "items":    employees,
    }


def get_employee_profile(db: Session, employee_id: int, organization_id: Optional[int] = None) -> EmployeeProfile:
    query = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee_id)
    if organization_id:
        query = query.filter(EmployeeProfile.organization_id == organization_id)
    profile = query.first()
    if not profile:
        raise NotFoundException("EmployeeProfile", employee_id)
    return profile


def create_employee_profile(db: Session, data: EmployeeProfileCreate) -> EmployeeProfile:
    profile = EmployeeProfile(**data.model_dump())
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def update_employee_profile(db: Session, employee_id: int, data: EmployeeProfileUpdate, organization_id: Optional[int] = None) -> EmployeeProfile:
    query = db.query(EmployeeProfile).filter(EmployeeProfile.employee_id == employee_id)
    if organization_id:
        query = query.filter(EmployeeProfile.organization_id == organization_id)
    profile = query.first()
    if not profile:
        raise NotFoundException("EmployeeProfile", employee_id)
    
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(profile, field, value)
    
    db.commit()
    db.refresh(profile)
    return profile


def get_employee_reporting(db: Session, employee_id: int, organization_id: Optional[int] = None) -> EmployeeReporting:
    query = db.query(EmployeeReporting).filter(EmployeeReporting.employee_id == employee_id)
    if organization_id:
        query = query.filter(EmployeeReporting.organization_id == organization_id)
    reporting = query.first()
    if not reporting:
        raise NotFoundException("EmployeeReporting", employee_id)
    return reporting


def create_employee_reporting(db: Session, data: EmployeeReportingCreate) -> EmployeeReporting:
    reporting = EmployeeReporting(**data.model_dump())
    db.add(reporting)
    db.commit()
    db.refresh(reporting)
    return reporting


def update_employee_reporting(db: Session, employee_id: int, data: EmployeeReportingUpdate) -> EmployeeReporting:
    reporting = get_employee_reporting(db, employee_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(reporting, field, value)
    db.commit()
    db.refresh(reporting)
    return reporting


def get_employee_lifecycle(db: Session, employee_id: Optional[int] = None, organization_id: Optional[int] = None) -> list[EmployeeLifecycle]:
    query = db.query(EmployeeLifecycle)
    if organization_id:
        query = query.filter(EmployeeLifecycle.organization_id == organization_id)
    if employee_id:
        query = query.filter(EmployeeLifecycle.employee_id == employee_id)
    return query.order_by(EmployeeLifecycle.event_date.desc()).all()


def create_employee_lifecycle_event(db: Session, data: EmployeeLifecycleCreate) -> EmployeeLifecycle:
    event = EmployeeLifecycle(**data.model_dump())
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def update_employee_lifecycle_event(db: Session, event_id: int, data: EmployeeLifecycleUpdate) -> EmployeeLifecycle:
    event = db.query(EmployeeLifecycle).filter(EmployeeLifecycle.id == event_id).first()
    if not event:
        raise NotFoundException("EmployeeLifecycle", event_id)
    
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(event, field, value)
    
    db.commit()
    db.refresh(event)
    return event


def get_employee_history(db: Session, employee_id: int) -> list[EmployeeHistory]:
    return db.query(EmployeeHistory).filter(
        EmployeeHistory.employee_id == employee_id
    ).order_by(EmployeeHistory.created_at.desc()).all()


def create_employee_history_entry(db: Session, employee_id: int, field_name: str, old_value: str, new_value: str, changed_by: Optional[int] = None, change_reason: Optional[str] = None) -> EmployeeHistory:
    # organization_id is NOT NULL on employee_history: take it from the employee (it was never set before).
    organization_id = db.query(Employee.organization_id).filter(Employee.id == employee_id).scalar()
    history = EmployeeHistory(
        employee_id=employee_id,
        organization_id=organization_id,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        changed_by=changed_by,
        change_reason=change_reason
    )
    db.add(history)
    db.commit()
    db.refresh(history)
    return history


def get_org_chart(db: Session, organization_id: int) -> dict:
    employees = db.query(
        Employee.id, Employee.first_name, Employee.last_name,
        Employee.job_title, Employee.department_id, Employee.status
    ).filter(
        Employee.organization_id == organization_id,
        Employee.status == EmployeeStatus.ACTIVE
    ).all()

    reporting = db.query(
        EmployeeReporting.employee_id, EmployeeReporting.manager_id
    ).filter(
        EmployeeReporting.organization_id == organization_id
    ).all()

    report_map = {r.employee_id: r.manager_id for r in reporting}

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
            "children": []
        }

    reporting_structure = []
    for emp in employees:
        manager_id = report_map.get(emp.id)
        if manager_id:
            if manager_id in employee_map:
                employee_map[emp.id]["manager_name"] = employee_map[manager_id]["name"]
                employee_map[manager_id]["children"].append(employee_map[emp.id])
        else:
            reporting_structure.append(employee_map[emp.id])

    return {
        "employees": list(employee_map.values()),
        "reporting_structure": reporting_structure,
        "departments": dept_map
    }


def change_manager(db: Session, data: ChangeManagerRequest, organization_id: Optional[int] = None) -> Employee:
    employee = get_employee_by_id(db, data.employee_id, organization_id)
    
    reporting = db.query(EmployeeReporting).filter(
        EmployeeReporting.employee_id == data.employee_id
    ).first()
    
    old_manager_id = reporting.manager_id if reporting else None
    
    if not reporting:
        reporting = EmployeeReporting(
            employee_id=data.employee_id,
            organization_id=employee.organization_id or 1,
            manager_id=data.new_manager_id,
            effective_from=date.today()
        )
        db.add(reporting)
    else:
        reporting.manager_id = data.new_manager_id
    
    db.commit()
    
    create_employee_history_entry(
        db, data.employee_id, "manager_id",
        str(old_manager_id), str(data.new_manager_id),
        change_reason=data.reason
    )
    
    return employee


def confirm_probation(db: Session, data: ConfirmProbationRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    employee = get_employee_by_id(db, data.employee_id, organization_id)
    
    employee.status = EmployeeStatus.ACTIVE
    employee.confirmation_date = data.confirmation_date
    
    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="confirmation",
        event_date=data.confirmation_date,
        status="completed",
        reason=data.notes
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    
    return event


def promote_employee(db: Session, data: PromoteEmployeeRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    employee = get_employee_by_id(db, data.employee_id, organization_id)
    
    if data.new_designation_id:
        employee.designation_id = data.new_designation_id
    if data.new_salary:
        employee.basic_salary = data.new_salary
    
    event = EmployeeLifecycle(
        employee_id=data.employee_id,
        organization_id=employee.organization_id,
        event_type="promotion",
        event_date=data.effective_date,
        status="completed",
        new_value={"designation_id": data.new_designation_id, "salary": str(data.new_salary)},
        reason=data.reason
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    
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
            "location": data.new_location
        },
        reason=data.reason
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    
    return event


def resign_employee(db: Session, data: ResignationRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    """Delegates to the single implementation in the employee module (sessions, documents exit handling, exit case)."""
    from app.modules.employee.service import resign_employee as _resign_employee
    return _resign_employee(db, data, organization_id)


def exit_employee(db: Session, data: ExitEmployeeRequest, organization_id: Optional[int] = None) -> EmployeeLifecycle:
    """Delegates to the single implementation in the employee module (status, lifecycle event and exit email)."""
    from app.modules.employee.service import exit_employee as _exit_employee
    return _exit_employee(db, data, organization_id)


def get_employee_reports(db: Session, filters: Optional[dict] = None, organization_id: Optional[int] = None, visible_roles: Optional[list] = None) -> list:
    query = db.query(Employee)
    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)
    if visible_roles:
        query = query.filter(Employee.role.in_(visible_roles))
    if filters:
        if "department_id" in filters:
            query = query.filter(Employee.department_id == filters["department_id"])
        if "status" in filters:
            query = query.filter(Employee.status == filters["status"])
        if "search" in filters:
            search_term = f"%{filters['search']}%"
            query = query.filter(
                (Employee.first_name.ilike(search_term)) |
                (name_like(search_term))  |
                (Employee.email.ilike(search_term))      |
                (Employee.employee_code.ilike(search_term))
            )

    return query.order_by(Employee.created_at.desc()).all()


def export_employee_reports(db: Session, data: EmployeeExportRequest, organization_id: Optional[int] = None, visible_roles: Optional[list] = None) -> list:
    return get_employee_reports(db, data.filters, organization_id, visible_roles=visible_roles)


# ════════════════════════════════════════════════════════════════════════════════
# DESIGNATION SERVICE
# ════════════════════════════════════════════════════════════════════════════════

def get_designations(db: Session, organization_id: int = None) -> list:
    """Designations with a LIVE employee count.

    `designations.employees_count` is a stored column nothing ever updated, so every
    dashboard built on it showed 0. The real number is the active employees whose
    designation_id points at the row.
    """
    from sqlalchemy import func

    from app.modules.hr.models import Designation
    if organization_id is not None:
        from app.modules.hr.designation_sync import sync_organization
        sync_organization(db, organization_id)        # built from the employees' job titles
    query = db.query(Designation)
    if organization_id is not None:
        query = query.filter(Designation.organization_id == organization_id)
    rows = query.order_by(Designation.created_at.desc()).all()
    if not rows:
        return []

    designation_ids = [d.id for d in rows]
    counts = dict(
        db.query(Employee.designation_id, func.count(Employee.id))
        .filter(
            Employee.designation_id.in_(designation_ids),
            Employee.status == EmployeeStatus.ACTIVE,
        )
        .group_by(Employee.designation_id)
        .all()
    )
    # Deletion is refused while ANY employee still points at the designation (see delete_designation),
    # so the list needs that number too: an unused-looking role can still be held by former staff.
    holder_counts = dict(
        db.query(Employee.designation_id, func.count(Employee.id))
        .filter(Employee.designation_id.in_(designation_ids))
        .group_by(Employee.designation_id)
        .all()
    )
    creator_ids = {d.created_by for d in rows if getattr(d, "created_by", None)}
    creators = {}
    if creator_ids:
        creators = {
            e.id: f"{e.first_name} {e.last_name}".strip()
            for e in db.query(Employee).filter(Employee.id.in_(creator_ids)).all()
        }
    out = []
    for d in rows:
        item = {c.name: getattr(d, c.name) for c in Designation.__table__.columns}
        item["employees_count"] = int(counts.get(d.id, 0))
        item["holders_count"] = int(holder_counts.get(d.id, 0))
        item["created_by_name"] = creators.get(d.created_by)
        out.append(item)
    return out


def _month_floor(d: date) -> date:
    return d.replace(day=1)


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + (d.month - 1) + n, 12)
    return date(y, m + 1, 1)


def get_designation_report(db: Session, organization_id: int, months: int = 12) -> dict:
    """Everything the Designation Reports page shows, computed from the organization's own data.

    Nothing here is a placeholder: counts come from designations and from the ACTIVE employees
    holding them; the two trends come from `designations.created_at` and `employees.date_of_joining`.
    """
    from app.modules.hr.designation_sync import sync_organization
    sync_organization(db, organization_id)            # built from the employees' job titles
    from sqlalchemy import func

    from app.modules.hr.models import Designation

    months = max(1, min(int(months or 12), 36))
    designations = db.query(Designation).filter(Designation.organization_id == organization_id).all()
    ids = [d.id for d in designations]

    holders = {}
    if ids:
        holders = dict(
            db.query(Employee.designation_id, func.count(Employee.id))
            .filter(Employee.designation_id.in_(ids), Employee.status == EmployeeStatus.ACTIVE)
            .group_by(Employee.designation_id).all()
        )

    rows = []
    for d in designations:
        n = int(holders.get(d.id, 0))
        rows.append({
            "id": d.id, "title": d.title, "designation_code": d.designation_code,
            "department": (d.department_name or "").strip() or "No department",
            "level": d.level, "status": d.status, "employees": n,
            "min_salary": d.min_salary, "max_salary": d.max_salary,
            "salary_min_total": (d.min_salary or 0) * n, "salary_max_total": (d.max_salary or 0) * n,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        })
    rows.sort(key=lambda r: (r["department"].lower(), r["title"].lower()))

    by_dept = {}
    for r in rows:
        row = by_dept.setdefault(r["department"], {
            "department": r["department"], "designations": 0, "active_designations": 0, "employees": 0,
            "salary_min_total": 0.0, "salary_max_total": 0.0,
        })
        row["designations"] += 1
        row["active_designations"] += 1 if str(r["status"]).lower() == "active" else 0
        row["employees"] += r["employees"]
        row["salary_min_total"] += r["salary_min_total"]
        row["salary_max_total"] += r["salary_max_total"]
    by_department = sorted(by_dept.values(), key=lambda r: (-r["designations"], r["department"].lower()))

    by_level = {}
    for r in rows:
        key = r["level"] or "No level"
        row = by_level.setdefault(key, {"level": key, "designations": 0, "employees": 0})
        row["designations"] += 1
        row["employees"] += r["employees"]

    today = datetime.utcnow().date()
    first = _add_months(_month_floor(today), -(months - 1))

    # Headcount build-up: active employees who hold a designation, by joining month (cumulative).
    joined = []
    if ids:
        joined = [
            d for (d,) in db.query(Employee.date_of_joining).filter(
                Employee.designation_id.in_(ids), Employee.status == EmployeeStatus.ACTIVE,
                Employee.date_of_joining.isnot(None),
            ).all()
        ]
    headcount = []
    for i in range(months):
        start = _add_months(first, i)
        end = _add_months(start, 1)  # exclusive
        headcount.append({
            "month": start.strftime("%Y-%m"), "label": start.strftime("%b %Y"),
            "count": sum(1 for d in joined if d < end),
            "joined": sum(1 for d in joined if start <= d < end),
        })

    # Designation growth by quarter, from when each designation was created.
    created = sorted(d.created_at.date() for d in designations if d.created_at)
    growth = []
    if created:
        def quarter(d):
            return (d.year, (d.month - 1) // 3 + 1)

        q, last = quarter(created[0]), quarter(today)
        while q <= last:
            new = sum(1 for d in created if quarter(d) == q)
            total = sum(1 for d in created if quarter(d) <= q)
            growth.append({"quarter": f"Q{q[1]} {q[0]}", "new": new, "total": total})
            q = (q[0], q[1] + 1) if q[1] < 4 else (q[0] + 1, 1)
        growth = growth[-8:]

    active = sum(1 for r in rows if str(r["status"]).lower() == "active")
    return {
        "totals": {
            "designations": len(rows), "active": active, "inactive": len(rows) - active,
            "employees": sum(r["employees"] for r in rows),
            "unfilled": sum(1 for r in rows if r["employees"] == 0),
            "without_salary_range": sum(1 for r in rows if not r["max_salary"] and not r["min_salary"]),
            "departments": len(by_department),
            "salary_min_total": sum(r["salary_min_total"] for r in rows),
            "salary_max_total": sum(r["salary_max_total"] for r in rows),
        },
        "by_department": by_department,
        "by_level": sorted(by_level.values(), key=lambda r: (len(r["level"]), r["level"])),
        "headcount_trend": headcount,
        "designation_growth": growth,
        "designations": rows,
    }


def get_designation_by_id(db: Session, designation_id: int, organization_id: Optional[int] = None):
    from app.modules.hr.models import Designation
    from app.core.exceptions import NotFoundException
    query = db.query(Designation).filter(Designation.id == designation_id)
    if organization_id is not None:
        query = query.filter(Designation.organization_id == organization_id)
    obj = query.first()
    if not obj:
        raise NotFoundException("Designation", designation_id)
    return obj


def get_designation_settings(db: Session, organization_id: int) -> "DesignationSettingsData":
    """The organization's saved preferences, or the defaults when it never saved any. Keys that no longer exist
    (a setting removed in a later release) are ignored instead of breaking the page."""
    from app.modules.hr.models import DesignationSettings
    from app.modules.hr.schemas import DesignationSettingsData

    row = db.query(DesignationSettings).filter(DesignationSettings.organization_id == organization_id).first()
    stored = dict(row.settings or {}) if row else {}
    known = set(DesignationSettingsData.model_fields)
    try:
        return DesignationSettingsData(**{k: v for k, v in stored.items() if k in known})
    except Exception:
        return DesignationSettingsData()


def save_designation_settings(db: Session, organization_id: int, data: "DesignationSettingsData", updated_by: Optional[int] = None) -> "DesignationSettingsData":
    from app.modules.hr.models import DesignationSettings

    row = db.query(DesignationSettings).filter(DesignationSettings.organization_id == organization_id).first()
    payload = data.model_dump(mode="json")
    if row is None:
        row = DesignationSettings(organization_id=organization_id, settings=payload, updated_by=updated_by)
        db.add(row)
    else:
        row.settings = payload
        row.updated_by = updated_by
        row.updated_at = datetime.utcnow()
    db.commit()
    return get_designation_settings(db, organization_id)


def get_department_settings(db: Session, organization_id: int) -> "DepartmentSettingsData":
    """The organization's saved department preferences, or the defaults when it never saved any. Keys
    that no longer exist (a setting removed in a later release) are ignored instead of breaking the page."""
    from app.modules.hr.models import DepartmentSettings
    from app.modules.hr.schemas import DepartmentSettingsData

    row = db.query(DepartmentSettings).filter(DepartmentSettings.organization_id == organization_id).first()
    stored = dict(row.settings or {}) if row else {}
    known = set(DepartmentSettingsData.model_fields)
    try:
        return DepartmentSettingsData(**{k: v for k, v in stored.items() if k in known})
    except Exception:
        return DepartmentSettingsData()


def save_department_settings(db: Session, organization_id: int, data: "DepartmentSettingsData", updated_by: Optional[int] = None) -> "DepartmentSettingsData":
    from app.modules.hr.models import DepartmentSettings

    row = db.query(DepartmentSettings).filter(DepartmentSettings.organization_id == organization_id).first()
    payload = data.model_dump(mode="json")
    if row is None:
        row = DepartmentSettings(organization_id=organization_id, settings=payload, updated_by=updated_by)
        db.add(row)
    else:
        row.settings = payload
        row.updated_by = updated_by
        row.updated_at = datetime.utcnow()
    db.commit()
    return get_department_settings(db, organization_id)


def _level_number(level) -> Optional[int]:
    m = re.fullmatch(r"[Ll](\d{1,2})", str(level or "").strip())
    return int(m.group(1)) if m else None


def _check_level_depth(level, settings) -> None:
    n = _level_number(level)
    if n is not None and n > settings.max_hierarchy_depth:
        raise BadRequestException(
            f"Level {str(level).upper()} is deeper than the maximum hierarchy depth of {settings.max_hierarchy_depth} "
            "set in Designation Settings."
        )


def create_designation(db: Session, data: DesignationCreate, organization_id: Optional[int] = None,
                       created_by: Optional[int] = None, source: str = "manual") -> object:
    from app.modules.hr.models import Designation

    title = (data.title or "").strip()
    if not title:
        raise BadRequestException("A designation title is required.")
    if organization_id is not None:
        clash = db.query(Designation).filter(
            Designation.organization_id == organization_id, func.lower(Designation.title) == title.lower()
        ).first()
        if clash is not None:
            raise AlreadyExistsException("Designation", "title")

    settings = get_designation_settings(db, organization_id) if organization_id is not None else None

    # Extract the schema payload into a dictionary
    payload = data.model_dump()
    manual_code = (payload.pop("designation_code", None) or "").strip().upper()

    # Explicitly guarantee employees_count is set for the return validation instance
    if "employees_count" not in payload or payload["employees_count"] is None:
        payload["employees_count"] = 0

    if settings is not None:
        _check_level_depth(payload.get("level"), settings)
        if not payload.get("status"):
            payload["status"] = settings.default_status
        if getattr(settings, "require_position_approval", False):
            # usable only after an approved position request (HR-ORG-004, workforce_documents.request_position)
            payload["status"] = "inactive"
            payload["approval_status"] = "pending"
            payload["requested_by"] = created_by
    elif not payload.get("status"):
        payload["status"] = "active"

    if organization_id is not None:
        if settings.auto_generate_codes or not manual_code:
            # designation codes are no longer typed or shown: without a typed one it is always generated
            from app.core.code_generation import generate_business_code
            payload["designation_code"] = generate_business_code(db, organization_id, settings.code_prefix, Designation, "designation_code")
        else:
            if settings.enforce_unique_codes:
                dup = db.query(Designation.id).filter(func.upper(Designation.designation_code) == manual_code)
                if organization_id is not None:
                    dup = dup.filter(Designation.organization_id == organization_id)
                if dup.first():
                    raise AlreadyExistsException("Designation", "code")
            payload["designation_code"] = manual_code

    payload["title"] = title
    obj = Designation(**payload)
    obj.source = source
    obj.created_by = created_by
    if organization_id is not None:
        obj.organization_id = organization_id
    db.add(obj)
    try:
        db.commit()
    except IntegrityError:
        # A database that was created before the unique constraint was lifted still refuses
        # duplicates itself: report it as a duplicate code, not a crash.
        db.rollback()
        raise AlreadyExistsException("Designation", field="code")
    db.refresh(obj)
    return obj


def update_designation(db: Session, designation_id: int, data: DesignationUpdate, organization_id: int) -> object:
    obj = get_designation_by_id(db, designation_id, organization_id)
    changes = data.model_dump(exclude_unset=True)
    if "level" in changes and changes["level"] != obj.level:
        # only a level that is being changed is checked, so older designations stay editable
        _check_level_depth(changes["level"], get_designation_settings(db, organization_id))
    old_title = obj.title
    for field, value in changes.items():
        setattr(obj, field, value)
    from app.modules.hr.designation_sync import rename_holders
    rename_holders(db, obj, old_title)              # holders' job titles follow a renamed designation
    db.commit()
    db.refresh(obj)
    return obj


def designation_holders(db: Session, designation_id: int, organization_id: int, limit: int = 200) -> list:
    """Who holds this designation (current people first), for the designation's detail panel."""
    obj = get_designation_by_id(db, designation_id, organization_id)
    rows = (db.query(Employee).filter(Employee.designation_id == obj.id, Employee.organization_id == organization_id)
            .order_by(Employee.first_name, Employee.last_name, Employee.id).limit(limit).all())
    status = lambda e: getattr(e.status, "value", e.status)  # noqa: E731
    rows.sort(key=lambda e: status(e) != EmployeeStatus.ACTIVE.value)
    return [{"id": e.id, "name": f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email,
             "employee_code": e.employee_code, "job_title": e.job_title, "status": status(e)} for e in rows]


_NOT_ASSIGNABLE = {EmployeeStatus.TERMINATED, EmployeeStatus.RESIGNED, EmployeeStatus.DEACTIVATED, EmployeeStatus.ARCHIVED}


def assign_designation(db: Session, designation_id: int, employee_ids: list, organization_id: int,
                       sync_job_title: bool = True, actor=None) -> dict:
    """Give a designation to existing people of the organization (all roles). Refused for a designation that is not
    active (inactive or awaiting position approval) and for anyone outside the organization or who has left."""
    from app.modules.employee import service as employee_service
    from app.modules.super_admin.activity_service import changes_from, snapshot

    obj = get_designation_by_id(db, designation_id, organization_id)
    if (obj.status or "active") != "active" or obj.approval_status == "pending":
        raise BadRequestException(f"'{obj.title}' is not active, so it can't be given to anyone yet.")
    ids = list(dict.fromkeys(int(i) for i in employee_ids))
    people = db.query(Employee).filter(Employee.id.in_(ids), Employee.organization_id == organization_id).all()
    found = {p.id: p for p in people}
    if any(i not in found for i in ids):
        raise BadRequestException("Some of the selected people are not in your organization.")
    gone = [p for p in people if p.status in _NOT_ASSIGNABLE]
    if gone:
        names = ", ".join(employee_service._full_name(p) for p in gone[:3])
        raise BadRequestException(f"These people have left or are deactivated: {names}. Remove them and try again.")

    changed, unchanged = [], 0
    for p in (found[i] for i in ids):
        values = {"designation_id": obj.id}
        if sync_job_title:
            values["job_title"] = obj.title
        if all(getattr(p, k) == v for k, v in values.items()):
            unchanged += 1
            continue
        before = snapshot(p, values.keys())
        for k, v in values.items():
            setattr(p, k, v)
        changed.append((p, changes_from(before, values)))
    db.commit()
    for p, changes in changed:
        employee_service._record(db, "employee.updated", actor, organization_id,
                                 **employee_service._employee_target(p), changes=changes)
    return {"designation_id": obj.id, "assigned": len(changed), "unchanged": unchanged,
            "employees": [{"id": p.id, "name": employee_service._full_name(p)} for p, _ in changed]}


def delete_designation(db: Session, designation_id: int, organization_id: int, move_to: Optional[int] = None) -> int:
    """Delete a designation. One that people hold can only go when `move_to` names another designation of the
    organisation: its holders move there first (their job title follows, so the job-title sync does not bring the old one
    back), all in one save (BUG-25). Returns how many people moved."""
    obj = get_designation_by_id(db, designation_id, organization_id)
    holders = db.query(Employee).filter(Employee.designation_id == obj.id).count()
    if holders and move_to is not None:
        if int(move_to) == obj.id:
            raise BadRequestException("Choose a different designation to move its people to.")
        target = get_designation_by_id(db, int(move_to), organization_id)
        if getattr(target, "is_active", True) is False or str(getattr(target, "status", "") or "").lower() in ("inactive", "archived"):
            raise BadRequestException(f"'{target.title}' is inactive. Choose an active designation.")
        from app.modules.hr.designation_sync import clean_title
        moved = 0
        for emp in db.query(Employee).filter(Employee.designation_id == obj.id).all():
            emp.designation_id = target.id
            emp.job_title = clean_title(target.title)
            moved += 1
        db.flush()
        db.delete(obj)
        db.commit()
        return moved
    if holders:
        # the list counts active people only, so say how many former / inactive people still hold it
        active = db.query(Employee).filter(Employee.designation_id == obj.id, Employee.status == EmployeeStatus.ACTIVE).count()
        others = holders - active
        parts = ([f"{active} active employee(s)"] if active else []) + ([f"{others} former or inactive employee(s)"] if others else [])
        raise BadRequestException(
            f"Cannot delete '{obj.title}'. {' and '.join(parts)} hold this designation; "
            "reassign them to another designation first, or mark it inactive instead."
        )
    db.delete(obj)
    db.commit()
    return 0

# ════════════════════════════════════════════════════════════════════════════════
# HR DOCUMENT SERVICE
# ════════════════════════════════════════════════════════════════════════════════

def _hr_doc_file_url(document_id: Optional[int], file_path: Optional[str]) -> Optional[str]:
    """
    URL for fetching a document's file. Points at the authenticated
    /hr/documents/{id}/file route (relative — no host/port baked in) rather
    than a static-file-mount path: no such mount is registered on this
    backend, so a URL built that way 404s. This route requires a Bearer
    token, so it must be fetched with JS (fetch + Authorization header),
    not used directly as an <a href>/<img src>.
    """
    if not file_path or not document_id:
        return None
    return f"/hr/documents/{document_id}/file"


def _hr_doc_version_file_url(document_id: Optional[int], version_id: Optional[int], file_path: Optional[str]) -> Optional[str]:
    """Same as _hr_doc_file_url, for a specific historical version's file."""
    if not file_path or not document_id or not version_id:
        return None
    return f"/hr/documents/{document_id}/versions/{version_id}/file"


def resolve_employee_ids_by_identifier(
    db: Session,
    term: Optional[str],
    organization_id: Optional[int] = None,
) -> list:
    """Return employee DB ids matching a free-text employee identifier.

    Organizations populate `employee_code` for every employee but `employee_id`
    on only a handful of rows, so a filter on `employee_id` alone matched
    nothing. Match every identifier a user can reasonably type: `employee_id`,
    `employee_code`, `legacy_code`, and the numeric employee primary key.
    Matching is case-insensitive and substring-based, scoped to one
    organization when `organization_id` is supplied.
    """
    from app.modules.employee.models import Employee

    cleaned = (term or "").strip()
    if not cleaned:
        return []

    query = db.query(Employee.id)
    if organization_id:
        query = query.filter(Employee.organization_id == organization_id)

    pattern = f"%{cleaned}%"
    clauses = [
        Employee.employee_id.ilike(pattern),
        Employee.employee_code.ilike(pattern),
        Employee.legacy_code.ilike(pattern),
    ]
    if cleaned.isdigit():
        clauses.append(Employee.id == int(cleaned))

    return [row[0] for row in query.filter(or_(*clauses)).distinct().all()]


def get_hr_documents(
    db: Session,
    organization_id: Optional[int] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    employee_id: Optional[int] = None,
    search: Optional[str] = None,
    employee_id_str: Optional[str] = None,
    exclude_categories: Optional[str] = None,
    folder_id: Optional[int] = None,
    current_user=None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
    mine: bool = False,
):
    """
    Return all non-deleted HR documents, with optional filtering.
    mine=True limits the list to the caller's own documents (about them or uploaded by them) for every role, so the
    employee-portal tabs show an admin their own files and not the whole organization's.
    Resolves employee_name, employee_id_str, employee_code, legacy_code and
    uploader_name for the response.
    `employee_id_str` matches employee_id / employee_code / legacy_code / numeric
    employee id, case-insensitively and as a substring, org-scoped (e.g. "TEE00024").
    exclude_categories: comma-separated list of categories to exclude (e.g. "employee,contract")
    """
    from app.modules.hr.models import HrDocument, HrDocumentCategory, HrDocumentStatus
    from app.modules.employee.models import Employee

    query = db.query(HrDocument).filter(HrDocument.is_deleted == False)

    if current_user:
        role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
        is_admin = role_val in ["admin", "hr_admin", "super_admin"]
        if mine:
            # "My documents": about me, or uploaded by me and about nobody else. Files an admin uploaded for other
            # employees are theirs, not the admin's.
            query = query.filter(
                HrDocument.organization_id == current_user.organization_id,
                or_(
                    HrDocument.employee_id == current_user.id,
                    and_(HrDocument.uploaded_by == current_user.id, HrDocument.employee_id.is_(None)),
                ),
            )
        elif not is_admin:
            # Organization membership is necessary but not sufficient: a plain
            # employee may only see documents they uploaded or that are
            # assigned to them via employee_id, not every document in the org
            # (that was the bug — org_id alone used to satisfy the whole OR).
            org_id = current_user.organization_id
            query = query.filter(
                HrDocument.organization_id == org_id,
                or_(
                    HrDocument.uploaded_by == current_user.id,
                    HrDocument.employee_id == current_user.id,
                ),
            )
        elif organization_id:
            query = query.filter(HrDocument.organization_id == organization_id)
    elif organization_id:
        query = query.filter(HrDocument.organization_id == organization_id)

    if category:
        try:
            cat_enum = HrDocumentCategory(category)
            query = query.filter(HrDocument.category == cat_enum)
        except ValueError:
            query = query.filter(HrDocument.category == category)
    if exclude_categories:
        exclude_list = [c.strip() for c in exclude_categories.split(",") if c.strip()]
        for ex_cat in exclude_list:
            try:
                ex_enum = HrDocumentCategory(ex_cat)
                query = query.filter(HrDocument.category != ex_enum)
            except ValueError:
                query = query.filter(HrDocument.category != ex_cat)
    if status:
        try:
            st_enum = HrDocumentStatus(status)
            query = query.filter(HrDocument.status == st_enum)
        except ValueError:
            query = query.filter(HrDocument.status == status)
    if employee_id:
        query = query.filter(HrDocument.employee_id == employee_id)
    if folder_id is not None:
        if folder_id == 0:
            query = query.filter(HrDocument.folder_id.is_(None))
        else:
            query = query.filter(HrDocument.folder_id == folder_id)
    if employee_id_str:
        emp_ids = resolve_employee_ids_by_identifier(db, employee_id_str, organization_id)
        if not emp_ids:
            return page_of(query.filter(false()), page, per_page) if wants_page(page, per_page) else []
        query = query.filter(HrDocument.employee_id.in_(emp_ids))
    if search:
        term = f"%{search.strip()}%"
        emp_ids = resolve_employee_ids_by_identifier(db, search, organization_id)
        text_clause = or_(
            HrDocument.title.ilike(term),
            HrDocument.document_type.ilike(term),
        )
        if emp_ids:
            query = query.filter(or_(text_clause, HrDocument.employee_id.in_(emp_ids)))
        else:
            query = query.filter(text_clause)

    ordered = query.order_by(HrDocument.created_at.desc())
    # pages need a total order (id breaks created_at ties); the plain list keeps its original ordering
    paged = page_of(ordered.order_by(HrDocument.id.desc()), page, per_page) if wants_page(page, per_page) else None
    docs = paged["items"] if paged else legacy_list(ordered, "/hr/documents")

    # Attach convenience name fields without a JOIN (keeps it simple)
    person_ids = {pid for doc in docs for pid in (doc.employee_id, doc.uploaded_by) if pid}
    people = {}
    if person_ids:
        for emp in db.query(Employee).filter(Employee.id.in_(person_ids)).all():
            people[emp.id] = emp

    result = []
    for doc in docs:
        d = doc.__dict__.copy()
        d.pop("_sa_instance_state", None)
        # Ensure enum fields are plain strings, not enum members
        if isinstance(d.get("category"), HrDocumentCategory):
            d["category"] = d["category"].value
        if isinstance(d.get("status"), HrDocumentStatus):
            d["status"] = d["status"].value

        emp = people.get(doc.employee_id) if doc.employee_id else None
        if emp:
            d["employee_name"] = f"{emp.first_name} {emp.last_name}"
            # employee_id is NULL for most employees, so fall back to the code
            d["employee_id_str"] = emp.employee_id or emp.employee_code
            d["employee_code"] = emp.employee_code
            d["legacy_code"] = emp.legacy_code
        else:
            d["employee_name"] = None
            d["employee_id_str"] = None
            d["employee_code"] = None
            d["legacy_code"] = None

        uploader = people.get(doc.uploaded_by) if doc.uploaded_by else None
        d["uploader_name"] = f"{uploader.first_name} {uploader.last_name}" if uploader else None

        d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
        # ZHR 44: surface a missing upload instead of failing silently later.
        d["file_missing"] = file_storage.file_missing(doc.file_path)

        result.append(d)

    if paged:
        return {**paged, "items": result}
    return result


def upload_hr_document(
    db: Session,
    title: str,
    category: str,
    file_path: str,
    file_name: str,
    file_size: Optional[int],
    mime_type: Optional[str],
    organization_id: Optional[int] = None,
    description: Optional[str] = None,
    document_type: Optional[str] = None,
    employee_id: Optional[int] = None,
    uploaded_by: Optional[int] = None,
    expiry_date=None,
    tags: Optional[list] = None,
) -> object:
    """
    Create a new HrDocument record after the file has been stored on disk.
    The caller (router) is responsible for writing the file and passing the path.
    """
    from app.modules.hr.models import HrDocument, HrDocumentStatus, HrDocumentCategory

    # category is a native Enum column — it needs an actual enum member, not
    # a raw string, or SQLAlchemy rejects the insert (same pattern as
    # update_hr_document_status below).
    try:
        category_value = HrDocumentCategory(category) if category else HrDocumentCategory.OTHER
    except ValueError:
        raise BadRequestException(
            f"Invalid category '{category}'. "
            f"Valid values: {[e.value for e in HrDocumentCategory]}"
        )

    doc = HrDocument(
        title=title,
        description=description,
        category=category_value,
        document_type=document_type,
        file_path=file_path,
        file_name=file_name,
        file_size=file_size,
        mime_type=mime_type,
        status=HrDocumentStatus.PENDING,
        employee_id=employee_id,
        uploaded_by=uploaded_by,
        expiry_date=expiry_date,
        tags=tags or [],
        organization_id=organization_id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    d = doc.__dict__.copy()
    d.pop("_sa_instance_state", None)
    d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
    return d


def update_hr_document(db: Session, document_id: int, data, organization_id: int) -> object:
    """Update editable metadata fields on an existing document."""
    from app.modules.hr.models import HrDocument

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    update_data = data.model_dump(exclude_unset=True)
    if update_data.get("category") is not None:
        from app.modules.hr.models import HrDocumentCategory
        try:
            update_data["category"] = HrDocumentCategory(update_data["category"])
        except ValueError:
            raise BadRequestException(
                f"Invalid category '{update_data['category']}'. Valid values: {[e.value for e in HrDocumentCategory]}"
            )
    if update_data.get("employee_id") is not None:
        _assert_employees_in_org(db, [update_data["employee_id"]], organization_id)
    for field, value in update_data.items():
        setattr(doc, field, value)

    db.commit()
    db.refresh(doc)
    d = doc.__dict__.copy()
    d.pop("_sa_instance_state", None)
    d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
    return d


def _assert_employees_in_org(db: Session, employee_ids, organization_id: int) -> None:
    """Every id must be an employee of this organization; otherwise 404 (never reveal other tenants' ids)."""
    ids = {int(i) for i in employee_ids if i is not None}
    if not ids:
        return
    found = {row[0] for row in db.query(Employee.id).filter(
        Employee.id.in_(ids), Employee.organization_id == organization_id).all()}
    missing = sorted(ids - found)
    if missing:
        raise NotFoundException("Employee", missing[0])


def update_hr_document_status(db: Session, document_id: int, data, organization_id: int, current_user=None) -> object:
    """
    Change the status of a document.

    `approved` and `rejected` go through the approval chain (approve_document / reject_document), so the steps, the
    approval log and approved_by stay consistent with the Approval Workflow. `pending` and `expired` are set directly
    and logged.
    """
    from app.modules.hr.models import HrDocument, HrDocumentStatus

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    try:
        new_status = HrDocumentStatus(data.status)
    except ValueError:
        raise BadRequestException(
            f"Invalid status '{data.status}'. "
            f"Valid values: {[e.value for e in HrDocumentStatus]}"
        )

    if new_status == HrDocumentStatus.APPROVED and current_user is not None:
        approve_document(db, document_id, current_user, comment=data.rejection_reason)
    elif new_status == HrDocumentStatus.REJECTED and current_user is not None:
        reason = (data.rejection_reason or "").strip()
        if not reason:
            raise BadRequestException("A reason is required to reject a document.")
        reject_document(db, document_id, current_user, comment=reason)
    else:
        doc.status = new_status
        if data.rejection_reason is not None:
            doc.rejection_reason = data.rejection_reason
        db.commit()
        if current_user is not None:
            role_val = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
            _log_approval_action(db, document_id, f"status_{new_status.value}"[:20], performed_by=current_user.id,
                                 role_at_time=role_val, comment=data.rejection_reason)

    db.refresh(doc)
    d = doc.__dict__.copy()
    d.pop("_sa_instance_state", None)
    d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
    return d


def delete_hr_document(db: Session, document_id: int, current_user) -> None:
    """Soft-delete a document (sets is_deleted=True).

    Deletion is allowed if the current user is an admin-level role or the
    original uploader (owner) of the document. Organization isolation is
    enforced for non-super-admin users.
    """
    from app.modules.hr.models import HrDocument
    from app.core.exceptions import ForbiddenException

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)

    allowed_roles = ["admin", "hr_admin", "super_admin"]
    is_admin = role_val in allowed_roles
    is_owner = doc.uploaded_by == current_user.id

    # Allow the document owner to delete their own upload.
    # For non-admins, skip the strict organization check when they are the owner.
    if not is_admin and not is_owner:
        if role_val != "super_admin" and doc.organization_id != current_user.organization_id:
            raise ForbiddenException("Access denied to this document.")

    # Owner or admin allowed
    if not is_admin and not is_owner:
        raise ForbiddenException("Only admins or the document owner can delete this document.")

    doc.is_deleted = True
    db.commit()


def get_hr_document_by_id(db: Session, document_id: int, organization_id: Optional[int] = None) -> dict:
    from app.modules.hr.models import HrDocument

    query = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.is_deleted == False,
    )
    if organization_id:
        query = query.filter(HrDocument.organization_id == organization_id)
    doc = query.first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    d = doc.__dict__.copy()
    d.pop("_sa_instance_state", None)
    if doc.employee_id:
        emp = db.query(Employee).filter(Employee.id == doc.employee_id).first()
        d["employee_name"] = f"{emp.first_name} {emp.last_name}" if emp else None
    else:
        d["employee_name"] = None
    if doc.uploaded_by:
        uploader = db.query(Employee).filter(Employee.id == doc.uploaded_by).first()
        d["uploader_name"] = f"{uploader.first_name} {uploader.last_name}" if uploader else None
    else:
        d["uploader_name"] = None
    d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
    # ZHR 44: distinguish "the bytes aren't on this host" from "the preview is
    # broken", so the UI can say the file is unavailable instead of opening a
    # modal that can only fail.
    d["file_missing"] = file_storage.file_missing(doc.file_path)
    return d


# ════════════════════════════════════════════════════════════════════════════════
# DOCUMENT DASHBOARD STATS
# ════════════════════════════════════════════════════════════════════════════════

def get_document_dashboard_stats(db: Session, organization_id: int) -> dict:
    from app.modules.hr.models import HrDocument, HrDocumentStatus
    from datetime import timedelta

    docs = db.query(HrDocument).filter(
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).all()

    total    = len(docs)
    pending  = sum(1 for d in docs if d.status == HrDocumentStatus.PENDING)
    approved = sum(1 for d in docs if d.status == HrDocumentStatus.APPROVED)
    rejected = sum(1 for d in docs if d.status == HrDocumentStatus.REJECTED)
    expired  = sum(1 for d in docs if d.status == HrDocumentStatus.EXPIRED)
    rate     = round((approved / total * 100), 1) if total else 0.0

    today = date.today()
    alert_window = today + timedelta(days=30)
    expiring = []
    owners = _rows_by_id(db, Employee, [d.employee_id for d in docs])
    for d in docs:
        if d.expiry_date and d.status != HrDocumentStatus.EXPIRED:
            remaining = (d.expiry_date - today).days
            if 0 <= remaining <= 30:
                emp_name = None
                if d.employee_id:
                    emp = owners.get(d.employee_id)
                    emp_name = f"{emp.first_name} {emp.last_name}" if emp else None
                expiring.append({
                    "id": d.id,
                    "title": d.title,
                    "category": d.category.value if hasattr(d.category, 'value') else str(d.category),
                    "employee_name": emp_name,
                    "expiry_date": d.expiry_date.isoformat(),
                    "days_remaining": remaining,
                })

    # BUG-6: whose documents these are, every group always listed (0 included) so the breakdown means something.
    # Same role rule as the Employee Documents Role column: login role, and an employee with direct reports is a manager.
    from app.modules.hr.documents.employee_docs_service import _managers_among, _role_of
    managers = _managers_among(db, organization_id, list(owners.values()))
    groups = {"employee": 0, "manager": 0, "hr_admin": 0, "company": 0, "unassigned": 0}
    for d in docs:
        category = d.category.value if hasattr(d.category, "value") else str(d.category or "")
        if (d.scope or "employee") == "company" or category in ("company", "policy"):
            groups["company"] += 1
            continue
        owner = owners.get(d.employee_id) if d.employee_id else None
        if owner is None:
            groups["unassigned"] += 1
            continue
        role, _ = _role_of(owner, managers)
        groups["manager" if role == "manager" else "hr_admin" if role in ("admin", "super_admin", "hr_admin", "billing_admin") else "employee"] += 1
    by_owner = [
        {"key": "employee", "label": "Employees", "hint": "Documents uploaded by or for employees", "count": groups["employee"]},
        {"key": "manager", "label": "Managers", "hint": "Documents of people with the manager role or direct reports", "count": groups["manager"]},
        {"key": "hr_admin", "label": "HR & Admins", "hint": "Documents of HR and organization admins", "count": groups["hr_admin"]},
        {"key": "company", "label": "Company", "hint": "Company-wide documents and policies", "count": groups["company"]},
    ]
    if groups["unassigned"]:
        by_owner.append({"key": "unassigned", "label": "Not linked to a person", "hint": "Employee documents with no owner", "count": groups["unassigned"]})

    # BUG-7: the cards open the Approval Workflow filtered by status, so they count exactly what that list shows
    # (each document's latest version, the same query the list runs) and the number on a card always matches its list.
    from sqlalchemy import func as _func
    from app.modules.hr.documents.models import VersionStatus
    from app.modules.hr.documents.queue_service import ApprovalFilter, _base as _queue_base
    from app.modules.hr.models import HrDocumentVersion as _Version
    by_status = dict(_queue_base(db, organization_id, ApprovalFilter(tab="all"))
                     .with_entities(_Version.status, _func.count()).group_by(_Version.status).all())
    listed = sum(by_status.values())
    listed_approved = by_status.get(VersionStatus.APPROVED.value, 0)
    cards = {
        "total": listed,
        "pending_review": by_status.get(VersionStatus.PENDING_APPROVAL.value, 0),
        "approved": listed_approved,
        "rejected": by_status.get(VersionStatus.REJECTED.value, 0),
        "reupload_requested": by_status.get(VersionStatus.REUPLOAD_REQUESTED.value, 0),
        "expired": by_status.get(VersionStatus.EXPIRED.value, 0),
        "completion_rate": round(listed_approved / listed * 100) if listed else 0,
    }

    # BUG-44: the dashboard shows 6 and "View more" reveals the rest of these in place (then links to the full list)
    RECENT_DOCUMENTS_LIMIT = 30
    # BUG-27: "Recently added" reads the SAME rows and the same status (each document's latest version) as the cards
    # and the Status Breakdown chart, so a status seen in the list is always a slice of the chart.
    recent = []
    for d, v in (_queue_base(db, organization_id, ApprovalFilter(tab="all"))
                 .order_by(HrDocument.created_at.desc(), HrDocument.id.desc()).limit(RECENT_DOCUMENTS_LIMIT).all()):
        status = v.status.value if hasattr(v.status, "value") else str(v.status)
        recent.append({
            "id": d.id,
            "title": d.title,
            "category": d.category.value if hasattr(d.category, "value") else str(d.category or ""),
            "status": "pending" if status == VersionStatus.PENDING_APPROVAL.value else status,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        })

    return {
        "cards": cards,
        "recent": recent,
        "by_owner": by_owner,
        "total_documents": total,
        "pending_review": pending,
        "approved": approved,
        "rejected": rejected,
        "expired": expired,
        "completion_rate": rate,
        "expiring_soon": sorted(expiring, key=lambda x: x["days_remaining"]),
        "expiring_soon_count": len(expiring),
    }


# ════════════════════════════════════════════════════════════════════════════════
# DOCUMENT VERSION HISTORY
# ════════════════════════════════════════════════════════════════════════════════

def get_document_versions(db: Session, document_id: int, organization_id: int) -> list:
    from app.modules.hr.models import HrDocument, HrDocumentVersion

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    versions = db.query(HrDocumentVersion).filter(
        HrDocumentVersion.document_id == document_id
    ).order_by(HrDocumentVersion.version.desc()).all()

    uploaders = _rows_by_id(db, Employee, [v.uploaded_by for v in versions])
    result = []
    for v in versions:
        entry = v.__dict__.copy()
        entry.pop("_sa_instance_state", None)
        entry["file_url"] = _hr_doc_version_file_url(v.document_id, v.id, v.file_path)
        entry["file_missing"] = file_storage.file_missing(v.file_path)
        if v.uploaded_by:
            uploader = uploaders.get(v.uploaded_by)
            entry["uploader_name"] = f"{uploader.first_name} {uploader.last_name}" if uploader else None
        else:
            entry["uploader_name"] = None
        result.append(entry)
    return result


def get_document_version_file(db: Session, document_id: int, version_id: int, organization_id: int) -> dict:
    from app.modules.hr.models import HrDocument, HrDocumentVersion

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    version = db.query(HrDocumentVersion).filter(
        HrDocumentVersion.id == version_id,
        HrDocumentVersion.document_id == document_id,
    ).first()
    if not version:
        raise NotFoundException("HrDocumentVersion", version_id)

    return {
        "file_path": version.file_path,
        "file_name": version.file_name,
        "mime_type": version.mime_type,
    }


def create_document_version(
    db: Session,
    document_id: int,
    file_path: str,
    file_name: str,
    file_size: int,
    mime_type: str,
    uploaded_by: int,
    organization_id: int,
    change_notes: Optional[str] = None,
) -> dict:
    from app.modules.hr.models import HrDocument, HrDocumentVersion

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    new_version = (doc.current_version or 1) + 1
    version = HrDocumentVersion(
        document_id=document_id,
        version=new_version,
        file_path=file_path,
        file_name=file_name,
        file_size=file_size,
        mime_type=mime_type,
        uploaded_by=uploaded_by,
        change_notes=change_notes,
    )
    db.add(version)
    doc.current_version = new_version
    db.commit()
    db.refresh(version)

    _log_approval_action(db, document_id, "version_uploaded", performed_by=uploaded_by,
                         comment=change_notes or f"Version {new_version} uploaded")

    result = version.__dict__.copy()
    result.pop("_sa_instance_state", None)
    result["file_url"] = _hr_doc_version_file_url(version.document_id, version.id, version.file_path)
    return result


# ════════════════════════════════════════════════════════════════════════════════
# APPROVAL WORKFLOW
# ════════════════════════════════════════════════════════════════════════════════

# No Manager stage: only an HR Admin or the Organization Admin approves a document (ZHR-49).
_DEFAULT_APPROVAL_CHAIN = ["hr_admin", "admin"]
# Steps created before this change may still say "manager"; that stage is now the HR Admin one.
_MIN_APPROVER_POWER = 2  # hr_admin


def _effective_step_role(required_role: str) -> str:
    return "hr_admin" if required_role == "manager" else required_role

_ROLE_POWER = {
    "employee": 0,
    "manager": 1,
    "hr_admin": 2,
    "admin": 3,
    "super_admin": 4,
}


def _get_role_power(role_val: str) -> int:
    return _ROLE_POWER.get(role_val, 0)


def create_default_approval_steps(db: Session, document_id: int, uploaded_by_role: str) -> list:
    """
    Create default approval steps for a newly uploaded document.
    If uploader is admin/hr_admin, document is auto-approved (no steps needed).
    Otherwise create steps: hr_admin -> admin,
    skipping steps matching uploader's own role.
    """
    from app.modules.hr.models import DocumentApprovalStep, ApprovalStepStatus, HrDocument, HrDocumentStatus

    power = _get_role_power(uploaded_by_role)
    if power >= _get_role_power("hr_admin"):
        doc = db.query(HrDocument).filter(HrDocument.id == document_id).first()
        if doc:
            doc.status = HrDocumentStatus.APPROVED
            doc.approved_at = datetime.utcnow()
            db.commit()
        return []

    steps = []
    for i, role in enumerate(_DEFAULT_APPROVAL_CHAIN):
        if _get_role_power(role) <= power:
            continue
        step = DocumentApprovalStep(
            document_id=document_id,
            step_order=i + 1,
            required_role=role,
            status=ApprovalStepStatus.PENDING,
        )
        db.add(step)
        steps.append(step)
    db.commit()
    return steps


def get_pending_approvals(db: Session, current_user) -> list:
    """Return pending approval steps visible to this user based on role power."""
    from app.modules.hr.models import DocumentApprovalStep, ApprovalStepStatus, HrDocument, HrDocumentStatus

    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    power = _get_role_power(role_val)
    if power < _MIN_APPROVER_POWER:
        return []

    steps = db.query(DocumentApprovalStep).join(HrDocument).filter(
        DocumentApprovalStep.status == ApprovalStepStatus.PENDING,
        HrDocument.organization_id == current_user.organization_id,
        HrDocument.is_deleted == False,
        HrDocument.status != HrDocumentStatus.APPROVED,
        HrDocument.status != HrDocumentStatus.REJECTED,
    ).order_by(DocumentApprovalStep.created_at.desc()).all()

    docs_by_id = _rows_by_id(db, HrDocument, [st.document_id for st in steps])
    people = _rows_by_id(db, Employee, [d.employee_id for d in docs_by_id.values()] + [d.uploaded_by for d in docs_by_id.values()])
    result = []
    for step in steps:
        doc = docs_by_id.get(step.document_id)
        if not doc:
            continue
        step_power = _get_role_power(_effective_step_role(step.required_role))
        if power < step_power:
            continue
        emp_name = None
        emp_id_str = None
        if doc.employee_id:
            emp = people.get(doc.employee_id)
            emp_name = f"{emp.first_name} {emp.last_name}" if emp else None
            emp_id_str = (emp.employee_id or emp.employee_code) if emp else None
        uploader_name = None
        if doc.uploaded_by:
            uploader = people.get(doc.uploaded_by)
            uploader_name = f"{uploader.first_name} {uploader.last_name}" if uploader else None
        result.append({
            "id": step.id,
            "document_id": doc.id,
            "document_title": doc.title,
            "category": doc.category.value if hasattr(doc.category, 'value') else str(doc.category),
            "employee_name": emp_name,
            "employee_id_str": emp_id_str,
            "uploader_name": uploader_name,
            "step_order": step.step_order,
            "required_role": _effective_step_role(step.required_role),
            "created_at": step.created_at.isoformat() if step.created_at else None,
        })
    return result


def _log_approval_action(
    db: Session,
    document_id: int,
    action: str,
    step_id: Optional[int] = None,
    performed_by: Optional[int] = None,
    role_at_time: Optional[str] = None,
    comment: Optional[str] = None,
):
    from app.modules.hr.models import DocumentApprovalLog
    log = DocumentApprovalLog(
        document_id=document_id,
        action=action,
        step_id=step_id,
        performed_by=performed_by,
        role_at_time=role_at_time,
        comment=comment,
    )
    db.add(log)
    db.commit()


def approve_document(db: Session, document_id: int, current_user, comment: Optional[str] = None) -> dict:
    # Documents with a version waiting in the versioned workflow (ZHR-DOCS-ARCH-001) are decided there: separation of
    # duties, the review lock, per-version status and the employee's notification all apply.
    from app.modules.hr.documents import approval_service
    if approval_service.has_versioned_review(db, document_id):
        approval_service.approve(db, current_user, document_id, None, comment)
        return {"message": "Document approved", "status": "approved"}
    from app.modules.hr.models import (
        HrDocument, HrDocumentStatus,
        DocumentApprovalStep, ApprovalStepStatus,
    )

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == current_user.organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    power = _get_role_power(role_val)

    if power < _MIN_APPROVER_POWER:
        from app.core.exceptions import ForbiddenException
        raise ForbiddenException("Only an HR Admin or the Organization Admin can approve documents")

    if doc.status == HrDocumentStatus.APPROVED:
        from app.core.exceptions import BadRequestException
        raise BadRequestException("Document is already approved")

    steps = db.query(DocumentApprovalStep).filter(
        DocumentApprovalStep.document_id == document_id,
        DocumentApprovalStep.status == ApprovalStepStatus.PENDING,
    ).order_by(DocumentApprovalStep.step_order).all()

    if not steps and doc.status != HrDocumentStatus.APPROVED:
        doc.status = HrDocumentStatus.APPROVED
        doc.approved_by = current_user.id
        doc.approved_at = datetime.utcnow()
        db.commit()
        _log_approval_action(db, document_id, "approved", performed_by=current_user.id,
                             role_at_time=role_val, comment=comment)
        return {"message": "Document approved", "status": "approved"}

    is_high_power = power >= _get_role_power("hr_admin")

    # An HR Admin or the Organization Admin completes the document: the steps they
    # hold are approved, any higher one is skipped (it no longer has anyone left to wait for).
    for step in steps:
        if power >= _get_role_power(_effective_step_role(step.required_role)):
            step.status = ApprovalStepStatus.APPROVED
            step.approved_by = current_user.id
            step.approved_at = datetime.utcnow()
            step.comment = comment
            _log_approval_action(db, document_id, "approved", step_id=step.id,
                                 performed_by=current_user.id, role_at_time=role_val, comment=comment)
        else:
            step.status = ApprovalStepStatus.SKIPPED
            _log_approval_action(db, document_id, "skipped", step_id=step.id,
                                 performed_by=current_user.id, role_at_time=role_val,
                                 comment=f"Auto-skipped - {role_val} approved the document")

    doc.status = HrDocumentStatus.APPROVED
    doc.approved_by = current_user.id
    doc.approved_at = datetime.utcnow()
    db.commit()
    db.refresh(doc)

    return {"message": "Document approved successfully", "status": "approved"}


def reject_document(db: Session, document_id: int, current_user, comment: Optional[str] = None) -> dict:
    from app.modules.hr.documents import approval_service
    if approval_service.has_versioned_review(db, document_id):
        approval_service.reject(db, current_user, document_id, None, "other", comment or "")
        return {"message": "Document rejected", "status": "rejected"}
    from app.modules.hr.models import HrDocument, HrDocumentStatus, DocumentApprovalStep, ApprovalStepStatus

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.organization_id == current_user.organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)

    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    power = _get_role_power(role_val)

    if power < _MIN_APPROVER_POWER:
        from app.core.exceptions import ForbiddenException
        raise ForbiddenException("Only an HR Admin or the Organization Admin can reject documents")

    if doc.status == HrDocumentStatus.APPROVED:
        from app.core.exceptions import BadRequestException
        raise BadRequestException("Document is already approved")

    steps = db.query(DocumentApprovalStep).filter(
        DocumentApprovalStep.document_id == document_id,
        DocumentApprovalStep.status == ApprovalStepStatus.PENDING,
    ).order_by(DocumentApprovalStep.step_order).all()

    if steps:
        current_step = steps[0]
        step_power = _get_role_power(_effective_step_role(current_step.required_role))
        if power < step_power:
            from app.core.exceptions import ForbiddenException
            raise ForbiddenException(f"Step requires {_effective_step_role(current_step.required_role)} role, you have {role_val}")

        current_step.status = ApprovalStepStatus.REJECTED
        current_step.approved_by = current_user.id
        current_step.approved_at = datetime.utcnow()
        current_step.comment = comment

        for rs in steps[1:]:
            rs.status = ApprovalStepStatus.SKIPPED

    doc.status = HrDocumentStatus.REJECTED
    doc.rejection_reason = comment
    db.commit()

    _log_approval_action(db, document_id, "rejected", performed_by=current_user.id,
                         role_at_time=role_val, comment=comment)

    return {"message": "Document rejected", "status": "rejected"}


def get_approval_audit_log(db: Session, organization_id: int, document_id: Optional[int] = None) -> list:
    from app.modules.hr.models import DocumentApprovalLog, HrDocument, DocumentApprovalStep

    query = db.query(DocumentApprovalLog).join(
        HrDocument, DocumentApprovalLog.document_id == HrDocument.id
    ).filter(
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    )
    if document_id:
        query = query.filter(DocumentApprovalLog.document_id == document_id)

    logs = query.order_by(DocumentApprovalLog.created_at.desc()).all()

    log_docs = _rows_by_id(db, HrDocument, [lg.document_id for lg in logs])
    performers = _rows_by_id(db, Employee, [lg.performed_by for lg in logs])
    log_steps = _rows_by_id(db, DocumentApprovalStep, [lg.step_id for lg in logs])
    result = []
    for log in logs:
        entry = log.__dict__.copy()
        entry.pop("_sa_instance_state", None)
        entry["document_title"] = None
        doc = log_docs.get(log.document_id)
        if doc:
            entry["document_title"] = doc.title
        if log.performed_by:
            performer = performers.get(log.performed_by)
            entry["performer_name"] = f"{performer.first_name} {performer.last_name}" if performer else None
        else:
            entry["performer_name"] = None
        if log.step_id:
            step = log_steps.get(log.step_id)
            entry["step_role"] = step.required_role if step else None
        else:
            entry["step_role"] = None
        result.append(entry)
    return result


# ── Upload helper with auto-approval workflow ───────────────────────────────

def upload_hr_document_with_approval(
    db: Session,
    title: str,
    category: str,
    file_path: str,
    file_name: str,
    file_size: Optional[int],
    mime_type: Optional[str],
    organization_id: Optional[int] = None,
    description: Optional[str] = None,
    document_type: Optional[str] = None,
    employee_id: Optional[int] = None,
    uploaded_by: Optional[int] = None,
    expiry_date=None,
    tags: Optional[list] = None,
    folder_id: Optional[int] = None,
) -> object:
    """
    Upload a document AND create approval workflow steps.
    If uploader is admin/hr_admin, document auto-approves.
    """
    from app.modules.hr.models import HrDocument, HrDocumentStatus, HrDocumentCategory

    try:
        category_value = HrDocumentCategory(category) if category else HrDocumentCategory.OTHER
    except ValueError:
        raise BadRequestException(
            f"Invalid category '{category}'. "
            f"Valid values: {[e.value for e in HrDocumentCategory]}"
        )

    uploader_role = None
    if uploaded_by:
        emp = db.query(Employee).filter(Employee.id == uploaded_by).first()
        if emp:
            uploader_role = emp.role.value if hasattr(emp.role, 'value') else str(emp.role)

    doc = HrDocument(
        title=title,
        description=description,
        category=category_value,
        document_type=document_type,
        file_path=file_path,
        file_name=file_name,
        file_size=file_size,
        mime_type=mime_type,
        status=HrDocumentStatus.PENDING,
        employee_id=employee_id,
        uploaded_by=uploaded_by,
        expiry_date=expiry_date,
        tags=tags or [],
        organization_id=organization_id,
        folder_id=folder_id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    create_default_approval_steps(db, doc.id, uploader_role or "employee")
    db.refresh(doc)
    from app.modules.hr.documents.company_service import adopt_legacy_upload   # company scope, v1, admin-only until shared
    adopt_legacy_upload(db, doc)
    db.refresh(doc)

    d = doc.__dict__.copy()
    d.pop("_sa_instance_state", None)
    d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
    return d


# ════════════════════════════════════════════════════════════════════════════════
# DOCUMENT-EMPLOYEE ASSIGNMENTS
# ════════════════════════════════════════════════════════════════════════════════

def assign_document_to_employees(
    db: Session,
    document_id: int,
    employee_ids: list[int],
    assigned_by: int,
    organization_id: int,
    notes: Optional[str] = None,
) -> list:
    from app.modules.hr.models import HrDocument, DocumentAssignment, AssignmentStatus

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)
    if doc.organization_id != organization_id:
        raise NotFoundException("HrDocument", document_id)
    _assert_employees_in_org(db, employee_ids, organization_id)

    created = []
    for emp_id in employee_ids:
        existing = db.query(DocumentAssignment).filter(
            DocumentAssignment.document_id == document_id,
            DocumentAssignment.employee_id == emp_id,
        ).first()
        if existing:
            continue
        assignment = DocumentAssignment(
            document_id=document_id,
            employee_id=emp_id,
            assigned_by=assigned_by,
            status=AssignmentStatus.PENDING,
            notes=notes,
        )
        db.add(assignment)
        created.append(assignment)

    db.commit()
    for a in created:
        db.refresh(a)

    result = []
    for a in created:
        entry = a.__dict__.copy()
        entry.pop("_sa_instance_state", None)
        _enrich_assignment(db, entry)
        result.append(entry)
    return result


def assign_folder_to_employees(
    db: Session,
    folder_id: int,
    employee_ids: list[int],
    assigned_by: int,
    organization_id: int,
    notes: Optional[str] = None,
) -> dict:
    """Assign ALL documents inside a folder to the given employees."""
    from app.modules.hr.models import HrDocument, HrDocumentFolder, DocumentAssignment, AssignmentStatus

    folder = db.query(HrDocumentFolder).filter(
        HrDocumentFolder.id == folder_id,
        HrDocumentFolder.organization_id == organization_id,
    ).first()
    if not folder:
        raise NotFoundException("HrDocumentFolder", folder_id)
    _assert_employees_in_org(db, employee_ids, organization_id)

    docs = db.query(HrDocument).filter(
        HrDocument.folder_id == folder_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).all()

    total_created = 0
    total_skipped = 0
    for doc in docs:
        for emp_id in employee_ids:
            existing = db.query(DocumentAssignment).filter(
                DocumentAssignment.document_id == doc.id,
                DocumentAssignment.employee_id == emp_id,
            ).first()
            if existing:
                total_skipped += 1
                continue
            assignment = DocumentAssignment(
                document_id=doc.id,
                employee_id=emp_id,
                assigned_by=assigned_by,
                status=AssignmentStatus.PENDING,
                notes=notes,
            )
            db.add(assignment)
            total_created += 1

    db.commit()
    return {
        "folder_id": folder_id,
        "folder_name": folder.name,
        "documents_count": len(docs),
        "assignments_created": total_created,
        "assignments_skipped": total_skipped,
    }


def get_document_assignments(db: Session, document_id: int, organization_id: int) -> list:
    from app.modules.hr.models import HrDocument, DocumentAssignment

    doc = db.query(HrDocument).filter(
        HrDocument.id == document_id,
        HrDocument.is_deleted == False,
    ).first()
    if not doc:
        raise NotFoundException("HrDocument", document_id)
    if doc.organization_id != organization_id:
        raise NotFoundException("HrDocument", document_id)

    assignments = db.query(DocumentAssignment).filter(
        DocumentAssignment.document_id == document_id
    ).order_by(DocumentAssignment.assigned_at.desc()).all()

    result = []
    for a in assignments:
        entry = a.__dict__.copy()
        entry.pop("_sa_instance_state", None)
        _enrich_assignment(db, entry)
        result.append(entry)
    return result


def remove_document_assignment(db: Session, assignment_id: int, organization_id: int) -> None:
    from app.modules.hr.models import DocumentAssignment, HrDocument

    assignment = db.query(DocumentAssignment).join(HrDocument).filter(
        DocumentAssignment.id == assignment_id,
        HrDocument.organization_id == organization_id,
        HrDocument.is_deleted == False,
    ).first()
    if not assignment:
        raise NotFoundException("DocumentAssignment", assignment_id)

    db.delete(assignment)
    db.commit()


def get_my_assigned_documents(db: Session, employee_id: int, organization_id: int) -> list:
    """Return documents assigned to a specific employee, with document details."""
    from app.modules.hr.models import DocumentAssignment, HrDocument, HrDocumentFolder, AssignmentStatus
    rows = (
        db.query(DocumentAssignment, HrDocument)
        .join(HrDocument, DocumentAssignment.document_id == HrDocument.id)
        .filter(
            DocumentAssignment.employee_id == employee_id,
            HrDocument.organization_id == organization_id,
            HrDocument.is_deleted == False,
        )
        .order_by(DocumentAssignment.assigned_at.desc())
        .all()
    )
    result = []
    for assn, doc in rows:
        d = assn.__dict__.copy()
        d.pop("_sa_instance_state", None)
        d["document_id"] = doc.id
        d["document_title"] = doc.title
        d["document_category"] = doc.category.value if doc.category else None
        d["file_url"] = _hr_doc_file_url(doc.id, doc.file_path)
        d["file_name"] = doc.file_name
        d["status"] = str(assn.status.value) if hasattr(assn.status, "value") else str(assn.status)
        d["acknowledged_at"] = assn.acknowledged_at.isoformat() if assn.acknowledged_at else None
        d["assigned_at"] = assn.assigned_at.isoformat() if assn.assigned_at else None
        d["folder_id"] = doc.folder_id
        d["folder_name"] = None
        if doc.folder_id:
            folder = db.query(HrDocumentFolder).filter(HrDocumentFolder.id == doc.folder_id).first()
            if folder:
                d["folder_name"] = folder.name
        result.append(d)
    return result


def _enrich_assignment(db: Session, entry: dict):
    entry["employee_name"] = None
    entry["employee_identifier"] = None
    entry["employee_code"] = None
    entry["assigner_name"] = None
    emp = db.query(Employee).filter(Employee.id == entry.get("employee_id")).first()
    if emp:
        entry["employee_name"] = f"{emp.first_name} {emp.last_name}"
        entry["employee_identifier"] = emp.employee_id
        entry["employee_code"] = emp.employee_code
    assigner = db.query(Employee).filter(Employee.id == entry.get("assigned_by")).first()
    if assigner:
        entry["assigner_name"] = f"{assigner.first_name} {assigner.last_name}"
    if entry.get("status") and hasattr(entry["status"], "value"):
        entry["status"] = entry["status"].value
    if entry.get("assigned_at"):
        entry["assigned_at"] = entry["assigned_at"].isoformat() if hasattr(entry["assigned_at"], "isoformat") else str(entry["assigned_at"])
    if entry.get("acknowledged_at"):
        entry["acknowledged_at"] = entry["acknowledged_at"].isoformat() if hasattr(entry["acknowledged_at"], "isoformat") else str(entry["acknowledged_at"])


# ══════════════════════════════════════════════════════════════════════════════
# DOCUMENT FOLDERS
# ══════════════════════════════════════════════════════════════════════════════

def get_document_folders(db: Session, organization_id: int, parent_id: int | None = None) -> list:
    from app.modules.hr.models import HrDocumentFolder
    folders = (
        db.query(HrDocumentFolder)
        .filter(
            HrDocumentFolder.organization_id == organization_id,
            HrDocumentFolder.parent_id == parent_id,
        )
        .order_by(HrDocumentFolder.name.asc())
        .all()
    )
    result = []
    for f in folders:
        doc_count = (
            db.query(HrDocument)
            .filter(HrDocument.folder_id == f.id, HrDocument.is_deleted == False)
            .count()
        )
        result.append({
            "id": f.id,
            "name": f.name,
            "parent_id": f.parent_id,
            "document_count": doc_count,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        })
    return result


def get_folder_breadcrumb(db: Session, folder_id: int | None, organization_id: int) -> list:
    from app.modules.hr.models import HrDocumentFolder
    if not folder_id:
        return []
    chain = []
    seen = set()
    current_id = folder_id
    while current_id and current_id not in seen:
        seen.add(current_id)
        folder = db.query(HrDocumentFolder).filter(
            HrDocumentFolder.id == current_id,
            HrDocumentFolder.organization_id == organization_id,
        ).first()
        if not folder:
            if current_id == folder_id:
                raise NotFoundException("HrDocumentFolder", folder_id)
            break
        chain.append({"id": folder.id, "name": folder.name})
        current_id = folder.parent_id
    chain.reverse()
    return chain


FOLDER_NAME_MAX = 100
_FOLDER_BAD_CHARS = set('/\\:*?"<>|')


def _clean_folder_name(name: str) -> str:
    """Trimmed folder name; 1–100 characters, none of / \\ : * ? " < > |."""
    from app.modules.hr.documents import errors as doc_errors
    text = " ".join((name or "").split())
    if not text:
        raise doc_errors.invalid("Give the folder a name.", field="name")
    if len(text) > FOLDER_NAME_MAX:
        raise doc_errors.invalid(f"A folder name can be at most {FOLDER_NAME_MAX} characters.", field="name")
    if any(c in _FOLDER_BAD_CHARS for c in text):
        raise doc_errors.invalid('A folder name cannot contain / \\ : * ? " < > |', field="name")
    return text


def _folder_name_taken(db: Session, organization_id: int, name: str, parent_id, company_category_id, exclude_id=None) -> bool:
    """Another folder with the same name (any letter case) in the same place: same parent, same company category."""
    from sqlalchemy import func as sa_func
    from app.modules.hr.models import HrDocumentFolder
    q = db.query(HrDocumentFolder.id).filter(HrDocumentFolder.organization_id == organization_id,
                                             sa_func.lower(HrDocumentFolder.name) == name.lower())
    q = q.filter(HrDocumentFolder.parent_id == parent_id) if parent_id else q.filter(HrDocumentFolder.parent_id.is_(None))
    q = (q.filter(HrDocumentFolder.company_category_id == company_category_id) if company_category_id
         else q.filter(HrDocumentFolder.company_category_id.is_(None)))
    if exclude_id:
        q = q.filter(HrDocumentFolder.id != exclude_id)
    return q.first() is not None


def _folder_audit(db: Session, actor, action: str, folder, before=None, after=None) -> None:
    if actor is None:
        return
    try:
        from app.modules.hr.documents import audit_service
        audit_service.record(db, org_id=folder.organization_id, actor=actor, action=action, target_type="folder",
                             target_id=folder.id, before=before, after=after)
    except Exception:
        logger.warning("folder audit entry failed (folder %s)", getattr(folder, "id", "?"))


def _folder_out(folder) -> dict:
    return {"id": folder.id, "name": folder.name, "parent_id": folder.parent_id, "company_category_id": folder.company_category_id,
            "created_at": folder.created_at.isoformat() if folder.created_at else None}


def create_document_folder(db: Session, name: str, organization_id: int, parent_id: int | None = None, created_by: int | None = None,
                           company_category_id: int | None = None, actor=None) -> dict:
    from app.modules.hr.models import HrDocumentFolder
    from app.modules.hr.documents import errors as doc_errors
    from app.modules.hr.documents.models import HrCompanyDocumentCategory
    clean = _clean_folder_name(name)
    if parent_id is not None and company_category_id is None:
        parent = db.query(HrDocumentFolder).filter(HrDocumentFolder.id == parent_id, HrDocumentFolder.organization_id == organization_id).first()
        company_category_id = parent.company_category_id if parent else None
    if company_category_id is not None and not db.query(HrCompanyDocumentCategory.id).filter(
            HrCompanyDocumentCategory.id == company_category_id, HrCompanyDocumentCategory.organization_id == organization_id).first():
        raise NotFoundException("Category", company_category_id)
    if parent_id is not None and not db.query(HrDocumentFolder.id).filter(
            HrDocumentFolder.id == parent_id, HrDocumentFolder.organization_id == organization_id).first():
        raise NotFoundException("HrDocumentFolder", parent_id)
    if _folder_name_taken(db, organization_id, clean, parent_id, company_category_id):
        raise doc_errors.DocError(409, "DOC_FOLDER_EXISTS", f"A folder called \u201c{clean}\u201d already exists here.", {"field": "name"})
    folder = HrDocumentFolder(
        name=clean,
        parent_id=parent_id,
        organization_id=organization_id,
        created_by=created_by,
        company_category_id=company_category_id,
    )
    db.add(folder)
    db.flush()
    _folder_audit(db, actor, "folder_created", folder, after={"name": clean, "parent_id": parent_id})
    db.commit()
    db.refresh(folder)
    return _folder_out(folder)


def rename_document_folder(db: Session, folder_id: int, name: str, organization_id: int, actor=None) -> dict:
    from app.modules.hr.models import HrDocumentFolder
    from app.modules.hr.documents import errors as doc_errors
    folder = db.query(HrDocumentFolder).filter(
        HrDocumentFolder.id == folder_id,
        HrDocumentFolder.organization_id == organization_id,
    ).first()
    if not folder:
        raise NotFoundException("HrDocumentFolder", folder_id)
    clean = _clean_folder_name(name)
    if clean != folder.name and _folder_name_taken(db, organization_id, clean, folder.parent_id, folder.company_category_id,
                                                   exclude_id=folder.id):
        raise doc_errors.DocError(409, "DOC_FOLDER_EXISTS", f"A folder called \u201c{clean}\u201d already exists here.", {"field": "name"})
    before = folder.name
    folder.name = clean
    _folder_audit(db, actor, "folder_renamed", folder, before={"name": before}, after={"name": clean})
    db.commit()
    db.refresh(folder)
    return _folder_out(folder)


def delete_document_folder(db: Session, folder_id: int, organization_id: int, actor=None) -> bool:
    """A company-document folder must be empty (no files, no sub-folders) before it can be deleted, so nothing moves
    without the admin seeing it. Other folders keep the old behaviour: their files and sub-folders move up a level."""
    from app.modules.hr.models import HrDocumentFolder
    from app.modules.hr.documents import errors as doc_errors
    folder = db.query(HrDocumentFolder).filter(
        HrDocumentFolder.id == folder_id,
        HrDocumentFolder.organization_id == organization_id,
    ).first()
    if not folder:
        raise NotFoundException("HrDocumentFolder", folder_id)
    if folder.company_category_id is not None:
        files = db.query(HrDocument.id).filter(HrDocument.folder_id == folder_id, HrDocument.is_deleted.isnot(True)).count()
        subs = db.query(HrDocumentFolder.id).filter(HrDocumentFolder.parent_id == folder_id).count()
        if files or subs:
            parts = [f"{files} file{'s' if files != 1 else ''}" if files else None,
                     f"{subs} folder{'s' if subs != 1 else ''}" if subs else None]
            raise doc_errors.DocError(409, "DOC_FOLDER_NOT_EMPTY",
                                      f"\u201c{folder.name}\u201d still has {' and '.join(p for p in parts if p)}. Move or remove them first.",
                                      {"files": files, "folders": subs})
        # removed files keep their history; they simply no longer point at the folder
        db.query(HrDocument).filter(HrDocument.folder_id == folder_id).update({"folder_id": None})
    else:
        # Move documents to root (no folder)
        db.query(HrDocument).filter(HrDocument.folder_id == folder_id).update({"folder_id": None})
        # Move child folders to root
        db.query(HrDocumentFolder).filter(HrDocumentFolder.parent_id == folder_id).update({"parent_id": folder.parent_id})
    _folder_audit(db, actor, "folder_deleted", folder, before={"name": folder.name, "parent_id": folder.parent_id})
    db.delete(folder)
    db.commit()
    return True


def _rows_by_id(db: Session, model, ids, *extra_filters) -> dict:
    """Load many rows of one table with a single query, as {id: row}. Replaces a query per row in list loops."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {row.id: row for row in db.query(model).filter(model.id.in_(wanted), *extra_filters).all()}
