"""One connected organisation structure: departments, teams, positions and managers are one record each, every screen
reads them, a rename or move reaches what is still open, and nothing crosses organisations or forms a loop."""
import io
from datetime import date
from unittest.mock import patch

import openpyxl
import pytest

from test_department_status import _dept, client  # noqa: F401  (fixture)
from app.core.exceptions import BadRequestException
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr import company_profile as CP
from app.modules.hr import org_structure as OS
from app.modules.hr import org_structure_service as SV
from app.modules.hr.models import (Appraisal, AppraisalStatus, Asset, Designation, EmployeeHistory, EmployeeReporting, LearningCourse,
                                   OfferStatus, OnboardingNewHire, RecruitmentCandidate, RecruitmentCandidateStatus, RecruitmentOffer,
                                   RecruitmentRequisition, RequisitionStatus, Team)


def _emp(c, key, org=1, role=UserRole.EMPLOYEE, title="Designer", **kw):
    e = Employee(email=f"{key}@example.com", hashed_password="x", employee_code=f"C-{key}", role=role, first_name=key.title(), last_name="P",
                 job_title=title, employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(),
                 organization_id=org, **kw)
    c.db.add(e)
    c.db.commit()
    return e


def _add(c, row):
    c.db.add(row)
    c.db.commit()
    return row


def _pos(c, title, org=1, **kw):
    return _add(c, Designation(title=title, organization_id=org, status="active", employees_count=0, **kw))


def _put(c, url, body):
    r = c.put(url, json=body)
    if r.status_code >= 400:
        c.db.rollback()                     # the app closes its session after each request; this one is shared
    return r


def _place(c, emp, **body):
    return _put(c, f"/hr/structure/people/{emp.id}", body)


# ── one source for managers ──────────────────────────────────────────────────────────────────────────────────────────

def test_the_manager_on_the_employee_record_is_what_the_chart_shows(client):
    boss, a = _emp(client, "boss", role=UserRole.MANAGER), _emp(client, "ann")
    client.db.add(EmployeeReporting(employee_id=a.id, organization_id=1, manager_id=client.people["hr"].id, effective_from=date.today()))
    client.db.commit()
    assert client.put(f"/hr/employees/{a.id}", json={"reporting_manager_id": boss.id}).status_code == 200
    row = next(p for p in client.get("/hr/structure").json()["people"] if p["id"] == a.id)
    assert row["manager_id"] == boss.id
    old = client.get("/hr/employee-management/org-chart").json()
    assert next(p for p in old["employees"] if p["id"] == a.id)["manager_id"] == boss.id
    assert client.db.query(EmployeeReporting).one().manager_id == boss.id          # the old table follows


def test_change_manager_works_and_is_written_to_the_history_by_name(client):
    boss, a = _emp(client, "boss", role=UserRole.MANAGER), _emp(client, "ann")
    r = client.put("/hr/employee-management/change-manager", json={"employee_id": a.id, "new_manager_id": boss.id, "effective_date": "2027-01-02"})
    assert r.status_code == 200, r.text
    assert a.reporting_manager_id == boss.id
    h = client.db.query(EmployeeHistory).filter_by(employee_id=a.id, field_name="reporting_manager_id").one()
    assert (h.old_value, h.new_value) == (None, "Boss P")


def test_nobody_can_end_up_reporting_to_themselves(client):
    a, b, c = _emp(client, "ann"), _emp(client, "ben"), _emp(client, "cat")
    assert _place(client, b, manager_id=a.id).status_code == 200
    assert _place(client, c, manager_id=b.id).status_code == 200
    r = _place(client, a, manager_id=c.id)
    assert r.status_code == 400 and "already reports to Ann P" in r.json()["message"]
    assert "their own manager" in _place(client, a, manager_id=a.id).json()["message"]
    client.db.refresh(a)
    assert a.reporting_manager_id is None
    assert client.put(f"/hr/employees/{a.id}", json={"reporting_manager_id": c.id}).status_code == 400      # every way in


def test_departments_and_positions_cannot_form_a_loop(client):
    top, sub = _dept(client.db, "Product", "PRD"), _dept(client.db, "Design", "DSN")
    assert client.put(f"/hr/departments/{sub.id}", json={"parent_id": top.id}).status_code == 200
    r = _put(client, f"/hr/departments/{top.id}", {"parent_id": sub.id})
    assert r.status_code == 400 and "already inside" in r.json()["message"]
    assert _put(client, f"/hr/departments/{top.id}", {"parent_id": top.id}).status_code == 400
    lead, dev = _pos(client, "Lead"), _pos(client, "Dev")
    dev.reports_to_designation_id = lead.id
    client.db.commit()
    lead.reports_to_designation_id = dev.id
    with pytest.raises(BadRequestException):
        client.db.commit()
    client.db.rollback()


def test_two_people_swapping_places_in_one_save_is_not_a_loop(client):
    a, b = _emp(client, "ann"), _emp(client, "ben")
    b.reporting_manager_id = a.id
    client.db.commit()
    a.reporting_manager_id, b.reporting_manager_id = b.id, None
    client.db.commit()
    assert (a.reporting_manager_id, b.reporting_manager_id) == (b.id, None)


# ── organisations stay apart ─────────────────────────────────────────────────────────────────────────────────────────

def test_nothing_of_another_organisation_can_be_chosen(client):
    a = _emp(client, "ann")
    dept, pos = _dept(client.db, "Theirs", "THR", org=2), _pos(client, "Their job", org=2)
    team = _add(client, Team(organization_id=2, name="Their team"))
    boss = client.people["other"]
    for body in ({"department_id": dept.id}, {"team_id": team.id}, {"designation_id": pos.id}):
        r = _place(client, a, **body)
        assert r.status_code == 400 and "not found in your organization" in r.json()["message"], body
    assert _place(client, a, manager_id=boss.id).status_code == 404
    for body in ({"department_id": dept.id}, {"designation_id": pos.id}, {"reporting_manager_id": boss.id}):
        assert _put(client, f"/hr/employees/{a.id}", body).status_code in (400, 404), body
    client.db.refresh(a)
    assert (a.department_id, a.team_id, a.reporting_manager_id) == (None, None, None) and a.job_title == "Designer"
    mine = _dept(client.db, "Mine", "MIN")
    assert _put(client, f"/hr/departments/{mine.id}", {"parent_id": dept.id}).status_code == 400
    assert client.put(f"/hr/teams/{team.id}", json={"name": "Taken"}).status_code == 404
    assert client.put(f"/hr/structure/people/{boss.id}", json={"manager_id": a.id}).status_code == 404


def test_each_organisation_reads_only_its_own_structure(client):
    _dept(client.db, "Ours", "OUR")
    _dept(client.db, "Theirs", "THR", org=2)
    _add(client, Team(organization_id=2, name="Their team"))
    ours = client.get("/hr/structure").json()
    assert [d["name"] for d in ours["departments"]] == ["Ours"] and ours["teams"] == []
    assert client.people["other"].id not in [p["id"] for p in ours["people"]]
    client.box["user"] = client.people["other"]
    theirs = client.get("/hr/structure").json()
    assert [d["name"] for d in theirs["departments"]] == ["Theirs"] and [t["name"] for t in theirs["teams"]] == ["Their team"]
    assert [d["name"] for d in SV.summary(client.db, 2)["departments"]] == ["Theirs"]


def test_two_organisations_can_use_the_same_department_code(client):
    _dept(client.db, "Theirs", "HR", org=2)
    assert client.post("/hr/departments", json={"name": "People", "code": "HR"}).status_code == 201
    assert client.post("/hr/departments", json={"name": "Other people", "code": "hr"}).status_code == 409
    d = _dept(client.db, "Sales", "SLS")
    assert client.put(f"/hr/departments/{d.id}", json={"code": "HR"}).status_code == 409


def test_only_hr_edits_and_others_see_names_only(client):
    a = _emp(client, "ann")
    client.box["user"] = client.people["emp"]
    seen = client.get("/hr/structure").json()
    assert seen["can_edit"] is False and "attention" not in seen
    assert set(next(p for p in seen["people"] if p["id"] == a.id)) == {"id", "name", "job_title", "department_id", "team_id",
                                                                       "designation_id", "manager_id", "reports"}
    assert _place(client, a, manager_id=client.people["hr"].id).status_code == 403
    assert client.post("/hr/teams", json={"name": "Mine"}).status_code == 403
    assert client.get("/hr/structure/matches").status_code == 403


# ── set up once, used everywhere ─────────────────────────────────────────────────────────────────────────────────────

def test_a_name_that_is_a_record_links_to_it_and_takes_its_spelling(client):
    d, p = _dept(client.db, "Design", "DSN"), _pos(client, "Product Designer")
    asset = _add(client, Asset(name="Laptop", asset_tag="A1", organization_id=1, department=" design "))
    cand = _add(client, RecruitmentCandidate(name="Cy", email="cy@x.com", position="product  designer", organization_id=1))
    assert (asset.department_id, asset.department) == (d.id, "Design")
    assert (cand.designation_id, cand.position) == (p.id, "Product Designer")
    other = _add(client, Asset(name="Desk", asset_tag="A2", organization_id=2, department="Design"))
    assert other.department_id is None                                                       # another organisation's list


def test_a_renamed_department_shows_wherever_it_is_used(client):
    d = _dept(client.db, "Design", "DSN")
    rows = [_add(client, Asset(name="Laptop", asset_tag="A1", organization_id=1, department="Design")),
            _add(client, LearningCourse(course_name="Figma", organization_id=1, department="Design")),
            _add(client, RecruitmentRequisition(title="Designer", department="Design", department_id=d.id, organization_id=1))]
    pos = _pos(client, "Designer", department_name="Design")
    assert client.put(f"/hr/departments/{d.id}", json={"name": "Product Design"}).status_code == 200
    assert [r.department for r in rows] == ["Product Design"] * 3 and pos.department_name == "Product Design"


def test_a_renamed_position_reaches_open_records_and_never_finished_ones(client):
    p = _pos(client, "Designer")
    emp = _emp(client, "ann")
    def req(s): return _add(client, RecruitmentRequisition(title="Designer", department="D", status=s, organization_id=1))
    def cand(n, s): return _add(client, RecruitmentCandidate(name=n, email=f"{n}@x.com", position="Designer", status=s, organization_id=1))
    def offer(s): return _add(client, RecruitmentOffer(candidate_name="Cy", position="Designer", status=s, organization_id=1))
    def hire(s): return _add(client, OnboardingNewHire(candidate_name="Cy", email="cy@x.com", position="Designer", status=s, organization_id=1))
    still_open = [cand("a", RecruitmentCandidateStatus.INTERVIEW), offer(OfferStatus.DRAFT), hire("in_progress")]
    done = [cand("b", RecruitmentCandidateStatus.HIRED), offer(OfferStatus.ACCEPTED), offer(OfferStatus.APPROVED), hire("completed")]
    open_req, closed = req(RequisitionStatus.OPEN), req(RequisitionStatus.CLOSED)
    r = client.put(f"/hr/designations/{p.id}", json={"title": "Product Designer"})
    assert r.status_code == 200, r.text
    assert [x.position for x in still_open] == ["Product Designer"] * 3 and open_req.title == "Product Designer"
    assert [x.position for x in done] == ["Designer"] * 4 and closed.title == "Designer"
    client.db.refresh(emp)
    assert emp.job_title == "Product Designer"


def test_placing_someone_fills_their_record_and_history(client):
    d, p, boss, a = _dept(client.db, "Design", "DSN"), _pos(client, "Lead Designer"), _emp(client, "boss"), _emp(client, "ann")
    t = client.post("/hr/teams", json={"name": "Web", "department_id": d.id, "lead_employee_id": boss.id}).json()
    r = _place(client, a, department_id=d.id, team_id=t["id"], designation_id=p.id, manager_id=boss.id, reason="New structure")
    assert r.status_code == 200, r.text
    client.db.refresh(a)
    assert (a.department_id, a.team_id, a.team, a.designation_id, a.job_title, a.reporting_manager_id) == \
        (d.id, t["id"], "Web", p.id, "Lead Designer", boss.id)
    h = {x.field_name: (x.new_value, x.change_reason) for x in client.db.query(EmployeeHistory).filter_by(employee_id=a.id)}
    assert h["department_id"] == ("Design", "New structure") and h["reporting_manager_id"][0] == "Boss P" and h["team_id"][0] == "Web"


def test_a_position_chosen_on_the_employee_form_brings_its_job_title(client):
    p, a = _pos(client, "Lead Designer"), _emp(client, "ann")
    assert client.put(f"/hr/employees/{a.id}", json={"designation_id": p.id, "job_title": "Designer"}).status_code == 200
    client.db.refresh(a)
    assert a.job_title == "Lead Designer"


def test_teams_have_one_name_and_are_kept_while_people_are_in_them(client):
    t = client.post("/hr/teams", json={"name": "Web"}).json()
    assert client.post("/hr/teams", json={"name": " web "}).status_code == 409
    a = _emp(client, "ann", team_id=t["id"])
    assert a.team == "Web"
    assert client.put(f"/hr/teams/{t['id']}", json={"name": "Web platform"}).status_code == 200
    client.db.refresh(a)
    assert a.team == "Web platform"
    assert client.delete(f"/hr/teams/{t['id']}").status_code == 400
    assert client.put(f"/hr/teams/{t['id']}", json={"is_active": False}).status_code == 400
    a.status = EmployeeStatus.RESIGNED
    client.db.commit()
    assert client.delete(f"/hr/teams/{t['id']}").status_code == 200
    client.db.refresh(a)
    assert (a.team_id, a.team) == (None, "Web platform")                                     # history of someone who left


def test_a_department_with_teams_is_not_switched_off(client):
    d = _dept(client.db, "Design", "DSN")
    client.post("/hr/teams", json={"name": "Web", "department_id": d.id})
    r = client.put(f"/hr/departments/{d.id}", json={"is_active": False})
    assert r.status_code == 400 and "active team" in r.json()["message"]
    assert client.delete(f"/hr/departments/{d.id}").status_code == 400


# ── open work ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_open_reviews_move_only_when_hr_says_so(client):
    old, new, a = _emp(client, "old", role=UserRole.MANAGER), _emp(client, "new", role=UserRole.MANAGER), _emp(client, "ann")
    a.reporting_manager_id = old.id
    mk = lambda s, c: _add(client, Appraisal(employee_id=a.id, reviewer_id=old.id, cycle=c, status=s, organization_id=1))  # noqa: E731
    draft, approved = mk(AppraisalStatus.DRAFT, "2027"), mk(AppraisalStatus.APPROVED, "2026")
    assert client.get(f"/hr/structure/people/{a.id}").json()["open_work"] == [{"label": "review", "count": 1}]
    assert _place(client, a, manager_id=new.id).json()["moved"] == 0
    assert draft.reviewer_id == old.id
    assert _place(client, a, manager_id=old.id).status_code == 200
    assert _place(client, a, manager_id=new.id, move_open_work=True).json()["moved"] == 1
    assert (draft.reviewer_id, approved.reviewer_id) == (new.id, old.id)


# ── matching old names ───────────────────────────────────────────────────────────────────────────────────────────────

def test_unclear_names_wait_for_hr_and_can_be_linked_or_added(client):
    d = _dept(client.db, "Engineering", "ENG")
    a = _add(client, Asset(name="Laptop", asset_tag="A1", organization_id=1, department="Enginering"))
    b = _add(client, Asset(name="Van", asset_tag="A2", organization_id=1, department="Logistics"))
    _add(client, Asset(name="Theirs", asset_tag="A3", organization_id=2, department="Secret"))
    rows = {m["name"]: m for m in client.get("/hr/structure/matches").json()}
    assert set(rows) == {"Enginering", "Logistics"}
    assert rows["Enginering"]["suggestion"] == {"id": d.id, "name": "Engineering"} and rows["Enginering"]["where"] == [{"label": "assets", "count": 1}]
    assert client.post("/hr/structure/matches", json={"kind": "department", "name": "Enginering", "target_id": d.id}).status_code == 200
    r = client.post("/hr/structure/matches", json={"kind": "department", "name": "Logistics", "create": True})
    assert r.status_code == 200, r.text
    assert (a.department_id, a.department) == (d.id, "Engineering") and b.department_id and b.department == "Logistics"
    assert client.get("/hr/structure/matches").json() == []


def test_adding_a_record_links_the_names_already_typed(client):
    cand = _add(client, RecruitmentCandidate(name="Cy", email="cy@x.com", position="Welder", organization_id=1))
    assert cand.designation_id is None
    r = client.post("/hr/designations", json={"title": "Welder"})
    assert r.status_code == 201 and cand.designation_id == r.json()["id"]


def test_a_manager_only_the_old_table_knew_is_offered_never_applied(client):
    boss, a = _emp(client, "boss", role=UserRole.MANAGER), _emp(client, "ann")
    _add(client, EmployeeReporting(employee_id=a.id, organization_id=1, manager_id=boss.id, effective_from=date.today()))
    m = client.get("/hr/structure/matches").json()
    assert [(x["kind"], x["name"], x["suggestion"]["name"]) for x in m] == [("manager", "Ann P", "Boss P")]
    assert a.reporting_manager_id is None
    body = {"kind": "manager", "name": "Ann P", "employee_id": a.id}
    assert client.post("/hr/structure/matches", json={**body, "target_id": boss.id}).status_code == 200
    assert a.reporting_manager_id == boss.id and client.get("/hr/structure/matches").json() == []


# ── import, exits, Company Profile ───────────────────────────────────────────────────────────────────────────────────

def test_import_reads_managers_and_teams(client):
    from app.modules.employee import service
    wb = openpyxl.Workbook()
    wb.active.append(["First Name", "Last Name", "Email", "Job Title", "Date of Joining", "Department", "Team", "Reporting Manager"])
    for row in (["Ira", "One", "ira@x.com", "Dev", "2026-01-05", "Design", "Web", "uma@x.com"],
                ["Uma", "Two", "uma@x.com", "Lead", "2026-01-05", "Design", "web", None],
                ["Oz", "Three", "oz@x.com", "Dev", "2026-01-05", "Design", None, "Nobody Here"]):
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    with patch("app.modules.employee.service._notify_email"):
        out = service.import_employees_from_file(db=client.db, file_bytes=buf.getvalue(), filename="p.xlsx", organization_id=1, current_user_id=None)
    p = {e.first_name: e for e in client.db.query(Employee).filter(Employee.organization_id == 1)}
    assert p["Oz"].team is None and p["Oz"].city is None                       # a blank cell is blank, not the word "None"
    assert out["created"] == 3 and p["Ira"].reporting_manager_id == p["Uma"].id
    assert p["Ira"].team_id == p["Uma"].team_id == client.db.query(Team).one().id
    assert [(e["row"], e["field"]) for e in out["errors"]] == [(4, "reporting_manager")] and "Nobody Here" in out["errors"][0]["error"]


def test_when_a_manager_leaves_and_one_of_their_people_takes_over_there_is_no_loop(client):
    from app.modules.hr.offboarding import service as off
    from app.modules.hr.offboarding.models import OffboardingCase
    top, mgr = _emp(client, "top"), _emp(client, "mgr")
    a, b = _emp(client, "ann"), _emp(client, "ben")
    mgr.reporting_manager_id, a.reporting_manager_id, b.reporting_manager_id = top.id, mgr.id, mgr.id
    client.db.commit()
    deep = _emp(client, "deep", reporting_manager_id=a.id)
    case = _add(client, OffboardingCase(organization_id=1, employee_id=mgr.id, case_number="EX-1", exit_type="termination", status="approved",
                                        last_working_day=date.today(), reportees_to_id=deep.id))
    with patch.object(off, "after_change", lambda *a, **k: None):
        off.finalize_exit(client.db, case)
    assert (a.reporting_manager_id, b.reporting_manager_id, deep.reporting_manager_id) == (top.id, deep.id, a.id)


def test_the_company_profile_shows_the_live_structure_and_people(client):
    d, boss = _dept(client.db, "Design", "DSN"), _emp(client, "boss", title="Director")
    _emp(client, "ann", department_id=d.id, reporting_manager_id=boss.id)
    hr = client.people["hr"]
    CP.save_profile(client.db, hr, {"signatory_employee_id": boss.id, "hr_contact_employee_id": hr.id})
    view = CP.profile_view(client.db, 1)
    assert (view["profile"]["signatory_name"], view["profile"]["signatory_title"], view["profile"]["hr_contact_email"]) == \
        ("Boss P", "Director", "hr@example.com")
    assert view["structure"]["departments"] == [{"id": d.id, "name": "Design", "head_name": None, "people": 1}]
    assert [(m["name"], m["reports"]) for m in view["structure"]["managers"]] == [("Boss P", 1)]
    boss.job_title = "Managing Director"
    client.db.commit()
    assert CP.get_profile(client.db, 1)["signatory_title"] == "Managing Director"            # follows the record
    boss.status = EmployeeStatus.RESIGNED
    client.db.commit()
    view = CP.profile_view(client.db, 1)
    assert view["people_who_left"] == ["signatory_employee_id"] and view["profile"]["signatory_name"] == "Boss P"
    with pytest.raises(Exception) as e:
        CP.save_profile(client.db, hr, {"hr_contact_employee_id": client.people["other"].id})
    assert "works here now" in str(e.value.detail)
    CP.save_profile(client.db, hr, {"signatory_name": "Olivia Stone", "signatory_title": "Chair"})      # somebody outside
    p = CP.get_profile(client.db, 1)
    assert (p["signatory_employee_id"], p["signatory_name"], p["signatory_title"]) == (None, "Olivia Stone", "Chair")


def test_loops_already_stored_do_not_hang_the_check(client):
    a, b, c = _emp(client, "ann"), _emp(client, "ben"), _emp(client, "cat")
    client.db.query(Employee).filter(Employee.id == a.id).update({"reporting_manager_id": b.id})
    client.db.query(Employee).filter(Employee.id == b.id).update({"reporting_manager_id": a.id})
    client.db.commit()
    assert _place(client, c, manager_id=a.id).status_code == 200
    assert OS.creates_loop(client.db, "Employee", c.id, a.id) is False


def test_a_requisition_and_an_employee_form_use_the_organisations_own_employment_types(client):
    from app.modules.hr import company_profile as CP
    row = CP._row(client.db, 1)
    types = [{"id": "et_part", "name": "Part-time staff", "basis": "part_time", "active": True}]
    if row is None:
        from app.modules.hr.models import OrganizationConfig
        import json
        _add(client, OrganizationConfig(organization_id=1, key=CP.PROFILE_KEY, value=json.dumps({"employment_types": types})))
    else:
        import json
        row.value = json.dumps({**CP._load(row), "employment_types": types})
        client.db.commit()
    assert client.get("/hr/structure/employment-types").json() == types
    from app.modules.hr import employment_types as ET
    person = _emp(client, "pat")
    values = {"employment_type_key": "et_part"}
    ET.apply_to_record(client.db, 1, values, person)
    assert values["employment_type"].value == "part_time"
    on_probation = {"employment_type_key": "et_part", "employment_type": "probation"}
    ET.apply_to_record(client.db, 1, on_probation, person)
    assert on_probation["employment_type"] == "probation"                 # choosing a type never ends a probation
    with pytest.raises(Exception):
        ET.apply_to_record(client.db, 2, {"employment_type_key": "et_part"}, None)        # another organisation's type
