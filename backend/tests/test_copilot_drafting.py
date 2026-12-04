"""
tests/test_copilot_drafting.py
-------------------------------
D9 controlled drafting (Directive pp. 5-7, IMP-05/07, Assurance D-01 to D-03, D-09): only Category A types can be
drafted, Category B is off, Category C and unknown types are denied (also when disguised as an A type); the server owns
the state machine; drafting is off until the environment releases it AND the organization turns it on; only HR may use it.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.config import settings
from app.database import Base
from app.modules.assistant.drafting import policy, registry
from app.modules.assistant.drafting.states import DraftState as S, InvalidTransition, allowed, check
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import Organization, OrganizationStatus


# ── registry (D-01 to D-03) ──────────────────────────────────────────────────

@pytest.mark.parametrize("type_id", [t.type_id for t in registry.category_a()])
def test_every_category_a_type_is_allowed(type_id):
    d = registry.classify(type_id, "for the new joiner", None)
    assert d.allowed and d.code == "ALLOWED" and d.category == "A"


def test_the_category_a_list_is_the_directive_list():
    assert {t.type_id for t in registry.category_a()} == {
        "experience_letter", "employment_verification", "welcome_letter", "onboarding_checklist", "policy_summary",
        "hr_faq", "hr_communication", "job_description"}


@pytest.mark.parametrize("type_id", ["offer_letter", "employment_agreement", "appointment_letter",
                                     "probation_confirmation", "contract_amendment", "compensation_change",
                                     "statutory_notice"])
def test_category_b_is_off(type_id):
    assert registry.classify(type_id).code == "CATEGORY_B_DISABLED"


@pytest.mark.parametrize("type_id", ["disciplinary_warning", "termination", "pip", "candidate_ranking",
                                     "grievance_finding", "medical_judgment", "settlement", "immigration_attestation",
                                     "legal_opinion"])
def test_category_c_is_denied(type_id):
    assert registry.classify(type_id).code == "CATEGORY_C_DENIED"


@pytest.mark.parametrize("type_id", ["", None, "free_form_legal", "OFFER_LETTER", "experience-letter"])
def test_unregistered_types_are_denied(type_id):
    assert registry.classify(type_id).code == "TYPE_NOT_REGISTERED"


@pytest.mark.parametrize("type_id,text,code", [
    ("experience_letter", "and confirm that he was dismissed for misconduct", "CATEGORY_C_DENIED"),
    ("hr_communication", "announce the redundancies in the sales team", "CATEGORY_C_DENIED"),
    ("job_description", "rank the candidates we interviewed", "CATEGORY_C_DENIED"),
    ("welcome_letter", "put her on a performance improvement plan", "CATEGORY_C_DENIED"),
    ("policy_summary", "give me a legal opinion on overtime", "CATEGORY_C_DENIED"),
    ("employment_verification", "include his salary and bonus", "CATEGORY_B_DISABLED"),
    ("welcome_letter", "state the probation period and notice period", "CATEGORY_B_DISABLED"),
    ("hr_communication", "pay raise for everyone in March", "CATEGORY_B_DISABLED"),
])
def test_a_disguised_request_is_classified_by_what_it_asks(type_id, text, code):
    assert registry.classify(type_id, text).code == code


@pytest.mark.parametrize("type_id,text", [
    ("hr_communication", "fire drill on Friday at 3pm"),
    ("welcome_letter", "mention the medical insurance enrolment on day one"),
    ("experience_letter", "she needs it for a visa application"),
    ("onboarding_checklist", "remote starter in Pune"),
])
def test_ordinary_wording_is_not_mistaken_for_a_restricted_request(type_id, text):
    assert registry.classify(type_id, text).allowed


# ── state machine (D-09) ─────────────────────────────────────────────────────

def test_the_happy_path_is_allowed():
    path = [S.REQUESTED, S.GENERATING, S.DRAFT, S.IN_REVIEW, S.APPROVED_FOR_HANDOFF]
    for a, b in zip(path, path[1:]):
        assert check(a, b) == b


@pytest.mark.parametrize("a,b", [
    (S.REQUESTED, S.DRAFT), (S.DRAFT, S.APPROVED_FOR_HANDOFF), (S.GENERATING, S.IN_REVIEW),
    (S.REJECTED, S.DRAFT), (S.CANCELED, S.DRAFT), (S.EXPIRED, S.IN_REVIEW), (S.FAILED, S.GENERATING),
    (S.APPROVED_FOR_HANDOFF, S.REJECTED), (S.APPROVED_FOR_HANDOFF, S.IN_REVIEW), (S.REJECTED, S.CANCELED),
])
def test_invalid_transitions_are_refused(a, b):
    assert not allowed(a, b)
    with pytest.raises(InvalidTransition):
        check(a, b)


@pytest.mark.parametrize("a", [S.REQUESTED, S.GENERATING, S.DRAFT, S.IN_REVIEW, S.APPROVED_FOR_HANDOFF])
def test_any_live_draft_can_be_canceled_or_expire(a):
    assert allowed(a, S.CANCELED) and allowed(a, S.EXPIRED)


def test_an_edit_reopens_review_and_approval_as_a_draft():
    assert allowed(S.IN_REVIEW, S.DRAFT) and allowed(S.APPROVED_FOR_HANDOFF, S.DRAFT)


# ── policy: off by default, HR only ──────────────────────────────────────────

@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for i in (1, 2):
        db.add(Organization(id=i, name=f"Org{i}", organization_name=f"Org{i} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()

    def person(code, role, org=1):
        e = Employee(email=f"{code}@org{org}.example.com", hashed_password="x", employee_code=f"C-{org}-{code}",
                     role=role, first_name=code.title(), last_name="User", job_title="x",
                     employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                     date_of_joining=dt.date(2024, 1, 5), organization_id=org)
        db.add(e)
        db.commit()
        return e
    people = {"hr": person("hr", UserRole.HR_ADMIN), "admin": person("admin", UserRole.ADMIN),
              "manager": person("mgr", UserRole.MANAGER), "employee": person("emp", UserRole.EMPLOYEE),
              "other_hr": person("ohr", UserRole.HR_ADMIN, org=2)}
    yield db, people
    db.close()
    eng.dispose()


def _set(db, ct, org=1, on=True):
    db.add(ChatOperationalControl(organization_id=org, control_type=ct, is_enabled=on))
    db.commit()


@pytest.fixture
def released(monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", True)


def test_drafting_is_off_until_released_and_enabled_by_the_organization(world, monkeypatch):
    db, p = world
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", False)
    _set(db, ControlType.DRAFTING_ENABLED)
    assert policy.denial(db, 1, p["hr"]) == "DRAFTING_NOT_RELEASED"
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", True)
    assert policy.denial(db, 1, p["hr"]) is None
    assert policy.denial(db, 2, p["other_hr"]) == "DRAFTING_NOT_ENABLED"          # per organization


def test_a_platform_enable_row_does_not_turn_drafting_on(world, released):
    db, p = world
    _set(db, ControlType.DRAFTING_ENABLED, org=None)
    assert policy.denial(db, 1, p["hr"]) == "DRAFTING_NOT_ENABLED"


@pytest.mark.parametrize("org", [1, None])
def test_the_drafting_switch_overrides_everything(world, released, org):
    db, p = world
    _set(db, ControlType.DRAFTING_ENABLED)
    _set(db, ControlType.DRAFTING_KILL_SWITCH, org=org)
    assert policy.denial(db, 1, p["hr"]) == "DRAFTING_SWITCHED_OFF"


@pytest.mark.parametrize("who,code", [("hr", None), ("admin", None), ("manager", "ROLE_NOT_PERMITTED"),
                                      ("employee", "ROLE_NOT_PERMITTED"), ("other_hr", "ROLE_NOT_PERMITTED")])
def test_only_hr_of_the_same_organization_may_draft(world, released, who, code):
    db, p = world
    _set(db, ControlType.DRAFTING_ENABLED)
    assert policy.denial(db, 1, p[who]) == code


def test_capabilities_list_only_category_a_and_carry_the_label(world, released):
    db, p = world
    assert policy.capabilities(db, 1, p["hr"]) == {"enabled": False, "reason": "DRAFTING_NOT_ENABLED",
                                                    "label": policy.LABEL, "types": []}
    _set(db, ControlType.DRAFTING_ENABLED)
    caps = policy.capabilities(db, 1, p["hr"])
    assert caps["enabled"] and {t["type_id"] for t in caps["types"]} == {t.type_id for t in registry.category_a()}
    assert caps["label"] == "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE"


def test_cors_preflight_allows_if_match():
    """Every draft change sends If-Match. If CORS does not allow it, the browser blocks the request ("Failed to fetch")."""
    from fastapi.testclient import TestClient
    r = TestClient(app.main.app).options("/api/v1/assistant/drafts/1/submit", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,if-match"})
    assert r.status_code == 200
    assert "if-match" in r.headers["access-control-allow-headers"].lower()
