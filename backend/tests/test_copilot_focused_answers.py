"""Live test findings (2026-12-10), answered from the records without the model:
"Who is my manager?" names the manager, or says plainly that none is set (it listed the other work details instead);
"How many sick days do I get per year?" shows the sick leave only (it listed every leave type);
"What is my manager's name?" is a profile question (it went to the policy model).
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.database import Base
from app.modules.assistant import orchestration_service as orch
from app.modules.assistant.adapters.zoiko_hr import data_answers as hr_data
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import LeaveBalance, LeaveType, Organization, OrganizationStatus

YEAR = dt.date.today().year


def _person(db, code, first, manager_id=None):
    e = Employee(email=f"{code}@org1.example.com", hashed_password="x", employee_code=code, role=UserRole.EMPLOYEE,
                 first_name=first, last_name="User", job_title="Engineer", employment_type=EmploymentType.FULL_TIME,
                 status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=1,
                 reporting_manager_id=manager_id)
    db.add(e)
    db.commit()
    return e


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    db.add(Organization(id=1, name="Org1", organization_name="Org1 Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()
    boss = _person(db, "C-1-boss", "Bea")
    ada = _person(db, "C-1-ada", "Ada", manager_id=boss.id)
    lone = _person(db, "C-1-lone", "Lou")
    for lt, total in ((LeaveType.SICK, 6), (LeaveType.CASUAL, 6), (LeaveType.ANNUAL, 15)):
        db.add(LeaveBalance(employee_id=ada.id, organization_id=1, leave_type=lt, total_days=total, used_days=0,
                            pending_days=0, year=YEAR))
    db.commit()
    yield db, ada, lone, boss
    db.close()
    eng.dispose()


@pytest.mark.parametrize("q", ["Who is my manager?", "Who is my reporting manager?", "What is my manager's name?",
                               "Who do I report to?"])
def test_manager_questions_are_profile_questions(q):
    assert orch.classify_intent(q) == "my_profile"


def test_the_manager_is_named(world):
    db, ada, lone, boss = world
    a = hr_data.my_profile(db, 1, ada.id, ada, "Who is my manager?")
    assert a.found and a.text == "Your reporting manager is Bea User."


def test_no_manager_set_is_said_plainly(world):
    db, ada, lone, boss = world
    a = hr_data.my_profile(db, 1, lone.id, lone, "Who is my manager?")
    assert not a.found and "no reporting manager set" in a.text and "Job title" not in a.text


def test_other_profile_questions_still_list_the_work_details(world):
    db, ada, lone, boss = world
    a = hr_data.my_profile(db, 1, ada.id, ada, "What is my department?")
    assert "Here are your work details:" in a.text and "Reporting manager: Bea User" in a.text


def test_a_named_leave_type_shows_only_that_leave(world):
    db, ada, lone, boss = world
    a = hr_data.leave_balance(db, 1, ada.id, ada, "How many sick days do I get per year?")
    assert a.text.startswith("Here is your sick leave:")
    assert "Sick: 6 day(s) remaining" in a.text and "Casual" not in a.text and "Annual" not in a.text


def test_no_leave_type_named_shows_the_whole_balance(world):
    db, ada, lone, boss = world
    a = hr_data.leave_balance(db, 1, ada.id, ada, "What is my leave balance?")
    assert a.text.startswith("Here is your current leave balance:") and "Sick" in a.text and "Casual" in a.text


def test_a_leave_type_not_set_up_says_so_and_shows_the_rest(world):
    db, ada, lone, boss = world
    a = hr_data.leave_balance(db, 1, ada.id, ada, "How many maternity days do I have left?")
    assert a.text.startswith("You have no balance for that leave type.") and "Sick" in a.text
