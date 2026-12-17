"""Offboarded people are never offered for anything new: someone who has left (resigned / terminated) and someone whose
exit is approved (serving their last days) drop out of every picker (the employee list the pickers use, the directory's
picker mode, the asset picker) and cannot be handed an asset or a course. Records still name them: the Employees
directory lists everyone with their status, and include_former=true brings them back where a screen needs them."""
from app.modules.employee.models import EmployeeStatus
from app.modules.hr.models import Asset, AssetStatus
from app.modules.hr.offboarding.models import OffboardingCase


def _names(resp):
    """The ids a list offers (the name of the helper says what the test means: who is shown)."""
    assert resp.status_code == 200, resp.text
    return {e["id"] for e in resp.json()["items"]}


def _full(u):
    return u.id


def _leave(world, who, status="approved"):
    emp = world.u[who]
    world.db.add(OffboardingCase(organization_id=emp.organization_id, employee_id=emp.id, case_number=f"EXIT-{emp.id}",
                                 exit_type="resignation", status=status))
    world.db.commit()
    return emp


def _left(world, who):
    emp = world.u[who]
    emp.status = EmployeeStatus.RESIGNED
    emp.is_active = False
    world.db.commit()
    return emp


def test_the_picker_list_leaves_out_people_who_left_or_are_leaving(world):
    leaving, gone = _leave(world, "a_emp1"), _left(world, "a_manager")
    names = _names(world.get("a_admin", "/hr/employees", params={"per_page": 100, "include_all_roles": True}))
    assert _full(leaving) not in names and _full(gone) not in names
    assert _full(world.u["a_admin"]) in names, "working people are still offered"
    # a screen that needs former staff asks for them
    names = _names(world.get("a_admin", "/hr/employees", params={"per_page": 100, "include_all_roles": True, "include_former": True}))
    assert {_full(leaving), _full(gone)} <= names


def test_a_withdrawn_or_rejected_exit_does_not_hide_anyone(world):
    for status in ("submitted", "withdrawn", "rejected"):
        world.db.query(OffboardingCase).delete()
        _leave(world, "a_emp1", status=status)
        names = _names(world.get("a_admin", "/hr/employees", params={"per_page": 100, "include_all_roles": True}))
        assert _full(world.u["a_emp1"]) in names, status


def test_the_directory_lists_everyone_and_its_picker_mode_does_not(world):
    leaving = _leave(world, "a_emp1")
    url = "/hr/employee-management/employees"
    params = {"per_page": 100, "include_all_roles": True}
    assert _full(leaving) in _names(world.get("a_admin", url, params=params)), "the Employees directory keeps their record"
    assert _full(leaving) not in _names(world.get("a_admin", url, params={**params, "selectable": True}))


def test_assets_are_neither_offered_to_nor_given_to_someone_leaving(world):
    leaving = _leave(world, "a_emp1")
    opts = world.get("a_admin", "/hr/assets/employee-options", params={"limit": 50})
    assert opts.status_code == 200, opts.text
    assert leaving.id not in {o["id"] for o in opts.json()}
    asset = Asset(name="Laptop", asset_tag="LT-OFF-1", organization_id=1, status=AssetStatus.AVAILABLE)
    world.db.add(asset)
    world.db.commit()
    r = world.put("a_admin", f"/hr/assets/{asset.id}/assign", json={"employee_id": leaving.id})
    assert r.status_code == 409 and "leaving the organization" in r.text
    world.db.expire_all()
    assert world.db.get(Asset, asset.id).employee_id is None


def test_a_course_cannot_be_assigned_to_someone_leaving(world):
    leaving = _leave(world, "a_emp1")
    course = world.post("a_admin", "/hr/learning/courses", json={
        "course_name": "Fire Safety", "description": "Basics", "category": "Compliance", "provider": "In-house",
        "course_type": "online", "duration_hours": 1, "status": "active"})
    assert course.status_code in (200, 201), course.text
    r = world.post("a_admin", f"/hr/learning/courses/{course.json()['id']}/assign", json={"employee_ids": [leaving.id]})
    assert r.status_code == 409 and "leaving the organization" in r.text


def test_hr_admin_bug2_shift_pickers_still_offer_someone_serving_notice(world):
    """HR Admin BUG-2: someone whose resignation is approved still works their notice and needs a shift, so the shift
    and roster pickers (include_serving_notice) offer them; whoever has already left stays out."""
    leaving, gone = _leave(world, "a_emp1"), _left(world, "a_manager")
    params = {"per_page": 100, "include_all_roles": True, "include_serving_notice": True}
    names = _names(world.get("a_admin", "/hr/employees", params=params))
    assert _full(leaving) in names
    assert _full(gone) not in names
    # a search by first name finds them (the ticket typed "van")
    first = leaving.first_name[:3]
    assert _full(leaving) in _names(world.get("a_admin", "/hr/employees", params={**params, "search": first}))


def test_hr_admin_bug4_learner_list_has_no_admin_logins(world):
    names = _names(world.get("a_admin", "/hr/employees", params={"per_page": 100, "learners_only": True}))
    assert _full(world.u["a_admin"]) not in names
    assert _full(world.u["a_emp1"]) in names
