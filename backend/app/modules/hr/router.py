"""
modules/hr/router.py
--------------------
Defines all HTTP endpoints for the HR module.

Endpoints created here:
  AUTH
    POST   /auth/login                  → Login, get token

  DEPARTMENTS
    POST   /hr/departments              → Create department
    GET    /hr/departments              → List all departments
    GET    /hr/departments/{id}         → Get one department
    PUT    /hr/departments/{id}         → Update department
    DELETE /hr/departments/{id}         → Delete department

  EMPLOYEES
    POST   /hr/employees                → Onboard new employee
    GET    /hr/employees                → List employees (with filters)
    GET    /hr/employees/{id}           → Get one employee
    PUT    /hr/employees/{id}           → Update employee
    DELETE /hr/employees/{id}           → Deactivate employee
    GET    /hr/employees/me             → Get my own profile

  DASHBOARD
    GET    /hr/dashboard/stats          → HR summary stats
"""

import logging as _logging
_notify_log = _logging.getLogger("zoiko.notifications.hr")
import os
import uuid
from datetime import date, datetime
from typing import Literal, Optional

from app.core.pagination import Page
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status, Body
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.dependencies import get_current_user, get_current_admin, get_current_org_admin
from app.core.entitlements import require_entitlement
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.core.response_cache import cached_response, invalidate_prefix, TTL_DASHBOARD

# Assuming these are imported from your config or database modules
# from app.database import get_db
# from app.modules.hr.auth import get_current_user, get_current_admin
# from app.modules.hr.schemas import DesignationCreate, DesignationUpdate, DesignationResponse, SuccessResponse


from app.modules.hr import service
from app.modules.hr import file_storage
from app.modules.super_admin.admin_notifications import notify_org_admins
from app.modules.hr.models import LeaveType, RequestStatus, HrDocument, OnboardingNewHire, OnboardingDocument
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.employee import ownership
from app.modules.hr.schemas import (
    DepartmentCreate, DepartmentUpdate, DepartmentResponse,
    SuccessResponse, RefreshRequest, TokenResponse,
    OrganizationUpdate,
    AttendanceCreate, AttendanceResponse,
    LeaveRequestCreate, LeaveRequestUpdate, LeaveRequestResponse,
    LeaveTypeConfigCreate, LeaveTypeConfigUpdate, LeaveTypeConfigResponse,
    LeaveSettingCreate, LeaveSettingUpdate, LeaveSettingResponse,
    LeaveBalanceResponse, LeaveBalanceUpdate,
    LeaveDashboardStats, LeaveCalendarEvent, LeaveStatisticsResponse,
    PayGradeCreate, PayGradeUpdate, PayGradeResponse,
    CompensationBandCreate, CompensationBandUpdate, CompensationBandResponse,
    SalaryComponentCreate, SalaryComponentUpdate, SalaryComponentResponse,
    SalaryStructureCreate, SalaryStructureUpdate, SalaryStructureResponse,
    StructureComponentCreate, StructureComponentUpdate, StructureComponentResponse,
    SalaryRevisionCreate, SalaryRevisionUpdate, SalaryRevisionResponse,
    AllowanceCreate, AllowanceUpdate, AllowanceResponse,
    BenefitCreate, BenefitUpdate, BenefitResponse,
    ComplianceRecordCreate, ComplianceRecordResponse,
    PolicyCreate, PolicyResponse,
    AuditCreate, AuditResponse,
    PolicyAcknowledgementCreate, PolicyAcknowledgementResponse,
    RegulatoryRequirementCreate, RegulatoryRequirementResponse,
    RiskCreate, RiskResponse,
    ViolationCreate, ViolationResponse,
    CorrectiveActionCreate, CorrectiveActionResponse,
    ComplianceDashboardResponse, ComplianceReportItem,
    EngagementSurveyCreate, EngagementSurveyResponse,
    EssRequestCreate, EssRequestUpdate, EssRequestResponse,
    OnboardingNewHireCreate, OnboardingNewHireUpdate, OnboardingNewHireResponse,
    OnboardingPreboardingTaskCreate, OnboardingPreboardingTaskUpdate, OnboardingPreboardingTaskResponse,
    OnboardingDocumentCreate, OnboardingDocumentUpdate, OnboardingChecklistCreate, OnboardingChecklistUpdate, OnboardingChecklistResponse,
    OnboardingChecklistAssignmentCreate,
    OnboardingOrientationCreate, OnboardingOrientationUpdate, OnboardingOrientationResponse,
    OnboardingOrientationAttendeeCreate, OnboardingOrientationAttendeeUpdate, OnboardingOrientationAttendeeResponse,
    OnboardingActivityResponse, OnboardingDashboardResponse, OnboardingAnalyticsResponse,
    PerformanceReviewCreate, PerformanceReviewUpdate, PerformanceReviewResponse,
    PerformanceGoalCreate, PerformanceGoalUpdate, PerformanceGoalResponse,
    PerformanceKpiCreate, PerformanceKpiUpdate, PerformanceKpiResponse,
    PerformanceFeedbackCreate, PerformanceFeedbackResponse,
    AppraisalCreate, AppraisalUpdate, AppraisalResponse,
    TravelRequestCreate, TravelRequestUpdate, TravelRequestResponse,
    TravelExpenseCreate, TravelExpenseCreateSimple, TravelExpenseUpdate, TravelExpenseResponse,
    TravelSettingUpdate, TravelSettingResponse,
    TravelDashboardStats, TravelExpensePage,
    WorkforcePlanCreate, WorkforcePlanResponse,
    WorkforceSummaryResponse,
    DesignationCreate,
    DesignationSettingsData,
    DepartmentSettingsData,
    DesignationUpdate,
    DesignationAssign,
    DesignationResponse,
    HrDocumentUpdate,
    HrDocumentStatusUpdate,
    HrDocumentResponse,
    ApprovalAction,
    DocumentAssignRequest,
    EmployeeDocumentResponse,
    OnboardingSettingsUpdate, OnboardingSettingsResponse, OnboardingWelcomePreview, OnboardingDocumentRequest,
    OnboardingDocumentResponse, OnboardingDocumentReview,
)

auth_router = APIRouter(prefix="/auth", tags=["🔐 Authentication"])
hr_router   = APIRouter(prefix="/hr",   tags=["👥 HR Module"])

# ── File upload validation constants ────────────────────────────────────────
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".pdf",
    ".doc", ".docx", ".xls", ".xlsx", ".csv", ".tsv", ".txt", ".rtf",
    ".odt", ".ods", ".odp", ".ppt", ".pptx",
}
ALLOWED_MIME_TYPES = {
    "image/jpeg", "image/png", "image/gif",
    "application/pdf",
    "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/csv", "text/plain", "application/rtf", "application/vnd.oasis.opendocument.text",
    "image/webp", "image/bmp", "text/tab-separated-values",
    "application/vnd.oasis.opendocument.spreadsheet", "application/vnd.oasis.opendocument.presentation",
    "application/vnd.ms-powerpoint", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    # Browsers/OSes routinely label Office files generically; the extension check above is the gate.
    "application/octet-stream", "application/x-pdf", "text/rtf", "application/zip",
}


def _require_document_uploader(current_user) -> None:
    """Only the organization's admins add documents. Employees (and managers) have
    read-only access to what is shared with them (ZHR-46)."""
    from app.core.exceptions import ForbiddenException

    role = getattr(current_user.role, "value", current_user.role)
    if str(role) not in ("admin", "hr_admin", "super_admin"):
        raise ForbiddenException("Only an organization admin can upload documents. You can view and download the documents shared with you.")


def _validate_upload_file(file: UploadFile):
    """Validate file size and type for uploads. Raises HTTPException on failure."""
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"File type '{ext}' not allowed. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    if file.content_type and file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail=f"File MIME type '{file.content_type}' not allowed.")


# ── Role visibility helpers ──────────────────────────────────────────────────────
def _get_visible_roles(caller_role: str) -> Optional[list]:
    """Return the list of roles visible to the given caller role.
    Used by User Management — Organization Admin sees all org roles.
    None means all roles are visible."""
    if caller_role == "hr_admin":
        return [UserRole.HR_ADMIN, UserRole.EMPLOYEE]
    if caller_role == "admin":
        return [UserRole.ADMIN, UserRole.HR_ADMIN, UserRole.EMPLOYEE]
    return None  # super_admin and others see all


def _get_employee_visible_roles() -> list:
    """Return roles visible in Employee Management.
    Organization Admin (ADMIN), Super Admin (SUPER_ADMIN) and
    platform roles are never returned."""
    return [
        UserRole.HR_ADMIN,
        UserRole.EMPLOYEE,
    ]


# ════════════════════════════════════════════════════════════════════════════
# AUTH ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════


# (Token refresh lives in app/modules/employee/router.py: /auth/refresh, with session rotation.)


# ════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT ENDPOINTS (Organization Admin / HR Admin)
# ════════════════════════════════════════════════════════════════════════════


# ════════════════════════════════════════════════════════════════════════════
# DEPARTMENT ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════
# ── Department endpoints ─────────────────────────────────────────────────
@hr_router.post(
    "/departments",
    response_model=DepartmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new department",
    dependencies=[Depends(get_current_admin)],
)
def create_department(
    data: DepartmentCreate, 
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.create_department(db, data, current_user.organization_id)


@hr_router.get(
    "/departments",
    response_model=list[DepartmentResponse],
    summary="List all departments",
)
def list_departments(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    include_inactive: bool = Query(False),
):
    return service.get_all_departments(db, current_user.organization_id, include_inactive)


@hr_router.get(
    "/departments/settings",
    response_model=DepartmentSettingsData,
    summary="Department module preferences of the caller's organization",
)
def get_department_settings_endpoint(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_department_settings(db, current_user.organization_id)


@hr_router.put(
    "/departments/settings",
    response_model=DepartmentSettingsData,
    summary="Save the department module preferences (replaces the whole set)",
    dependencies=[Depends(get_current_admin)],
)
def save_department_settings_endpoint(data: DepartmentSettingsData, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.save_department_settings(db, current_user.organization_id, data, updated_by=current_user.id)


# These two routes must stay above /departments/{dept_id}, or "settings" would be read as an id.
@hr_router.get(
    "/departments/{dept_id}",
    response_model=DepartmentResponse,
    summary="Get a single department by ID",
)
def get_department(
    dept_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_department_by_id(db, dept_id, current_user.organization_id)


@hr_router.put(
    "/departments/{dept_id}",
    response_model=DepartmentResponse,
    summary="Update a department",
    dependencies=[Depends(get_current_admin)],
)
def update_department(
    dept_id: int,
    data: DepartmentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.update_department(db, dept_id, data, current_user.organization_id)


@hr_router.delete(
    "/departments/{dept_id}",
    response_model=SuccessResponse,
    summary="Deactivate a department",
    dependencies=[Depends(get_current_admin)],
)
def delete_department(
    dept_id: int, 
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service.delete_department(db, dept_id, current_user.organization_id)
    return {"message": f"Department {dept_id} has been deactivated successfully."}


# ════════════════════════════════════════════════════════════════════════════
# DASHBOARD STATS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/dashboard/stats",
    summary="HR Dashboard statistics",
    description="Returns total employees, active count, departments, new joiners this month, etc."
)
def dashboard_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_hr_dashboard_stats(db, current_user.organization_id)


@hr_router.get(
    "/organization",
    summary="Get current user's organization details",
    description="Returns organization info with admin details, subscription, employee counts."
)
@cached_response(prefix="hr:organization", ttl=TTL_DASHBOARD)
def get_my_organization(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_organization_details(db, current_user.organization_id)


@hr_router.put(
    "/organization",
    summary="Update current user's organization details",
    description="Org admin can update their organization name, industry, address, city, state, country, timezone, currency, domain.",
)
def update_my_organization(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    data: OrganizationUpdate = Body(...),
):
    if not current_user.organization_id:
        raise HTTPException(status_code=403, detail="Your account is not linked to an organization.")
    result = service.update_organization(db, current_user.organization_id, data)
    invalidate_prefix("hr:organization", org_id=current_user.organization_id)
    invalidate_prefix("hr:org-dashboard", org_id=current_user.organization_id)
    return result


@hr_router.get(
    "/organization/dashboard",
    summary="Organization Admin dashboard stats",
    description="Returns dashboard statistics for the organization admin."
)
@cached_response(prefix="hr:org-dashboard", ttl=TTL_DASHBOARD)
def organization_dashboard_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_org_admin_dashboard_stats(db, current_user.organization_id)


@hr_router.get(
    "/organization/metrics",
    summary="Organization Admin detailed metrics",
    description="Returns comprehensive detailed metrics for the organization admin analytics page."
)
def organization_detailed_metrics(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_org_admin_detailed_metrics(db, current_user.organization_id)


@hr_router.get(
    "/performance/dashboard",
    summary="Performance dashboard stats",
    description="Returns performance review summary statistics."
)
def performance_dashboard(
    employee_id: Optional[int] = Query(None, description="Filter dashboard stats to a single employee"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.hr import performance_access as PA
    employee_id, ids = PA.list_scope(db, current_user, employee_id)          # HR: everyone; manager: team; others: self
    return service.get_performance_dashboard(db, current_user.organization_id, employee_id=employee_id, employee_ids=ids)


@hr_router.get(
    "/engagement/dashboard",
    summary="Engagement dashboard stats",
    description="Returns engagement survey summary statistics."
)
def engagement_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_engagement_dashboard(db, current_user.organization_id)


@hr_router.get(
    "/compensation/dashboard",
    summary="Compensation dashboard stats",
    description="Returns compensation summary statistics."
)
def compensation_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_compensation_dashboard(db, current_user.organization_id)


# ── Legacy compatibility endpoints ──────────────────────────────────────────
@hr_router.get("/overview", summary="HR overview stats")
def overview(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_hr_dashboard_stats(db, current_user.organization_id)


@hr_router.get("/workforce", summary="Workforce overview")
def workforce(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_workforce_summary(db, current_user.organization_id)


@hr_router.get("/compensation", summary="Compensation overview")
def compensation_overview(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_compensation_dashboard(db, current_user.organization_id)


@hr_router.get("/learning", summary="Learning overview")
def learning_overview(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import learning_service
    return learning_service.get_learning_dashboard(db, current_user.organization_id)


@hr_router.get("/payrollSummary", summary="Payroll summary")
def payroll_summary(db: Session = Depends(get_db), _=Depends(get_current_user)):
    return {"message": "Payroll summary not yet implemented", "data": []}


# ════════════════════════════════════════════════════════════════════════════
# HR SUBMODULE ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.post(
    "/attendance",
    summary="Record attendance",
    description="Create a new attendance record for an employee."
)
def create_attendance(data: AttendanceCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    # Admins and HR admins only (anyone signed in could create records for anyone before). Same checks as
    # POST /hr/attendance/records: the employee must belong to the caller's organization.
    from app.modules.hr.attendance import records_service
    body = data.model_dump()
    body["status"] = getattr(body.get("status"), "value", body.get("status"))
    body["reason"] = "Added through the attendance API"
    for key in ("check_in", "check_out"):
        if body.get(key) is not None:
            body[key] = body[key].isoformat()
    return records_service.create(db, current_user, body)





# ── Leave Dashboard ────────────────────────────────────────────────────────

@hr_router.get(
    "/leaves/dashboard",
    response_model=LeaveDashboardStats,
    summary="Leave dashboard statistics",
)
def leave_dashboard(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    visible_roles = _get_employee_visible_roles()
    return service.get_leave_dashboard(db, current_user.organization_id, visible_roles=visible_roles,
                                       employee_ids=ownership.visible_employee_ids(db, current_user))


@hr_router.get(
    "/leaves/calendar",
    response_model=list[LeaveCalendarEvent],
    summary="Leave calendar events",
)
def leave_calendar(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
):
    return service.get_leave_calendar(db, current_user.organization_id, year, month,
                                      visible_ids=ownership.visible_employee_ids(db, current_user))


@hr_router.get(
    "/leaves/statistics",
    response_model=LeaveStatisticsResponse,
    summary="Leave statistics & reports",
)
def leave_statistics(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    return service.get_leave_statistics(db, current_user.organization_id,
                                        employee_ids=ownership.visible_employee_ids(db, current_user))


# ── Leave Requests ─────────────────────────────────────────────────────────

@hr_router.get(
    "/leaves",
    response_model=list[LeaveRequestResponse] | Page[LeaveRequestResponse],
    summary="List leave requests",
)
def list_leave_requests(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
    status: Optional[RequestStatus] = Query(None, description="Filter by status"),
    leave_type: Optional[LeaveType] = Query(None, description="Filter by leave type"),
    start_date: Optional[date] = Query(None, description="Filter by start date"),
    end_date: Optional[date] = Query(None, description="Filter by end date"),
    department_id: Optional[int] = Query(None, description="Filter by department ID"),
    search: Optional[str] = Query(None, max_length=100, description="Employee name, code or department"),
    department_name: Optional[str] = Query(None, max_length=150, description="Exact department name"),
    decided: Optional[bool] = Query(None, description="true = only approved/rejected requests"),
):
    # HR and organization admins: everyone. A manager: themselves and their direct reports. Everyone else: themselves.
    employee_ids = ownership.scoped_employee_filter(db, current_user, employee_id)
    return service.get_leave_requests(db, current_user.organization_id, None, status, leave_type, start_date, end_date, department_id,
                                      page=page, per_page=per_page, search=search, department_name=department_name, decided=decided, employee_ids=employee_ids)


# ── Leave Type Configs ─────────────────────────────────────────────────────

@hr_router.get(
    "/leaves/type-configs",
    response_model=list[LeaveTypeConfigResponse],
    summary="List leave type configurations",
)
def list_leave_type_configs(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    return service.get_leave_type_configs(db, current_user.organization_id)


@hr_router.post(
    "/leaves/type-configs",
    response_model=LeaveTypeConfigResponse,
    summary="Create leave type configuration",
)
def create_leave_type_config(
    data: LeaveTypeConfigCreate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    return service.create_leave_type_config(db, data, current_user.organization_id, actor=current_user)


@hr_router.put(
    "/leaves/type-configs/{config_id}",
    response_model=LeaveTypeConfigResponse,
    summary="Update leave type configuration",
)
def update_leave_type_config(
    config_id: int,
    data: LeaveTypeConfigUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    return service.update_leave_type_config(db, config_id, data, current_user.organization_id, actor=current_user)


@hr_router.delete(
    "/leaves/type-configs/{config_id}",
    response_model=SuccessResponse,
    summary="Delete leave type configuration",
)
def delete_leave_type_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    service.delete_leave_type_config(db, config_id, current_user.organization_id, actor=current_user)
    return SuccessResponse(message="Leave type config deleted")


# ── Leave Balances ─────────────────────────────────────────────────────────

@hr_router.get(
    "/leaves/balance",
    response_model=list[LeaveBalanceResponse],
    summary="Get leave balances",
)
def list_leave_balances(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return service.get_leave_balances(db, current_user.organization_id,
                                      employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id))


@hr_router.put(
    "/leaves/balance/{balance_id}",
    response_model=LeaveBalanceResponse,
    summary="Update leave balance",
)
def update_leave_balance(
    balance_id: int,
    data: LeaveBalanceUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    return service.update_leave_balance(db, balance_id, data, current_user.organization_id)


@hr_router.post(
    "/leaves/balance/init",
    response_model=SuccessResponse,
    summary="Initialize leave balances for an employee",
)
def init_leave_balance(
    employee_id: int = Query(...),
    year: int = Query(...),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    ownership.get_org_employee_or_404(db, current_user.organization_id, employee_id)
    service.init_leave_balance(db, employee_id, current_user.organization_id, year)
    return SuccessResponse(message=f"Leave balances initialized for employee {employee_id}")


# ── Leave Settings ─────────────────────────────────────────────────────────

@hr_router.get(
    "/leaves/settings",
    response_model=LeaveSettingResponse,
    summary="Get leave settings",
)
def get_leave_settings(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    return service.get_leave_settings(db, current_user.organization_id)


@hr_router.put(
    "/leaves/settings",
    response_model=LeaveSettingResponse,
    summary="Update leave settings",
    dependencies=[Depends(require_entitlement("hr.leave.core"))],
)
def update_leave_settings(
    data: LeaveSettingUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    return service.update_leave_settings(db, current_user.organization_id, data, actor=current_user)


@hr_router.delete(
    "/leaves/settings",
    response_model=SuccessResponse,
    summary="Reset leave settings to defaults",
)
def reset_leave_settings(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_admin),
):
    service.reset_leave_settings(db, current_user.organization_id, actor=current_user)
    return SuccessResponse(message="Leave settings reset to defaults")


# ── Leave Request Dynamic Routes ───────────────────────────────────────────

@hr_router.get(
    "/leaves/{leave_id}",
    response_model=LeaveRequestResponse,
    summary="Get a single leave request",
)
def get_leave_request(
    leave_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    record = service.get_leave_request(db, leave_id, current_user.organization_id)
    _visible_leave_or_404(db, record, current_user, leave_id)
    return record


def _visible_leave_or_404(db, record, user, leave_id):
    """HR sees every leave request, a manager their own and their direct reports', everyone else only their own. Any other
    request looks like it does not exist."""
    if not ownership.can_see_employee(db, user, record.employee_id):
        raise NotFoundException("LeaveRequest", leave_id)


def _own_leave_or_refuse(db, leave_id, user):
    """The caller's own request, for the things a person may do to their own leave."""
    record = service.get_leave_request(db, leave_id, user.organization_id)
    _visible_leave_or_404(db, record, user, leave_id)
    if record.employee_id != user.id:
        raise ForbiddenException("You can approve or reject this request. Changing or deleting it is done by HR.")
    return record


@hr_router.put(
    "/leaves/{leave_id}",
    response_model=LeaveRequestResponse,
    summary="Update a leave request",
)
def update_leave_request(
    leave_id: int,
    data: LeaveRequestUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    if not ownership.is_admin(current_user):
        record = _own_leave_or_refuse(db, leave_id, current_user)
        changes = data.model_dump(exclude_unset=True)
        if set(changes) - {"status"} or changes.get("status") != RequestStatus.CANCELLED:
            raise BadRequestException("You can only withdraw your own request. Changes and approvals are done by HR.")
        return service.withdraw_leave_request(db, record, actor=current_user)
    return service.update_leave_request(db, leave_id, data, current_user.organization_id, actor=current_user)


@hr_router.delete(
    "/leaves/{leave_id}",
    response_model=SuccessResponse,
    summary="Delete a leave request",
)
def delete_leave_request(
    leave_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    if not ownership.is_admin(current_user):
        record = _own_leave_or_refuse(db, leave_id, current_user)
        if record.status not in (RequestStatus.PENDING, RequestStatus.IN_PROGRESS):
            raise BadRequestException("Only a request nobody has decided yet can be removed.")
    service.delete_leave_request(db, leave_id, current_user.organization_id, actor=current_user)
    return SuccessResponse(message="Leave request deleted")


@hr_router.put(
    "/leaves/{leave_id}/review",
    response_model=LeaveRequestResponse,
    summary="Review (approve/reject) a leave request",
)
def review_leave(
    leave_id: int,
    data: LeaveRequestUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    # HR decides anyone's leave; a manager decides for their direct reports only, and never for themselves.
    if not ownership.is_admin(current_user):
        if not ownership.is_manager(current_user):
            raise ForbiddenException("Only HR or the person's manager can decide a leave request.")
        record = service.get_leave_request(db, leave_id, current_user.organization_id)
        _visible_leave_or_404(db, record, current_user, leave_id)
        if record.employee_id == current_user.id:
            raise ForbiddenException("You cannot decide your own leave request. HR will review it.")
    result = service.review_leave_request(db, leave_id, data, current_user.organization_id, current_user.id)
    # Notify org admins about leave review decision
    try:
        status_label = (data.status or "reviewed").replace("_", " ").title()
        emp = db.query(Employee).filter(Employee.id == result.employee_id).first()
        emp_name = f"{emp.first_name} {emp.last_name}" if emp else f"Employee #{result.employee_id}"
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title=f"Leave Request {status_label}",
            message=f"{emp_name}'s leave request has been {status_label.lower()} by {current_user.first_name} {current_user.last_name}.",
            notification_type="leave",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


# ── Compensation Endpoints (Expanded) ─────────────────────────────────────────

@hr_router.get("/compensation/pay-grades", response_model=list[PayGradeResponse], summary="List pay grades")
def get_pay_grades(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_pay_grades(db, current_user.organization_id)

@hr_router.post("/compensation/pay-grades", response_model=PayGradeResponse, summary="Create pay grade", dependencies=[Depends(get_current_admin)])
def create_pay_grade(data: PayGradeCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_pay_grade(db, data, current_user.organization_id)

@hr_router.put("/compensation/pay-grades/{id}", response_model=PayGradeResponse, summary="Update pay grade", dependencies=[Depends(get_current_admin)])
def update_pay_grade(id: int, data: PayGradeUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_pay_grade(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/pay-grades/{id}", summary="Delete pay grade", dependencies=[Depends(get_current_admin)])
def delete_pay_grade(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_pay_grade(db, id, current_user.organization_id)
    return {"message": "Pay grade deleted successfully."}

@hr_router.get("/compensation/bands", response_model=list[CompensationBandResponse], summary="List bands")
def get_compensation_bands(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_compensation_bands(db, current_user.organization_id)

@hr_router.post("/compensation/bands", response_model=CompensationBandResponse, summary="Create band", dependencies=[Depends(get_current_admin)])
def create_compensation_band(data: CompensationBandCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_compensation_band(db, data, current_user.organization_id)

@hr_router.put("/compensation/bands/{id}", response_model=CompensationBandResponse, summary="Update band", dependencies=[Depends(get_current_admin)])
def update_compensation_band(id: int, data: CompensationBandUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_compensation_band(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/bands/{id}", summary="Delete band", dependencies=[Depends(get_current_admin)])
def delete_compensation_band(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_compensation_band(db, id, current_user.organization_id)
    return {"message": "Compensation band deleted successfully."}

@hr_router.get("/compensation/salary-components", response_model=list[SalaryComponentResponse], summary="List components")
def get_salary_components(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_salary_components(db, current_user.organization_id)

@hr_router.post("/compensation/salary-components", response_model=SalaryComponentResponse, summary="Create component", dependencies=[Depends(get_current_admin)])
def create_salary_component(data: SalaryComponentCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_salary_component(db, data, current_user.organization_id)

@hr_router.put("/compensation/salary-components/{id}", response_model=SalaryComponentResponse, summary="Update component", dependencies=[Depends(get_current_admin)])
def update_salary_component(id: int, data: SalaryComponentUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_salary_component(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/salary-components/{id}", summary="Delete component", dependencies=[Depends(get_current_admin)])
def delete_salary_component(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_salary_component(db, id, current_user.organization_id)
    return {"message": "Salary component deleted successfully."}

@hr_router.get("/compensation/salary-structures", response_model=list[SalaryStructureResponse], summary="List structures")
def get_salary_structures(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_salary_structures(db, current_user.organization_id)

@hr_router.post("/compensation/salary-structures", response_model=SalaryStructureResponse, summary="Create structure", dependencies=[Depends(get_current_admin)])
def create_salary_structure(data: SalaryStructureCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_salary_structure(db, data, current_user.organization_id)

@hr_router.put("/compensation/salary-structures/{id}", response_model=SalaryStructureResponse, summary="Update structure", dependencies=[Depends(get_current_admin)])
def update_salary_structure(id: int, data: SalaryStructureUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_salary_structure(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/salary-structures/{id}", summary="Delete structure", dependencies=[Depends(get_current_admin)])
def delete_salary_structure(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_salary_structure(db, id, current_user.organization_id)
    return {"message": "Salary structure deleted successfully."}

@hr_router.post("/compensation/salary-structures/{id}/components", response_model=StructureComponentResponse, summary="Add component to structure", dependencies=[Depends(get_current_admin)])
def add_structure_component(id: int, data: StructureComponentCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_structure_component(db, data, current_user.organization_id, structure_id=id)

@hr_router.get("/compensation/salary-structures/{id}/components", response_model=list[StructureComponentResponse], summary="Get structure components")
def get_structure_components(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_structure_components(db, id, current_user.organization_id)

@hr_router.delete("/compensation/salary-structures/{id}/components/{comp_id}", summary="Remove component from structure", dependencies=[Depends(get_current_admin)])
def delete_structure_component(id: int, comp_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_structure_component(db, comp_id, current_user.organization_id, structure_id=id)
    return {"message": "Structure component removed successfully."}

@hr_router.put("/compensation/salary-structures/{id}/components/{comp_id}", response_model=StructureComponentResponse, summary="Change a component's amount in a structure", dependencies=[Depends(get_current_admin)])
def update_structure_component(id: int, comp_id: int, data: StructureComponentUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_structure_component(db, id, comp_id, data, current_user.organization_id)



@hr_router.get("/compensation/revisions", response_model=list[SalaryRevisionResponse] | Page[SalaryRevisionResponse], summary="List salary revisions")
def get_salary_revisions(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_salary_revisions(db, current_user.organization_id, page=page, per_page=per_page)

@hr_router.post("/compensation/revisions", response_model=SalaryRevisionResponse, summary="Create salary revision", dependencies=[Depends(get_current_admin)])
def create_salary_revision(data: SalaryRevisionCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_salary_revision(db, data, current_user.organization_id)

@hr_router.put("/compensation/revisions/{id}", response_model=SalaryRevisionResponse, summary="Update salary revision", dependencies=[Depends(get_current_admin)])
def update_salary_revision(id: int, data: SalaryRevisionUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_salary_revision(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/revisions/{id}", summary="Delete salary revision", dependencies=[Depends(get_current_admin)])
def delete_salary_revision(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_salary_revision(db, id, current_user.organization_id)
    return {"message": f"Salary revision {id} deleted successfully."}

@hr_router.get("/compensation/allowances", response_model=list[AllowanceResponse], summary="List allowances")
def get_allowances(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_allowances(db, current_user.organization_id)

@hr_router.post("/compensation/allowances", response_model=AllowanceResponse, summary="Add allowance", dependencies=[Depends(get_current_admin)])
def create_allowance(data: AllowanceCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_allowance(db, data, current_user.organization_id)

@hr_router.put("/compensation/allowances/{id}", response_model=AllowanceResponse, summary="Update allowance", dependencies=[Depends(get_current_admin)])
def update_allowance(id: int, data: AllowanceUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_allowance(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/allowances/{id}", summary="Delete allowance", dependencies=[Depends(get_current_admin)])
def delete_allowance(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_allowance(db, id, current_user.organization_id)
    return {"message": "Allowance deleted successfully."}

@hr_router.get("/compensation/benefits", response_model=list[BenefitResponse], summary="List benefits")
def get_benefits(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_benefits(db, current_user.organization_id)

@hr_router.post("/compensation/benefits", response_model=BenefitResponse, summary="Add benefit", dependencies=[Depends(get_current_admin)])
def create_benefit(data: BenefitCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_benefit(db, data, current_user.organization_id)

@hr_router.put("/compensation/benefits/{id}", response_model=BenefitResponse, summary="Update benefit", dependencies=[Depends(get_current_admin)])
def update_benefit(id: int, data: BenefitUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_benefit(db, id, data, current_user.organization_id)

@hr_router.delete("/compensation/benefits/{id}", summary="Delete benefit", dependencies=[Depends(get_current_admin)])
def delete_benefit(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_benefit(db, id, current_user.organization_id)
    return {"message": "Benefit deleted successfully."}




@hr_router.post(
    "/compliance",
    response_model=ComplianceRecordResponse,
    summary="Create a compliance record",
    dependencies=[Depends(get_current_admin)],
)
def create_compliance_record(data: ComplianceRecordCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_compliance_record(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance",
    response_model=list[ComplianceRecordResponse],
    summary="List compliance records",
)
def list_compliance_records(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return service.get_compliance_records(db, organization_id=current_user.organization_id, employee_id=employee_id)


# ════════════════════════════════════════════════════════════════════════════════
# COMPLIANCE & RISK MANAGEMENT ENDPOINTS  (the "/comply" frontend)
#   GET  /hr/compliance/dashboard
#   GET  /hr/compliance/reports
#   CRUD /hr/compliance/policies
#   GET+POST /hr/compliance/acknowledgements
#   CRUD /hr/compliance/audits
#   GET+POST /hr/compliance/regulations
#   CRUD /hr/compliance/risks
#   CRUD /hr/compliance/violations
#   CRUD /hr/compliance/corrective-actions
# ════════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/compliance/dashboard",
    response_model=ComplianceDashboardResponse,
    summary="Compliance dashboard stats",
    tags=["📜 Compliance"],
)
def get_compliance_dashboard_endpoint(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_compliance_dashboard(db, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance/reports",
    response_model=list[ComplianceReportItem],
    summary="List downloadable compliance report exports",
    tags=["📜 Compliance"],
)
def list_compliance_reports_endpoint(_=Depends(get_current_admin)):
    return service.get_compliance_reports()


# --- Structural System Audits ---

@hr_router.get(
    "/compliance/audits",
    response_model=list[AuditResponse] | Page[AuditResponse],
    summary="List structural system audits",
    tags=["📜 Compliance"],
)
def list_audits_endpoint(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    status_filter: Optional[str] = Query(None, alias="status"),
):
    return service.get_audits(db, status=status_filter, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/compliance/audits",
    response_model=AuditResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an audit",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def create_audit_endpoint(data: AuditCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_audit(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance/audits/{audit_id}",
    response_model=AuditResponse,
    summary="Get an audit by ID",
    tags=["📜 Compliance"],
)
def get_audit_endpoint(audit_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_audit_by_id(db, audit_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/compliance/audits/{audit_id}",
    response_model=AuditResponse,
    summary="Update an audit",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def update_audit_endpoint(audit_id: int, data: AuditCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.update_audit(db, audit_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/compliance/audits/{audit_id}",
    response_model=SuccessResponse,
    summary="Delete an audit",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def delete_audit_endpoint(audit_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    service.delete_audit(db, audit_id, organization_id=current_user.organization_id)
    return {"message": f"Audit {audit_id} deleted successfully."}


# --- Statutory Frameworks ---

@hr_router.get(
    "/compliance/regulations",
    response_model=list[RegulatoryRequirementResponse] | Page[RegulatoryRequirementResponse],
    summary="List regulatory requirements",
    tags=["📜 Compliance"],
)
def list_regulations_endpoint(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_regulatory_requirements(db, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/compliance/regulations",
    response_model=RegulatoryRequirementResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a regulatory requirement",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def create_regulation_endpoint(data: RegulatoryRequirementCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_regulatory_requirement(db, data, organization_id=current_user.organization_id)


# --- Risk Assessments ---

@hr_router.get(
    "/compliance/risks",
    response_model=list[RiskResponse] | Page[RiskResponse],
    summary="List risk assessments",
    tags=["📜 Compliance"],
)
def list_risks_endpoint(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    status_filter: Optional[str] = Query(None, alias="status"),
):
    return service.get_risk_assessments(db, status=status_filter, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/compliance/risks",
    response_model=RiskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a risk assessment",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def create_risk_endpoint(data: RiskCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_risk_assessment(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance/risks/{risk_id}",
    response_model=RiskResponse,
    summary="Get a risk assessment by ID",
    tags=["📜 Compliance"],
)
def get_risk_endpoint(risk_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_risk_assessment_by_id(db, risk_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/compliance/risks/{risk_id}",
    response_model=RiskResponse,
    summary="Update a risk assessment",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def update_risk_endpoint(risk_id: int, data: RiskCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.update_risk_assessment(db, risk_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/compliance/risks/{risk_id}",
    response_model=SuccessResponse,
    summary="Delete a risk assessment",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def delete_risk_endpoint(risk_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    service.delete_risk_assessment(db, risk_id, organization_id=current_user.organization_id)
    return {"message": f"Risk assessment {risk_id} deleted successfully."}


# --- Violations & Breaches ---

@hr_router.get(
    "/compliance/violations",
    response_model=list[ViolationResponse] | Page[ViolationResponse],
    summary="List compliance violations",
    tags=["📜 Compliance"],
)
def list_violations_endpoint(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    status_filter: Optional[str] = Query(None, alias="status"),
    severity: Optional[str] = Query(None),
):
    return service.get_compliance_violations(db, status=status_filter, severity=severity, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/compliance/violations",
    response_model=ViolationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report a compliance violation",
    tags=["📜 Compliance"],
)
def create_violation_endpoint(data: ViolationCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_compliance_violation(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance/violations/{violation_id}",
    response_model=ViolationResponse,
    summary="Get a violation by ID",
    tags=["📜 Compliance"],
)
def get_violation_endpoint(violation_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_compliance_violation_by_id(db, violation_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/compliance/violations/{violation_id}",
    response_model=ViolationResponse,
    summary="Update a violation",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def update_violation_endpoint(violation_id: int, data: ViolationCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.update_compliance_violation(db, violation_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/compliance/violations/{violation_id}",
    response_model=SuccessResponse,
    summary="Delete a violation",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def delete_violation_endpoint(violation_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    service.delete_compliance_violation(db, violation_id, organization_id=current_user.organization_id)
    return {"message": f"Violation {violation_id} deleted successfully."}


# --- Corrective Remediation Actions ---

@hr_router.get(
    "/compliance/corrective-actions",
    response_model=list[CorrectiveActionResponse] | Page[CorrectiveActionResponse],
    summary="List corrective actions",
    tags=["📜 Compliance"],
)
def list_corrective_actions_endpoint(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    violation_id: Optional[int] = Query(None),
    assigned_to: Optional[str] = Query(None),
):
    return service.get_corrective_actions(db, violation_id=violation_id, assigned_to=assigned_to, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/compliance/corrective-actions",
    response_model=CorrectiveActionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a corrective action",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def create_corrective_action_endpoint(data: CorrectiveActionCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.create_corrective_action(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/compliance/corrective-actions/{action_id}",
    response_model=CorrectiveActionResponse,
    summary="Get a corrective action by ID",
    tags=["📜 Compliance"],
)
def get_corrective_action_endpoint(action_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_corrective_action_by_id(db, action_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/compliance/corrective-actions/{action_id}",
    response_model=CorrectiveActionResponse,
    summary="Update a corrective action",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def update_corrective_action_endpoint(action_id: int, data: CorrectiveActionCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.update_corrective_action(db, action_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/compliance/corrective-actions/{action_id}",
    response_model=SuccessResponse,
    summary="Delete a corrective action",
    tags=["📜 Compliance"],
    dependencies=[Depends(get_current_admin)],
)
def delete_corrective_action_endpoint(action_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    service.delete_corrective_action(db, action_id, organization_id=current_user.organization_id)
    return {"message": f"Corrective action {action_id} deleted successfully."}


@hr_router.post(
    "/engagement",
    response_model=EngagementSurveyResponse,
    summary="Submit an engagement survey",
)
def create_engagement_survey(data: EngagementSurveyCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    data = data.model_copy(update={"employee_id": ownership.on_behalf_employee_id(current_user, data.employee_id)})
    ownership.get_org_employee_or_404(db, current_user.organization_id, data.employee_id)
    return service.create_engagement_survey(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/engagement",
    response_model=list[EngagementSurveyResponse] | Page[EngagementSurveyResponse],
    summary="List engagement surveys",
)
def list_engagement_surveys(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return service.get_engagement_surveys(db, organization_id=current_user.organization_id,
                                          employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id), page=page, per_page=per_page)


@hr_router.post(
    "/ess",
    response_model=EssRequestResponse,
    summary="Create an ESS request",
)
def create_ess_request(data: EssRequestCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    data = data.model_copy(update={"employee_id": ownership.on_behalf_employee_id(current_user, data.employee_id)})
    ownership.get_org_employee_or_404(db, current_user.organization_id, data.employee_id)
    return service.create_ess_request(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/ess",
    response_model=list[EssRequestResponse] | Page[EssRequestResponse],
    summary="List ESS requests",
)
def list_ess_requests(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return service.get_ess_requests(db, organization_id=current_user.organization_id,
                                    employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id), page=page, per_page=per_page)


@hr_router.put(
    "/ess/{request_id}",
    response_model=EssRequestResponse,
    summary="Update an ESS request",
)
def update_ess_request(
    request_id: int,
    data: EssRequestUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_ess_request(db, request_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/ess/{request_id}",
    response_model=SuccessResponse,
    summary="Delete an ESS request",
)
def delete_ess_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service.delete_ess_request(db, request_id, organization_id=current_user.organization_id,
                               owner_id=None if ownership.is_admin(current_user) else current_user.id)
    return {"message": f"ESS request {request_id} deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# ONBOARDING MODULE — Production-Ready Endpoints
# ════════════════════════════════════════════════════════════════════════════

# ── New Hires ──────────────────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/new-hires",
    response_model=list[OnboardingNewHireResponse] | Page[OnboardingNewHireResponse],
    summary="List all new hires",
)
def list_new_hires(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    accepted_offer_only: bool = Query(False, description="Only candidates linked to an accepted recruitment offer"),
):
    return service.get_new_hires(db, search=search, status=status, organization_id=current_user.organization_id,
                                 page=page, per_page=per_page, accepted_offer_only=accepted_offer_only)


@hr_router.post(
    "/onboarding/new-hires",
    response_model=OnboardingNewHireResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new hire record",
    dependencies=[Depends(require_entitlement("hr.onboarding.core"))],
)
def create_new_hire(data: OnboardingNewHireCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_new_hire(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/new-hires/{new_hire_id}",
    response_model=OnboardingNewHireResponse,
    summary="Get a single new hire by ID",
)
def get_new_hire(new_hire_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/new-hires/{new_hire_id}",
    response_model=OnboardingNewHireResponse,
    summary="Update a new hire record",
)
def update_new_hire(new_hire_id: int, data: OnboardingNewHireUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_new_hire(db, new_hire_id, data, organization_id=current_user.organization_id, actor=current_user)["new_hire"]


@hr_router.delete(
    "/onboarding/new-hires/{new_hire_id}",
    response_model=SuccessResponse,
    summary="Soft-delete a new hire record",
)
def delete_new_hire(new_hire_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_new_hire(db, new_hire_id, organization_id=current_user.organization_id)
    return {"message": f"New hire {new_hire_id} deleted successfully."}


# ── Legacy alias endpoints (kept for backward compatibility) ────────────────

@hr_router.post(
    "/onboarding/records",
    response_model=OnboardingNewHireResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an onboarding record (alias)",
)
def create_onboarding_record(data: OnboardingNewHireCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_new_hire(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/records",
    response_model=list[OnboardingNewHireResponse] | Page[OnboardingNewHireResponse],
    summary="List onboarding records (alias)",
)
def list_onboarding_records(
    page: Optional[int] = Query(None, ge=1, description="Page number (omit for the full list)"),
    per_page: Optional[int] = Query(None, ge=1, le=200, description="Rows per page"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    accepted_offer_only: bool = Query(False, description="Only candidates linked to an accepted recruitment offer"),
):
    return service.get_new_hires(db, search=search, status=status, organization_id=current_user.organization_id,
                                 page=page, per_page=per_page, accepted_offer_only=accepted_offer_only)


@hr_router.get(
    "/onboarding/records/{record_id}",
    response_model=OnboardingNewHireResponse,
    summary="Get onboarding record by ID (alias)",
)
def get_onboarding_record(record_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_new_hire_by_id(db, record_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/records/{record_id}",
    response_model=OnboardingNewHireResponse,
    summary="Update onboarding record (alias)",
)
def update_onboarding_record(record_id: int, data: OnboardingNewHireUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_new_hire(db, record_id, data, organization_id=current_user.organization_id, actor=current_user)["new_hire"]


@hr_router.delete(
    "/onboarding/records/{record_id}",
    response_model=SuccessResponse,
    summary="Delete onboarding record (alias)",
)
def delete_onboarding_record(record_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_new_hire(db, record_id, organization_id=current_user.organization_id)
    return {"message": f"Onboarding record {record_id} deleted successfully."}


# ── Pre-boarding / Tasks ───────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/preboarding-tasks",
    response_model=list[OnboardingPreboardingTaskResponse] | Page[OnboardingPreboardingTaskResponse],
    summary="List pre-boarding tasks",
)
def list_preboarding_tasks(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    new_hire_id: Optional[int] = Query(None),
    employee_id: Optional[int] = Query(None),
):
    return service.get_preboarding_tasks(db, new_hire_id=new_hire_id, employee_id=employee_id, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/onboarding/preboarding-tasks",
    response_model=OnboardingPreboardingTaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a pre-boarding task",
)
def create_preboarding_task(data: OnboardingPreboardingTaskCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_preboarding_task(db, data, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/preboarding-tasks/{task_id}",
    response_model=OnboardingPreboardingTaskResponse,
    summary="Update a pre-boarding task",
)
def update_preboarding_task(task_id: int, data: OnboardingPreboardingTaskUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_preboarding_task(db, task_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/onboarding/preboarding-tasks/{task_id}",
    response_model=SuccessResponse,
    summary="Delete a pre-boarding task",
)
def delete_preboarding_task(task_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_preboarding_task(db, task_id, organization_id=current_user.organization_id)
    return {"message": f"Task {task_id} deleted successfully."}

# ── Checklist Templates ────────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/checklist-templates",
    response_model=list[OnboardingChecklistResponse],
    summary="List checklist templates",
)
def list_checklist_templates(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    category: Optional[str] = Query(None),
):
    return service.get_checklists(db, is_template=True, category=category, organization_id=current_user.organization_id)


@hr_router.post(
    "/onboarding/checklist-templates",
    response_model=OnboardingChecklistResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a checklist template",
)
def create_checklist_template(data: OnboardingChecklistCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_checklist(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/checklist-templates/{checklist_id}",
    response_model=OnboardingChecklistResponse,
    summary="Get a checklist template by ID",
)
def get_checklist_template(checklist_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    checklists = service.get_checklists(db, is_template=True, organization_id=current_user.organization_id)
    checklist = next((c for c in checklists if c.id == checklist_id), None)
    if not checklist:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("OnboardingChecklist", checklist_id)
    return checklist


@hr_router.put(
    "/onboarding/checklist-templates/{checklist_id}",
    response_model=OnboardingChecklistResponse,
    summary="Update a checklist template",
)
def update_checklist_template(checklist_id: int, data: OnboardingChecklistUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    checklist = service.update_checklist(db, checklist_id, data, organization_id=current_user.organization_id, template=True)
    if data.items is not None:
        checklist = service.update_checklist_items(db, checklist_id, [item.model_dump() for item in data.items], organization_id=current_user.organization_id)
    return checklist


@hr_router.delete(
    "/onboarding/checklist-templates/{checklist_id}",
    response_model=SuccessResponse,
    summary="Delete a checklist template",
)
def delete_checklist_template(checklist_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_checklist(db, checklist_id, organization_id=current_user.organization_id)
    return {"message": f"Checklist template {checklist_id} deleted successfully."}


# ── Checklist Assignments ──────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/checklist-assignments",
    response_model=list[OnboardingChecklistResponse] | Page[OnboardingChecklistResponse],
    summary="List checklist assignments for a new hire",
)
def list_checklist_assignments(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    onboarding_record_id: Optional[int] = Query(None),
):
    return service.get_checklists(db, is_template=False, new_hire_id=onboarding_record_id, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/onboarding/checklist-assignments",
    response_model=OnboardingChecklistResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assign a checklist template to a new hire",
)
def assign_checklist(data: OnboardingChecklistAssignmentCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.assign_checklist_template(db, data.onboarding_record_id, data.template_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/checklist-assignments/{checklist_id}",
    response_model=OnboardingChecklistResponse,
    summary="Update a checklist assignment (mark items complete etc.)",
)
def update_checklist_assignment(checklist_id: int, data: OnboardingChecklistUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    checklist = service.update_checklist(db, checklist_id, data, organization_id=current_user.organization_id, template=False)
    if data.items is not None:
        checklist = service.update_checklist_items(db, checklist_id, [item.model_dump() for item in data.items], organization_id=current_user.organization_id)
    return checklist


@hr_router.delete(
    "/onboarding/checklist-assignments/{checklist_id}",
    response_model=SuccessResponse,
    summary="Remove a checklist assignment",
)
def delete_checklist_assignment(checklist_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_checklist(db, checklist_id, organization_id=current_user.organization_id)
    return {"message": f"Checklist assignment {checklist_id} removed."}


# ── Orientation Sessions ───────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/orientation-sessions",
    response_model=list[OnboardingOrientationResponse] | Page[OnboardingOrientationResponse],
    summary="List orientation sessions",
)
def list_orientation_sessions(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_orientations(db, organization_id=current_user.organization_id, page=page, per_page=per_page)


@hr_router.post(
    "/onboarding/orientation-sessions",
    response_model=OnboardingOrientationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an orientation session",
)
def create_orientation_session(data: OnboardingOrientationCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_orientation(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/orientation-sessions/{session_id}",
    response_model=OnboardingOrientationResponse,
    summary="Get an orientation session by ID",
)
def get_orientation_session(session_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    sessions = service.get_orientations(db, organization_id=current_user.organization_id)
    session = next((s for s in sessions if s.id == session_id), None)
    if not session:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("OnboardingOrientation", session_id)
    return session


@hr_router.put(
    "/onboarding/orientation-sessions/{session_id}",
    response_model=OnboardingOrientationResponse,
    summary="Update an orientation session",
)
def update_orientation_session(session_id: int, data: OnboardingOrientationUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_orientation(db, session_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/onboarding/orientation-sessions/{session_id}",
    response_model=SuccessResponse,
    summary="Delete an orientation session",
)
def delete_orientation_session(session_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_orientation(db, session_id, organization_id=current_user.organization_id)
    return {"message": f"Orientation session {session_id} deleted."}


# ── Orientation Attendees ──────────────────────────────────────────────────

@hr_router.get(
    "/onboarding/orientation-attendees",
    response_model=list[OnboardingOrientationAttendeeResponse],
    summary="List orientation attendees",
)
def list_orientation_attendees(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    session_id: Optional[int] = Query(None),
    onboarding_record_id: Optional[int] = Query(None),
):
    return service.get_orientation_attendees(db, session_id=session_id, new_hire_id=onboarding_record_id, organization_id=current_user.organization_id)


@hr_router.post(
    "/onboarding/orientation-attendees",
    response_model=OnboardingOrientationAttendeeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an attendee to an orientation session",
)
def add_orientation_attendee(data: OnboardingOrientationAttendeeCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.add_orientation_attendee(db, data, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/orientation-attendees/{attendee_id}",
    response_model=OnboardingOrientationAttendeeResponse,
    summary="Update orientation attendee status",
)
def update_orientation_attendee(attendee_id: int, data: OnboardingOrientationAttendeeUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_orientation_attendee(db, attendee_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/onboarding/orientation-attendees/{attendee_id}",
    response_model=SuccessResponse,
    summary="Remove an orientation attendee",
)
def remove_orientation_attendee(attendee_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.remove_orientation_attendee(db, attendee_id, organization_id=current_user.organization_id)
    return {"message": f"Attendee {attendee_id} removed."}


# ── Onboarding Documents ────────────────────────────────────────────────────

_ONBOARDING_DOC_UPLOAD_DIR = os.environ.get(
    "ONBOARDING_DOC_UPLOAD_DIR",
    os.path.join(os.environ.get("UPLOAD_BASE_DIR", "/tmp/uploads"), "onboarding_documents"),
)


@hr_router.get(
    "/onboarding/documents",
    response_model=list[OnboardingDocumentResponse],
    summary="List onboarding documents",
    description="Returns onboarding documents, optionally filtered by onboarding_record_id or category.",
)
def list_onboarding_documents(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    onboarding_record_id: Optional[int] = Query(None, description="Filter by onboarding record ID"),
    category: Optional[str] = Query(None, description="Filter by document category"),
    hire_id: Optional[int] = Query(None, description="Filter by new hire (same as onboarding_record_id)"),
    status: Optional[Literal["requested", "pending", "approved", "rejected"]] = Query(None, description="Filter by status"),
    type: Optional[str] = Query(None, description="Filter by document category (type)"),
):
    return service.get_onboarding_documents(db, onboarding_record_id=hire_id or onboarding_record_id, category=type or category,
                                            status=status, organization_id=current_user.organization_id)


ONBOARDING_DOC_CATEGORIES = ("id_proof", "offer_letter", "nda", "education_certificates", "experience_letters", "bank_details", "other")


def _field_problems(**problems: str) -> HTTPException:
    """A 422 in the same shape as a validation error, so the page can show each message next to its own field."""
    return HTTPException(status_code=422, detail=[{"loc": ["body", field], "msg": f"Value error, {msg}", "type": "value_error"} for field, msg in problems.items()])


@hr_router.post(
    "/onboarding/documents",
    response_model=OnboardingDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload an onboarding document",
    description="Accepts multipart/form-data with file, title, category, and optional onboarding_record_id.",
)
def upload_onboarding_document(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    file: Optional[UploadFile] = File(None, description="The document file"),
    title: str = Form("", description="Document title"),
    category: str = Form("", description="Document category"),
    onboarding_record_id: Optional[str] = Form(None),
):
    problems = {}
    title = " ".join((title or "").split())
    category = (category or "").strip()
    if not title:
        problems["title"] = "Title is required."
    elif len(title) > 200:
        problems["title"] = "Title can be at most 200 characters."
    if not category:
        problems["category"] = "Category is required."
    else:
        from app.modules.hr import onboarding_org_settings as OS
        if category not in ONBOARDING_DOC_CATEGORIES and category not in OS.active_keys(db, current_user.organization_id):
            problems["category"] = "Choose one of the listed categories."
    if file is None or not (file.filename or "").strip():
        problems["file"] = "Choose a file to upload."
    record_id = None
    if onboarding_record_id not in (None, ""):
        try:
            record_id = int(onboarding_record_id)
        except ValueError:
            problems["onboarding_record_id"] = "Choose a valid onboarding record."
    if problems:
        raise _field_problems(**problems)

    if record_id is not None:
        exists = db.query(OnboardingNewHire.id).filter(
            OnboardingNewHire.id == record_id, OnboardingNewHire.is_deleted == False,
            OnboardingNewHire.organization_id == current_user.organization_id,
        ).first()
        if not exists:
            raise _field_problems(onboarding_record_id="The selected onboarding record was not found.")

    try:
        _validate_upload_file(file)
    except HTTPException as exc:
        raise _field_problems(file=str(exc.detail))
    contents = file.file.read()
    if not contents:
        raise _field_problems(file="The selected file is empty.")
    if len(contents) > MAX_FILE_SIZE_BYTES:
        raise _field_problems(file=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")
    if record_id is not None and category in ("offer_letter", "nda"):
        # a template uploaded as this hire's own letter would reach them with its blanks unfilled
        from app.modules.hr.docs_setup import unfilled_template_blanks
        blanks = unfilled_template_blanks(contents, file.filename or "")
        if blanks:
            raise _field_problems(file=(
                f"This file still has blanks to fill in ({', '.join(blanks)}). Fill them in before uploading, or add the "
                "template under Onboarding › Settings › Set up docs so each new hire's copy is filled in from their record."))
    os.makedirs(_ONBOARDING_DOC_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    from app.core.privacy.files import tenant_upload_path
    file_path = tenant_upload_path(_ONBOARDING_DOC_UPLOAD_DIR, current_user.organization_id, unique_name)   # filed under the tenant (C05)
    with open(file_path, "wb") as fh:
        fh.write(contents)
    if record_id is not None:
        waiting = db.query(OnboardingDocument).filter(
            OnboardingDocument.onboarding_new_hire_id == record_id, OnboardingDocument.category == category,
            OnboardingDocument.status.in_(["requested", "rejected"]), OnboardingDocument.is_deleted == False,
            OnboardingDocument.organization_id == current_user.organization_id).first()
        if waiting is not None:
            waiting.file_path, waiting.status, waiting.rejection_reason, waiting.title = file_path, "pending", None, title
            db.commit()
            return service.get_onboarding_document_by_id(db, waiting.id, organization_id=current_user.organization_id)
    doc = service.create_onboarding_document(
        db=db,
        title=title,
        category=category,
        file_path=file_path,
        onboarding_new_hire_id=record_id,
        organization_id=current_user.organization_id,
    )
    # Notify org admins about onboarding document upload
    try:
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title="Onboarding Document Uploaded",
            message=f'Onboarding document "{title}" ({category}) has been uploaded by {current_user.first_name} {current_user.last_name}.',
            notification_type="onboarding",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return doc


@hr_router.get(
    "/onboarding/documents/{document_id}/file",
    summary="Download an onboarding document's file",
)
def get_onboarding_document_file(
    document_id: int,
    download: bool = Query(False, description="Send as an attachment instead of inline"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    from app.modules.hr import onboarding_submissions
    return onboarding_submissions.file_response(db, _onboarding_doc_row(db, document_id, current_user), download=download)


def _onboarding_doc_row(db, document_id: int, user) -> OnboardingDocument:
    doc = db.query(OnboardingDocument).filter(OnboardingDocument.id == document_id, OnboardingDocument.is_deleted == False,  # noqa: E712
                                              OnboardingDocument.organization_id == user.organization_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Onboarding document not found.")
    return doc


@hr_router.get(
    "/onboarding/documents/{document_id}/detail",
    summary="One onboarding document with its answers, signature / acknowledgement evidence and version history",
)
def get_onboarding_document_detail(
    document_id: int,
    reveal: bool = Query(False, description="Unmasked financial values (finance / payroll or organisation admins only)"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    from app.modules.hr import onboarding_submissions
    doc = _onboarding_doc_row(db, document_id, current_user)
    item = service.get_onboarding_document_by_id(db, document_id, organization_id=current_user.organization_id)
    return onboarding_submissions.detail(db, current_user, doc, item, reveal=reveal)


@hr_router.post(
    "/onboarding/documents/{document_id}/review",
    response_model=OnboardingDocumentResponse,
    summary="Approve or reject (with a reason) a submitted onboarding document",
)
def review_onboarding_document(
    document_id: int,
    data: OnboardingDocumentReview,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    from app.modules.hr import onboarding_submissions
    if data.decision == "reject" and not (data.reason or "").strip():
        raise _field_problems(reason="Enter a reason for rejecting this document.")
    onboarding_submissions.review(db, current_user, _onboarding_doc_row(db, document_id, current_user), data.decision, data.reason)
    return service.get_onboarding_document_by_id(db, document_id, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/new-hires/{hire_id}/documents.zip",
    summary="Every available onboarding file of one new hire, as one ZIP",
)
def onboarding_hire_documents_zip(hire_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_submissions as S
    hire = service.get_new_hire_by_id(db, hire_id, organization_id=current_user.organization_id)
    return S.zip_response(db, S.hire_documents(db, hire), S.hire_zip_name(hire))


@hr_router.post(
    "/onboarding/submissions/backfill",
    summary="Re-sync submitted documents and their checklists (idempotent; one tenant)",
)
def backfill_onboarding_submissions(data: Optional[dict] = Body(default=None), db: Session = Depends(get_db),
                                    current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_submissions as S
    requested = (data or {}).get("organization_id")
    if requested is not None and int(requested) != current_user.organization_id:
        raise HTTPException(403, "You can only backfill your own organisation.")
    return S.backfill(db, current_user.organization_id)


@hr_router.get(
    "/onboarding/documents/{document_id}",
    response_model=OnboardingDocumentResponse,
    summary="Get an onboarding document by ID",
)
def get_onboarding_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_onboarding_document_by_id(db, document_id, organization_id=current_user.organization_id)


@hr_router.put(
    "/onboarding/documents/{document_id}",
    response_model=OnboardingDocumentResponse,
    summary="Update an onboarding document (status, title, category, etc.)",
)
def update_onboarding_document(
    document_id: int,
    data: OnboardingDocumentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_onboarding_document(db, document_id, data, organization_id=current_user.organization_id, actor=current_user)


@hr_router.delete(
    "/onboarding/documents/{document_id}",
    response_model=SuccessResponse,
    summary="Soft-delete an onboarding document",
)
def delete_onboarding_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    service.delete_onboarding_document(db, document_id, organization_id=current_user.organization_id)
    return {"message": f"Onboarding document {document_id} deleted successfully."}


# ── Activities, Dashboard & Analytics ─────────────────────────────────────

@hr_router.get(
    "/onboarding/activities",
    response_model=list[OnboardingActivityResponse],
    summary="List onboarding activity log",
)
def list_onboarding_activities(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    limit: int = Query(50, ge=1, le=200),
):
    return service.get_onboarding_activities(db, limit, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/dashboard",
    response_model=OnboardingDashboardResponse,
    summary="Get onboarding dashboard overview",
)
def onboarding_dashboard(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_onboarding_dashboard(db, organization_id=current_user.organization_id)


@hr_router.get(
    "/onboarding/analytics",
    response_model=OnboardingAnalyticsResponse,
    summary="Get onboarding analytics summary",
)
def onboarding_analytics(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_onboarding_analytics(db, organization_id=current_user.organization_id)


# ── Reports ───────────────────────────────────────────────────────────────

@hr_router.get("/onboarding/reports/joining", summary="Joining report")
def onboarding_joining_report(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from datetime import date as ddate
    from collections import defaultdict
    hires = [r for r in service.get_new_hires(db, organization_id=current_user.organization_id) if r.status != "cancelled"]
    today = ddate.today()
    quarter = (today.month - 1) // 3
    this_month = [r for r in hires if r.joining_date and (r.joining_date.year, r.joining_date.month) == (today.year, today.month)]
    this_quarter = [r for r in hires if r.joining_date and r.joining_date.year == today.year and (r.joining_date.month - 1) // 3 == quarter]
    monthly: dict = defaultdict(int)
    for r in hires:
        if r.joining_date:
            monthly[(r.joining_date.year, r.joining_date.month)] += 1
    monthly_trend = [{"month": ddate(y, m, 1).strftime("%b %Y"), "count": monthly[(y, m)]} for (y, m) in sorted(monthly)]
    spans = [max((r.completed_at.date() - r.joining_date).days, 0) for r in hires if r.joining_date and r.completed_at]
    return {
        "totalJoiners": len(hires),
        "thisMonth": len(this_month),
        "thisQuarter": len(this_quarter),
        "completed": sum(r.status == "completed" for r in hires),
        "avgDaysToOnboard": round(sum(spans) / len(spans), 1) if spans else 0,
        "avgDaysMeasured": len(spans),
        "monthlyTrend": monthly_trend,
    }


# ── Settings, pre-onboarding link, document requests, progress ────────────

@hr_router.get("/onboarding/settings", response_model=OnboardingSettingsResponse, summary="Onboarding settings")
def get_onboarding_settings(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    return onboarding_flow.get_settings(db, current_user.organization_id)


@hr_router.put("/onboarding/settings", response_model=OnboardingSettingsResponse, summary="Save onboarding settings")
def save_onboarding_settings(data: OnboardingSettingsUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    return onboarding_flow.update_settings(db, current_user.organization_id, data.model_dump(exclude_unset=True))


@hr_router.post("/onboarding/settings/reset", summary="Clear all onboarding settings and start from fresh defaults")
def reset_onboarding_settings(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.doc_templates import access
    from app.modules.hr import onboarding_reset
    # It also removes who may see bank details and every checklist template: an organisation admin's decision, recorded.
    access.require_org_admin(current_user)
    return onboarding_reset.reset(db, current_user.organization_id, actor=current_user)


def _welcome_preview(db: Session, current_user, data) -> tuple[str, dict]:
    """The offer-accepted e-mail as a new hire would get it, from the message typed in Settings (sample hire values,
    this organisation's own name and HR contact)."""
    from app.modules.hr import onboarding_flow
    from app.modules.hr import welcome_message as WM
    WM.validate_message(data.welcome_message)
    WM.validate_signature(data.welcome_signature)
    org_id = current_user.organization_id
    settings = onboarding_flow.get_settings(db, org_id)
    company = onboarding_flow._org_name(db, org_id)
    text = data.welcome_message if (data.welcome_message or "").strip() else WM.DEFAULT_WELCOME_MESSAGE
    rendered = WM.render(text, {**WM.SAMPLE_VALUES, "company_name": company})
    signature = (data.welcome_signature or "").strip() or WM.DEFAULT_WELCOME_SIGNATURE
    hr_name, hr_email = onboarding_flow._hr_contact(db, org_id)
    auto = settings.auto_send_portal_invite if data.auto_send_portal_invite is None else data.auto_send_portal_invite
    # the link lasts what "Link valid for" says (typed, not yet saved, or saved), not a fixed 30 days
    days = int(data.portal_link_days or settings.portal_link_days or 30)
    portal = f"{onboarding_flow.app_base() or 'https://app.zoikohr.com'}/onboarding-portal/sample-link"
    ctx = {
        "first_name": WM.SAMPLE_VALUES["employee_first_name"], "organization_name": company,
        "position": WM.SAMPLE_VALUES["position"], "start_date_display": WM.SAMPLE_VALUES["start_date"],
        "manager_name": WM.SAMPLE_VALUES["manager_name"], "accepted_on_display": f"{date.today().day} {date.today():%B %Y}",
        "portal_url": portal if auto else None, "expires_display": f"{days} days from today" if auto else None,
        "signed_letter_in_portal": True, "welcome_blocks": rendered["blocks"], "welcome_signature": signature,
        "next_steps": [{"title": "Confirm your personal details", "detail": "Check your contact details, address and emergency contact."},
                       {"title": "Upload 2 documents", "detail": "ID proof, Bank details"}],
        "hr_contact_name": hr_name, "hr_contact_email": hr_email, "documents": [],
    }
    return company, {**ctx, "rendered": rendered}


@hr_router.post("/onboarding/settings/welcome-preview", summary="Preview the offer-accepted welcome e-mail and portal message")
def preview_welcome_message(data: OnboardingWelcomePreview, db: Session = Depends(get_db),
                            current_user=Depends(get_current_admin)):
    from app.services import email_service
    company, ctx = _welcome_preview(db, current_user, data)
    rendered = ctx.pop("rendered")
    first = ctx["first_name"]
    mail = email_service.render_email("offer_accepted_welcome.html", {
        **ctx, "subject": f"Offer accepted — welcome to {email_service._subject_safe(company)}, {first}",
        "support_email": ctx["hr_contact_email"]}, organization_id=current_user.organization_id, db=db)
    return {"subject": mail.subject, "email_html": mail.html, "email_text": mail.text,
            "blocks": rendered["blocks"], "html": rendered["html"], "text": rendered["text"], "signature": ctx["welcome_signature"]}


@hr_router.post("/onboarding/settings/welcome-test", summary="Send yourself a test offer-accepted welcome e-mail")
def send_test_welcome_message(data: OnboardingWelcomePreview, db: Session = Depends(get_db),
                              current_user=Depends(get_current_admin)):
    from app.services import email_service
    to = getattr(current_user, "work_email", None) or getattr(current_user, "email", None)
    if not to:
        raise HTTPException(status_code=400, detail="Your account has no e-mail address to send the test to.")
    _company, ctx = _welcome_preview(db, current_user, data)
    ctx.pop("rendered")
    errors: list = []
    ok = email_service.send_offer_accepted_welcome(
        to, ctx["first_name"], ctx["organization_name"], ctx["position"], start_date_display=ctx["start_date_display"],
        manager_name=ctx["manager_name"], accepted_on_display=ctx["accepted_on_display"], portal_url=ctx["portal_url"],
        expires_display=ctx["expires_display"], signed_letter_in_portal=True, welcome_blocks=ctx["welcome_blocks"],
        welcome_signature=ctx["welcome_signature"], next_steps=ctx["next_steps"], hr_contact_name=ctx["hr_contact_name"],
        hr_contact_email=ctx["hr_contact_email"], db=db, organization_id=current_user.organization_id, error_out=errors)
    if not ok:
        raise HTTPException(status_code=502, detail="The test e-mail could not be sent. Check the e-mail configuration.")
    return {"sent": True, "to": to}


@hr_router.post("/onboarding/new-hires/{new_hire_id}/portal-invite", summary="Email the new hire their pre-onboarding link (a new link replaces the old one)")
def send_portal_invite(new_hire_id: int, confirm_past_start: bool = False, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    hire = service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)
    if not confirm_past_start and hire.status in onboarding_flow.ACTIVE_STATUSES:
        onboarding_flow.check_start_not_passed(hire)
    out = onboarding_flow.issue_portal_link(db, hire, send=True)
    return {"email_sent": out["email_sent"], "expires_at": out["expires_at"], "url": out["url"]}


@hr_router.delete("/onboarding/new-hires/{new_hire_id}/portal-invite", summary="Revoke the new hire's pre-onboarding link (e.g. sent to the wrong address)")
def revoke_portal_invite(new_hire_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    hire = service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)
    onboarding_flow.revoke_portal_link(db, hire)
    return {"revoked": True}


@hr_router.post("/onboarding/new-hires/{new_hire_id}/document-requests", response_model=list[OnboardingDocumentResponse],
                summary="Ask the new hire for documents (they upload them on their pre-onboarding page)")
def request_onboarding_documents(new_hire_id: int, data: OnboardingDocumentRequest, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    hire = service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)
    if hire.status not in onboarding_flow.ACTIVE_STATUSES:
        raise HTTPException(status_code=400, detail="Documents can only be requested while onboarding is active.")
    created = onboarding_flow.request_documents(db, hire, data.categories, notify=False)
    if created:
        onboarding_flow.notify_document_request(db, hire, [{"title": d.title, "note": "Requested"} for d in created])
    result = [service.get_onboarding_document_by_id(db, d.id, organization_id=current_user.organization_id) for d in created]
    # Notify org admins about document request
    if created:
        try:
            cats = ", ".join(d.category for d in created)
            notify_org_admins(
                db, org_id=current_user.organization_id,
                title="Onboarding Documents Requested",
                message=f"Documents ({cats}) have been requested for a new hire by {current_user.first_name} {current_user.last_name}.",
                notification_type="onboarding",
            )
            db.commit()
        except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
            db.rollback()
            _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.post(
    "/onboarding/new-hires/{new_hire_id}/send-package",
    summary="Generate and send all 10 onboarding package documents to the new hire",
)
@hr_router.post(
    "/onboarding/records/{new_hire_id}/send-package",
    summary="Generate and send all 10 onboarding package documents to the new hire (alias)",
)
def send_onboarding_package(
    new_hire_id: int,
    data: Optional[dict] = Body(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    """Issue every ready package document that has not been issued yet and e-mail the portal link.
    Documents still missing HR data or counsel clauses are held and listed in the response."""
    from app.modules.hr import onboarding_package
    hire = service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)
    categories = (data or {}).get("categories") or None
    result = onboarding_package.send_package(db, hire, actor=current_user, categories=categories)
    n, h = len(result["issued"]), len(result["held"])
    if n:
        message = f"{n} document(s) sent to {hire.candidate_name}." + (f" {h} held until they are ready." if h else "")
    elif h:
        message = (f"Nothing sent yet: {h} document(s) are not ready. Documents waiting only for the new hire's details "
                   "are sent automatically once they enter them.")
    else:
        message = "Every package document has already been sent."
    return {"success": n > 0, "message": message, "new_hire_id": hire.id, "candidate_name": hire.candidate_name,
            "documents_count": n, **result}


@hr_router.get("/onboarding/new-hires/{new_hire_id}/progress", summary="Checklist, document and orientation progress, and what blocks completion")
def new_hire_progress(new_hire_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    from app.modules.hr import onboarding_flow
    hire = service.get_new_hire_by_id(db, new_hire_id, organization_id=current_user.organization_id)
    return onboarding_flow.progress(db, hire)


@hr_router.post(
    "/performance",
    response_model=PerformanceReviewResponse,
    summary="Create a performance review",
)
def create_performance_review(data: PerformanceReviewCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_performance_review(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/performance",
    response_model=list[PerformanceReviewResponse] | Page[PerformanceReviewResponse],
    summary="List performance reviews",
)
def list_performance_reviews(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    # an ordinary employee sees only reviews they are part of; admins see the whole organization
    involved = current_user.id if current_user.role == UserRole.EMPLOYEE else None
    return service.get_performance_reviews(db, organization_id=current_user.organization_id, employee_id=employee_id, involved_id=involved, page=page, per_page=per_page)


# ── Performance Default Reviewers ────────────────────────────────

from pydantic import BaseModel as _BaseModel

class DefaultReviewersResponse(_BaseModel):
    manager_id: Optional[int] = None
    manager_name: Optional[str] = None
    hr_reviewer_id: Optional[int] = None
    hr_reviewer_name: Optional[str] = None
    admin_reviewer_id: Optional[int] = None
    admin_reviewer_name: Optional[str] = None


@hr_router.get(
    "/performance/default-reviewers",
    response_model=DefaultReviewersResponse,
    summary="Get default reviewers for an employee (manager, HR, org admin)",
)
def get_default_reviewers(
    employee_id: int = Query(..., description="Employee ID to resolve reviewers for"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    employee = db.query(Employee).filter(Employee.id == employee_id, Employee.organization_id == current_user.organization_id).first()
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")

    manager_id = employee.reporting_manager_id
    manager_name = None
    if manager_id:
        mgr = db.query(Employee).filter(Employee.id == manager_id).first()
        if mgr:
            manager_name = mgr.full_name

    hr = (
        db.query(Employee)
        .filter(
            Employee.organization_id == current_user.organization_id,
            Employee.role.in_([UserRole.HR_ADMIN]),
            Employee.is_active == True,
        )
        .first()
    )
    hr_id = hr.id if hr else None
    hr_name = hr.full_name if hr else None

    admin_id = current_user.id
    admin_name = current_user.full_name if hasattr(current_user, "full_name") else None
    if not admin_name:
        admin_emp = db.query(Employee).filter(Employee.id == current_user.id).first()
        admin_name = admin_emp.full_name if admin_emp else None

    return DefaultReviewersResponse(
        manager_id=manager_id,
        manager_name=manager_name,
        hr_reviewer_id=hr_id,
        hr_reviewer_name=hr_name,
        admin_reviewer_id=admin_id,
        admin_reviewer_name=admin_name,
    )


# ── Performance Goals ──────────────────────────────────────────────

@hr_router.get(
    "/performance/goals",
    response_model=list[PerformanceGoalResponse] | Page[PerformanceGoalResponse],
    summary="List performance goals",
)
def list_performance_goals(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    from app.modules.hr import performance_access as PA
    employee_id, ids = PA.list_scope(db, current_user, employee_id)
    return service.get_performance_goals(db, organization_id=current_user.organization_id, employee_id=employee_id, page=page, per_page=per_page,
                                         employee_ids=ids)


@hr_router.post(
    "/performance/goals",
    response_model=PerformanceGoalResponse,
    summary="Create a performance goal",
)
def create_performance_goal(data: PerformanceGoalCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    PA.require_manage(db, current_user, data.employee_id)          # HR or the manager chain (employees add goals in My Performance)
    goal = service.create_performance_goal(db, data, organization_id=current_user.organization_id)
    from app.modules.hr.hr_notifications import notify_employee
    notify_employee(db, current_user.organization_id, [goal.employee_id], "performance.goal_assigned", title=goal.title,
                    link="/employee/performance")
    return goal


@hr_router.get(
    "/performance/goals/{goal_id}",
    response_model=PerformanceGoalResponse,
    summary="Get a performance goal",
)
def get_performance_goal(goal_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    goal = service.get_performance_goal(db, goal_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, goal.employee_id)
    return goal


@hr_router.put(
    "/performance/goals/{goal_id}",
    response_model=PerformanceGoalResponse,
    summary="Update a performance goal",
)
def update_performance_goal(goal_id: int, data: PerformanceGoalUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    goal = service.get_performance_goal(db, goal_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, goal.employee_id)
    PA.require_manage(db, current_user, goal.employee_id)          # the person updates progress in My Performance
    if data.employee_id is not None and data.employee_id != goal.employee_id:
        PA.require_manage(db, current_user, data.employee_id)
    return service.update_performance_goal(db, goal_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/performance/goals/{goal_id}",
    response_model=SuccessResponse,
    summary="Delete a performance goal",
)
def delete_performance_goal(goal_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    goal = service.get_performance_goal(db, goal_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, goal.employee_id)
    PA.require_manage(db, current_user, goal.employee_id)
    service.delete_performance_goal(db, goal_id, organization_id=current_user.organization_id)
    return {"message": f"Performance goal {goal_id} deleted successfully."}


# ── Performance KPIs ───────────────────────────────────────────────

@hr_router.get(
    "/performance/kpis",
    response_model=list[PerformanceKpiResponse] | Page[PerformanceKpiResponse],
    summary="List performance KPIs",
)
def list_performance_kpis(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    goal_id: Optional[int] = Query(None, description="Filter by goal ID"),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    from app.modules.hr import performance_access as PA
    employee_id, ids = PA.list_scope(db, current_user, employee_id)
    return service.get_performance_kpis(db, organization_id=current_user.organization_id, goal_id=goal_id, employee_id=employee_id, page=page, per_page=per_page,
                                        employee_ids=ids)


@hr_router.post(
    "/performance/kpis",
    response_model=PerformanceKpiResponse,
    summary="Create a performance KPI",
)
def create_performance_kpi(data: PerformanceKpiCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    PA.require_manage(db, current_user, data.employee_id)
    return service.create_performance_kpi(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/performance/kpis/{kpi_id}",
    response_model=PerformanceKpiResponse,
    summary="Get a performance KPI",
)
def get_performance_kpi(kpi_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    kpi = service.get_performance_kpi(db, kpi_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, kpi.employee_id)
    return kpi


@hr_router.put(
    "/performance/kpis/{kpi_id}",
    response_model=PerformanceKpiResponse,
    summary="Update a performance KPI",
)
def update_performance_kpi(kpi_id: int, data: PerformanceKpiUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    kpi = service.get_performance_kpi(db, kpi_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, kpi.employee_id)
    PA.require_manage(db, current_user, kpi.employee_id)
    return service.update_performance_kpi(db, kpi_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/performance/kpis/{kpi_id}",
    response_model=SuccessResponse,
    summary="Delete a performance KPI",
)
def delete_performance_kpi(kpi_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    kpi = service.get_performance_kpi(db, kpi_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, kpi.employee_id)
    PA.require_manage(db, current_user, kpi.employee_id)
    service.delete_performance_kpi(db, kpi_id, organization_id=current_user.organization_id)
    return {"message": f"Performance KPI {kpi_id} deleted successfully."}


# ── Performance Feedback ───────────────────────────────────────────

@hr_router.get(
    "/performance/feedback",
    response_model=list[PerformanceFeedbackResponse] | Page[PerformanceFeedbackResponse],
    summary="List performance feedback",
)
def list_performance_feedback(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
    reviewer_id: Optional[int] = Query(None, description="Filter by reviewer ID"),
    review_id: Optional[int] = Query(None, description="Filter by review ID"),
):
    from app.modules.hr import performance_access as PA
    ids = PA.visible_ids(db, current_user)
    if employee_id is not None and ids is not None and employee_id not in ids:
        raise HTTPException(status_code=404, detail="Employee not found")
    return service.get_performance_feedback(db, organization_id=current_user.organization_id, employee_id=employee_id, reviewer_id=reviewer_id,
                                            review_id=review_id, page=page, per_page=per_page,
                                            employee_ids=ids, or_reviewer_id=current_user.id if ids is not None else None)


@hr_router.post(
    "/performance/feedback",
    response_model=PerformanceFeedbackResponse,
    summary="Create performance feedback",
)
def create_performance_feedback(data: PerformanceFeedbackCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    # feedback is always given as yourself (it could be posted in anyone's name), about someone in your organisation
    from app.modules.employee.ownership import get_org_employee_or_404
    get_org_employee_or_404(db, current_user.organization_id, data.employee_id)
    data = data.model_copy(update={"reviewer_id": current_user.id})
    return service.create_performance_feedback(db, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/performance/feedback/{fb_id}",
    response_model=SuccessResponse,
    summary="Delete performance feedback",
)
def delete_performance_feedback(fb_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    from app.modules.hr.models import PerformanceFeedback
    fb = db.query(PerformanceFeedback).filter(PerformanceFeedback.id == fb_id,
                                              PerformanceFeedback.organization_id == current_user.organization_id).first()
    if fb is None or not (PA.is_hr(current_user) or fb.reviewer_id == current_user.id):
        raise HTTPException(status_code=404, detail="Feedback not found")        # only its author or HR removes it
    service.delete_performance_feedback(db, fb_id, organization_id=current_user.organization_id)
    return {"message": f"Performance feedback {fb_id} deleted successfully."}


# ── Appraisals ─────────────────────────────────────────────────────

@hr_router.get(
    "/performance/appraisals",
    response_model=list[AppraisalResponse] | Page[AppraisalResponse],
    summary="List appraisals",
)
def list_appraisals(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    from app.modules.hr import performance_access as PA
    employee_id, ids = PA.list_scope(db, current_user, employee_id)
    return service.get_appraisals(db, organization_id=current_user.organization_id, employee_id=employee_id, page=page, per_page=per_page,
                                  employee_ids=ids)


@hr_router.post(
    "/performance/appraisals",
    response_model=AppraisalResponse,
    summary="Create an appraisal",
)
def create_appraisal(data: AppraisalCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    PA.require_manage(db, current_user, data.employee_id)           # never your own appraisal
    return service.create_appraisal(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/performance/appraisals/{appraisal_id}",
    response_model=AppraisalResponse,
    summary="Get an appraisal",
)
def get_appraisal(appraisal_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.hr import performance_access as PA
    a = service.get_appraisal(db, appraisal_id, organization_id=current_user.organization_id)
    if not (PA.can_see(db, current_user, a.employee_id) or a.reviewer_id == current_user.id):
        raise HTTPException(status_code=404, detail="Appraisal not found")
    return a


@hr_router.put(
    "/performance/appraisals/{appraisal_id}",
    response_model=AppraisalResponse,
    summary="Update an appraisal",
)
def update_appraisal(appraisal_id: int, data: AppraisalUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    # scores, recommendation, pay and status are HR's or the manager chain's; an employee never edits their own appraisal
    from app.modules.hr import performance_access as PA
    a = service.get_appraisal(db, appraisal_id, organization_id=current_user.organization_id)
    PA.require_see(db, current_user, a.employee_id)
    PA.require_manage(db, current_user, a.employee_id)
    if a.finalised_at and not PA.is_hr(current_user):
        raise HTTPException(status_code=409, detail="This appraisal is final.")
    return service.update_appraisal(db, appraisal_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/performance/appraisals/{appraisal_id}",
    response_model=SuccessResponse,
    summary="Delete an appraisal",
)
def delete_appraisal(appraisal_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_appraisal(db, appraisal_id, organization_id=current_user.organization_id)
    return {"message": f"Appraisal {appraisal_id} deleted successfully."}


# ── Performance Analytics ──────────────────────────────────────────

@hr_router.get(
    "/performance/analytics",
    summary="Performance analytics data",
)
def performance_analytics(
    employee_id: Optional[int] = Query(None, description="Filter analytics to a single employee"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.hr import performance_access as PA
    employee_id, ids = PA.list_scope(db, current_user, employee_id)
    return service.get_performance_analytics(db, organization_id=current_user.organization_id, employee_id=employee_id, employee_ids=ids)


# ════════════════════════════════════════════════════════════════════════════
# PERFORMANCE CYCLES — stub endpoints
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get("/performance/cycles", summary="List performance cycles (stub)")
def list_performance_cycles(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return []


@hr_router.get("/performance/cycles/{cycle_id}", summary="Get performance cycle by ID (stub)")
def get_performance_cycle(
    cycle_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return {"id": cycle_id, "name": "", "status": "inactive", "start_date": None, "end_date": None}


@hr_router.post("/performance/cycles", summary="Create performance cycle (stub)", status_code=201)
def create_performance_cycle(
    data: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"id": 0, **data}


@hr_router.put("/performance/cycles/{cycle_id}", summary="Update performance cycle (stub)")
def update_performance_cycle(
    cycle_id: int,
    data: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"id": cycle_id, **data}


@hr_router.delete("/performance/cycles/{cycle_id}", summary="Delete performance cycle (stub)")
def delete_performance_cycle(
    cycle_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"message": f"Performance cycle {cycle_id} deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# PERFORMANCE PIPS — stub endpoints
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get("/performance/pips", summary="List performance improvement plans (stub)")
def list_improvement_plans(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None),
):
    return []


@hr_router.get("/performance/pips/{pip_id}", summary="Get PIP by ID (stub)")
def get_improvement_plan(
    pip_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return {"id": pip_id, "employee_id": None, "reason": "", "status": "open", "created_at": None}


@hr_router.post("/performance/pips", summary="Create PIP (stub)", status_code=201)
def create_improvement_plan(
    data: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"id": 0, **data}


@hr_router.put("/performance/pips/{pip_id}", summary="Update PIP (stub)")
def update_improvement_plan(
    pip_id: int,
    data: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"id": pip_id, **data}


@hr_router.delete("/performance/pips/{pip_id}", summary="Delete PIP (stub)")
def delete_improvement_plan(
    pip_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return {"message": f"PIP {pip_id} deleted successfully."}


@hr_router.get(
    "/performance/{review_id}",
    response_model=PerformanceReviewResponse,
    summary="Get a performance review",
)
def get_performance_review(
    review_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    review = service.get_performance_review(db, review_id, organization_id=current_user.organization_id)
    if current_user.role == UserRole.EMPLOYEE and current_user.id not in (
        review.employee_id, review.reviewer_id, review.hr_reviewer_id, review.admin_reviewer_id,
    ):
        raise NotFoundException("PerformanceReview", review_id)
    return review


@hr_router.put(
    "/performance/{review_id}",
    response_model=PerformanceReviewResponse,
    summary="Update a performance review",
)
def update_performance_review(
    review_id: int,
    data: PerformanceReviewUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_performance_review(db, review_id, data, organization_id=current_user.organization_id)


@hr_router.delete(
    "/performance/{review_id}",
    response_model=SuccessResponse,
    summary="Delete a performance review",
)
def delete_performance_review(
    review_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    service.delete_performance_review(db, review_id, organization_id=current_user.organization_id)
    return {"message": f"Performance review {review_id} deleted successfully."}


@hr_router.get(
    "/travel",
    response_model=list[TravelRequestResponse] | Page[TravelRequestResponse],
    summary="List travel requests",
)
def list_travel_requests(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
    page: Optional[int] = Query(None, ge=1, description="Page number (omit page and per_page for the plain list)"),
    per_page: Optional[int] = Query(None, ge=1, le=200, description="Rows per page"),
    search: Optional[str] = Query(None, max_length=100, description="Destination, purpose or the traveller's name"),
    status: Optional[RequestStatus] = Query(None),
):
    # admins: everyone in the organization; a manager: their own trips and their direct reports'; anyone else: their own.
    # With page / per_page: {items, total, page, per_page}; without: the plain list, as before (audit T6).
    return service.get_travel_requests(
        db, organization_id=current_user.organization_id,
        employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id), page=page, per_page=per_page,
        search=search, status=status,
    )


@hr_router.get(
    "/travel/dashboard",
    response_model=TravelDashboardStats,
    summary="Travel dashboard stats",
)
def travel_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_travel_dashboard_stats(db, organization_id=current_user.organization_id)


@hr_router.get(
    "/travel/settings",
    response_model=TravelSettingResponse,
    summary="Get travel settings",
)
def get_travel_settings(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_travel_settings(db, organization_id=current_user.organization_id)


@hr_router.put(
    "/travel/settings",
    response_model=TravelSettingResponse,
    summary="Update travel settings",
)
def update_travel_settings(
    data: TravelSettingUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_travel_settings(db, organization_id=current_user.organization_id, data=data)


@hr_router.get(
    "/travel/{travel_id}",
    response_model=TravelRequestResponse,
    summary="Get travel request by ID",
)
def get_travel_request(
    travel_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    request = service.get_travel_request(db, travel_id, organization_id=current_user.organization_id)
    _own_travel_or_404(request, current_user, travel_id, db)
    return request


def _own_travel_or_404(request, user, travel_id, db=None):
    """Who can open a travel request: an admin (any in the organization), the traveller, and the traveller's direct manager.
    For anyone else it looks like it does not exist."""
    if request.employee_id == user.id or ownership.is_admin(user):
        return
    if db is not None and ownership.is_direct_report(db, user, request.employee_id):
        return
    raise NotFoundException("TravelRequest", travel_id)


_DECISIONS = (RequestStatus.APPROVED, RequestStatus.REJECTED)


def _check_travel_change(db, current, data: TravelRequestUpdate, user, travel_id) -> None:
    """The Travel rule (audit T1):
      - an admin (organization admin, HR admin) may approve, reject, edit or delete anyone else's trip;
      - a manager may approve or reject a direct report's trip, and change nothing else on it;
      - nobody approves, rejects or otherwise sets the status of their own trip: the traveller can only edit it while it is
        pending, or withdraw (cancel) it;
      - anyone else's trip looks like it does not exist."""
    changes = data.model_dump(exclude_unset=True)
    if current.employee_id == user.id:                                   # the traveller, whatever their role
        if "status" in changes and changes["status"] in _DECISIONS:
            raise ForbiddenException("You cannot approve or reject your own travel request.")
        if current.status != RequestStatus.PENDING:
            raise BadRequestException("Only a request that is still pending can be changed.")
        if "status" in changes and changes["status"] not in (None, RequestStatus.PENDING, RequestStatus.CANCELLED):
            raise ForbiddenException("You can only withdraw your own travel request.")
        if "start_date" in changes or "end_date" in changes:
            service.check_travel_dates(changes.get("start_date", current.start_date), changes.get("end_date", current.end_date),
                                       allow_past=ownership.is_admin(user))
        return
    if ownership.is_admin(user):
        return
    if ownership.is_direct_report(db, user, current.employee_id):
        if set(changes) - {"status"} or changes.get("status") not in _DECISIONS:
            raise ForbiddenException("As their manager you can approve or reject this travel request; an admin can make other changes.")
        return
    raise NotFoundException("TravelRequest", travel_id)


@hr_router.put(
    "/travel/{travel_id}",
    response_model=TravelRequestResponse,
    summary="Update a travel request",
)
def update_travel_request(
    travel_id: int,
    data: TravelRequestUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current = service.get_travel_request(db, travel_id, organization_id=current_user.organization_id)
    _check_travel_change(db, current, data, current_user, travel_id)
    result = service.update_travel_request(db, travel_id, data, organization_id=current_user.organization_id)
    # Notify org admins about travel request updates (especially status changes)
    try:
        changes_dict = data.model_dump(exclude_unset=True)
        if "status" in changes_dict and changes_dict["status"] is not None:
            status_label = str(changes_dict["status"]).replace("_", " ").title()
            notify_org_admins(
                db, org_id=current_user.organization_id,
                title=f"Travel Request {status_label}",
                message=f"Travel request #{travel_id} has been {status_label.lower()} by {current_user.first_name} {current_user.last_name}.",
                notification_type="travel",
            )
            db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.delete(
    "/travel/{travel_id}",
    summary="Delete a travel request",
)
def delete_travel_request(
    travel_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # an admin can delete anyone else's trip; the traveller can withdraw their own while it is pending; nobody else can
    current = service.get_travel_request(db, travel_id, organization_id=current_user.organization_id)
    if current.employee_id == current_user.id:
        if current.status != RequestStatus.PENDING:
            raise BadRequestException("Only a request that is still pending can be withdrawn.")
    elif not ownership.is_admin(current_user):
        _own_travel_or_404(current, current_user, travel_id, db)          # 404 unless they may see it
        raise ForbiddenException(ownership.ADMIN_ONLY_MESSAGE)
    service.delete_travel_request(db, travel_id, organization_id=current_user.organization_id)
    return {"message": "Travel request deleted successfully."}


@hr_router.get(
    "/travel-expenses",
    response_model=list[TravelExpenseResponse] | TravelExpensePage,
    summary="List travel expenses",
)
def list_travel_expenses(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    request_id: Optional[int] = Query(None),
    employee_id: Optional[int] = Query(None),
    status: Optional[RequestStatus] = Query(None),
    page: Optional[int] = Query(None, ge=1, description="Page number (omit page and per_page for the plain list)"),
    per_page: Optional[int] = Query(None, ge=1, le=200, description="Rows per page"),
    search: Optional[str] = Query(None, max_length=100),
):
    # admins: everyone in the organization; a manager: their own claims and their direct reports'; anyone else: their own.
    # With page / per_page: {items, total, page, per_page, totals} where totals cover every matching claim, per currency;
    # without: the plain list, as before (audit T6).
    result = service.get_travel_expenses(
        db, organization_id=current_user.organization_id,
        request_id=request_id, employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id),
        status=status, page=page, per_page=per_page, search=search,
    )
    service.mark_first_approver(result["items"] if isinstance(result, dict) else result, current_user.id)   # audit T16
    return result


@hr_router.put(
    "/travel-expenses/{expense_id}",
    response_model=TravelExpenseResponse,
    summary="Approve, reject or reimburse an expense claim",
)
def review_travel_expense(
    expense_id: int,
    data: TravelExpenseUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    changes = data.model_dump(exclude_unset=True)
    if set(changes) != {"status"} or changes["status"] is None:
        raise BadRequestException("Send the decision as a status: approved, rejected or completed.")
    result = service.review_travel_expense(db, expense_id, current_user.organization_id, changes["status"], current_user.id)
    service.mark_first_approver(result, current_user.id)                                                    # audit T16
    # Notify org admins about expense review decision
    try:
        status_label = str(changes["status"]).replace("_", " ").title()
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title=f"Expense Claim {status_label}",
            message=f"Expense claim #{expense_id} has been {status_label.lower()} by {current_user.first_name} {current_user.last_name}.",
            notification_type="expense",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.post(
    "/workforce-planning",
    response_model=WorkforcePlanResponse,
    summary="Create workforce planning item",
    dependencies=[Depends(get_current_admin)],
)
def create_workforce_plan(data: WorkforcePlanCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_workforce_plan(db, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/workforce-planning",
    response_model=list[WorkforcePlanResponse],
    summary="List workforce planning items",
    dependencies=[Depends(get_current_admin)],
)
def list_workforce_plans(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.get_workforce_plans(db, organization_id=current_user.organization_id)


@hr_router.get(
    "/workforce/summary",
    response_model=WorkforceSummaryResponse,
    summary="Get workforce analytics summary"
)
def workforce_summary(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_workforce_summary(db, organization_id=current_user.organization_id)


# ════════════════════════════════════════════════════════════════════════════════
# DESIGNATION ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/designations",
    response_model=list[DesignationResponse],
    summary="List all designations",
    tags=["📋 Designations"],
)
def list_designations(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    rows = service.get_designations(db, organization_id=current_user.organization_id)
    return rows if ownership.is_admin(current_user) else [_without_pay(r) for r in rows]


def _without_pay(row) -> DesignationResponse:
    """A job title without its salary range: pay is for HR and organization admins only."""
    return DesignationResponse.model_validate(row).model_copy(update={"min_salary": None, "max_salary": None})


@hr_router.get(
    "/designations/report",
    summary="Designation report: totals, per-department table, headcount and growth trends",
    tags=["📋 Designations"],
)
def designation_report(
    months: int = Query(12, ge=1, le=36),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_designation_report(db, organization_id=current_user.organization_id, months=months)


# These two routes must stay above /designations/{designation_id}, or "settings" would be read as an id.
@hr_router.get(
    "/designations/settings",
    response_model=DesignationSettingsData,
    summary="Designation module preferences of the caller's organization",
    tags=["📋 Designations"],
)
def get_designation_settings_endpoint(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_designation_settings(db, current_user.organization_id)


@hr_router.put(
    "/designations/settings",
    response_model=DesignationSettingsData,
    summary="Save the designation module preferences (replaces the whole set)",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def save_designation_settings_endpoint(data: DesignationSettingsData, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.save_designation_settings(db, current_user.organization_id, data, updated_by=current_user.id)


@hr_router.post(
    "/designations",
    response_model=DesignationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new designation",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def create_designation_endpoint(data: DesignationCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_designation(db, data, organization_id=current_user.organization_id, created_by=current_user.id, source="manual")


@hr_router.get(
    "/designations/{designation_id}",
    response_model=DesignationResponse,
    summary="Get a single designation by ID",
    tags=["📋 Designations"],
)
def get_designation(
    designation_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = service.get_designation_by_id(db, designation_id, organization_id=current_user.organization_id)
    return row if ownership.is_admin(current_user) else _without_pay(row)


@hr_router.put(
    "/designations/{designation_id}",
    response_model=DesignationResponse,
    summary="Update a designation",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def update_designation_endpoint(
    designation_id: int,
    data: DesignationUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_designation(db, designation_id, data, organization_id=current_user.organization_id)


@hr_router.get(
    "/designations/{designation_id}/employees",
    summary="People who hold this designation (current people first)",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def designation_holders_endpoint(designation_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.designation_holders(db, designation_id, current_user.organization_id)


@hr_router.post(
    "/designations/{designation_id}/assign",
    summary="Give this designation to existing employees of the organization",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def assign_designation_endpoint(designation_id: int, data: DesignationAssign = Body(...), db: Session = Depends(get_db),
                                current_user=Depends(get_current_admin)):
    return service.assign_designation(db, designation_id, data.employee_ids, current_user.organization_id,
                                      sync_job_title=data.sync_job_title, actor=current_user)


@hr_router.delete(
    "/designations/{designation_id}",
    response_model=SuccessResponse,
    summary="Delete a designation",
    tags=["📋 Designations"],
    dependencies=[Depends(get_current_admin)],
)
def delete_designation_endpoint(designation_id: int, move_to: Optional[int] = Query(None, description="Move its people to this designation first"),
                                db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    moved = service.delete_designation(db, designation_id, organization_id=current_user.organization_id, move_to=move_to)
    return {"message": f"Designation {designation_id} deleted successfully."
                       + (f" {moved} {'person was' if moved == 1 else 'people were'} moved." if moved else "")}
# ════════════════════════════════════════════════════════════════════════════════
# HR DOCUMENT ENDPOINTS
# GET    /hr/documents                    → list all (with filters)
# POST   /hr/documents/upload             → upload a new document (multipart)
# PUT    /hr/documents/{id}               → update document metadata
# PATCH  /hr/documents/{id}/status        → approve / reject / expire
# DELETE /hr/documents/{id}               → soft-delete
# ════════════════════════════════════════════════════════════════════════════════

# Directory where uploaded files are stored. In production replace with S3 or
# a proper media volume; for now we write to a local uploads folder.
_DOCUMENT_UPLOAD_DIR = os.environ.get(
    "HR_DOCUMENT_UPLOAD_DIR",
    os.path.join(os.environ.get("UPLOAD_BASE_DIR", "/tmp/uploads"), "hr_documents"),
)


@hr_router.get(
    "/documents",
    response_model=list[HrDocumentResponse] | Page[HrDocumentResponse],
    summary="List HR documents",
    description=(
        "Returns all non-deleted HR documents. "
        "Supports optional filtering by `category`, `status`, `employee_id`, "
        "`employee_id_str`, and `search`. "
        "`employee_id_str` matches employee_id, employee_code, legacy_code or the "
        "numeric employee id, case-insensitively, scoped to the caller's organization."
    ),
    tags=["📄 HR Documents"],
)
def list_hr_documents(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    category:       Optional[str] = Query(None, description="Filter by category (company, employee, policy, contract, other)"),
    doc_status:     Optional[str] = Query(None, alias="status", description="Filter by status (pending, approved, rejected, expired)"),
    employee_id:    Optional[int] = Query(None, description="Filter by employee database ID"),
    employee_id_str: Optional[str] = Query(None, description="Filter by Employee ID/code (e.g., TEE00024, RA0001) — case-insensitive partial match"),
    search:         Optional[str] = Query(None, description="Search by title, document type, employee name/code/ID"),
    exclude_categories: Optional[str] = Query(None, description="Comma-separated categories to exclude (e.g. employee,contract)"),
    folder_id:      Optional[int] = Query(None, description="Filter by folder ID (null = root)"),
    mine:           bool = Query(False, description="Only the caller's own documents (about them or uploaded by them), whatever their role"),
):
    return service.get_hr_documents(
        db,
        mine=mine,
        category=category,
        status=doc_status,
        employee_id=employee_id,
        employee_id_str=employee_id_str,
        search=search,
        exclude_categories=exclude_categories,
        folder_id=folder_id,
        organization_id=current_user.organization_id,
        current_user=current_user,
        page=page,
        per_page=per_page,
    )


@hr_router.post(
    "/documents/upload",
    response_model=HrDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload an HR document",
    description=(
        "Accepts multipart/form-data with `file` plus optional `title`, `document_type`, "
        "`category`, `description`/`note`, `employee_id`, and `expiry_date`. "
        "Documents are associated with the Employee ID (EMP format) for consistent "
        "cross-module identification. Any authenticated employee can upload; the "
        "document is created with status `pending` for HR/admin review."
    ),
    tags=["📄 HR Documents"],
)
def upload_hr_document_route(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    file: UploadFile = File(..., description="The document file"),
    title: Optional[str] = Form(None, max_length=200),
    document_type: Optional[str] = Form(None, max_length=100),
    category: str = Form("other"),
    description: Optional[str] = Form(None),
    note: Optional[str] = Form(None),
    employee_id: Optional[int] = Form(None),
    expiry_date: Optional[date] = Form(None),
    folder_id: Optional[int] = Form(None),
):
    _require_document_uploader(current_user)
    # ZHR-DOCS-ARCH-001 Module A: admins never upload on an employee's behalf. Employees upload their own documents in My
    # Files (POST /hr/me/documents); this route only adds company documents.
    if employee_id is not None or (category or "").lower() in ("employee", "contract", "payslip", "tax"):
        raise HTTPException(status_code=403, detail="Employees upload their own documents in My Files. "
                                                    "Use this upload for company documents only.")
    _validate_upload_file(file)
    contents = file.file.read()
    if len(contents) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")
    os.makedirs(_DOCUMENT_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    from app.core.privacy.files import tenant_upload_path
    file_path = tenant_upload_path(_DOCUMENT_UPLOAD_DIR, current_user.organization_id, unique_name)   # filed under the tenant (C05)
    with open(file_path, "wb") as fh:
        fh.write(contents)

    # The upload form only sends document_type (not a separate title), so
    # fall back sensibly rather than 422-ing on a missing required field.
    resolved_title = title or document_type or file.filename or "Untitled Document"
    resolved_employee_id = None          # company documents are about nobody (employees upload their own in My Files)

    doc = service.upload_hr_document_with_approval(
        db=db,
        title=resolved_title,
        category=category,
        file_path=file_path,
        file_name=file.filename,
        file_size=len(contents),
        mime_type=file_storage.effective_media_type(file.filename, file.content_type),
        organization_id=current_user.organization_id,
        description=description or note,
        document_type=document_type,
        employee_id=resolved_employee_id,
        uploaded_by=current_user.id,
        expiry_date=expiry_date,
        folder_id=folder_id,
    )
    # Notify org admins about new document upload
    try:
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title="New Document Uploaded",
            message=f'"{resolved_title}" has been uploaded by {current_user.first_name} {current_user.last_name} and is pending review.',
            notification_type="document",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return doc


@hr_router.get(
    "/documents/assigned-to-me",
    response_model=list[EmployeeDocumentResponse],
    summary="Get documents assigned to the current employee",
    tags=["📄 HR Documents"],
)
def my_assigned_documents(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_my_assigned_documents(
        db, employee_id=current_user.id, organization_id=current_user.organization_id,
    )


@hr_router.get(
    "/documents/{document_id}",
    response_model=HrDocumentResponse,
    summary="Get an HR document by ID",
)
def get_hr_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.hr.documents.file_access import get_readable_document
    get_readable_document(db, current_user, document_id)          # 404 unless the caller may read it (P30)
    return service.get_hr_document_by_id(db, document_id, organization_id=current_user.organization_id)


import os as _os
from fastapi import Request as _Request
from fastapi.responses import Response


def _document_request_ctx(request: _Request):
    from app.modules.hr.documents.audit_service import request_ctx
    return request_ctx(request)


@hr_router.get(
    "/documents/{document_id}/file",
    summary="Download / view a document file",
    description="Serves the raw file for a given document ID with Content-Disposition: inline so browsers can render PDFs & images directly.",
    tags=["📄 HR Documents"],
)
def get_hr_document_file(
    document_id: int,
    download: bool = Query(False, description="Send as an attachment instead of inline"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    ctx=Depends(_document_request_ctx),
):
    # P30: only people who may read the document get its bytes (admins, the person it is about, or readers of a shared
    # company document); the latest version for admins and owners, the approved one for everyone else.
    from app.modules.hr.documents import file_access
    doc = file_access.get_readable_document(db, current_user, document_id)
    version = file_access.readable_version(db, current_user, doc)
    return file_access.serve(db, current_user, doc, version, disposition="attachment" if download else "inline", ctx=ctx)


@hr_router.post(
    "/documents/{document_id}/download-link",
    summary="A short-lived link to a document's file (5 minutes, one document, one organization)",
    tags=["📄 HR Documents"],
)
def create_document_download_link(document_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.core.privacy.files import MAX_TTL_SECONDS, sign_download
    from app.modules.hr.documents.file_access import get_readable_document
    get_readable_document(db, current_user, document_id)          # 404 unless the caller may read it (P30)
    token = sign_download("hr_document", document_id, current_user.organization_id)
    return {"url": f"/hr/files/signed/{token}", "expires_in": MAX_TTL_SECONDS}


@hr_router.get("/files/signed/{token}", summary="Open a file through a short-lived signed link", tags=["📄 HR Documents"])
def open_signed_file(token: str, db: Session = Depends(get_db)):
    from app.core.privacy.files import verify_download
    from app.modules.hr.documents import storage_service
    from app.modules.hr.models import HrDocumentVersion
    try:
        claims = verify_download(token)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not Found")                  # a bad, expired or tampered link looks like no link
    if claims["kind"] != "hr_document":
        raise HTTPException(status_code=404, detail="Not Found")
    doc = (db.query(HrDocument).filter(HrDocument.id == claims["object_id"], HrDocument.organization_id == claims["organization_id"],
                                       HrDocument.is_deleted.is_(False)).first())
    if doc is None:
        raise HTTPException(status_code=404, detail="Not Found")
    version = db.get(HrDocumentVersion, doc.approved_version_id) if doc.approved_version_id else None
    source = version if version is not None and (version.storage_key or version.file_path) else doc
    data = storage_service.open_for_read(source) or (storage_service.open_for_read(doc) if source is not doc else None)
    if data is None:
        raise HTTPException(status_code=404, detail="Not Found")
    name = (getattr(source, "file_name", None) or doc.file_name or f"document-{doc.id}").replace('"', "")
    return Response(content=data, media_type=file_storage.effective_media_type(name, getattr(source, "mime_type", None) or doc.mime_type),
                    headers={"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "private, no-store"})


@hr_router.put(
    "/documents/{document_id}",
    response_model=HrDocumentResponse,
    summary="Update HR document metadata (admins only)",
    tags=["📄 HR Documents"],
)
def update_hr_document(
    document_id: int,
    data: HrDocumentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.update_hr_document(db, document_id, data, organization_id=current_user.organization_id)


@hr_router.patch(
    "/documents/{document_id}/status",
    response_model=HrDocumentResponse,
    summary="Update HR document status (approve / reject / expire)",
    description="Allowed status values: `pending`, `approved`, `rejected`, `expired`.",
    tags=["📄 HR Documents"],
    dependencies=[Depends(get_current_admin)],   # only admins can approve/reject
)
def update_hr_document_status(
    document_id: int,
    data: HrDocumentStatusUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    result = service.update_hr_document_status(db, document_id, data, organization_id=current_user.organization_id,
                                               current_user=current_user)
    # Notify org admins about document status change
    try:
        new_status = (data.status or "updated").replace("_", " ").title()
        doc_title = result.get("title") if isinstance(result, dict) else getattr(result, "title", f"Document #{document_id}")
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title=f"Document {new_status}",
            message=f'"{doc_title}" status has been changed to {new_status.lower()} by {current_user.first_name} {current_user.last_name}.',
            notification_type="document",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.delete(
    "/documents/{document_id}",
    response_model=SuccessResponse,
    summary="Soft-delete an HR document (admins or owner)",
    tags=["📄 HR Documents"],
)
def delete_hr_document(document_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Allow deletion if the current user is an admin-level user or the original uploader (owner).
    """
    service.delete_hr_document(db, document_id, current_user=current_user)
    return {"message": f"Document {document_id} deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# DOCUMENT DASHBOARD STATS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/documents/dashboard/stats",
    summary="Document dashboard stats",
    description="Returns document counts by status, completion rate, and expiring documents alert.",
    tags=["📄 HR Documents"],
)
def document_dashboard_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_document_dashboard_stats(db, organization_id=current_user.organization_id)


# ════════════════════════════════════════════════════════════════════════════
# DOCUMENT VERSION ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/documents/{document_id}/versions",
    summary="List document versions",
    tags=["📄 HR Documents"],
)
def list_document_versions(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.hr.documents import errors as doc_errors, file_access
    from app.modules.hr.documents.permissions import is_document_admin
    doc = file_access.get_readable_document(db, current_user, document_id)
    if not (is_document_admin(current_user) or file_access.is_owner(current_user, doc)):
        raise doc_errors.not_found()                                # readers see the current version only
    return service.get_document_versions(db, document_id, organization_id=current_user.organization_id)


@hr_router.post(
    "/documents/{document_id}/versions",
    summary="Upload a new document version",
    status_code=status.HTTP_201_CREATED,
    tags=["📄 HR Documents"],
)
def upload_document_version(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    file: UploadFile = File(..., description="The updated document file"),
    change_notes: Optional[str] = Form(None),
):
    _require_document_uploader(current_user)
    from app.modules.hr.models import HrDocument as _HrDocument
    _target = db.query(_HrDocument).filter(_HrDocument.id == document_id,
                                           _HrDocument.organization_id == current_user.organization_id).first()
    if _target is not None and (_target.scope or "employee") == "employee" and _target.employee_id is not None:
        raise HTTPException(status_code=403, detail="Only the employee can upload a new copy of their document (in My Files).")
    _validate_upload_file(file)
    contents = file.file.read()
    if len(contents) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")
    os.makedirs(_DOCUMENT_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    from app.core.privacy.files import tenant_upload_path
    file_path = tenant_upload_path(_DOCUMENT_UPLOAD_DIR, current_user.organization_id, unique_name)   # filed under the tenant (C05)
    # (the upload was already read above; reading it again returned empty bytes and saved empty files)
    with open(file_path, "wb") as fh:
        fh.write(contents)

    version = service.create_document_version(
        db=db,
        document_id=document_id,
        file_path=file_path,
        file_name=file.filename,
        file_size=len(contents),
        mime_type=file_storage.effective_media_type(file.filename, file.content_type),
        uploaded_by=current_user.id,
        organization_id=current_user.organization_id,
        change_notes=change_notes,
    )
    # Notify org admins about new document version
    try:
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title="New Document Version Uploaded",
            message=f"A new version of document #{document_id} has been uploaded by {current_user.first_name} {current_user.last_name}.",
            notification_type="document",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return version


@hr_router.get(
    "/documents/{document_id}/versions/{version_id}/file",
    summary="Download / view a specific document version's file",
    description="Serves the raw file for a historical version of a document, same as /documents/{id}/file.",
    tags=["📄 HR Documents"],
)
def get_document_version_file(
    document_id: int,
    version_id: int,
    download: bool = Query(False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    ctx=Depends(_document_request_ctx),
):
    from app.modules.hr.documents import file_access
    doc = file_access.get_readable_document(db, current_user, document_id)
    version = file_access.readable_version(db, current_user, doc, version_id)
    return file_access.serve(db, current_user, doc, version, disposition="attachment" if download else "inline", ctx=ctx)


# ════════════════════════════════════════════════════════════════════════════
# DOCUMENT APPROVAL WORKFLOW ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/documents/approvals/pending",
    summary="Get pending approvals for current user",
    tags=["📄 HR Documents"],
)
def get_pending_approvals(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_pending_approvals(db, current_user)


@hr_router.post(
    "/documents/{document_id}/approve",
    summary="Approve a document",
    description=(
        "If the current user is org admin (admin) or HR admin (hr_admin), "
        "all pending steps are approved and skipped — document is approved immediately. "
        "Only an HR Admin or the Organization Admin can approve."
    ),
    tags=["📄 HR Documents"],
)
def approve_document(
    document_id: int,
    data: ApprovalAction = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    comment = data.comment if data else None
    result = service.approve_document(db, document_id, current_user, comment=comment)
    # Notify org admins about document approval
    try:
        doc_title = result.get("title") if isinstance(result, dict) else getattr(result, "title", f"Document #{document_id}")
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title="Document Approved",
            message=f'"{doc_title}" has been approved by {current_user.first_name} {current_user.last_name}.',
            notification_type="document",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.post(
    "/documents/{document_id}/reject",
    summary="Reject a document",
    tags=["📄 HR Documents"],
)
def reject_document(
    document_id: int,
    data: ApprovalAction = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    comment = data.comment if data else None
    result = service.reject_document(db, document_id, current_user, comment=comment)
    # Notify org admins about document rejection
    try:
        doc_title = result.get("title") if isinstance(result, dict) else getattr(result, "title", f"Document #{document_id}")
        notify_org_admins(
            db, org_id=current_user.organization_id,
            title="Document Rejected",
            message=f'"{doc_title}" has been rejected by {current_user.first_name} {current_user.last_name}.',
            notification_type="document",
        )
        db.commit()
    except Exception:   # the action already succeeded; a notification failure must not undo it, but must be visible
        db.rollback()
        _notify_log.exception("org-admin notification failed (org %s)", current_user.organization_id)
    return result


@hr_router.get(
    "/documents/approvals/audit-log",
    summary="Get approval audit log",
    tags=["📄 HR Documents"],
)
def get_approval_audit_log(
    document_id: Optional[int] = Query(None, description="Filter by document ID"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_approval_audit_log(db, organization_id=current_user.organization_id, document_id=document_id)


# ════════════════════════════════════════════════════════════════════════════
# DOCUMENT-EMPLOYEE ASSIGNMENT ENDPOINTS
# ════════════════════════════════════════════════════════════════════════════

@hr_router.post(
    "/documents/{document_id}/assign",
    summary="Assign document to employees",
    description="Assign a company document to one or more employees. Existing assignments are skipped.",
    tags=["📄 HR Documents"],
    dependencies=[Depends(require_entitlement("hr.documents.bulk_distribution"))],
)
def assign_document(
    document_id: int,
    data: DocumentAssignRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.assign_document_to_employees(
        db, document_id, data.employee_ids,
        assigned_by=current_user.id,
        organization_id=current_user.organization_id,
        notes=data.notes,
    )


@hr_router.get(
    "/documents/{document_id}/assignments",
    summary="List document assignments",
    tags=["📄 HR Documents"],
)
def list_document_assignments(
    document_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return service.get_document_assignments(db, document_id, organization_id=current_user.organization_id)


@hr_router.delete(
    "/documents/assignments/{assignment_id}",
    summary="Remove a document assignment",
    tags=["📄 HR Documents"],
)
def remove_assignment(
    assignment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    service.remove_document_assignment(db, assignment_id, organization_id=current_user.organization_id)
    return {"message": f"Assignment {assignment_id} removed."}


# ════════════════════════════════════════════════════════════════════════════════
# DOCUMENT FOLDERS
# ════════════════════════════════════════════════════════════════════════════════

@hr_router.get(
    "/document-folders",
    summary="List document folders",
    tags=["📄 HR Documents"],
)
def list_folders(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    parent_id: Optional[int] = Query(None, description="Parent folder ID (null = root)"),
):
    return service.get_document_folders(db, current_user.organization_id, parent_id=parent_id)


@hr_router.get(
    "/document-folders/{folder_id}/breadcrumb",
    summary="Get folder breadcrumb path",
    tags=["📄 HR Documents"],
)
def folder_breadcrumb(
    folder_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_folder_breadcrumb(db, folder_id, current_user.organization_id)


@hr_router.post(
    "/document-folders",
    status_code=status.HTTP_201_CREATED,
    summary="Create a document folder",
    tags=["📄 HR Documents"],
)
def create_folder(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    name: str = Form(...),
    parent_id: Optional[int] = Form(None),
    company_category_id: Optional[int] = Form(None),
):
    _require_document_uploader(current_user)
    return service.create_document_folder(
        db,
        name=name,
        organization_id=current_user.organization_id,
        parent_id=parent_id,
        created_by=current_user.id,
        company_category_id=company_category_id,
        actor=current_user,
    )


@hr_router.patch(
    "/document-folders/{folder_id}",
    summary="Rename a document folder",
    tags=["📄 HR Documents"],
)
def rename_folder(
    folder_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    name: str = Form(...),
):
    return service.rename_document_folder(db, folder_id, name, current_user.organization_id, actor=current_user)


@hr_router.delete(
    "/document-folders/{folder_id}",
    summary="Delete a document folder (company folders must be empty; others move their contents up)",
    tags=["📄 HR Documents"],
)
def delete_folder(
    folder_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    service.delete_document_folder(db, folder_id, current_user.organization_id, actor=current_user)
    return {"message": f"Folder {folder_id} deleted."}


@hr_router.post(
    "/document-folders/{folder_id}/assign",
    summary="Assign all documents in a folder to employees",
    tags=["📄 HR Documents"],
)
def assign_folder(
    folder_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    employee_ids: str = Form(..., description="Comma-separated employee IDs"),
    notes: Optional[str] = Form(None),
):
    ids = [int(x.strip()) for x in employee_ids.split(",") if x.strip().isdigit()]
    if not ids:
        raise HTTPException(status_code=400, detail="No valid employee IDs provided")
    return service.assign_folder_to_employees(
        db,
        folder_id=folder_id,
        employee_ids=ids,
        assigned_by=current_user.id,
        organization_id=current_user.organization_id,
        notes=notes,
    )
