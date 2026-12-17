"""M7.2: HR and admins ask the Copilot for organization-wide figures (who is on leave, attendance today, leave requests
waiting for approval, new joiners) and get them from live records. A manager gets the same reports about the people who
report to them only; an employee (or a manager with no reports) gets a clear "this is for HR" answer and no figures. A
leave's type or reason never appears; another organization's records never count."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import conversation_service, tool_registry
from app.modules.assistant import orchestration_service as orch
from app.modules.assistant.adapters.zoiko_hr import data_answers
from app.modules.assistant.models import ChatConversation
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import (AttendanceRecord, AttendanceStatus, LeaveRequest, LeaveType, Organization,
                                   OrganizationStatus, RequestStatus)

TODAY = dt.date.today()


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for oid in (1, 2):
        db.add(Organization(id=oid, name=f"Org{oid}", organization_name=f"Org{oid} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()

    def person(name, role=UserRole.EMPLOYEE, org=1, joined=dt.date(2024, 1, 5), title="Staff"):
        e = Employee(email=f"{name}@org{org}.example.com", hashed_password="x", employee_code=f"C-{name}", role=role,
                     first_name=name.title(), last_name="User", job_title=title, employment_type=EmploymentType.FULL_TIME,
                     status=EmployeeStatus.ACTIVE, date_of_joining=joined, organization_id=org)
        db.add(e)
        db.commit()
        return e

    p = {n: person(n, r) for n, r in (("hana", UserRole.HR_ADMIN), ("adam", UserRole.ADMIN), ("mona", UserRole.MANAGER),
                                      ("eve", UserRole.EMPLOYEE), ("sid", UserRole.EMPLOYEE), ("lia", UserRole.EMPLOYEE))}
    p["nora"] = person("nora", joined=TODAY.replace(day=1), title="Designer")         # joins this month
    p["max"] = person("max", UserRole.MANAGER)                                           # a manager with no reports
    for who in ("eve", "sid"):                                                           # Mona's team: Eve and Sid
        p[who].reporting_manager_id = p["mona"].id
    db.commit()
    p["otto"] = person("otto", org=2)                                                    # another organization

    def leave(who, start, end, status, kind=LeaveType.SICK, reason="Flu and fever"):
        db.add(LeaveRequest(employee_id=who.id, organization_id=who.organization_id, leave_type=kind, start_date=start,
                            end_date=end, days=(end - start).days + 1, reason=reason, status=status))

    leave(p["sid"], TODAY, TODAY + dt.timedelta(days=1), RequestStatus.APPROVED)           # on leave today
    leave(p["lia"], TODAY + dt.timedelta(days=9), TODAY + dt.timedelta(days=10), RequestStatus.PENDING, LeaveType.CASUAL)
    leave(p["otto"], TODAY, TODAY, RequestStatus.APPROVED)                                  # other org: never shown
    leave(p["otto"], TODAY + dt.timedelta(days=3), TODAY + dt.timedelta(days=3), RequestStatus.PENDING)
    for who, status in (("hana", AttendanceStatus.PRESENT), ("adam", AttendanceStatus.LATE)):
        db.add(AttendanceRecord(employee_id=p[who].id, organization_id=1, date=TODAY, status=status))
    db.add(AttendanceRecord(employee_id=p["otto"].id, organization_id=2, date=TODAY, status=AttendanceStatus.PRESENT))
    db.commit()
    yield db, p
    db.close()
    eng.dispose()


def ask(db, who, text):
    conv = ChatConversation(organization_id=who.organization_id, employee_id=who.id, title="t")
    db.add(conv)
    db.commit()
    turn = conversation_service.create_and_process_turn(db, conv, who, text)
    return turn.intent, conversation_service.serialize_turn(db, turn)["answer_text"] or ""


@pytest.mark.parametrize("text,intent", [
    ("Who is on leave today?", "hr_on_leave"),
    ("who's on leave this week", "hr_on_leave"),
    ("Is anyone on leave tomorrow?", "hr_on_leave"),
    ("Can I see who is on leave today?", "hr_on_leave"),
    ("how many people are on leave next week", "hr_on_leave"),
    ("Who hasn't checked in today?", "hr_attendance"),
    ("attendance summary for this month", "hr_attendance"),
    ("how many employees are absent today", "hr_attendance"),
    ("How many leave requests are pending approval?", "hr_pending_approvals"),
    ("show pending leave requests", "hr_pending_approvals"),
    ("new joiners this month", "hr_new_joiners"),
    ("who is joining next week", "hr_new_joiners"),
])
def test_report_questions_are_recognised(text, intent):
    assert orch.classify_intent(text) == intent


@pytest.mark.parametrize("text", [
    "Am I on leave today?", "my attendance this month", "is my leave approved", "my pending leaves",
    "How many leave days do I have?", "what is the leave policy for new joiners",
])
def test_personal_and_policy_questions_are_not_reports(text):
    assert orch.classify_intent(text) not in tool_registry.HR_REPORT_INTENTS


def test_hr_sees_who_is_on_leave_today_without_type_or_reason(world):
    db, p = world
    intent, text = ask(db, p["hana"], "Who is on leave today?")
    assert intent == "hr_on_leave"
    assert "Sid User" in text and "1 person" in text
    assert "Otto" not in text                                  # another organization
    assert "Lia" not in text                                   # her leave is next week and not approved
    assert "sick" not in text.lower() and "flu" not in text.lower()


def test_requests_still_waiting_are_mentioned_for_the_period_asked(world):
    db, p = world
    lia_start = TODAY + dt.timedelta(days=9)                     # ask as if it were the Monday before Lia's leave
    monday = lia_start - dt.timedelta(days=lia_start.weekday()) - dt.timedelta(days=7)
    text = data_answers.who_is_on_leave(db, 1, "who is on leave next week", today=monday).text
    assert "No one is on approved leave next week" in text
    assert "1 more leave request for next week is still waiting for approval" in text


def test_attendance_today_shows_counts_and_who_has_not_checked_in(world):
    db, p = world
    intent, text = ask(db, p["adam"], "Who hasn't checked in today?")
    assert intent == "hr_attendance"
    assert "present: 1" in text and "late: 1" in text
    assert "on approved leave: 1" in text                     # Sid is on leave, not "missing"
    missing = text.split("Not checked in yet:", 1)[1]
    for name in ("Mona User", "Eve User", "Lia User", "Nora User"):
        assert name in missing
    assert "Sid User" not in missing and "Hana User" not in missing and "Otto" not in text


def test_month_attendance_is_a_summary_by_status(world):
    db, p = world
    text = data_answers.attendance_report(db, 1, "attendance summary this month").text
    assert "this month" in text and "present: 1" in text and "late: 1" in text


def test_pending_leave_approvals_lists_only_this_organization(world):
    db, p = world
    intent, text = ask(db, p["hana"], "How many leave requests are pending approval?")
    assert intent == "hr_pending_approvals"
    assert text.startswith("1 leave request waiting for approval") and "Lia User" in text
    assert "Otto" not in text and "casual" not in text.lower()


def test_new_joiners_this_month(world):
    db, p = world
    intent, text = ask(db, p["hana"], "new joiners this month")
    assert intent == "hr_new_joiners"
    assert "Nora User (Designer)" in text and "Hana User" not in text and "Otto" not in text


@pytest.mark.parametrize("who", ["eve", "max"])
@pytest.mark.parametrize("question", ["Who is on leave today?", "Who hasn't checked in today?",
                                      "show pending leave requests", "new joiners this month"])
def test_employees_and_managers_without_reports_get_no_figures(world, who, question):
    db, p = world
    _, text = ask(db, p[who], question)
    assert text == tool_registry.HR_REPORT_REFUSAL
    for name in ("Sid", "Lia", "Nora", "Hana"):
        assert name not in text


def test_a_manager_sees_who_in_their_team_is_on_leave(world):
    db, p = world
    for question in ("Who is on leave today?", "who in my team is on leave today"):
        intent, text = ask(db, p["mona"], question)
        assert intent == "hr_on_leave"
        assert text.startswith("On leave in your team today (1 person)") and "Sid User" in text
        assert "sick" not in text.lower()


def test_a_managers_attendance_report_covers_only_their_team(world):
    db, p = world
    _, text = ask(db, p["mona"], "who in my team hasn't checked in today")
    assert text.startswith("Attendance in your team today") and "2 people" in text
    assert "on approved leave: 1" in text and "Eve User" in text.split("Not checked in yet:", 1)[1]
    for outsider in ("Hana", "Adam", "Lia", "Nora", "Otto", "present"):
        assert outsider not in text


def test_a_managers_other_reports_hold_nothing_from_outside_the_team(world):
    db, p = world
    _, pending = ask(db, p["mona"], "show pending leave requests")
    assert pending == "There are no leave requests in your team waiting for approval."   # Lia is not in Mona's team
    _, joiners = ask(db, p["mona"], "new joiners this month")
    assert joiners.startswith("No one in your team joins this month") and "Nora" not in joiners


def test_a_manager_is_authorized_person_by_person():
    """Only people in the manager's scope pass; an employee role passes no one even with names handed in."""
    class U:
        def __init__(self, i, role):
            self.id, self.role, self.organization_id = i, role, 1
    assert tool_registry.team_report_ids(U(1, UserRole.MANAGER), "hr_on_leave", organization_id=1, member_ids=[5, 6]) == [5, 6]
    assert tool_registry.team_report_ids(U(1, UserRole.EMPLOYEE), "hr_on_leave", organization_id=1, member_ids=[5, 6]) == []
    assert tool_registry.team_report_ids(U(1, UserRole.MANAGER), "my_profile", organization_id=1, member_ids=[5]) == []


def test_reports_are_never_read_aloud():
    from app.modules.assistant import voice_policy
    for intent in tool_registry.HR_REPORT_INTENTS:
        assert not voice_policy.read_aloud_allowed(intent)


def test_a_joining_date_already_past_says_joined():
    """Nora joins on the 10th: asked on the 5th it says "joining", asked on the 17th "joined"."""
    from unittest import mock
    e = mock.Mock(full_name="Nora User", job_title="Designer", date_of_joining=dt.date(2026, 12, 10))
    q = mock.MagicMock()
    q.filter.return_value.all.return_value = [e]
    db = mock.Mock(query=mock.Mock(return_value=q))
    assert "joining 10 Dec 2026" in data_answers.new_joiners(db, 1, "new joiners this month", today=dt.date(2026, 12, 5)).text
    assert "joined 10 Dec 2026" in data_answers.new_joiners(db, 1, "new joiners this month", today=dt.date(2026, 12, 17)).text


# ── the whole reporting chain: a senior manager's reports include their managers' teams ─────────────────────────────
@pytest.fixture
def chain(world):
    """Mona → Eve, Sid, and Max (a manager) → Lia: Lia reports to Mona through Max."""
    db, p = world
    p["max"].reporting_manager_id = p["mona"].id
    p["lia"].reporting_manager_id = p["max"].id
    db.commit()
    return db, p


def test_a_senior_manager_sees_their_whole_reporting_chain(chain):
    db, p = chain
    _, pending = ask(db, p["mona"], "show pending leave requests")
    assert "Lia User" in pending and "in your team" in pending           # Lia reports to Mona through Max
    _, attendance = ask(db, p["mona"], "Who hasn't checked in today?")
    assert "4 people" in attendance                                         # Eve, Sid, Max and Lia
    for name in ("Eve User", "Max User", "Lia User"):
        assert name in attendance.split("Not checked in yet:", 1)[1]
    assert "Hana" not in attendance and "Adam" not in attendance and "Nora" not in attendance


def test_a_middle_manager_sees_only_the_chain_below_them(chain):
    db, p = chain
    _, pending = ask(db, p["max"], "show pending leave requests")
    assert "Lia User" in pending
    _, on_leave = ask(db, p["max"], "Who is on leave today?")
    assert "Sid" not in on_leave                                            # Sid is Mona's, not below Max
    assert on_leave.startswith("No one in your team is on approved leave today")


def test_the_chain_matches_what_the_platforms_screens_give_a_manager(chain):
    from app.modules.assistant.adapters.zoiko_hr import platform as hr_platform
    from app.modules.doc_templates import access
    db, p = chain
    assert {e.id for e in hr_platform.reporting_chain(db, p["mona"])} == set(access.report_ids(db, p["mona"]))
    assert hr_platform.reporting_chain(db, p["eve"]) == []                   # an employee has no team, whoever reports to them


def test_a_reporting_loop_does_not_hang_or_leak(world):
    """Bad data: two managers reporting to each other. The walk is bounded and stays inside the organization."""
    db, p = world
    p["mona"].reporting_manager_id = p["max"].id
    p["max"].reporting_manager_id = p["mona"].id
    db.commit()
    _, text = ask(db, p["max"], "Who hasn't checked in today?")
    assert "Otto" not in text and "Hana" not in text
