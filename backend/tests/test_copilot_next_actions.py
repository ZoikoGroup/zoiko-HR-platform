"""
tests/test_copilot_next_actions.py
-----------------------------------
M2 (AI-002, AI-003): "What needs to be done next?" answered from live records, each area authorised for the asker:
HR sees their organization; a manager only their own team's leave requests and probation reviews; an employee only
their own items; another organization's records never; leave reasons never.
"""
import datetime as dt
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401  (every model registered)
from app.database import Base
from app.modules.assistant.adapters.zoiko_hr import work_items as wi
from app.modules.assistant.copilot_core import next_actions as na
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import (
    LeaveRequest, LeaveType, OnboardingChecklist, OnboardingChecklistItem, OnboardingDocument, OnboardingNewHire, Organization,
    OrganizationStatus, ProbationReview, RequestStatus,
)
from app.modules.hr.offboarding.models import OffboardingCase

TODAY = dt.date(2026, 12, 1)


def _person(org_id, key, role, **kw):
    return Employee(email=f"{key}@org{org_id}.example.com", hashed_password="x", employee_code=f"C-{org_id}-{key}", role=role,
                    first_name=key.title(), last_name="User", job_title="Engineer", employment_type=EmploymentType.FULL_TIME,
                    status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=org_id, **kw)


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for oid in (1, 2):
        db.add(Organization(id=oid, name=f"Org{oid}", organization_name=f"Org{oid} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    p = {"hr": _person(1, "hr", UserRole.HR_ADMIN), "mgr": _person(1, "mgr", UserRole.MANAGER),
         "outsider": _person(1, "outsider", UserRole.EMPLOYEE), "other": _person(2, "other", UserRole.EMPLOYEE),
         "hr2": _person(2, "hrtwo", UserRole.HR_ADMIN)}
    db.add_all(p.values())
    db.commit()
    p["ada"] = _person(1, "ada", UserRole.EMPLOYEE, reporting_manager_id=p["mgr"].id)
    p["ben"] = _person(1, "ben", UserRole.EMPLOYEE, reporting_manager_id=p["mgr"].id)
    db.add_all([p["ada"], p["ben"]])
    db.commit()

    # onboarding: Jane joins in 3 days with 2 open checklist items and a document not approved; another org's hire
    jane = OnboardingNewHire(organization_id=1, candidate_name="Jane Hire", email="jane@example.com", position="Analyst",
                             joining_date=TODAY + dt.timedelta(days=3), status="in_progress")
    other_hire = OnboardingNewHire(organization_id=2, candidate_name="Zed Elsewhere", email="zed@example.com", position="Ops",
                                   joining_date=TODAY + dt.timedelta(days=2), status="in_progress")
    db.add_all([jane, other_hire])
    db.commit()
    cl = OnboardingChecklist(organization_id=1, onboarding_new_hire_id=jane.id, name="Day one")
    db.add(cl)
    db.commit()
    db.add_all([OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title="Laptop"),
                OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title="Badge"),
                OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title="Welcome", completed=True),
                OnboardingDocument(organization_id=1, onboarding_new_hire_id=jane.id, title="ID proof", category="identity",
                                   status="requested")])
    # offboarding: Ben's resignation is waiting for a decision; another org's case
    db.add_all([OffboardingCase(organization_id=1, employee_id=p["ben"].id, case_number="EX-1", exit_type="resignation",
                                status="submitted"),
                OffboardingCase(organization_id=2, employee_id=p["other"].id, case_number="EX-9", exit_type="resignation",
                                status="submitted")])
    # leave: Ada (the manager's team) and the outsider are pending; one in org 2; a reason that must never show
    db.add_all([LeaveRequest(organization_id=1, employee_id=p["ada"].id, leave_type=LeaveType.SICK, start_date=TODAY + dt.timedelta(days=1),
                             end_date=TODAY + dt.timedelta(days=2), days=2, reason="migraine", status=RequestStatus.PENDING),
                LeaveRequest(organization_id=1, employee_id=p["outsider"].id, leave_type=LeaveType.CASUAL,
                             start_date=TODAY + dt.timedelta(days=9), end_date=TODAY + dt.timedelta(days=9), days=1,
                             status=RequestStatus.PENDING),
                LeaveRequest(organization_id=2, employee_id=p["other"].id, leave_type=LeaveType.CASUAL,
                             start_date=TODAY + dt.timedelta(days=4), end_date=TODAY + dt.timedelta(days=4), days=1,
                             status=RequestStatus.PENDING)])
    # probation: Ada (team) due in 5 days, the outsider due in 3 days
    db.add_all([ProbationReview(organization_id=1, employee_id=p["ada"].id, review_number=1,
                                scheduled_date=TODAY + dt.timedelta(days=5), status="SCHEDULED"),
                ProbationReview(organization_id=1, employee_id=p["outsider"].id, review_number=2,
                                scheduled_date=TODAY + dt.timedelta(days=3), status="SCHEDULED")])
    db.commit()
    yield SimpleNamespace(db=db, p=p)
    db.close()
    eng.dispose()


def _answer(world, who, page=None):
    sections = wi.collect(world.db, world.p[who], page, today=TODAY)
    return sections, na.render(sections, today=TODAY)


def test_hr_sees_onboarding_offboarding_approvals_and_probation_for_their_organization(world):
    sections, text = _answer(world, "hr")
    keys = {s.key for s in sections if s.items}
    assert {"onboarding", "offboarding", "approvals", "probation"} <= keys
    assert "**Jane Hire** (Analyst) joins 4 Dec: 1 document not approved (1 still with the new hire), 2 checklist items open" in text
    assert "1 exit request waiting for a decision" in text
    assert "2 leave requests to approve" in text and "Ada User" in text and "Outsider User" in text
    assert "probation review" in text and "Ada User" in text


def test_another_organizations_records_never_appear(world):
    _, text = _answer(world, "hr")
    for foreign in ("Zed Elsewhere", "Other User", "EX-9"):
        assert foreign not in text
    _, text2 = _answer(world, "hr2")
    assert "Jane Hire" not in text2 and "Ada User" not in text2 and "Other User" in text2   # org 2's own leave request


def test_a_manager_sees_only_their_own_team(world):
    sections, text = _answer(world, "mgr")
    assert {s.key for s in sections} <= {"approvals", "probation", "mine"}          # no onboarding or offboarding lists
    assert "1 leave request to approve: Ada User (2 Dec, 2 days) — starts within 2 days" in text
    assert "Outsider User" not in text and "Jane Hire" not in text and "EX-1" not in text


def test_an_employee_sees_none_of_the_organizations_work(world):
    sections, text = _answer(world, "ada")
    assert not any(s.key in ("onboarding", "offboarding", "approvals", "probation") for s in sections)
    assert "Jane Hire" not in text and "leave request" not in text
    assert text.startswith("Nothing needs your action right now (checked your documents to sign or acknowledge")


def test_leave_reasons_and_types_are_never_shown(world):
    _, text = _answer(world, "hr")
    assert "migraine" not in text.lower() and "sick" not in text.lower()


def test_the_open_page_comes_first(world):
    sections, _ = _answer(world, "hr", page="/zoiko-hr/offboarding/cases/12")
    assert sections[0].key == "offboarding"
    sections, _ = _answer(world, "hr", page="/zoiko-hr/onboarding/new-hires")
    assert sections[0].key == "onboarding"


def test_a_module_outside_the_plan_is_skipped(world, monkeypatch):
    monkeypatch.setattr(wi, "_entitled", lambda db, org, key: key != "hr.lifecycle.onboarding")
    sections, text = _answer(world, "hr")
    assert "onboarding" not in {s.key for s in sections} and "Jane Hire" not in text


def test_nothing_waiting_says_so(world):
    world.db.query(LeaveRequest).delete()
    world.db.query(ProbationReview).delete()
    world.db.commit()
    _, text = _answer(world, "mgr")
    assert text.startswith("Nothing needs your action right now")


@pytest.mark.parametrize("q", ["What needs to be done next?", "What should I do now?", "What's pending?", "Anything waiting for me?",
                               "What needs my attention today?", "Show my to-do list", "what needs to be done here?"])
def test_what_next_questions_are_recognised(q):
    from app.modules.assistant import orchestration_service as orch
    assert orch.classify_intent(q) == "next_actions"


@pytest.mark.parametrize("q", ["What do I need to do to apply for leave?", "What is the annual leave policy?", "How does offboarding work?",
                               "Where are my tasks?", "What should I do first?"])
def test_how_to_and_policy_questions_are_not(q):
    from app.modules.assistant import orchestration_service as orch
    assert orch.classify_intent(q) != "next_actions"


def test_it_is_answered_end_to_end_without_the_model(world, monkeypatch):
    from app.modules.assistant import analytics_service, conversation_service, llm_client
    from app.modules.assistant.models import ChatConversation, ChatResponse
    def no_model(*a, **k):
        raise AssertionError("no model call expected")
    monkeypatch.setattr(llm_client, "generate", no_model)
    monkeypatch.setattr(llm_client, "stream_text_and_metadata", no_model)
    monkeypatch.setattr(analytics_service, "budget_status", lambda db, org: {"exhausted": True})   # works with the AI allowance used up
    conv = ChatConversation(organization_id=1, employee_id=world.p["hr"].id, title="t")
    world.db.add(conv)
    world.db.commit()
    turn = conversation_service.create_and_process_turn(world.db, conv, world.p["hr"], "What needs to be done next?",
                                                        page_route="/zoiko-hr/onboarding/new-hires")
    answer = world.db.query(ChatResponse).filter_by(turn_id=turn.id).one()
    assert turn.intent == "next_actions" and "Jane Hire" in answer.answer_text
    assert answer.answer_text.index("Onboarding") < answer.answer_text.index("Approvals")   # the open page first


def test_the_copilot_core_never_imports_a_product_module():
    """Step A of the core/adapter split: the core reaches Zoiko HR only through its adapter (adapters/zoiko_hr)."""
    import pathlib
    import re
    core = pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "assistant" / "copilot_core"
    pattern = re.compile(r"^\s*(from|import)\s+app\.modules\.(hr|employee|doc_templates|billing)\b|adapters\.zoiko_hr", re.M)
    offenders = [p.name for p in core.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


# ── per-person detail: "What's left for Jane?" (AI-003) ──────────────────────────────────────────────────────────────
def _status_of(world, who, name):
    from app.modules.assistant.adapters.zoiko_hr import person_status as ps
    return na.render_person(ps.lookup(world.db, world.p[who], name, today=TODAY))


def test_a_new_hires_outstanding_items_are_listed_one_by_one(world):
    text = _status_of(world, "hr", "jane")
    assert text.startswith("**Jane Hire (Analyst) — joins 4 Dec · 25% done**")
    assert "- ID proof: waiting for Jane to upload it" in text
    assert "- Laptop" in text and "- Badge" in text and "Welcome" not in text          # done items are not listed


def test_a_leavers_open_items_are_listed(world):
    from app.modules.hr.offboarding.models import OffboardingTask
    case = world.db.query(OffboardingCase).filter_by(case_number="EX-1").one()
    world.db.add(OffboardingTask(organization_id=1, case_id=case.id, title="Return laptop", owner_role="it",
                                 due_date=TODAY - dt.timedelta(days=1)))
    world.db.commit()
    text = _status_of(world, "hr", "Ben User")
    assert "**Ben User — exit request waiting for a decision (case EX-1) · 1 overdue**" in text
    assert "**Overdue (1)**\n- Return laptop (IT, overdue since 30 Nov, required)" in text


def test_only_hr_and_admins_get_person_details(world):
    for who in ("mgr", "ada"):
        text = _status_of(world, who, "Jane")
        assert "HR and admins only" in text and "Jane Hire" not in text


def test_another_organizations_people_are_not_found(world):
    text = _status_of(world, "hr", "Zed")
    assert text.startswith("I couldn't find anyone called \"Zed\"") and "Elsewhere" not in text


def test_several_matches_ask_for_the_full_name(world):
    world.db.add(OnboardingNewHire(organization_id=1, candidate_name="Jane Second", email="j2@example.com", position="Ops",
                                   joining_date=TODAY + dt.timedelta(days=9), status="offer_sent"))
    world.db.commit()
    text = _status_of(world, "hr", "Jane")
    assert text.startswith("More than one person matches \"Jane\"") and "Jane Hire" in text and "Jane Second" in text


@pytest.mark.parametrize("q,name", [("What's left for Jane?", "Jane"), ("What is pending for Jane HR?", "Jane HR"),
                                    ("Status of Priya's onboarding", "Priya"), ("Outstanding tasks for Ben Beta", "Ben Beta"),
                                    ("What does Jane still need to do?", "Jane"), ("Is Jane ready to join?", "Jane")])
def test_person_questions_find_the_name(q, name):
    assert na.person_name_in(q) == name


@pytest.mark.parametrize("q", ["what is the status of my leave request", "status of the leave policy",
                               "What is the status of my expense claim?", "What's left for this week?", "What is left for my team?"])
def test_things_are_not_taken_for_names(q):
    assert na.person_name_in(q) is None


def test_person_status_end_to_end(world):
    from app.modules.assistant import conversation_service
    from app.modules.assistant.models import ChatConversation, ChatResponse
    conv = ChatConversation(organization_id=1, employee_id=world.p["hr"].id, title="t")
    world.db.add(conv)
    world.db.commit()
    turn = conversation_service.create_and_process_turn(world.db, conv, world.p["hr"], "What's left for Jane?")
    answer = world.db.query(ChatResponse).filter_by(turn_id=turn.id).one()
    assert turn.intent == "person_status" and "ID proof" in answer.answer_text


# ── tasks assigned to a person, and onboarding setup (M2 slice 3) ────────────────────────────────────────────────────
def test_tasks_assigned_to_a_person_are_listed_for_them_only(world):
    from app.modules.hr.offboarding.models import OffboardingTask
    db, p = world.db, world.p
    laptop = db.query(OnboardingChecklistItem).filter_by(title="Laptop").one()
    laptop.assignee_employee_id, laptop.due_date = p["mgr"].id, TODAY - dt.timedelta(days=1)
    case = db.query(OffboardingCase).filter_by(case_number="EX-1").one()
    case.status = "approved"
    db.add(OffboardingTask(organization_id=1, case_id=case.id, title="Knowledge handover", owner_role="manager",
                           assignee_id=p["mgr"].id, due_date=TODAY + dt.timedelta(days=2)))
    db.commit()
    _, text = _answer(world, "mgr")
    assert "**Tasks assigned to you: 2**" in text
    assert "- Laptop for **Jane Hire**'s onboarding — overdue since 30 Nov" in text
    assert "- Knowledge handover for **Ben User**'s exit (case EX-1) — due 3 Dec" in text
    _, ada_text = _answer(world, "ada")
    assert "Laptop" not in ada_text and "Knowledge handover" not in ada_text         # someone else's assignments


def test_a_leavers_own_exit_tasks_are_not_listed_as_assigned_work(world):
    from app.modules.hr.offboarding.models import OffboardingTask
    case = world.db.query(OffboardingCase).filter_by(case_number="EX-1").one()
    case.status = "approved"
    world.db.add(OffboardingTask(organization_id=1, case_id=case.id, title="Return badge", owner_role="employee",
                                 assignee_id=world.p["ben"].id))
    world.db.commit()
    sections, _ = _answer(world, "ben")
    assert "assigned" not in {s.key for s in sections}                               # their own exit: its own screen


def test_unfinished_onboarding_setup_is_listed_for_hr(world, monkeypatch):
    from app.modules.hr import onboarding_setup_check
    monkeypatch.setattr(onboarding_setup_check, "setup_status", lambda db, org: {"steps": [
        {"key": "company", "title": "Company profile", "done": False, "required": True,
         "detail": "2 required detail(s) missing: Registered address, Signatory"},
        {"key": "profiles", "title": "Employment types & roles", "done": False, "required": False, "detail": "optional"},
        {"key": "documents", "title": "Documents in the package", "done": True, "required": True, "detail": "ok"}]})
    _, text = _answer(world, "hr", page="/zoiko-hr/onboarding/settings")
    assert text.split("\n")[2].startswith("**Onboarding setup: 1 required step to finish**")   # the open page first
    assert "- Company profile: 2 required detail(s) missing: Registered address, Signatory" in text
    assert "Employment types" not in text                                            # optional steps are not to-dos
    _, mgr_text = _answer(world, "mgr")
    assert "Onboarding setup" not in mgr_text


def test_the_assistant_reaches_zoiko_hr_only_through_its_adapter():
    """The core/adapter split (architecture plan, Step A): outside adapters/, the assistant module imports no product
    module — HR records, billing, documents and the rest come through adapters/zoiko_hr. The signed-in person's account
    (app.modules.employee) is platform identity and stays allowed."""
    import pathlib
    import re
    assistant = pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "assistant"
    product = re.compile(r"^\s*(from|import)\s+app\.modules\.(hr|billing|doc_templates|super_admin|integrations|support_\w+|"
                         r"payroll|recruitment)\b", re.M)
    offenders = sorted(str(p.relative_to(assistant)) for p in assistant.rglob("*.py")
                       if "adapters" not in p.relative_to(assistant).parts and product.search(p.read_text(encoding="utf-8")))
    assert offenders == []
