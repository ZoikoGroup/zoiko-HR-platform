"""
tests/test_copilot_proactive.py
--------------------------------
Proactive alerts and data queries (brief s.3D and s.5): the Copilot notices incomplete employee records, overdue acknowledgements
and overdue performance assessments, and answers "Show me all employees whose probation reviews are due this week" from live
records. Every list is authorised for the asker (HR/admins: their organization; managers: their own reports; employees:
refused in words), limited to their organization, and carries names and dates only: never a leave type or reason, a score or a
comment. No model is called.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import conversation_service, orchestration_service
from app.modules.assistant.adapters.zoiko_hr import ADAPTER
from app.modules.assistant.copilot_core import list_queries as LQ
from app.modules.assistant.models import ChatConversation
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import (Appraisal, LeaveRequest, LeaveType, Organization, OrganizationStatus, PerformanceCycle,
                                   ProbationReview, RequestStatus)

TODAY = dt.date.today()
MONDAY = TODAY - dt.timedelta(days=TODAY.weekday())


def _p(db, org, email, role, first, **kw):
    e = Employee(email=email, hashed_password="x", employee_code=f"C-{org}-{first}", role=role, first_name=first, last_name="Test",
                 job_title="Staff", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                 date_of_joining=kw.pop("date_of_joining", dt.date(2024, 1, 5)), organization_id=org, **kw)
    db.add(e)
    db.commit()
    return e


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for i in (1, 2):
        db.add(Organization(id=i, name=f"Org{i}", organization_name=f"Org{i} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    hr = _p(db, 1, "hr@o1.example.com", UserRole.HR_ADMIN, "Hana", department_id=None)
    mgr = _p(db, 1, "m@o1.example.com", UserRole.MANAGER, "Max")
    mine = _p(db, 1, "a@o1.example.com", UserRole.EMPLOYEE, "Ann", reporting_manager_id=mgr.id, work_country="IN", emergency_contacts=[{"n": "x"}], department_id=1)
    other = _p(db, 1, "b@o1.example.com", UserRole.EMPLOYEE, "Ben")                 # not Max's report, record incomplete
    _p(db, 1, "ada@o1.example.com", UserRole.ADMIN, "Ada", department_id=1, work_country="IN", emergency_contacts=[{"n": "x"}])   # org admin: no manager needed
    foreign = _p(db, 2, "z@o2.example.com", UserRole.EMPLOYEE, "Zed")
    emp = _p(db, 1, "e@o1.example.com", UserRole.EMPLOYEE, "Eli", reporting_manager_id=mgr.id)
    # probation: Ann this week, Ben next month, Eli overdue, Zed (other org) this week
    # dates hold on any weekday: "this week" is today (a fixed Wednesday turned overdue from Thursday on), and the overdue one is
    # before this week began (so it is never inside "this week")
    this_week = TODAY
    for who, d, org in ((mine, this_week, 1), (other, TODAY + dt.timedelta(days=40), 1), (emp, MONDAY - dt.timedelta(days=3), 1),
                        (foreign, this_week, 2)):
        db.add(ProbationReview(organization_id=org, employee_id=who.id, review_number=1, scheduled_date=d, status="SCHEDULED"))
    # leave: Ann approved today with a reason that must never appear; Ben pending
    r = LeaveRequest(employee_id=mine.id, organization_id=1, leave_type=LeaveType.SICK, start_date=TODAY, end_date=TODAY, days=1,
                     status=RequestStatus.APPROVED, reason="SECRET-DIAGNOSIS")
    db.add(r)
    db.add(LeaveRequest(employee_id=other.id, organization_id=1, leave_type=LeaveType.ANNUAL, start_date=TODAY, end_date=TODAY,
                        days=1, status=RequestStatus.PENDING))
    # acknowledgements: Ann overdue
    doc = (GeneratedDocument(document_number="D-1", organization_id=1, canonical_id="HR-DOC-014", family_id="DOC", title="Code of Conduct",
                             kind="policy", legal_risk="L1", sensitivity="C1", output_mode="x", execution_mode="ACKNOWLEDGE",
                             audience="EMPLOYEE", approval_policy="A0", subject_type="employee", requested_by=hr.id,
                             recipient_employee_id=mine.id, distribution_id=1, due_by=dt.datetime.combine(TODAY - dt.timedelta(days=3), dt.time.min)))
    from app.modules.doc_templates import state as doc_state
    doc_state._set(doc, "ISSUED")                                  # the module's own setter: the status is guarded
    db.add(doc)
    # performance: a cycle whose self-review and manager review dates have passed
    cyc = PerformanceCycle(organization_id=1, name="H1", status="active", self_review_due=TODAY - dt.timedelta(days=10),
                           manager_review_due=TODAY - dt.timedelta(days=2))
    db.add(cyc)
    db.commit()
    db.add(Appraisal(employee_id=mine.id, reviewer_id=mgr.id, cycle="H1", cycle_id=cyc.id, organization_id=1, comments="SECRET-COMMENT",
                     final_score=1.5))
    db.commit()
    conv = {p.id: ChatConversation(organization_id=p.organization_id, employee_id=p.id, title="t") for p in (hr, mgr, emp)}
    db.add_all(conv.values())
    db.commit()
    yield db, hr, mgr, emp, conv
    db.close()
    eng.dispose()


def ask(db, conv, person, text):
    turn = conversation_service.create_and_process_turn(db, conv[person.id], person, text)
    return conversation_service.serialize_turn(db, turn)["answer_text"]


# ── reading the question ─────────────────────────────────────────────────────────────────────────────────────────────
def test_windows_are_read_from_the_words():
    d = dt.date(2026, 12, 9)                                       # a Wednesday
    assert LQ.parse_window("due this week", d).start == dt.date(2026, 12, 7) and LQ.parse_window("this week", d).end == dt.date(2026, 12, 13)
    assert LQ.parse_window("next week", d).start == dt.date(2026, 12, 14)
    assert LQ.parse_window("in the next 10 days", d).end == dt.date(2026, 12, 19)
    assert LQ.parse_window("overdue", d).overdue and LQ.parse_window("overdue", d).end == dt.date(2026, 12, 8)
    assert LQ.parse_window("this month", d).end == dt.date(2026, 12, 31)
    assert LQ.parse_window("hello", d) is None


@pytest.mark.parametrize("text,kind", [
    ("Show me all employees whose probation reviews are due this week", "probation"),
    ("which probation reviews are overdue", "probation"),
    ("who is on leave today", "on_leave"), ("who's on leave next week", "on_leave"), ("show me who is off tomorrow", "on_leave"),
    ("which employees have incomplete records", "records"), ("who hasn't acknowledged the code of conduct", "acks"),
    ("which appraisals are overdue", "reviews"), ("who joined this month", "joiners"), ("who is joining next week", "joiners"),
])
def test_requests_for_lists_are_recognised(text, kind):
    assert orchestration_service.classify_intent(text) == "list_query"
    assert LQ.recognise(text).kind == kind


@pytest.mark.parametrize("text", ["what is the probation policy", "how do I schedule a probation review", "what is my leave balance",
                                  "what is the leave policy", "who is in the engineering department", "What needs to be done next?"])
def test_other_questions_keep_their_own_routes(text):
    assert orchestration_service.classify_intent(text) != "list_query"


# ── the answers ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_hr_sees_this_weeks_probation_reviews_in_their_organization_only(world):
    db, hr, mgr, emp, conv = world
    a = ask(db, conv, hr, "Show me all employees whose probation reviews are due this week")
    assert "Ann Test" in a and "1 found" in a
    assert "Zed" not in a and "Ben" not in a, "another organization and a later date are not listed"
    assert "1 more is overdue" in a, "the overdue one is mentioned, not mixed in"


def test_overdue_probation_reviews(world):
    db, hr, mgr, emp, conv = world
    a = ask(db, conv, hr, "which probation reviews are overdue")
    assert "Eli Test" in a and "overdue" in a and "Ann" not in a


def test_a_manager_sees_only_their_own_reports(world):
    db, hr, mgr, emp, conv = world
    assert "Ann Test" in ask(db, conv, mgr, "show employees whose probation reviews are due this week")
    a = ask(db, conv, mgr, "which probation reviews are due in the next 60 days")
    assert "Ann Test" in a and "Ben" not in a, "Ben is not Max's report"
    assert "Eli" not in a and "1 more is overdue" in a, "a future window excludes overdue, and says one is overdue"
    assert "Eli Test" in ask(db, conv, mgr, "which probation reviews are overdue")
    assert "Hana" not in ask(db, conv, mgr, "who is on leave today")


def test_an_employee_is_refused_in_words_not_with_an_empty_list(world):
    db, hr, mgr, emp, conv = world
    for q in ("Show me all employees whose probation reviews are due this week", "who is on leave today",
              "which employees have incomplete records", "who hasn't acknowledged the code of conduct"):
        a = ask(db, conv, emp, q)
        assert "HR" in a and "found" not in a, q


def test_who_is_on_leave_gives_names_and_dates_never_the_type_or_reason(world):
    db, hr, mgr, emp, conv = world
    a = ask(db, conv, hr, "who is on leave today")
    assert "Ann Test" in a and "Ben" not in a, "pending leave is not 'on leave'"
    assert "SECRET" not in a and "sick" not in a.lower()


def test_incomplete_records_name_who_and_what_is_missing(world):
    db, hr, mgr, emp, conv = world
    a = ask(db, conv, hr, "which employees have incomplete records")
    assert "Ben Test" in a and "no reporting manager" in a and "no work country" in a
    assert "Ann Test" not in a, "Ann's record is complete"
    assert "Hana Test" in a, "an HR admin is flagged like anyone else"
    assert "Ada Test" not in a, "the organization's top admin has no reporting manager and is not flagged for it"
    assert "Zed" not in a


def test_overdue_acknowledgements_and_assessments(world):
    db, hr, mgr, emp, conv = world
    a = ask(db, conv, hr, "who hasn't acknowledged the code of conduct")
    assert "Ann Test" in a and "Code of Conduct" in a
    r = ask(db, conv, hr, "which appraisals are overdue")
    assert "Ann Test" in r and "self-assessment" in r and "manager assessment" in r
    assert "SECRET" not in r and "1.5" not in r, "never a score or a comment"
    m = ask(db, conv, mgr, "which appraisals are overdue")
    assert "manager assessment" in m and "self-assessment" not in m, "a manager sees only what they owe"


# ── noticed without being asked ──────────────────────────────────────────────────────────────────────────────────────
def test_the_attention_sections_are_in_what_needs_doing_for_hr_and_empty_for_staff(world):
    db, hr, mgr, emp, conv = world
    keys = {s.key for s in ADAPTER.work_items(db, hr, None) if s.items}
    assert {"records", "acks", "reviews", "probation"} <= keys
    assert not ({"records", "acks"} & {s.key for s in ADAPTER.work_items(db, mgr, None)})
    assert not ({"records", "acks", "reviews"} & {s.key for s in ADAPTER.work_items(db, emp, None)})
    assert "reviews" in {s.key for s in ADAPTER.work_items(db, mgr, None) if s.items}, "the manager's own overdue assessment"
    assert "Employee records" in ask(db, conv, hr, "What needs to be done next?")


def test_the_attention_endpoint_summarises_for_the_badge(world):
    db, hr, mgr, emp, conv = world
    from app.modules.assistant.conversation_router import get_attention
    out = get_attention(page_route=None, db=db, current_user=hr, organization_id=1)
    assert out["total"] >= 4 and {"records", "acks", "reviews"} <= {s["key"] for s in out["sections"]}
    assert all(s["count"] and s["preview"] for s in out["sections"])
    assert get_attention(page_route=None, db=db, current_user=emp, organization_id=1)["total"] == 0
