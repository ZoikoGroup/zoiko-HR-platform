"""Designations are built from the employees' job titles, not by hand (2026-12-01)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import Designation, Organization, OrganizationStatus


@pytest.fixture
def client():
    from app.main import app

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add_all([Organization(id=1, name="Acme", status=OrganizationStatus.ACTIVE), Organization(id=2, name="Globex", status=OrganizationStatus.ACTIVE)])
    s.commit()
    admin = Employee(email="a@example.com", hashed_password="x", employee_code="C-a", role=UserRole.ADMIN, first_name="A", last_name="U",
                     job_title="HR Director", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                     date_of_joining=date.today(), organization_id=1)
    s.add(admin)
    s.commit()
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: admin
    c = TestClient(app, raise_server_exceptions=False)
    c.db = s
    yield c
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)
    s.close()
    engine.dispose()


def _emp(db, n, title, org=1, **extra):
    e = Employee(email=f"e{n}@example.com", hashed_password="x", employee_code=f"E-{n}", role=UserRole.EMPLOYEE, first_name="E",
                 last_name=str(n), job_title=title, employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                 date_of_joining=date.today(), organization_id=org, **extra)
    db.add(e)
    db.commit()
    return e


def _titles(db, org=1):
    return sorted(d.title for d in db.query(Designation).filter(Designation.organization_id == org).all())


def test_a_new_employee_creates_and_holds_the_designation_of_their_job_title(client):
    db = client.db
    a = _emp(db, 1, "Data Analyst")
    b = _emp(db, 2, "  data   analyst ")              # same title, other spacing and case
    c = _emp(db, 3, "Engineer")
    assert a.designation_id and a.designation_id == b.designation_id
    assert c.designation_id and c.designation_id != a.designation_id
    assert "Data Analyst" in _titles(db) and "Engineer" in _titles(db)
    assert _titles(db).count("Data Analyst") == 1
    d = db.get(Designation, a.designation_id)
    assert d.source == "employee" and d.status == "active"


def test_each_organization_gets_its_own_designations(client):
    db = client.db
    x = _emp(db, 1, "Engineer", org=1)
    y = _emp(db, 2, "Engineer", org=2)
    assert x.designation_id != y.designation_id
    assert db.get(Designation, y.designation_id).organization_id == 2


def test_a_job_title_change_moves_the_person_to_that_designation(client):
    db = client.db
    e = _emp(db, 1, "Engineer")
    first = e.designation_id
    e.job_title = "Senior Engineer"
    db.commit()
    assert e.designation_id != first
    assert db.get(Designation, e.designation_id).title == "Senior Engineer"


def test_a_designation_set_explicitly_is_kept(client):
    db = client.db
    lead = Designation(title="Team Lead", organization_id=1, status="active")
    db.add(lead)
    db.commit()
    e = _emp(db, 1, "Engineer")
    e.designation_id = lead.id                       # a promotion
    db.commit()
    assert e.designation_id == lead.id
    arch = Designation(title="Architect", organization_id=1, status="active")
    db.add(arch)
    db.commit()
    e.job_title, e.designation_id = "Principal", arch.id   # title and designation in one save: the designation stays
    db.commit()
    assert e.designation_id == arch.id and "Principal" not in _titles(db)


def test_organization_admin_accounts_are_not_positions(client):
    db = client.db
    admin = db.query(Employee).filter(Employee.email == "a@example.com").one()
    client.get("/hr/designations")
    db.expire_all()
    assert db.get(Employee, admin.id).designation_id is None
    assert "HR Director" not in _titles(db)


def test_the_list_fills_in_people_saved_before_the_rule_and_keeps_existing_links(client):
    db = client.db
    kept = Designation(title="Architect", organization_id=1, status="active")
    db.add(kept)
    db.commit()
    linked = _emp(db, 1, "Something else", designation_id=kept.id)     # HR's own link is never overwritten
    old = _emp(db, 2, "Recruiter")
    db.query(Employee).filter(Employee.id == old.id).update({"designation_id": None})   # as stored before this rule
    db.commit()
    db.expire_all()
    r = client.get("/hr/designations")
    assert r.status_code == 200, r.text
    by_title = {d["title"]: d for d in r.json()}
    assert by_title["Recruiter"]["employees_count"] == 1
    assert by_title["Architect"]["employees_count"] == 1
    assert db.get(Employee, linked.id).designation_id == kept.id
    assert db.get(Employee, old.id).designation_id == by_title["Recruiter"]["id"]


def test_renaming_a_designation_renames_its_holders_titles(client):
    db = client.db
    e = _emp(db, 1, "Dev")
    r = client.put(f"/hr/designations/{e.designation_id}", json={"title": "Software Developer"})
    assert r.status_code == 200, r.text
    db.expire_all()
    e = db.get(Employee, e.id)
    assert e.job_title == "Software Developer"
    assert db.get(Designation, e.designation_id).title == "Software Developer"
    assert _titles(db).count("Dev") == 0 or db.query(Employee).filter(Employee.job_title == "Dev").count() == 0


def test_bug25_a_held_designation_is_deleted_by_moving_its_people_first(client):
    db = client.db
    a = _emp(db, 1, "Software Developer")
    target = _emp(db, 2, "Engineer").designation_id
    old = a.designation_id
    r = client.delete(f"/hr/designations/{old}")
    assert r.status_code == 400 and "reassign them" in r.text, "without a target it still refuses"
    assert client.delete(f"/hr/designations/{old}", params={"move_to": old}).status_code == 400
    r = client.delete(f"/hr/designations/{old}", params={"move_to": target})
    assert r.status_code == 200, r.text
    assert "1 person was moved" in r.json()["message"]
    db.expire_all()
    a = db.get(Employee, a.id)
    assert a.designation_id == target and a.job_title == "Engineer", "the job title follows, so the sync keeps it there"
    assert "Software Developer" not in _titles(db), "and the old one does not come back"
    a.last_name = "Changed"                                    # a later save of the person
    db.commit()
    assert "Software Developer" not in _titles(db)
