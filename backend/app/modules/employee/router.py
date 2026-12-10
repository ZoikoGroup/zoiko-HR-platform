import io
import json
import logging
import os
import re
import uuid
from datetime import datetime
from typing import Optional, List, Union

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import func
from app.core.security import verify_password
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.client_ip import get_client_ip
from app.core.dependencies import get_current_user, get_current_admin, get_current_org_admin
from app.core.rate_limiter import limiter
from app.core.exceptions import NotFoundException, BadRequestException

logger = logging.getLogger("zoiko.employee.router")

from app.modules.super_admin.models import AuditLog, AuditAction, LoginActivity

from app.modules.employee import ownership
from app.modules.employee import roles as roles_mod
from app.modules.employee import service
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.employee.schema import (
    EmployeeCreate, EmployeeUpdate, EmployeeResponse, EmployeeListResponse,
    LoginRequest, OrganizationSelectionResponse, SelectOrganizationRequest, MfaEnrollRequest, MyMfaCode, StepUpRequest, RegisterRequest, SendRegistrationOtpRequest, VerifyRegistrationOtpRequest, ForgotPasswordRequest, TokenResponse, RefreshRequest, SuccessResponse,
    UserCreateRequest, UserUpdateRequest, UserResponse, UserListResponse,
    PasswordResetResponse, PasswordResetRequest, ChangePasswordRequest, TokenPasswordRequest,
    ChangeManagerRequest, ConfirmProbationRequest,
    EmployeeCompensationCreate, EmployeeCompensationUpdate, EmployeeCompensationResponse,
    EmployeeBenefitCreate, EmployeeBenefitResponse,
    EmployeeDashboardResponse,
    EmployeeExportRequest,
    EmployeeLifecycleResponse,
    EmployeeProfileResponse,
    EmployeeProfileUpdate,
    ExitEmployeeRequest,
    PromoteEmployeeRequest,
    ResignationRequest,
    TransferEmployeeRequest,
    ImportResultResponse,
    BulkEmployeeDeleteRequest,
    BulkDeleteResultResponse,
    EmployeeSelfUpdate,
    ContactHRRequest,
)
from app.modules.hr.schemas import (
    LeaveRequestCreate, LeaveRequestResponse,
    TravelRequestCreate, TravelRequestResponse,
    TravelExpenseCreateSimple, TravelExpenseResponse,
    HrDocumentResponse, HrDocumentUpdate, HrDocumentStatusUpdate,
)
from app.modules.hr import service as hr_service
from app.services.email_service import LOGIN_URL

auth_router = APIRouter(prefix="/auth", tags=["Authentication"])
employee_router = APIRouter(prefix="/hr", tags=["Employees"])


def _is_super_admin(user) -> bool:
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    return role == UserRole.SUPER_ADMIN.value


def _role_str(user) -> str:
    return user.role.value if hasattr(user.role, "value") else str(user.role)


def _may_use_profile(current_user, employee_id: int) -> bool:
    """Bank and identity details belong to their owner; admins/HR may open any profile in the organization."""
    if current_user.id == employee_id:
        return True
    return _role_str(current_user) in ("admin", "hr_admin", "super_admin")


def _audit_user_action(db, actor, action, target, details: dict) -> None:
    """Audit row for a sensitive user-management action. Never put passwords,
    hashes or tokens in `details`."""
    db.add(AuditLog(
        action=action, entity_type="Employee", entity_id=target.id,
        performed_by=actor.id, performed_by_email=actor.email, details=details,
    ))


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

def _record_sign_in(request: Request, db: Session, result: dict, method: str = "password") -> dict:
    employee = result.get("employee")
    if result.pop("support_session", False):
        return result                       # a temporary support sign-in is recorded on its own session, not as the admin's login
    if employee:
        ip = get_client_ip(request)
        ua = request.headers.get("user-agent")
        login_activity = LoginActivity(
            user_id=employee.id,
            email=employee.email,
            organization_id=employee.organization_id,
            ip_address=ip,
            user_agent=ua,
            status="success",
        )
        db.add(login_activity)
        audit = AuditLog(
            action=AuditAction.LOGIN,
            entity_type="User",
            entity_id=employee.id,
            performed_by=employee.id,
            performed_by_email=employee.email,
            details={"ip": ip, "user_agent": ua, "method": method},
        )
        db.add(audit)
        from app.core.privacy import context as privacy_ctx
        # the platform's sign-in record has no organization (the platform filter shows it): written as SYSTEM (M5)
        with privacy_ctx.system_context(reason="sign-in: the platform's record of the sign-in"):
            db.commit()
    return result


@auth_router.post(
    "/login",
    response_model=Union[TokenResponse, OrganizationSelectionResponse],
    summary="Login and get access token",
    description="When the address has a matching account in more than one organization, no tokens are issued: the answer "
                "lists the organizations (requires_org_selection) and POST /auth/login/select-organization completes the "
                "sign-in for the one chosen.",
)
@limiter.limit("10/minute")
def login(request: Request, data: LoginRequest, db: Session = Depends(get_db)):
    return _record_sign_in(request, db, service.login_employee(db, data))


@auth_router.post(
    "/login/select-organization",
    response_model=TokenResponse,
    summary="Finish signing in to the organization chosen from the list /auth/login returned",
)
@limiter.limit("10/minute")
def login_select_organization(request: Request, data: SelectOrganizationRequest, db: Session = Depends(get_db)):
    return _record_sign_in(request, db, service.login_selected_organization(
        db, data.selection_token, data.organization_id, mfa_code=data.mfa_code))


# ── Confirming an e-mail address ─────────────────────────────────────────────

class VerifyEmailRequest(BaseModel):
    token: str


class ResendVerificationRequest(BaseModel):
    email: str


@auth_router.post("/verify-email", response_model=dict, summary="Confirm an email address from the emailed link")
@limiter.limit("20/minute")
def verify_email(request: Request, data: VerifyEmailRequest, db: Session = Depends(get_db)):
    return service.verify_email(db, data.token)


@auth_router.post("/resend-verification", response_model=dict, summary="Send a new confirmation link")
@limiter.limit("5/hour")
def resend_verification(request: Request, data: ResendVerificationRequest, db: Session = Depends(get_db)):
    return service.resend_email_verification(db, data.email)


# ── Sign in with Google ───────────────────────────────────────────────────────

class GoogleExchangeRequest(BaseModel):
    ticket: str


@auth_router.get("/google/status", response_model=dict, summary="Is Sign in with Google set up?")
def google_status():
    from app.modules.employee import google_auth
    return {"enabled": google_auth.is_configured()}


@auth_router.get("/google/login", summary="Start Sign in with Google", include_in_schema=True)
@limiter.limit("20/minute")
def google_login(request: Request, return_to: Optional[str] = None):
    """return_to: the app origin the button was pressed on (checked against CORS_ORIGINS / FRONTEND_URL). The browser is sent
    back there after Google, so a missing or local FRONTEND_URL cannot strand people on localhost (A1)."""
    from fastapi.responses import RedirectResponse
    from app.modules.employee import google_auth

    origin = google_auth.app_origin_from(return_to) or google_auth.app_origin_from(request.headers.get("referer"))
    if not google_auth.is_configured():
        return RedirectResponse(google_auth.frontend_login_url(origin, google_error="not_configured"), status_code=302)
    nonce = google_auth.new_nonce()
    response = RedirectResponse(google_auth.authorize_url(nonce, request, origin), status_code=302)
    response.set_cookie(
        google_auth.NONCE_COOKIE, nonce, max_age=google_auth.STATE_TTL_SECONDS, httponly=True,
        secure=str(request.url.scheme) == "https", samesite="lax", path="/auth/google",
    )
    return response


@auth_router.get("/google/callback", name="google_callback", summary="Google sends the browser back here", include_in_schema=True)
@limiter.limit("20/minute")
def google_callback(request: Request, db: Session = Depends(get_db), code: Optional[str] = None, state: Optional[str] = None, error: Optional[str] = None):
    from fastapi.responses import RedirectResponse
    from app.modules.employee import google_auth

    origin = google_auth.origin_in_state(state)

    def back(problem: Optional[str] = None, **params):
        if problem:
            # ids and reason codes only: never the e-mail address (ZHR-PRIV-001)
            google_auth.logger.info("[google] sign-in did not complete: %s", problem)
            params["google_error"] = problem
        response = RedirectResponse(google_auth.frontend_login_url(origin, **params), status_code=302)
        response.delete_cookie(google_auth.NONCE_COOKIE, path="/auth/google")
        return response

    if not google_auth.is_configured():
        return back("not_configured")
    if error:
        return back("cancelled" if error == "access_denied" else "failed")
    if not code or not google_auth.state_matches_browser(state or "", request.cookies.get(google_auth.NONCE_COOKIE)):
        return back("expired")
    profile = google_auth.verified_profile_for_code(code, request)
    email, problem = profile["email"], profile["error"]
    if problem:
        return back(problem)
    # Google proves the address, not which organization: every usable account for it goes into the one-time ticket, and the
    # exchange either signs in (one account) or asks the person to choose (several), exactly like a password sign-in.
    from app.modules.employee import identity
    from app.core.privacy import context as privacy_ctx
    with privacy_ctx.system_context(reason="Google sign-in: the accounts for the address Google verified"):
        accounts = identity.sign_in_candidates(db, email)
    if not accounts:
        # Google confirmed who they are, but they have no account yet: send them to Register with their address filled in
        # (the Register page explains there is no Zoiko HR account for this address yet).
        google_auth.logger.info("[google] no account for the verified address; sent to registration")
        response = RedirectResponse(google_auth.frontend_register_url(
            origin, google_email=email, google_name=profile.get("name") or "", google_proof=google_auth.make_signup_proof(email)),
            status_code=302)
        response.delete_cookie(google_auth.NONCE_COOKIE, path="/auth/google")
        return response
    changed = False
    for employee in accounts:
        if not employee.email_verified:   # Google has just confirmed this person controls the address
            employee.email_verified = True
            employee.email_verified_at = datetime.utcnow()
            changed = True
    if changed:
        with privacy_ctx.system_context(reason="Google sign-in: Google verified the address of each of these accounts"):
            db.commit()
    return back(google_ticket=google_auth.make_ticket([e.id for e in accounts]))


@auth_router.post("/google/exchange", response_model=Union[TokenResponse, OrganizationSelectionResponse],
                  summary="Trade the one-time Google ticket for tokens (or the list of organizations to choose from)")
@limiter.limit("20/minute")
def google_exchange(request: Request, data: GoogleExchangeRequest, db: Session = Depends(get_db)):
    from app.core.exceptions import UnauthorizedException
    from app.modules.employee import google_auth, identity

    from app.core.privacy import context as privacy_ctx
    employee_ids = google_auth.redeem_ticket_accounts(data.ticket)
    # M5: the ticket names accounts, possibly in several organizations; once ONE is resolved the request acts as it
    with privacy_ctx.system_context(reason="Google sign-in: the accounts this Google identity holds"):
        accounts = db.query(Employee).filter(Employee.id.in_(employee_ids)).order_by(Employee.id).all() if employee_ids else []
        if not accounts:
            raise UnauthorizedException(google_auth.ERRORS["expired"])
        employee, choices = identity.resolve_sign_in(db, accounts)
        if employee is None:
            return identity.selection_response(db, accounts[0].email, choices)
    privacy_ctx.identified_as(employee)
    if employee.mfa_enabled:
        # the one-time Google ticket cannot be retried with a code, so say how to sign in instead of a code box that cannot work
        from app.core.privacy import mfa
        raise UnauthorizedException("Your account uses an authenticator app. Sign in with your email and password, then enter the "
                                    "6-digit code from the app.") if not mfa.is_platform(employee) else UnauthorizedException(
            "Platform accounts sign in with email, password and the authenticator code.")
    return _record_sign_in(request, db, service.issue_login(db, employee), method="google")


@auth_router.post(
    "/register",
    response_model=dict,
    summary="Register a new organization",
)
@limiter.limit("5/minute")
def register(request: Request, data: RegisterRequest, db: Session = Depends(get_db)):
    from app.core import field_rules
    field_rules.check_registration(data)       # B7-B13: the same rules as the form, even when the form is bypassed
    return service.register_enterprise(db, data)



@auth_router.post(
    "/send-registration-otp",
    response_model=dict,
    summary="Send an OTP to the organization's registered email address",
)
@limiter.limit("5/minute")
def send_registration_otp(request: Request, data: SendRegistrationOtpRequest, db: Session = Depends(get_db)):
    return service.generate_and_send_registration_otp(db, data.registered_email, data.org_name)


@auth_router.post(
    "/verify-registration-otp",
    response_model=dict,
    summary="Verify an OTP sent to the organization's registered email address",
)
@limiter.limit("15/minute")
def verify_registration_otp(request: Request, data: VerifyRegistrationOtpRequest, db: Session = Depends(get_db)):
    is_valid = service.verify_registration_otp(db, data.registered_email, data.otp, consume=False)
    if not is_valid:
        raise BadRequestException("Invalid or expired verification code.")
    return {"valid": True, "message": "Verification code is valid."}


@auth_router.get(
    "/products",
    response_model=list[dict],
    summary="List active products for registration",
)
def list_products_public(db: Session = Depends(get_db)):
    from app.modules.billing import service as billing_service
    plans = billing_service.get_plans(db, active_only=True)
    return [billing_service.plan_to_dict(p) for p in plans]


@auth_router.get(
    "/me",
    response_model=EmployeeResponse,
    summary="Get current logged-in user",
)
def get_me(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.modules.employee.schema import EmployeeResponse as EmpResp
    emp_data = EmpResp.model_validate(current_user).model_dump()
    if current_user.organization_id:
        emp_data["products"] = ["hr"]
        from app.modules.hr.models import Organization
        from app.core import regions
        org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
        if org:
            emp_data["organization_country"] = org.country
            effective_country = current_user.country or current_user.work_country or org.country
            emp_data["currency"] = org.currency or regions.currency_for(effective_country, "USD")
            if not emp_data.get("work_country") and effective_country:
                emp_data["work_country"] = regions.country_code(effective_country)
        logger.debug("[PRODUCTS] GET /me: user=%s org_id=%s products=%s", current_user.email, current_user.organization_id, emp_data['products'])
    else:
        logger.debug("[PRODUCTS] GET /me: user=%s no organization, products=[]", current_user.email)
    return EmpResp.model_validate(emp_data)


@auth_router.post(
    "/logout",
    response_model=SuccessResponse,
    summary="Logout",
)
def logout(current_user=Depends(get_current_user), request: Request = None, db: Session = Depends(get_db)):
    ip = get_client_ip(request) if request else None
    audit = AuditLog(
        action=AuditAction.LOGOUT,
        entity_type="User",
        entity_id=current_user.id,
        performed_by=current_user.id,
        performed_by_email=current_user.email,
        details={"ip": ip},
    )
    db.add(audit)
    db.commit()
    return {"message": "Logged out successfully."}


# ── Second factor for platform accounts (ZHR-PRIV-001 B02) ─────────────────────────────────────────────────────────

def _platform_account(db: Session, email: str, password: str) -> Employee:
    """The platform account for these credentials, or the same generic refusal a wrong password gets (no enumeration)."""
    from app.core.exceptions import UnauthorizedException
    from app.core.privacy import mfa
    # platform accounts only (organization_id IS NULL): the same address may also have organization accounts
    from app.modules.employee import identity
    from app.core.privacy import context as privacy_ctx
    with privacy_ctx.system_context(reason="platform second factor: the platform account for these credentials"):
        employee = identity.account_in_organization(db, email, None)
    if not employee or not verify_password(password, employee.hashed_password) or not mfa.is_platform(employee) or not employee.is_active:
        raise UnauthorizedException("Invalid email or password.")
    return employee


@auth_router.post("/mfa/enroll/start", summary="Begin setting up the authenticator app (platform accounts)")
@limiter.limit("5/minute")
def mfa_enroll_start(request: Request, data: MfaEnrollRequest, db: Session = Depends(get_db)):
    """Needs the account's password (a platform account without a factor cannot sign in yet). Returns the secret ONCE; it is not
    active until /confirm proves the app has it. A second start replaces an unconfirmed secret, never an active one."""
    from app.core.exceptions import BadRequestException
    from app.core.privacy import mfa
    employee = _platform_account(db, data.email, data.password)
    if employee.mfa_enabled:
        raise BadRequestException("A second factor is already set up for this account. Ask another platform administrator to reset it.")
    info = mfa.begin_enrollment(employee)
    db.commit()
    return info


@auth_router.post("/mfa/enroll/confirm", response_model=TokenResponse, summary="Confirm the authenticator app and sign in")
@limiter.limit("10/minute")
def mfa_enroll_confirm(request: Request, data: MfaEnrollRequest, db: Session = Depends(get_db)):
    from app.core.exceptions import BadRequestException, ZoikoException
    from app.core.privacy import mfa
    employee = _platform_account(db, data.email, data.password)
    if employee.mfa_enabled or not employee.mfa_secret:
        raise BadRequestException("Start the setup first.")
    if not mfa.verify_code(employee, data.code):
        raise ZoikoException(401, mfa.MFA_INVALID_CODE, "That code is not valid. Check the code and try again.")
    from datetime import datetime as _dt
    employee.mfa_enabled, employee.mfa_enrolled_at = True, _dt.utcnow()
    db.add(AuditLog(action=AuditAction.CONFIG_CHANGE, entity_type="User", entity_id=employee.id, performed_by=employee.id,
                    performed_by_email=employee.email, details={"event": "mfa.enrolled"}))
    db.commit()
    import time as _time
    return _record_sign_in(request, db, service.issue_login(db, employee, mfa_verified_at=int(_time.time())), method="password+mfa")


@auth_router.post("/mfa/step-up", summary="Confirm it is you: a fresh access token carrying a fresh second-factor check")
@limiter.limit("10/minute")
def mfa_step_up(request: Request, data: StepUpRequest, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.core.exceptions import ZoikoException
    from app.core.privacy import mfa
    from app.core.security import create_access_token
    import time as _time
    if not mfa.is_platform(current_user) or not current_user.mfa_enabled:
        raise ZoikoException(400, "MFA_NOT_ENROLLED", "No second factor is set up for this account.")
    if not mfa.verify_code(current_user, data.code):
        raise ZoikoException(401, mfa.MFA_INVALID_CODE, "That code is not valid. Check the code and try again.")
    db.commit()
    from datetime import timedelta
    from app.config import settings as _settings
    token = create_access_token(data={"sub": current_user.email, "role": "super_admin", "id": current_user.id, "organization_id": None,
                                      "aud": "zoiko-hr", "mfa_at": int(_time.time())},
                                expires_delta=timedelta(minutes=max(int(_settings.PLATFORM_IDLE_TIMEOUT_MINUTES), 1)))
    return {"access_token": token, "token_type": "bearer"}


@auth_router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
    description="Send a valid refresh token, get a new access token.",
)
def refresh_token(data: RefreshRequest, db: Session = Depends(get_db)):
    from app.core.security import decode_access_token, create_access_token
    from app.core.exceptions import UnauthorizedException

    payload = decode_access_token(data.refresh_token)
    if not payload or "id" not in payload:
        raise UnauthorizedException("Invalid or expired refresh token.")
    if "role" in payload:                         # an access token is not a refresh token
        raise UnauthorizedException("Invalid or expired refresh token.")
    if payload.get("sls"):                        # temporary support sign-in: only while its session is still live
        from app.modules.support_login import service as support_login
        return support_login.refresh(db, payload, data.refresh_token)

    from app.core.privacy import context as privacy_ctx
    # M5: a refresh token carries no organization the request context trusts yet: find the ONE account it names, then
    # act as that account for the rest of the request
    with privacy_ctx.system_context(reason="token refresh: the account the signed refresh token names"):
        employee = db.query(Employee).filter(Employee.id == payload["id"]).first()
    if employee is not None:
        privacy_ctx.identified_as(employee)
    # The refresh token names ONE account: its id, address and organization must all still be that account's (an address
    # can have an account in several organizations, so the id alone is not trusted to mean the same person-in-organization).
    if employee is not None and (
        ("sub" in payload and (payload.get("sub") or "").strip().lower() != (employee.email or "").strip().lower())
        or ("organization_id" in payload and payload.get("organization_id") != employee.organization_id)
    ):
        raise UnauthorizedException("Invalid or expired refresh token.")
    if employee and employee.organization_id:
        # before the is_active check: a deleted organization deactivates its users
        from app.core import org_access
        oa = org_access.get_org_access(db, employee.organization_id)
        if oa.deleted:
            from app.modules.super_admin import organization_service
            raise UnauthorizedException(organization_service.DELETED_ORG_MESSAGE)
    if not employee or not employee.is_active:
        raise UnauthorizedException("Employee not found or inactive.")

    if employee.organization_id:
        from app.core import org_access
        oa = org_access.get_org_access(db, employee.organization_id)
        if oa.status in ("active", "approved") and oa.evaluation_block_reason:
            raise UnauthorizedException(oa.evaluation_block_reason)

    from app.core.security import token_predates_password_change
    if token_predates_password_change(payload, employee):
        raise UnauthorizedException("Your password was changed. Please log in again.")

    role_value = employee.role.value if hasattr(employee.role, "value") else employee.role
    ttl = None
    if role_value == "super_admin":
        from datetime import timedelta
        from app.config import settings as _settings
        ttl = timedelta(minutes=max(int(_settings.PLATFORM_IDLE_TIMEOUT_MINUTES), 1))      # the platform's short access token
    new_token = create_access_token(data={
        "sub": employee.email,
        "role": role_value,
        "id": employee.id,
        "organization_id": employee.organization_id,
        "aud": "zoiko-hr",
    }, expires_delta=ttl)
    from app.modules.employee.schema import EmployeeResponse as EmpResp
    emp_data = EmpResp.model_validate(employee).model_dump()
    if employee.organization_id:
        emp_data["products"] = ["hr"]
    employee_serialized = EmpResp.model_validate(emp_data)

    return {
        "access_token": new_token,
        "refresh_token": data.refresh_token,
        "token_type": "bearer",
        "employee": employee_serialized,
    }


@auth_router.post(
    "/change-password",
    response_model=SuccessResponse,
    summary="Change current user password",
)
def change_password(
    data: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.change_password(
        db,
        employee_id=current_user.id,
        current_password=data.current_password,
        new_password=data.new_password,
    )


# ── Two-factor sign-in for one's own account (Employee QA BUG-77) ─────────────────────────────────────────────────────

@auth_router.get("/me/mfa", summary="Is the authenticator app turned on for my account?")
def my_mfa_status(current_user=Depends(get_current_user)):
    return {"enabled": bool(current_user.mfa_enabled)}


@auth_router.post("/me/mfa/start", summary="Begin setting up the authenticator app for my account")
@limiter.limit("5/minute")
def my_mfa_start(request: Request, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Returns the secret ONCE (and its otpauth link for a QR code). Nothing changes at sign-in until /confirm proves the app has it."""
    from app.core.exceptions import BadRequestException
    from app.core.privacy import mfa
    me = db.query(Employee).filter(Employee.id == current_user.id).first()
    if me.mfa_enabled:
        raise BadRequestException("Two-factor authentication is already on for your account.")
    info = mfa.begin_enrollment(me)
    db.commit()
    return info


@auth_router.post("/me/mfa/confirm", summary="Turn on two-factor sign-in with a code from the app")
@limiter.limit("10/minute")
def my_mfa_confirm(request: Request, data: MyMfaCode, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from datetime import datetime as _dt
    from app.core.exceptions import BadRequestException, ZoikoException
    from app.core.privacy import mfa
    me = db.query(Employee).filter(Employee.id == current_user.id).first()
    if me.mfa_enabled:
        return {"enabled": True}
    if not me.mfa_secret:
        raise BadRequestException("Start the setup first.")
    if not mfa.verify_code(me, data.code):
        raise ZoikoException(400, mfa.MFA_INVALID_CODE, "That code is not valid. Enter the 6-digit code your app shows now.")
    me.mfa_enabled, me.mfa_enrolled_at = True, _dt.utcnow()
    db.add(AuditLog(action=AuditAction.CONFIG_CHANGE, entity_type="User", entity_id=me.id, performed_by=me.id,
                    performed_by_email=me.email, details={"event": "mfa.enrolled"}))
    db.commit()
    return {"enabled": True}


@auth_router.post("/me/mfa/disable", summary="Turn off two-factor sign-in (needs a current code)")
@limiter.limit("10/minute")
def my_mfa_disable(request: Request, data: MyMfaCode, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.config import settings
    from app.core.exceptions import BadRequestException, ZoikoException
    from app.core.privacy import mfa
    me = db.query(Employee).filter(Employee.id == current_user.id).first()
    if not me.mfa_enabled:
        return {"enabled": False}
    if mfa.is_platform(me) and settings.PLATFORM_MFA_REQUIRED:
        raise BadRequestException("Platform accounts must keep two-factor authentication on.")
    if not mfa.verify_code(me, data.code):
        raise ZoikoException(400, mfa.MFA_INVALID_CODE, "That code is not valid. Enter the 6-digit code your app shows now.")
    me.mfa_enabled, me.mfa_secret, me.mfa_last_step = False, None, None
    db.add(AuditLog(action=AuditAction.CONFIG_CHANGE, entity_type="User", entity_id=me.id, performed_by=me.id,
                    performed_by_email=me.email, details={"event": "mfa.disabled"}))
    db.commit()
    return {"enabled": False}


@auth_router.post(
    "/me/forgot-password",
    response_model=dict,
    summary="Email yourself a password reset link (signed-in user)",
)
@limiter.limit("3/minute")
def forgot_my_password(request: Request, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.request_own_password_reset(db, current_user)


# ── Single-Use Action Links (invite / reset) ─────────────────────────────────


def _invalid_token_page() -> HTMLResponse:
    """One byte-identical page for every invalid state (unknown, expired, used,
    wrong purpose) — the GET endpoint must not disclose which."""
    return HTMLResponse(
        status_code=400,
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;"
            "padding:32px;text-align:center;\">"
            "<h1 style=\"color:#7C3AED;\">Zoiko HR Security</h1>"
            "<p style=\"color:#374151;line-height:1.6;\">This link is no longer valid. Please request a new one.</p>"
            "</div></body></html>"
        ),
    )


def _action_form_page(title: str, token: str, action_path: str) -> HTMLResponse:
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;\">"
            f"<h1 style=\"color:#7C3AED;\">{title}</h1>"
            "<p style=\"color:#6B7280;font-size:13px;\">Choose a strong password you have not used for this account before.</p>"
            "<input id=\"password\" type=\"password\" placeholder=\"New password (min 8 characters)\" "
            "style=\"width:100%;padding:12px;margin:12px 0;border:1px solid #D1D5DB;border-radius:8px;box-sizing:border-box;\"/>"
            "<p id=\"error\" style=\"color:#DC2626;font-size:13px;display:none;\"></p>"
            "<button onclick=\"submitForm()\" "
            "style=\"width:100%;background:#FF7A00;color:#ffffff;padding:12px;border:none;border-radius:24px;"
            "font-size:15px;font-weight:bold;cursor:pointer;\">Continue</button>"
            "<script>"
            f"var TOKEN={json.dumps(token)};"
            f"var PATH={json.dumps(action_path)};"
            "var busy=false;"
            "function submitForm(){"
            "if(busy)return;"
            "var p=document.getElementById('password').value;"
            "var e=document.getElementById('error');"
            "if(!p||p.length<8){e.textContent='Password must be at least 8 characters.';e.style.display='block';return;}"
            "busy=true;"
            "document.querySelector('button').disabled=true;"
            "document.querySelector('button').textContent='Submitting…';"
            "fetch(PATH,{method:'POST',headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({token:TOKEN,password:p})})"
            ".then(function(r){return r.json().then(function(j){return {ok:r.ok,json:j};});})"
            ".then(function(res){"
            "if(res.ok){document.body.innerHTML="
            "'<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;text-align:center;\">"
            "<h1 style=\"color:#059669;\">All set</h1><p style=\"color:#374151;\">Your password has been set. "
            "<a href=\"" + LOGIN_URL + "\">Sign in to Zoiko HR</a>.</p></div>';}"
            "else{busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent=(typeof res.json.message==='string'&&res.json.message)||(typeof res.json.detail==='string'&&res.json.detail)||(Array.isArray(res.json.detail)&&res.json.detail[0]&&res.json.detail[0].msg)||'Something went wrong.';e.style.display='block';}"
            "})"
            ".catch(function(){busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent='Network error. Please try again.';e.style.display='block';});}"
            "</script>"
            "</div></body></html>"
        ),
    )


@auth_router.get(
    "/accept-invite",
    response_class=HTMLResponse,
    summary="Render the account-setup form from an invitation link",
    include_in_schema=False,
)
def accept_invite_form(token: str = Query(...), db: Session = Depends(get_db)):
    ctx = service.validate_action_token(db, token, service.SecurityActionPurpose.INVITE)
    if ctx is None:
        return _invalid_token_page()
    return _action_form_page("Set up your account", ctx["token"], "/auth/accept-invite")


@auth_router.post(
    "/accept-invite",
    summary="Complete account setup from an invitation link",
)
@limiter.limit("10/minute")
def accept_invite(request: Request, data: TokenPasswordRequest, db: Session = Depends(get_db)):
    return service.complete_action_token(db, data.token, service.SecurityActionPurpose.INVITE, data.password)


@auth_router.get(
    "/reset-password",
    response_class=HTMLResponse,
    summary="Render the password-reset form from a reset link",
    include_in_schema=False,
)
def reset_password_form(token: str = Query(...), db: Session = Depends(get_db)):
    ctx = service.validate_action_token(db, token, service.SecurityActionPurpose.RESET)
    if ctx is None:
        return _invalid_token_page()
    return _action_form_page("Reset your password", ctx["token"], "/auth/reset-password")


@auth_router.post(
    "/reset-password",
    summary="Set a new password from a reset link",
)
@limiter.limit("10/minute")
def reset_password(request: Request, data: TokenPasswordRequest, db: Session = Depends(get_db)):
    return service.complete_action_token(db, data.token, service.SecurityActionPurpose.RESET, data.password)


@auth_router.post(
    "/forgot-password",
    response_model=dict,
    summary="Request a password reset link for an organization admin",
    description="Public endpoint. Always returns the same message to avoid revealing whether an email is registered.",
)
@limiter.limit("5/minute")
def forgot_password(request: Request, data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    return service.request_password_reset(db, data.email)


# ═══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT ENDPOINTS (Organization Admin)
# ═══════════════════════════════════════════════════════════════════════════════

@employee_router.get(
    "/admin/users",
    response_model=UserListResponse,
    summary="List users in the organization",
    dependencies=[Depends(get_current_admin)],
)
def list_users(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    search: Optional[str] = Query(None, description="Search by name, email, or code"),
    role: Optional[str] = Query(None, description="Filter by role"),
    status: Optional[str] = Query(None, description="Filter by status: active, inactive"),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=100, description="Items per page"),
):
    role_filter = None
    if role:
        try:
            role_filter = UserRole(role)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid role: {role}")

    return service.get_organization_users(
        db,
        organization_id=current_user.organization_id,
        search=search,
        role=role_filter,
        status=status,
        page=page,
        per_page=per_page,
    )


@employee_router.post(
    "/admin/users",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user",
    dependencies=[Depends(get_current_admin)],
)
def create_user(
    data: UserCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # One rule set (employee/roles.py) decides who may assign which role and
    # which organization the new user belongs to.
    target_organization_id = roles_mod.resolve_target_organization(
        db, current_user, data.role, data.organization_id, data.confirm_super_admin,
    )
    current_role = _role_str(current_user)

    employee, temp_password = service.create_organization_user(
        db, data,
        organization_id=target_organization_id,
        created_by_id=current_user.id,
        actor=current_user,
    )

    _audit_user_action(
        db, current_user, AuditAction.CREATE, employee,
        {"event": "user.created", "role": data.role.value, "organization_id": target_organization_id,
         "target_email": employee.email, "confirmed_super_admin": bool(data.confirm_super_admin) or None},
    )
    db.commit()

    if data.role in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
        return {
            "message": f"Invitation sent to {employee.email}. They will set up their own password via the secure link.",
            "user": UserResponse.model_validate(employee),
            "temporary_password": None,
        }

    return {
        "message": f"User {employee.full_name} created successfully.",
        "user": UserResponse.model_validate(employee),
        "temporary_password": temp_password,
    }


@employee_router.get(
    "/admin/users/{user_id}",
    response_model=UserResponse,
    summary="Get user details",
    dependencies=[Depends(get_current_admin)],
)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_organization_user(
        db, user_id, current_user.organization_id,
        skip_org_filter=_is_super_admin(current_user),
    )


@employee_router.put(
    "/admin/users/{user_id}",
    response_model=UserResponse,
    summary="Update a user",
    dependencies=[Depends(get_current_admin)],
)
def update_user(
    user_id: int,
    data: UserUpdateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Get the existing user to check their role
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    
    # Validate role hierarchy: what roles can the current user edit?
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)
    
    if current_role == "hr_admin":
        # HR Admin cannot edit ADMIN or SUPER_ADMIN roles
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(
                status_code=403,
                detail=f"You do not have permission to edit users with role '{target_role}'. HR Admins can only edit HR staff and employees."
            )
    
    old_role = target_role
    if data.role is not None and data.role.value != old_role:
        if existing_user.id == current_user.id:
            raise HTTPException(status_code=403, detail="You cannot change your own role.")
        # Same rules as creation: the caller must be allowed to assign the new
        # role, and the user must stay in a valid organization for it.
        roles_mod.resolve_target_organization(
            db, current_user, data.role,
            None if roles_mod.is_platform_role(data.role) else existing_user.organization_id,
            data.confirm_super_admin,
        )
        if roles_mod.is_platform_role(data.role):
            raise HTTPException(status_code=400, detail="Convert an existing user to Super Admin by creating a new Super Admin account instead.")
        if roles_mod.is_platform_role(old_role):
            raise HTTPException(status_code=400, detail="A Super Admin's role cannot be changed here.")

    updated = service.update_organization_user(
        db, user_id, data,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
    )
    if data.role is not None and data.role.value != old_role:
        _audit_user_action(
            db, current_user, AuditAction.UPDATE, updated,
            {"event": "user.role_changed", "from": old_role, "to": data.role.value, "target_email": updated.email},
        )
        db.commit()
        from app.modules.hr.documents.hooks import on_employee_role_changed
        on_employee_role_changed(db, updated, from_role=old_role, to_role=data.role.value, changed_by=current_user.id)
    return updated


@employee_router.delete(
    "/admin/users/{user_id}",
    response_model=UserResponse,
    summary="Deactivate (soft-delete) a user",
    dependencies=[Depends(get_current_admin)],
)
def deactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Get the existing user to check their role
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    
    # Validate role hierarchy
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)
    
    if current_role == "hr_admin":
        # HR Admin cannot deactivate ADMIN or SUPER_ADMIN roles
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(
                status_code=403,
                detail=f"You do not have permission to deactivate users with role '{target_role}'."
            )
    
    return service.deactivate_organization_user(
        db, user_id,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
    )


@employee_router.delete(
    "/admin/users/{user_id}/hard-delete",
    response_model=SuccessResponse,
    summary="Permanently delete a user and all associated records",
    dependencies=[Depends(get_current_admin)],
)
def hard_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Get the existing user to check their role
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    target_name = existing_user.full_name

    # Validate role hierarchy
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)

    if current_role == "hr_admin":
        # HR Admin cannot delete ADMIN or SUPER_ADMIN roles
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(
                status_code=403,
                detail=f"You do not have permission to delete users with role '{target_role}'."
            )

    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")

    try:
        service.hard_delete_employee(db, user_id, organization_id=current_user.organization_id)
    except Exception as exc:
        db.rollback()
        logger.error("Hard-delete of user %s failed: %s", user_id, exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to permanently delete user '{target_name}'. No changes were committed.",
        ) from exc
    return {"message": f"User {target_name} has been permanently deleted."}


@employee_router.post(
    "/admin/users/{user_id}/activate",
    response_model=UserResponse,
    summary="Activate a user",
    dependencies=[Depends(get_current_admin)],
)
def activate_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Get the existing user to check their role
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    
    # Validate role hierarchy
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)
    
    if current_role == "hr_admin":
        # HR Admin cannot activate ADMIN or SUPER_ADMIN roles
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(
                status_code=403,
                detail=f"You do not have permission to activate users with role '{target_role}'."
            )
    
    return service.activate_organization_user(
        db, user_id,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
    )


@employee_router.post(
    "/admin/users/{user_id}/suspend",
    response_model=UserResponse,
    summary="Suspend a user",
    dependencies=[Depends(get_current_admin)],
)
def suspend_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)
    if current_role == "hr_admin":
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(status_code=403, detail=f"Cannot suspend user with role '{target_role}'.")
    return service.suspend_organization_user(
        db, user_id,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
    )


@employee_router.post(
    "/admin/users/{user_id}/archive",
    response_model=UserResponse,
    summary="Archive a user",
    dependencies=[Depends(get_current_admin)],
)
def archive_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )
    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)
    if current_role == "hr_admin":
        if target_role in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.BILLING_ADMIN]:
            raise HTTPException(status_code=403, detail=f"Cannot archive user with role '{target_role}'.")
    return service.archive_organization_user(
        db, user_id,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
    )


@employee_router.post(
    "/admin/users/{user_id}/reset-password",
    response_model=PasswordResetResponse,
    summary="Reset user password (email link or temporary password)",
    dependencies=[Depends(get_current_admin)],
)
@limiter.limit("10/minute")
def reset_user_password(
    request: Request,
    user_id: int,
    data: PasswordResetRequest = Body(default_factory=PasswordResetRequest),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    skip_org_filter = _is_super_admin(current_user)
    existing_user = service.get_organization_user(
        db, user_id, current_user.organization_id, skip_org_filter,
    )

    current_role = _role_str(current_user)
    target_role = existing_user.role.value if hasattr(existing_user.role, 'value') else str(existing_user.role)

    if current_role == "hr_admin":
        # HR Admin cannot reset password for ADMIN or SUPER_ADMIN roles
        if target_role in [UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value, UserRole.BILLING_ADMIN.value]:
            raise HTTPException(
                status_code=403,
                detail=f"You do not have permission to reset password for users with role '{target_role}'."
            )
    if current_role == "admin" and target_role == UserRole.SUPER_ADMIN.value:
        raise HTTPException(status_code=403, detail="Only a Super Admin can reset a Super Admin's password.")

    user, temp_password = service.reset_user_password(
        db, user_id,
        organization_id=current_user.organization_id,
        updated_by_id=current_user.id,
        skip_org_filter=skip_org_filter,
        method=data.method,
    )
    _audit_user_action(
        db, current_user, AuditAction.PASSWORD_RESET, user,
        {"event": "user.password_reset", "method": data.method, "target_email": user.email,
         "target_role": target_role, "organization_id": user.organization_id},
    )
    db.commit()

    if temp_password is None:
        return PasswordResetResponse(
            message=f"Reset link sent to {user.email}. It expires in {service.RESET_TOKEN_TTL_MINUTES} minutes.",
            temporary_password=None, method="link",
        )
    return PasswordResetResponse(
        message=f"Temporary password set for {user.full_name or user.email}. They must change it at next login.",
        temporary_password=temp_password, method="temporary",
    )


@employee_router.get(
    "/admin/roles",
    summary="Roles the current user may assign (single source of truth)",
    dependencies=[Depends(get_current_admin)],
)
def list_assignable_roles(current_user=Depends(get_current_user)):
    return {"roles": roles_mod.assignable_roles(current_user.role)}


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@employee_router.get(
    "/employees/me",
    response_model=EmployeeResponse,
    summary="Get my own profile",
)
def get_my_profile(current_user=Depends(get_current_user)):
    return current_user


@employee_router.post(
    "/employees/me/contact-hr",
    response_model=dict,
    summary="Send a message to the HR team",
)
@limiter.limit("5/hour")
def contact_hr(
    request: Request,
    data: ContactHRRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.contact_hr(db, current_user, data.topic, data.message)


@employee_router.put(
    "/employees/me",
    response_model=EmployeeResponse,
    summary="Update my own profile",
)
def update_my_profile(
    data: EmployeeSelfUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from pydantic import ValidationError
    from app.core import field_rules
    from app.modules.employee.schema import self_update_problems
    problems = self_update_problems(data)
    try:
        update = EmployeeUpdate(**data.model_dump(exclude_unset=True))
    except ValidationError as exc:              # e.g. a disposable personal e-mail: a 422 on that field, never a 500
        for err in exc.errors():
            problems.setdefault(str(err["loc"][-1]), str(err["msg"]).removeprefix("Value error, "))
        field_rules.raise_if_errors(problems)
    # BUG-33: admins and HR admins hear about a change to the employee's emergency contacts
    contacts_sent = "emergency_contacts" in data.model_fields_set
    before = list(current_user.emergency_contacts or []) if contacts_sent else None
    saved = service.update_employee(
        db, current_user.id, update, current_user.organization_id, actor=current_user, extra_errors=problems,
    )
    if contacts_sent:
        from app.modules.employee.contact_change_notice import notify_admins
        notify_admins(db, saved, before, list(saved.emergency_contacts or []))
    return saved


@employee_router.post(
    "/employees",
    response_model=EmployeeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Onboard a new employee",
    dependencies=[Depends(get_current_admin)],
)
def create_employee(data: EmployeeCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    # the same rule set as "add user" decides who may assign which role (an organization admin cannot create a Super Admin)
    organization_id = roles_mod.resolve_target_organization(db, current_user, data.role, None, False)
    return service.create_employee(db, data, organization_id or current_user.organization_id, actor=current_user)


@employee_router.get(
    "/employees",
    response_model=EmployeeListResponse,
    summary="List employees with search and filters",
)
def list_employees(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=200, description="Results per page"),
    search: Optional[str] = Query(None, description="Search name/email/employee ID/code"),
    department_id: Optional[int] = Query(None, description="Filter by department ID"),
    status: Optional[EmployeeStatus] = Query(None, description="Filter by status"),
    include_all_roles: bool = Query(False, description="Include admin/HR-admin roles (e.g. for performance reviewer pickers)"),
    include_former: bool = Query(False, description="Also list people who have left or whose exit is approved (records "
                                                     "screens). Pickers leave it off: offboarded people are never offered."),
):
    # By default, filter out administrative roles — only HR staff, managers, and employees.
    # Some callers (e.g. performance goal/review/appraisal pickers) need every org member.
    visible_roles = None if include_all_roles else [UserRole.EMPLOYEE]
    # This list feeds the pickers across the product: offboarded people (left, or exit approved) are left out unless the
    # caller asks for them or for a specific status.
    return service.get_all_employees(db, page, per_page, search, department_id, status, current_user.organization_id, visible_roles,
                                     selectable_only=not include_former and status is None)


@employee_router.get(
    "/employees/{employee_id}",
    response_model=EmployeeResponse,
    summary="Get a single employee by ID",
)
@limiter.limit("120/minute")          # ID lookups are rate limited: walking IDs is how another tenant's records get probed (ZHR-PRIV-001 C07)
def get_employee(
    request: Request,
    employee_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_employee_by_id(db, employee_id, current_user.organization_id)


@employee_router.put(
    "/employees/{employee_id}",
    response_model=EmployeeResponse,
    summary="Update employee details",
    dependencies=[Depends(get_current_admin)],
)
def update_employee(
    employee_id: int,
    data: EmployeeUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.update_employee(db, employee_id, data, current_user.organization_id, actor=current_user)


@employee_router.delete(
    "/employees/{employee_id}",
    response_model=SuccessResponse,
    summary="Deactivate / terminate an employee",
    dependencies=[Depends(get_current_admin)],
)
def deactivate_employee(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service.deactivate_employee(db, employee_id, current_user.organization_id, actor=current_user)
    return {"message": f"Employee {employee_id} has been deactivated successfully."}


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE SELF-SERVICE — LEAVE
# ═══════════════════════════════════════════════════════════════════════════════

@employee_router.post(
    "/leaves",
    response_model=LeaveRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Apply for leave",
)
def create_leave(
    data: LeaveRequestCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if data.employee_id is None or current_user.role == UserRole.EMPLOYEE:
        data.employee_id = current_user.id          # an employee can only apply for themselves
    hr_service.check_leave_application(db, data, current_user.organization_id)      # dates, reason, clashes and balance
    return hr_service.create_leave_request(db, data, org_id=current_user.organization_id, actor=current_user)


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE SELF-SERVICE — TRAVEL
# ═══════════════════════════════════════════════════════════════════════════════

@employee_router.post(
    "/travel",
    response_model=TravelRequestResponse,
    summary="Create a travel request",
)
def create_travel(
    data: TravelRequestCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # only an organization admin or HR admin may raise a trip for someone else (audit T2); everyone else raises their own
    data.employee_id = ownership.on_behalf_employee_id(current_user, data.employee_id)
    hr_service.check_travel_dates(data.start_date, data.end_date, allow_past=ownership.is_admin(current_user))
    return hr_service.create_travel_request(db, data, organization_id=current_user.organization_id)


@employee_router.post(
    "/travel/expenses",
    response_model=TravelExpenseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a travel expense",
)
def create_travel_expense(
    data: TravelExpenseCreateSimple,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # only an organization admin or HR admin may file a claim for someone else (audit T2)
    data.employee_id = ownership.on_behalf_employee_id(current_user, data.employee_id)
    hr_service.check_expense_trip(db, data, current_user.organization_id)       # same organization, own trip (audit T4)
    hr_service.check_expense_limit(db, data, current_user.organization_id)      # over the expense limit: refused, with why
    return hr_service.create_travel_expense(db, data, organization_id=current_user.organization_id)


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE SELF-SERVICE — DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE MANAGEMENT ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

# ── DASHBOARD ────────────────────────────────────────────────────────────────

@employee_router.get(
    "/employee-management/dashboard",
    summary="Employee management dashboard",
    description="Returns employee statistics and analytics."
)
def employee_dashboard(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_employee_dashboard(db, current_user.organization_id)

# ── EMPLOYEES ────────────────────────────────────────────────────────────────

@employee_router.get(
    "/employee-management/employees",
    response_model=EmployeeListResponse,
    summary="List employees with search and filters",
    description="""
    Returns a paginated list of employees.

    **Query parameters:**
    - `page`          \u2192 page number (default: 1)
    - `per_page`      \u2192 results per page (default: 20, max: 100)
    - `search`        \u2192 search by name, email, employee ID, or employee code
    - `department_id` \u2192 filter by department
    - `status`        \u2192 filter by status (active, inactive, on_leave, terminated)
    """
)
def list_employees_mgmt(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page:          int                         = Query(1,    ge=1,   description="Page number"),
    per_page:      int                         = Query(20,   ge=1,   le=200, description="Results per page"),
    search:             Optional[str]               = Query(None, description="Search name/email/employee ID/code"),
    department_id:      Optional[int]               = Query(None, description="Filter by department ID"),
    status:             Optional[EmployeeStatus]    = Query(None, description="Filter by status"),
    employment_type:    Optional[EmploymentType]    = Query(None, description="Filter by employment type"),
    include_all_roles: bool = Query(False, description="Include admin/HR-admin roles (e.g. for performance reviewer pickers)"),
    selectable: bool = Query(False, description="A picker's list: leave out offboarded people (left, or exit approved)"),
):
    # Only show actual employees, exclude administrative roles, unless the caller opts in.
    # get_employees() treats a falsy visible_roles as "use the restrictive default", so
    # opting in means passing every role explicitly rather than None.
    visible_roles = list(UserRole) if include_all_roles else [UserRole.EMPLOYEE]
    return service.get_employees(db, page, per_page, search, department_id, status, employment_type, current_user.organization_id,
                                 visible_roles, selectable_only=selectable)


@employee_router.get(
    "/employee-management/employees/{employee_id}",
    response_model=EmployeeResponse,
    summary="Get a single employee by ID",
)
@limiter.limit("120/minute")
def get_employee_mgmt(
    request: Request,
    employee_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise NotFoundException("Employee", employee_id)          # another organization's employee looks exactly like a missing one
    return emp


@employee_router.post(
    "/employee-management/employees",
    response_model=EmployeeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new employee",
    dependencies=[Depends(get_current_admin)],
)
def create_employee_mgmt(data: EmployeeCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    # the same rule set as "add user" decides who may assign which role (an organization admin cannot create a Super Admin)
    organization_id = roles_mod.resolve_target_organization(db, current_user, data.role, None, False)
    return service.create_employee(db, data, organization_id or current_user.organization_id, actor=current_user)


@employee_router.post(
    "/employee-management/employees/import",
    response_model=ImportResultResponse,
    summary="Bulk import employees from Excel/CSV",
    dependencies=[Depends(get_current_admin)],
)
async def import_employees_mgmt(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    contents = await file.read()
    filename = file.filename or "import.xlsx"
    result = service.import_employees_from_file(
        db=db,
        file_bytes=contents,
        filename=filename,
        organization_id=current_user.organization_id,
        current_user_id=current_user.id,
        actor=current_user,
    )
    return ImportResultResponse(**result)


@employee_router.get(
    "/employee-management/employees/import/template-countries",
    summary="Countries with their own import template (currency and identifiers)",
)
def list_import_template_countries(current_user=Depends(get_current_user)):
    from app.modules.employee import import_countries
    return import_countries.summary()


@employee_router.get(
    "/employee-management/employees/import/template",
    summary="Download sample import template (optionally localised for a country)",
)
def download_import_template(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    country: Optional[str] = Query(None, description="Localise ID headers and the sample row, e.g. India, United States"),
):
    from fastapi.responses import StreamingResponse
    data = service._generate_import_template_bytes(country=country)
    slug = re.sub(r"[^a-z0-9]+", "-", str(country or "").strip().lower()).strip("-") or "default"
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=employee-import-template-{slug}.xlsx"},
    )


@employee_router.put(
    "/employee-management/employees/{employee_id}",
    response_model=EmployeeResponse,
    summary="Update employee details",
    dependencies=[Depends(get_current_admin)],
)
def update_employee_mgmt(
    employee_id: int,
    data: EmployeeUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    return service.update_employee(db, employee_id, data, organization_id=current_user.organization_id, actor=current_user)


@employee_router.delete(
    "/employee-management/employees/{employee_id}",
    response_model=SuccessResponse,
    summary="Delete an employee (active employees are deactivated; inactive ones are permanently deleted)",
    dependencies=[Depends(get_current_admin)],
)
def delete_employee_mgmt(employee_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    result = service.delete_employee(
        db,
        employee_id,
        organization_id=current_user.organization_id,
        current_user_id=current_user.id,
        actor=current_user,
    )
    return {"message": result["message"]}


@employee_router.post(
    "/employee-management/employees/bulk-delete",
    response_model=BulkDeleteResultResponse,
    summary="Bulk delete employees (active ones are deactivated; inactive ones are permanently deleted)",
    dependencies=[Depends(get_current_admin)],
)
def bulk_delete_employees_mgmt(
    data: BulkEmployeeDeleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.config import settings as _settings
    from app.core.privacy import approvals
    if len(data.ids) >= _settings.DUAL_CONTROL_BULK_THRESHOLD:
        held = approvals.gate_high_impact(db, current_user, "bulk_delete", {"ids": sorted(set(data.ids))}, data.approval_id)
        if held is not None:
            return held
    return service.bulk_delete_employees(
        db,
        data.ids,
        organization_id=current_user.organization_id,
        current_user_id=current_user.id,
        actor=current_user,
    )


@employee_router.post(
    "/employee-management/employees/delete-all",
    response_model=BulkDeleteResultResponse,
    summary="Delete all employees in the organization (active ones are deactivated; inactive ones are permanently deleted)",
    dependencies=[Depends(get_current_admin)],
)
def delete_all_employees_mgmt(approval_id: Optional[int] = Query(None), db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.core.privacy import approvals
    held = approvals.gate_high_impact(db, current_user, "delete_all_employees", {"scope": "organization"}, approval_id)
    if held is not None:
        return held
    return service.delete_all_employees(
        db,
        organization_id=current_user.organization_id,
        current_user_id=current_user.id,
        actor=current_user,
    )


@employee_router.delete(
    "/employee-management/employees/{employee_id}/hard-delete",
    response_model=SuccessResponse,
    summary="Permanently delete an employee and all related records",
    dependencies=[Depends(get_current_admin)],
)
def hard_delete_employee(employee_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    service.hard_delete_employee(db, employee_id, organization_id=current_user.organization_id)  # event recorded by bulk_hard_delete_employees
    return {"message": f"Employee {employee_id} has been permanently deleted."}


class BulkHardDeleteRequest(BaseModel):
    employee_ids: List[int]
    approval_id: Optional[int] = None


@employee_router.post(
    "/employee-management/employees/bulk-hard-delete",
    response_model=SuccessResponse,
    summary="Permanently delete multiple employees",
    dependencies=[Depends(get_current_admin)],
)
def bulk_hard_delete_employees(
    body: BulkHardDeleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.core.privacy import approvals
    held = approvals.gate_high_impact(db, current_user, "bulk_hard_delete", {"ids": sorted(set(body.employee_ids))}, body.approval_id)
    if held is not None:
        return held
    result = service.bulk_hard_delete_employees(
        db, body.employee_ids,
        organization_id=current_user.organization_id,
        actor=current_user,
    )
    return {
        "message": f"{len(result['deleted'])} employee(s) deleted. {len(result['failed'])} failed.",
        "failed": result["failed"],
    }


@employee_router.get(
    "/employee-management/employees/{employee_id}/profile",
    response_model=EmployeeProfileResponse,
    summary="Get employee profile",
)
def get_employee_profile_mgmt(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    if not _may_use_profile(current_user, employee_id):
        raise HTTPException(status_code=403, detail="You can only open your own profile.")
    return service.get_employee_profile(db, employee_id, organization_id=current_user.organization_id)


@employee_router.put(
    "/employee-management/employees/{employee_id}/profile",
    response_model=EmployeeProfileResponse,
    summary="Update employee profile",
)
def update_employee_profile_mgmt(
    employee_id: int,
    data: EmployeeProfileUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    emp = service.get_employee_by_id(db, employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    if not _may_use_profile(current_user, employee_id):
        raise HTTPException(status_code=403, detail="You can only change your own profile.")
    return service.update_employee_profile(db, employee_id, data, organization_id=current_user.organization_id, actor=current_user)


# ── ORGANIZATION STRUCTURE ────────────────────────────────────────────────────

@employee_router.get(
    "/employee-management/org-chart",
    response_model=dict,
    summary="Get organization chart",
)
def get_org_chart(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    organization_id: Optional[int] = Query(None, description="Filter by organization ID"),
):
    caller_role = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    if caller_role == "super_admin" and organization_id:
        target_org = organization_id
    else:
        target_org = current_user.organization_id
    return service.get_org_chart(db, target_org)


@employee_router.put(
    "/employee-management/change-manager",
    response_model=EmployeeResponse,
    summary="Change employee manager",
    dependencies=[Depends(get_current_admin)],
)
def change_manager_mgmt(
    data: ChangeManagerRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    emp = service.get_employee_by_id(db, data.employee_id, organization_id=current_user.organization_id)
    if current_user.organization_id and emp.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Access denied")
    return service.change_manager(db, data, organization_id=current_user.organization_id)

# ── EMPLOYEE LIFECYCLE ─────────────────────────────────────────────────────────

@employee_router.get(
    "/employee-management/lifecycle",
    response_model=list[EmployeeLifecycleResponse],
    summary="Get employee lifecycle events",
)
def get_employee_lifecycle_mgmt(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return service.get_employee_lifecycle(db, employee_id, current_user.organization_id)


@employee_router.post(
    "/employee-management/confirm",
    response_model=EmployeeLifecycleResponse,
    summary="Confirm employee probation",
    dependencies=[Depends(get_current_admin)],
)
def confirm_probation_mgmt(
    data: ConfirmProbationRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.confirm_probation(db, data, current_user.organization_id)


@employee_router.post(
    "/employee-management/promote",
    response_model=EmployeeLifecycleResponse,
    summary="Promote employee",
    dependencies=[Depends(get_current_admin)],
)
def promote_employee_mgmt(
    data: PromoteEmployeeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.promote_employee(db, data, current_user.organization_id)


@employee_router.post(
    "/employee-management/transfer",
    response_model=EmployeeLifecycleResponse,
    summary="Transfer employee",
    dependencies=[Depends(get_current_admin)],
)
def transfer_employee_mgmt(
    data: TransferEmployeeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.transfer_employee(db, data, current_user.organization_id)


@employee_router.post(
    "/employee-management/resign",
    response_model=EmployeeLifecycleResponse,
    summary="Resign employee",
    dependencies=[Depends(get_current_admin)],
)
def resign_employee_mgmt(
    data: ResignationRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.resign_employee(db, data, current_user.organization_id, actor=current_user)


@employee_router.post(
    "/employee-management/exit",
    response_model=EmployeeLifecycleResponse,
    summary="Exit employee",
    dependencies=[Depends(get_current_admin)],
)
def exit_employee_mgmt(
    data: ExitEmployeeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.exit_employee(db, data, current_user.organization_id, actor=current_user)

# ── REPORTS ─────────────────────────────────────────────────────────────────────

@employee_router.get(
    "/employee-management/reports",
    summary="Get employee reports",
    dependencies=[Depends(get_current_admin)],
)
def get_employee_reports_mgmt(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    department_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    report_type: Optional[str] = Query(None),
):
    filters = {}
    if department_id: filters["department_id"] = department_id
    if status:
        if status not in {s.value for s in EmployeeStatus}:
            raise HTTPException(status_code=422, detail=f"Invalid status: {status}")
        filters["status"] = status
    if search: filters["search"] = search
    if report_type: filters["report_type"] = report_type
    return service.get_employee_reports(db, filters or None, current_user.organization_id)


@employee_router.post(
    "/employee-management/export",
    response_model=list[EmployeeResponse],
    summary="Export employee reports",
    dependencies=[Depends(get_current_admin)],
)
def export_employee_reports_mgmt(
    data: EmployeeExportRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.export_employee_reports(db, data, current_user.organization_id)


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEE COMPENSATION & BENEFITS
# ═══════════════════════════════════════════════════════════════════════════════

@employee_router.get("/compensation/employee-compensation", response_model=list[EmployeeCompensationResponse], summary="List employee compensation")
def get_employee_compensations(db: Session = Depends(get_db), current_user=Depends(get_current_user), employee_id: Optional[int] = Query(None)):
    return service.get_employee_compensations(db, current_user.organization_id, employee_id)

@employee_router.post("/compensation/employee-compensation", response_model=EmployeeCompensationResponse, summary="Assign compensation", dependencies=[Depends(get_current_admin)])
def create_employee_compensation(data: EmployeeCompensationCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_employee_compensation(db, data, current_user.organization_id, actor=current_user)

@employee_router.put("/compensation/employee-compensation/{id}", response_model=EmployeeCompensationResponse, summary="Update employee compensation", dependencies=[Depends(get_current_admin)])
def update_employee_compensation(id: int, data: EmployeeCompensationUpdate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.update_employee_compensation(db, id, data, current_user.organization_id, actor=current_user)

@employee_router.delete("/compensation/employee-compensation/{id}", summary="Delete employee compensation", dependencies=[Depends(get_current_admin)])
def delete_employee_compensation(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_employee_compensation(db, id, current_user.organization_id, actor=current_user)
    return {"message": "Employee compensation deleted successfully."}

@employee_router.post("/compensation/employee-benefits", response_model=EmployeeBenefitResponse, summary="Enroll in benefit", dependencies=[Depends(get_current_admin)])
def create_employee_benefit(data: EmployeeBenefitCreate, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    return service.create_employee_benefit(db, data, current_user.organization_id, actor=current_user)

@employee_router.get("/compensation/employee-benefits", response_model=list[EmployeeBenefitResponse], summary="List employee benefits")
def get_employee_benefits(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return service.get_employee_benefits(db, current_user.organization_id)

@employee_router.delete("/compensation/employee-benefits/{id}", summary="Remove benefit", dependencies=[Depends(get_current_admin)])
def delete_employee_benefit(id: int, db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    service.delete_employee_benefit(db, id, current_user.organization_id, actor=current_user)
    return {"message": "Employee benefit removed successfully."}
