"""Pay is for HR and organization admins: the whole Compensation section, read as well as changed."""
import pytest

READS = ("", "/dashboard", "/pay-grades", "/bands", "/salary-components", "/salary-structures", "/salary-structures/1/components",
         "/revisions", "/allowances", "/benefits")


@pytest.mark.parametrize("who", ["a_emp1", "a_manager"])
def test_nobody_else_reads_pay(world, who):
    for path in READS:
        code = world.get(who, f"/hr/compensation{path}").status_code
        assert code in (403, 404), (path, code)
        if path != "/employee-compensation/1":
            assert code == 403, path


def test_hr_reads_pay(world):
    for path in ("/dashboard", "/pay-grades", "/bands", "/revisions", "/allowances", "/benefits"):
        assert world.get("a_hr", f"/hr/compensation{path}").status_code == 200, path


def test_a_pay_range_runs_from_low_to_high(world):
    url = "/hr/compensation/pay-grades"
    assert world.post("a_hr", url, json={"name": "G5", "min_salary": 900, "max_salary": 1}).status_code == 400
    assert world.post("a_hr", url, json={"name": "G5", "min_salary": -1, "max_salary": 5}).status_code == 400
    made = world.post("a_hr", url, json={"name": "G5", "min_salary": 100, "max_salary": 900})
    assert made.status_code == 200, made.text
    assert world.put("a_hr", f"{url}/{made.json()['id']}", json={"max_salary": 50}).status_code == 400
    assert world.post("a_hr", "/hr/compensation/bands", json={"band_name": "B", "level": 1, "min_salary": 9, "max_salary": 1}).status_code == 400


@pytest.mark.parametrize("who", ["a_emp1", "a_manager"])
def test_everyones_pay_and_compliance_records_are_hrs(world, who):
    for url in ("/hr/compensation/employee-compensation", f"/hr/compensation/employee-compensation?employee_id={world.u['a_emp2'].id}",
                "/hr/compensation/employee-benefits", "/hr/compliance", "/hr/compliance/violations", "/hr/compliance/risks",
                "/hr/compliance/audits", "/hr/compliance/corrective-actions", "/hr/compliance/dashboard", "/hr/documents/dashboard/stats",
                "/hr/documents/1/assignments"):
        assert world.get(who, url).status_code == 403, url
    for url in ("/hr/compensation/employee-compensation", "/hr/compliance/violations", "/hr/documents/dashboard/stats"):
        assert world.get("a_hr", url).status_code == 200, url


def test_attendance_figures_are_for_hr_and_managers(world):
    for path in ("/dashboard", "/analytics", "/analytics/summary", "/analytics/department", "/analytics/overtime"):
        assert world.get("a_emp1", f"/hr/attendance{path}").status_code == 403, path
        assert world.get("a_manager", f"/hr/attendance{path}").status_code == 200, path
