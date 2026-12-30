"""Leave, configuration and dashboards: who may see and change what, through the real endpoints."""
from datetime import date, timedelta

import pytest

from app.modules.employee.models import Employee
from app.modules.hr.models import LeaveBalance, LeaveRequest, LeaveType, Organization, RequestStatus

NEXT = date.today() + timedelta(days=30)


def _leave(world, who, status=RequestStatus.PENDING, kind=LeaveType.SICK, start=NEXT):
    person = world.u[who]
    row = LeaveRequest(organization_id=person.organization_id, employee_id=person.id, leave_type=kind, start_date=start,
                       end_date=start, days=1, status=status, reason="private reason")
    world.db.add(row)
    world.db.commit()
    return row.id


@pytest.fixture
def team(world):
    """a_emp1 reports to a_manager; a_emp2 does not."""
    world.db.get(Employee, world.u["a_emp1"].id).reporting_manager_id = world.u["a_manager"].id
    world.db.commit()
    return {"mine": _leave(world, "a_emp1"), "other": _leave(world, "a_emp2"), "own": _leave(world, "a_manager")}


def _status(world, leave_id):
    world.db.expire_all()
    return world.db.get(LeaveRequest, leave_id).status


def test_a_manager_lists_only_their_team_and_themselves(world, team):
    ids = {r["id"] for r in world.get("a_manager", "/hr/leaves").json()}
    assert ids == {team["mine"], team["own"]}
    asked = world.get("a_manager", f"/hr/leaves?employee_id={world.u['a_emp2'].id}")
    assert asked.status_code == 200 and asked.json() == []
    assert {r["id"] for r in world.get("a_emp2", "/hr/leaves").json()} == {team["other"]}
    assert {r["id"] for r in world.get("a_hr", "/hr/leaves").json()} >= set(team.values())


def test_a_manager_decides_their_own_team_only(world, team):
    ok = world.put("a_manager", f"/hr/leaves/{team['mine']}/review", json={"status": "approved"})
    assert ok.status_code == 200, ok.text
    assert _status(world, team["mine"]) == RequestStatus.APPROVED
    assert world.put("a_manager", f"/hr/leaves/{team['other']}/review", json={"status": "approved"}).status_code == 404
    assert world.put("a_manager", f"/hr/leaves/{team['own']}/review", json={"status": "approved"}).status_code == 403
    assert _status(world, team["other"]) == _status(world, team["own"]) == RequestStatus.PENDING


def test_only_hr_applies_for_someone_else(world, team):
    day = (NEXT + timedelta(days=9)).isoformat()
    body = {"employee_id": world.u["a_emp2"].id, "leave_type": "casual", "start_date": day, "end_date": day, "reason": "Family matters today"}
    assert world.post("a_manager", "/hr/leaves", json=body).status_code == 403
    assert world.post("a_hr", "/hr/leaves", json=body).status_code == 201
    mine = world.post("a_manager", "/hr/leaves", json={**body, "employee_id": None})
    assert mine.status_code == 201 and mine.json()["employee_id"] == world.u["a_manager"].id


def test_an_employee_decides_nothing(world, team):
    for leave_id in team.values():
        assert world.put("a_emp1", f"/hr/leaves/{leave_id}/review", json={"status": "approved"}).status_code == 403
        assert _status(world, leave_id) == RequestStatus.PENDING


def test_the_edit_and_delete_routes_are_no_way_round(world, team):
    assert world.put("a_manager", f"/hr/leaves/{team['other']}", json={"status": "approved"}).status_code == 404
    assert world.put("a_manager", f"/hr/leaves/{team['mine']}", json={"status": "approved"}).status_code == 403
    assert world.put("a_manager", f"/hr/leaves/{team['own']}", json={"status": "approved"}).status_code == 400
    assert world.get("a_manager", f"/hr/leaves/{team['other']}").status_code == 404
    assert world.delete("a_manager", f"/hr/leaves/{team['other']}").status_code == 404
    assert world.delete("a_manager", f"/hr/leaves/{team['mine']}").status_code == 403
    assert {_status(world, i) for i in team.values()} == {RequestStatus.PENDING}
    assert world.put("a_manager", f"/hr/leaves/{team['own']}", json={"status": "cancelled"}).status_code == 200
    assert world.put("a_hr", f"/hr/leaves/{team['other']}/review", json={"status": "approved"}).status_code == 200


def test_another_organization_cannot_touch_it(world, team):
    outsider = next(k for k in world.u if k.startswith("b_") and "admin" in k)
    assert world.get(outsider, f"/hr/leaves/{team['mine']}").status_code == 404
    assert world.put(outsider, f"/hr/leaves/{team['mine']}/review", json={"status": "approved"}).status_code == 404


def test_the_calendar_says_a_colleague_is_away_not_why(world, team):
    away = _leave(world, "a_emp1", RequestStatus.APPROVED, LeaveType.SICK, NEXT + timedelta(days=1))
    rows = {r["id"]: r for r in world.get("a_emp2", "/hr/leaves/calendar").json()}
    assert rows[away]["leave_type"] is None and rows[away]["employee_name"]
    assert rows[team["other"]]["leave_type"] == "sick", "your own leave is shown in full"
    assert team["mine"] not in rows, "a colleague's undecided request is not shown"
    assert {r["id"]: r for r in world.get("a_manager", "/hr/leaves/calendar").json()}[away]["leave_type"] == "sick"


def test_counts_cover_only_the_people_the_caller_may_see(world, team):
    assert world.get("a_emp1", "/hr/leaves/dashboard").json()["total_requests"] == 1
    assert world.get("a_manager", "/hr/leaves/dashboard").json()["total_requests"] == 2
    assert world.get("a_hr", "/hr/leaves/dashboard").json()["total_requests"] == 3
    assert world.get("a_emp1", "/hr/leaves/statistics").json()["total_requests"] == 1


def test_nobody_but_hr_changes_a_balance(world):
    me = world.u["a_emp1"]
    row = LeaveBalance(organization_id=me.organization_id, employee_id=me.id, leave_type=LeaveType.ANNUAL, total_days=10,
                       used_days=0, pending_days=0, year=NEXT.year)
    world.db.add(row)
    world.db.commit()
    for who in ("a_emp1", "a_manager"):
        assert world.put(who, f"/hr/leaves/balance/{row.id}", json={"total_days": 99}).status_code == 403
        assert world.post(who, f"/hr/leaves/balance/init?employee_id={me.id}&year=2030").status_code == 403
    assert [b["employee_id"] for b in world.get("a_emp1", "/hr/leaves/balance").json()] == [me.id]
    assert world.get("a_emp2", "/hr/leaves/balance").json() == []
    assert world.put("a_hr", f"/hr/leaves/balance/{row.id}", json={"total_days": 12}).status_code == 200


def test_company_settings_and_figures_are_for_administrators(world):
    org = world.u["a_admin"].organization_id
    before = world.db.get(Organization, org).organization_name
    for who in ("a_emp1", "a_manager"):
        for url in ("/hr/config", "/hr/config/anything", "/hr/organization/dashboard", "/hr/organization/metrics",
                    "/hr/employee-management/dashboard", "/hr/attendance/leaves", "/hr/attendance/leaves/balance"):
            assert world.get(who, url).status_code == 403, (who, url)
        assert world.put(who, "/hr/organization", json={"organization_name": "Taken over"}).status_code == 403
        assert world.put(who, "/hr/leaves/settings", json={"carry_forward_days": 99}).status_code == 403
        assert world.delete(who, "/hr/leaves/settings").status_code == 403
        assert world.post(who, "/hr/leaves/type-configs", json={"name": "Free", "code": "free", "default_days_per_year": 99}).status_code == 403
    world.db.expire_all()
    assert world.db.get(Organization, org).organization_name == before
    for url in ("/hr/config", "/hr/organization/dashboard", "/hr/employee-management/dashboard"):
        assert world.get("a_hr", url).status_code == 200, url


def test_self_service_requests_belong_to_the_person(world):
    other = world.u["a_emp2"].id
    assert world.post("a_emp1", "/hr/ess", json={"employee_id": other, "request_type": "letter"}).status_code == 403
    made = world.post("a_emp1", "/hr/ess", json={"employee_id": world.u["a_emp1"].id, "request_type": "letter"})
    assert made.status_code == 200, made.text
    rid = made.json()["id"]
    assert world.get("a_emp2", "/hr/ess").json() == []
    assert world.delete("a_emp2", f"/hr/ess/{rid}").status_code == 404
    assert world.put("a_emp1", f"/hr/ess/{rid}", json={"status": "approved"}).status_code == 403
    assert world.delete("a_emp1", f"/hr/ess/{rid}").status_code == 200


def test_the_starting_travel_limit_fits_the_currency(world):
    from app.modules.hr.service import get_travel_settings
    org = world.db.get(Organization, world.u["a_admin"].organization_id)
    org.currency = "INR"
    world.db.commit()
    assert float(get_travel_settings(world.db, org.id).expense_limit_per_day) == 10000


def test_salary_ranges_of_job_titles_are_for_hr(world):
    made = world.post("a_hr", "/hr/designations", json={"title": "Loom Fitter", "min_salary": 411111, "max_salary": 622222})
    assert made.status_code == 201, made.text
    did = made.json()["id"]
    for who in ("a_emp1", "a_manager"):
        listing = world.get(who, "/hr/designations")
        assert "Loom Fitter" in listing.text and "411111" not in listing.text and "622222" not in listing.text
        assert world.get(who, f"/hr/designations/{did}").json()["max_salary"] is None
        assert world.get(who, "/hr/designations/report").status_code == 403
    assert world.get("a_hr", f"/hr/designations/{did}").json()["max_salary"] == 622222


def test_lifecycle_events_are_hrs_and_a_manager_never_sees_pay(world, team):
    from app.modules.hr.models import EmployeeLifecycle
    for who in ("a_emp1", "a_emp2", "a_manager"):
        person = world.u[who]
        world.db.add(EmployeeLifecycle(employee_id=person.id, organization_id=person.organization_id, event_type="promotion",
                                       event_date=date.today(), status="completed",
                                       new_value={"designation_id": 1, "salary": "733333"}))
    world.db.commit()
    url = "/hr/employee-management/lifecycle"
    assert world.get("a_emp1", url).status_code == 403
    rows = world.get("a_manager", url)
    assert [r["employee_id"] for r in rows.json()] == [world.u["a_emp1"].id] and "733333" not in rows.text
    assert world.get("a_manager", f"{url}?employee_id={world.u['a_emp2'].id}").json() == []
    full = world.get("a_hr", url)
    assert len(full.json()) == 3 and "733333" in full.text
