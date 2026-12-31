"""M7.2 (docs/privacy/m7_offboarding_reports_plan.md, Part B): HR admins and organization admins ask the Copilot for the
five report figures the product already shows on its report screens — headcount by department, who joins this month or
next, who is leaving this month and exits this quarter, leave taken this month by type, attendance this week.

The plan's rules, each tested here: HR admins and organization admins only, with the same rights as the screen (in their
menu and in the plan); at most 10 names; no exit reasons, no leave reasons, no pay; a group of fewer than 5 people is
merged or not shown; another organization's records never count; the answer links to the screen."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import conversation_service, platform_guide, tool_registry
from app.modules.assistant import orchestration_service as orch
from app.modules.assistant.adapters.zoiko_hr import reports
from app.modules.assistant.models import ChatConversation
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import (AttendanceRecord, AttendanceStatus, Department, LeaveRequest, LeaveType,
                                   OnboardingNewHire, Organization, OrganizationStatus, RequestStatus)
from app.modules.hr.offboarding.models import OffboardingCase

TODAY = dt.date.today()
NEXT_MONTH = (TODAY.replace(day=1) + dt.timedelta(days=32)).replace(day=1)


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for oid in (1, 2):
        db.add(Organization(id=oid, name=f"Org{oid}", organization_name=f"Org{oid} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    depts = {}
    for key, name, org in (("eng", "Engineering", 1), ("sales", "Sales", 1), ("eng2", "Engineering", 2)):
        depts[key] = Department(name=name, code=f"D-{key}", organization_id=org)
        db.add(depts[key])
    db.commit()

    def person(name, role=UserRole.EMPLOYEE, org=1, dept=None):
        e = Employee(email=f"{name}@org{org}.example.com", hashed_password="x", employee_code=f"C-{name}", role=role,
                     first_name=name.title(), last_name="User", job_title="Staff", employment_type=EmploymentType.FULL_TIME,
                     status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=org,
                     department_id=depts[dept].id if dept else None)
        db.add(e)
        db.commit()
        return e

    p = {n: person(n, r) for n, r in (("hana", UserRole.HR_ADMIN), ("adam", UserRole.ADMIN), ("mona", UserRole.MANAGER),
                                      ("lia", UserRole.EMPLOYEE))}
    for n in ("eve", "sid"):                                       # Sales: 2 people, too few to show on its own
        p[n] = person(n, dept="sales")
        p[n].reporting_manager_id = p["mona"].id
    for i in range(1, 7):                                          # Engineering: 6 people
        p[f"eng{i}"] = person(f"eng{i}", dept="eng")
    p["otto"] = person("otto", org=2, dept="eng2")                 # another organization
    db.commit()

    def hire(name, joining, status="offer_accepted", org=1, deleted=False):
        db.add(OnboardingNewHire(organization_id=org, candidate_name=name, email=f"{name.split()[0].lower()}@x.example.com",
                                 position="Designer", joining_date=joining, status=status, is_deleted=deleted))

    hire("Nina New", TODAY)
    hire("Carl Cancelled", TODAY, status="cancelled")
    hire("Dan Deleted", TODAY, deleted=True)
    hire("Nate Next", NEXT_MONTH)
    hire("Olga Other", TODAY, org=2)

    def case(who, status, last_day, n):
        db.add(OffboardingCase(organization_id=who.organization_id, employee_id=who.id, case_number=f"EX-{n}",
                               exit_type="resignation", status=status, reason_category="compensation",
                               reason="Better pay elsewhere", hr_notes="Unhappy with manager", last_working_day=last_day))

    case(p["eng1"], "approved", TODAY, 1)                          # leaving this month
    case(p["eng2"], "submitted", TODAY, 2)                         # not decided yet: not counted
    case(p["otto"], "approved", TODAY, 3)                          # another organization
    db.commit()
    yield db, p
    db.close()
    eng.dispose()


def ask(db, who, text):
    conv = ChatConversation(organization_id=who.organization_id, employee_id=who.id, title="t")
    db.add(conv)
    db.commit()
    turn = conversation_service.create_and_process_turn(db, conv, who, text)
    body = conversation_service.serialize_turn(db, turn)
    return turn.intent, body["answer_text"] or "", [a.get("route") for a in body["next_actions"] or []]


# ── which questions are reports ──────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,intent", [
    ("headcount by department", "hr_headcount_by_department"),
    ("How many employees are in each department?", "hr_headcount_by_department"),
    ("department wise headcount", "hr_headcount_by_department"),
    ("Who is joining this month?", "hr_joiners"),
    ("new joiners next month", "hr_joiners"),
    ("new hires this month", "hr_joiners"),
    ("who joined this month", "hr_joiners"),
    ("Who has joined this month?", "hr_joiners"),
    ("who started last month", "hr_joiners"),
    ("Who is leaving this month?", "hr_exits"),
    ("exits this quarter", "hr_exits"),
    ("how many resignations this quarter", "hr_exits"),
    ("why are people leaving?", "hr_exits"),
    ("leave taken this month by type", "hr_leave_taken"),
    ("leave report for this month", "hr_leave_taken"),
    ("attendance this week", "hr_attendance_week"),
    ("how many people were late this week", "hr_attendance_week"),
    ("who started work late this week", "hr_attendance_week"),
    ("weekly attendance summary", "hr_attendance_week"),
])
def test_report_questions_are_recognised(text, intent):
    assert orch.classify_intent(text) == intent


@pytest.mark.parametrize("text", [
    "Am I on leave today?", "my attendance this week", "How many leave days do I have?", "is my leave approved",
    "what is the leave policy for new joiners", "what is the exit process", "when is my last working day",
    "when did I join", "what date did I start",
    "who started this leave request", "who joined the sales team", "who started the onboarding for Ada",
    "who has started their exit interview", "who joined late to the meeting", "who started using the app",
])
def test_personal_and_policy_questions_are_not_reports(text):
    assert orch.classify_intent(text) not in tool_registry.HR_REPORT_INTENTS


# ── who may ask ──────────────────────────────────────────────────────────────────────────────────────────────────────
QUESTIONS = ["headcount by department", "Who is joining this month?", "Who is leaving this month?",
             "leave taken this month by type", "attendance this week"]


@pytest.mark.parametrize("who", ["hana", "adam"])
def test_hr_admins_and_organization_admins_get_the_reports_with_the_screen(world, who):
    db, p = world
    for question in QUESTIONS:
        intent, text, routes = ask(db, p[who], question)
        assert intent in tool_registry.HR_REPORT_INTENTS, question
        assert reports.REFUSAL not in text, question
        assert routes == [reports.SCREENS[intent]], question


@pytest.mark.parametrize("who", ["mona", "eve"])
@pytest.mark.parametrize("question", QUESTIONS)
def test_managers_and_employees_are_told_it_is_for_hr_and_see_no_figures(world, who, question):
    db, p = world
    intent, text, routes = ask(db, p[who], question)
    assert text.split(" For your team's attendance")[0] == tool_registry.HR_REPORT_REFUSAL      # a manager is also told where theirs is
    assert routes == []


def test_not_in_the_plan_means_no_report(world, monkeypatch):
    """The exits screen belongs to the offboarding plan feature: without it, HR gets the refusal, not the names."""
    db, p = world
    monkeypatch.setattr(orch, "_unavailable_plan_features", lambda db, org, features: {f: "Growth" for f in features})
    _, text, _ = ask(db, p["hana"], "Who is leaving this month?")
    assert text == tool_registry.HR_REPORT_REFUSAL and "Eng1" not in text
    _, text, _ = ask(db, p["hana"], "headcount by department")          # its screen needs no plan feature
    assert text.startswith("Headcount by department")


def test_not_in_the_askers_menu_means_no_report(world, monkeypatch):
    db, p = world
    monkeypatch.setattr(platform_guide, "visible_to", lambda screen, role: False)
    assert not reports.may_ask(db, p["hana"], "hr_headcount_by_department", lambda f: {})
    assert reports.may_ask(db, p["hana"], "hr_unknown", lambda f: {}) is False


# ── the figures ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_headcount_by_department_merges_small_departments(world):
    db, p = world
    _, text, _ = ask(db, p["hana"], "headcount by department")
    assert "(12 active employees)" in text
    assert "- Engineering: 6 people" in text
    assert "Sales" not in text                                           # 2 people: merged, never shown by name
    assert "- Smaller departments (under 5 each): 6 people" in text      # Sales 2 + no department 4


def test_a_merged_group_under_five_is_not_counted_exactly():
    assert reports._breakdown_lines({"A": 7, "B": 2, "C": 1}, "Other") == ["- A: 7 people", "- Other: fewer than 5"]
    assert reports.merge_small_groups({"A": 5, "B": 4}) == ([("A", 5)], 4)


def test_joiners_this_month_and_next_month(world):
    db, p = world
    _, text, _ = ask(db, p["hana"], "Who is joining this month?")
    assert "Joining this month (1)" in text and "Nina New (Designer)" in text
    for absent in ("Carl", "Dan", "Olga", "Nate"):                         # cancelled, deleted, other org, next month
        assert absent not in text
    _, text, _ = ask(db, p["hana"], "new joiners next month")
    assert "Nate Next" in text and "Nina" not in text


def test_at_most_ten_names_then_the_screen(world):
    db, p = world
    day = dt.date(2030, 3, 10)
    for i in range(12):
        db.add(OnboardingNewHire(organization_id=1, candidate_name=f"Hire {i:02d}", email=f"h{i}@x.example.com",
                                 position="Analyst", joining_date=day, status="offer_accepted"))
    db.commit()
    text = reports.joiners(db, 1, "who is joining this month", today=day).text
    assert "Joining this month (12)" in text
    assert "| Name | Position | Joins |" in text                         # more than three rows: a table (plan §3)
    assert text.count("| Hire") == 10 and "…and 2 more on the screen." in text


def test_joined_this_month_is_the_joining_report_and_earlier_months_point_to_the_screen(world):
    db, p = world
    day = dt.date(2030, 3, 10)
    db.add(OnboardingNewHire(organization_id=1, candidate_name="Early March", email="em@x.example.com",
                             position="Analyst", joining_date=dt.date(2030, 3, 2), status="joined"))
    db.commit()
    assert "Early March" in reports.joiners(db, 1, "who joined this month", today=day).text
    text = reports.joiners(db, 1, "who joined last month", today=day).text
    assert "covers this month and next month" in text and "Early March" not in text


def test_leaving_this_month_names_the_person_and_last_day_never_the_reason(world):
    db, p = world
    _, text, _ = ask(db, p["adam"], "Who is leaving this month?")
    assert "Leaving this month (1)" in text and f"Eng1 User, last working day {TODAY:%d %b}" in text
    assert "Eng2" not in text and "Otto" not in text
    for secret in ("pay", "compensation", "manager", "resignation"):
        assert secret not in text.lower()


def test_exit_reasons_are_never_reported(world):
    db, p = world
    for question in ("why are people leaving?", "what are the reasons for exits this quarter", "exit interview answers"):
        _, text, _ = ask(db, p["hana"], question)
        assert "pay" not in text.lower() and "compensation" not in text.lower() and "Eng1" not in text, question
    assert "not reported" in reports.exits(db, 1, "why are people leaving", TODAY).text


def test_exits_this_quarter_count_people_with_a_decided_case_once():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add(Organization(id=1, name="O", organization_name="O Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    cases = (("Ann", "exited", dt.date(2030, 10, 2)), ("Ben", "approved", dt.date(2030, 11, 20)),
             ("Ben", "closed", dt.date(2030, 11, 22)),                      # the same person twice: one line, one exit
             ("Cal", "withdrawn", dt.date(2030, 11, 21)), ("Dee", "closed", dt.date(2030, 12, 31)),
             ("Eli", "exited", dt.date(2030, 9, 30)))                       # last quarter
    people = {}
    for n, (name, status, day) in enumerate(cases):
        if name not in people:
            people[name] = Employee(email=f"{name}@o.example.com", hashed_password="x", employee_code=name,
                                    role=UserRole.EMPLOYEE, first_name=name, last_name="Lee", job_title="Staff",
                                    employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                                    date_of_joining=dt.date(2020, 1, 1), organization_id=1)
            db.add(people[name])
            db.commit()
        db.add(OffboardingCase(organization_id=1, employee_id=people[name].id, case_number=f"X{n}", exit_type="resignation",
                               status=status, last_working_day=day))
    db.commit()
    text = reports.exits(db, 1, "", dt.date(2030, 11, 5)).text
    assert "Leaving this month (1)" in text and text.count("Ben Lee") == 1 and "Cal" not in text
    assert "Exits in Q4 2030: 3." in text                                   # Ann, Ben, Dee


def test_one_person_is_one_person():
    assert reports._people(1) == "1 person" and reports._people(6) == "6 people"


def test_leave_taken_by_type_hides_small_types_and_every_reason(world):
    db, p = world
    may = dt.date(2030, 5, 15)

    def leave(who, start, end, kind=LeaveType.SICK, status=RequestStatus.APPROVED):
        db.add(LeaveRequest(employee_id=who.id, organization_id=who.organization_id, leave_type=kind, start_date=start,
                            end_date=end, days=(end - start).days + 1, reason="Flu and fever", status=status))

    leave(p["eng1"], dt.date(2030, 4, 30), dt.date(2030, 5, 2))            # 2 of its days fall in May
    for i in range(2, 7):
        leave(p[f"eng{i}"], dt.date(2030, 5, 10), dt.date(2030, 5, 11))
    leave(p["eve"], dt.date(2030, 5, 20), dt.date(2030, 5, 20), LeaveType.CASUAL)
    leave(p["sid"], dt.date(2030, 5, 21), dt.date(2030, 5, 21), LeaveType.CASUAL)
    leave(p["lia"], dt.date(2030, 5, 22), dt.date(2030, 5, 23), status=RequestStatus.PENDING)
    leave(p["otto"], dt.date(2030, 5, 5), dt.date(2030, 5, 9))
    db.commit()
    text = reports.leave_taken(db, 1, may).text
    assert "Leave taken in May 2030" in text and "8 people" in text
    assert "- Sick: 12 days, 6 people" in text
    assert "- Other types: fewer than 5 people" in text and "casual" not in text.lower()
    assert "flu" not in text.lower() and "Eve" not in text


def test_attendance_this_week_hides_figures_about_fewer_than_five_people(world):
    db, p = world
    wednesday = dt.date(2030, 5, 15)
    monday = wednesday - dt.timedelta(days=wednesday.weekday())
    for i in range(1, 6):
        for day in (monday, wednesday):
            db.add(AttendanceRecord(employee_id=p[f"eng{i}"].id, organization_id=1, date=day, status=AttendanceStatus.PRESENT))
    db.add(AttendanceRecord(employee_id=p["eng6"].id, organization_id=1, date=wednesday, status=AttendanceStatus.LATE))
    db.add(AttendanceRecord(employee_id=p["eve"].id, organization_id=1, date=wednesday, status=AttendanceStatus.ABSENT,
                            is_deleted=True))
    db.add(AttendanceRecord(employee_id=p["otto"].id, organization_id=2, date=wednesday, status=AttendanceStatus.ABSENT))
    db.add(AttendanceRecord(employee_id=p["sid"].id, organization_id=1, date=monday - dt.timedelta(days=1),
                            status=AttendanceStatus.ABSENT))                 # last week
    db.commit()
    text = reports.attendance_week(db, 1, wednesday).text
    assert "- On time: 10 days, 5 people" in text
    assert "- Late: fewer than 5 people" in text and "Eng6" not in text
    assert "- Absent: none" in text


def test_no_other_organizations_records_ever_count(world):
    db, p = world
    for question in QUESTIONS:
        _, text, _ = ask(db, p["hana"], question)
        assert "Otto" not in text and "Olga" not in text, question


# ── M7.4: more than three rows come as a simple table, three or fewer as a list ─────────────────────────────────────
def test_three_rows_or_fewer_stay_a_list():
    text = reports._rows(["- a", "- b", "- c"], ("X", "Y"), [("a", 1), ("b", 2), ("c", 3)])
    assert text == "- a\n- b\n- c" and "|" not in text


def test_more_than_three_rows_are_a_table_and_a_pipe_in_a_name_cannot_break_it():
    rows = [("Ann", "Dev"), ("Ben|Evil", "QA"), ("Cal", "Ops"), ("Dee", "HR")]
    text = reports._rows([], ("Name", "Team"), rows)
    lines = text.split("\n")
    assert lines[0] == "| Name | Team |" and lines[1] == "|---|---|" and len(lines) == 6
    assert "| Ben/Evil | QA |" in text                                    # every row keeps exactly two cells


def test_a_big_headcount_breakdown_is_a_table_with_small_departments_still_merged(world):
    db, p = world
    for i, name in enumerate(("Ops", "Finance", "Legal")):
        d = Department(name=name, code=f"D-x{i}", organization_id=1)
        db.add(d)
        db.commit()
        for j in range(5):
            e = Employee(email=f"{name}{j}@org1.example.com", hashed_password="x", employee_code=f"X-{name}-{j}",
                         role=UserRole.EMPLOYEE, first_name=f"{name}{j}", last_name="User", job_title="Staff",
                         employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                         date_of_joining=dt.date(2024, 1, 5), organization_id=1, department_id=d.id)
            db.add(e)
    db.commit()
    text = reports.headcount_by_department(db, 1).text
    assert "| Department | People |" in text and "| Engineering | 6 |" in text and "| Ops | 5 |" in text
    assert "Sales" not in text and "| Smaller departments (under 5 each) | 6 |" in text


def test_reports_keep_working_when_the_ai_allowance_is_used_up(world, monkeypatch):
    """The figures come from code, not the model, so a used-up daily AI allowance never blocks them (plan Part B)."""
    from app.modules.assistant import analytics_service
    db, p = world
    monkeypatch.setattr(analytics_service, "budget_status", lambda db, org: {"exhausted": True})
    for question in QUESTIONS:
        intent, text, _ = ask(db, p["hana"], question)
        assert intent in tool_registry.HR_REPORT_INTENTS, question
        assert "limit" not in text.lower() and text != tool_registry.HR_REPORT_REFUSAL, (question, text)
