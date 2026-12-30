"""Everyone who works here has the leave days the organization's leave policy promises, whenever they were hired."""
from datetime import date

from app.modules.hr.models import LeaveBalance, LeaveTypeConfig


def _policy(world, days=12):
    org = world.u["a_admin"].organization_id
    world.db.add_all([LeaveTypeConfig(organization_id=org, code="annual", name="Annual leave", default_days_per_year=days, is_active=True),
                      LeaveTypeConfig(organization_id=org, code="unpaid", name="Unpaid", default_days_per_year=0, is_active=True)])
    world.db.commit()


def test_someone_hired_after_the_policy_gets_their_days(world):
    _policy(world)
    mine = world.get("a_emp1", "/hr/leaves/balance").json()
    assert [(b["leave_type"], b["total_days"], b["used_days"], b["year"]) for b in mine] == [("annual", 12, 0, date.today().year)]
    again = world.get("a_emp1", "/hr/leaves/balance").json()
    assert [b["id"] for b in again] == [b["id"] for b in mine], "asking twice must not create a second balance"


def test_a_balance_hr_changed_is_kept(world):
    _policy(world)
    me = world.u["a_emp1"]
    world.db.add(LeaveBalance(employee_id=me.id, organization_id=me.organization_id, leave_type="annual", total_days=20,
                              used_days=3, pending_days=0, year=date.today().year))
    world.db.commit()
    row = world.get("a_emp1", "/hr/leaves/balance").json()[0]
    assert (row["total_days"], row["used_days"]) == (20, 3)


def test_the_policy_limit_applies_from_the_first_request(world):
    _policy(world, days=2)
    year = date.today().year + 1
    r = world.post("a_emp1", "/hr/leaves", json={"leave_type": "annual", "start_date": f"{year}-03-01",
                                                             "end_date": f"{year}-03-05", "reason": "A family wedding away"})
    assert r.status_code == 400 and "only 2 day(s) are left" in r.text, (r.status_code, r.text)


def test_no_policy_means_no_balances(world):
    assert world.get("a_emp1", "/hr/leaves/balance").json() == []
