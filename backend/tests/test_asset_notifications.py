"""BUG-51 / BUG-53: asset events notify the people they are about.

- the employee: an asset assigned to them (directly, on creation, or by fulfilling their request), returned, edited,
  and their request approved or not; each opens Asset Details
- the organization's admins and HR admins: a new asset request, which opens the Requests tab
"""
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr import asset_service
from app.modules.hr.models import AssetStatus, Organization, OrganizationStatus
from app.modules.hr.schemas import AssetCreate, AssetRequestCreate, AssetUpdate
from app.modules.super_admin.models import Notification


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()
    engine.dispose()


def _person(db, org_id, code, role, first):
    p = Employee(email=f"{code.lower()}@a.example", hashed_password="x", employee_code=code, role=role,
                 first_name=first, last_name="Ros", job_title="Dev", employment_type=EmploymentType.FULL_TIME,
                 status=EmployeeStatus.ACTIVE, is_active=True, date_of_joining=date(2024, 1, 1), organization_id=org_id)
    db.add(p)
    db.flush()
    return p


@pytest.fixture
def org(db):
    o = Organization(organization_name="Alpha", status=OrganizationStatus.ACTIVE)
    db.add(o)
    db.flush()
    admin = _person(db, o.id, "A001", UserRole.ADMIN, "Ada")
    hr = _person(db, o.id, "H001", UserRole.HR_ADMIN, "Hal")
    emp = _person(db, o.id, "E001", UserRole.EMPLOYEE, "Van")
    db.commit()
    return SimpleNamespace(id=o.id, admin=admin, hr=hr, emp=emp)


def _for(db, user_id):
    return [n for n in db.query(Notification).order_by(Notification.id).all()
            if any(t.kind == "user" and t.ref == str(user_id) for t in n.targets)]


def test_assigning_an_asset_tells_the_employee_and_links_to_asset_details(db, org):
    asset = asset_service.create_asset(db, AssetCreate(name="Laptop", asset_tag="LAP-0001"), organization_id=org.id,
                                       created_by=org.admin.id)
    asset_service.assign_asset(db, asset.id, org.emp.id, assigned_by=org.admin.id, organization_id=org.id)
    [n] = _for(db, org.emp.id)
    assert n.title == "New asset assigned"
    assert "Laptop (LAP-0001)" in n.message
    assert n.link == "/employee/profile/assets"
    assert _for(db, org.admin.id) == []


def test_creating_an_asset_already_assigned_tells_the_employee(db, org):
    asset_service.create_asset(db, AssetCreate(name="Desktop Computer", asset_tag="DSK-0001", employee_id=org.emp.id),
                               organization_id=org.id, created_by=org.admin.id)
    assert [n.title for n in _for(db, org.emp.id)] == ["New asset assigned"]


def test_return_and_edit_tell_the_holder(db, org):
    asset = asset_service.create_asset(db, AssetCreate(name="Phone", asset_tag="PH-1", employee_id=org.emp.id),
                                       organization_id=org.id, created_by=org.admin.id)
    asset_service.update_asset(db, asset.id, AssetUpdate(name="Phone 2"), updated_by=org.admin.id, organization_id=org.id)
    asset_service.return_asset(db, asset.id, "upgrade", returned_by=org.admin.id, organization_id=org.id)
    assert [n.title for n in _for(db, org.emp.id)] == ["New asset assigned", "Asset details updated", "Asset returned"]


def test_a_new_request_tells_admins_and_hr_and_opens_the_requests_tab(db, org):
    req = asset_service.create_asset_request(db, AssetRequestCreate(asset_type="Laptop", requested_on=date.today()),
                                             organization_id=org.id, current_user=org.emp)
    for admin in (org.admin, org.hr):
        [n] = _for(db, admin.id)
        assert n.title == "New asset request"
        assert "Van Ros" in n.message and "awaiting approval" in n.message
        assert n.link == "/organization-admin/assets/requests"
    assert _for(db, org.emp.id) == []

    asset_service.approve_asset_request(db, req.id, approved_by=org.admin.id, organization_id=org.id)
    assert [n.title for n in _for(db, org.emp.id)] == ["Asset request approved"]
    laptop = asset_service.create_asset(db, AssetCreate(name="Laptop", asset_tag="LAP-0002"), organization_id=org.id,
                                        created_by=org.admin.id)
    asset_service.fulfill_asset_request(db, req.id, laptop.id, fulfilled_by=org.admin.id, organization_id=org.id)
    assert [n.title for n in _for(db, org.emp.id)] == ["Asset request approved", "New asset assigned"]


def test_a_rejected_request_tells_the_requester(db, org):
    req = asset_service.create_asset_request(db, AssetRequestCreate(asset_type="Monitor", requested_on=date.today()),
                                             organization_id=org.id, current_user=org.emp)
    asset_service.reject_asset_request(db, req.id, organization_id=org.id)
    [n] = _for(db, org.emp.id)
    assert n.title == "Asset request not approved" and "Monitor" in n.message


def test_an_admin_requesting_for_themselves_is_not_notified_of_their_own_request(db, org):
    asset_service.create_asset_request(db, AssetRequestCreate(asset_type="Chair", requested_on=date.today()),
                                       organization_id=org.id, current_user=org.admin)
    assert _for(db, org.admin.id) == []
    assert len(_for(db, org.hr.id)) == 1
