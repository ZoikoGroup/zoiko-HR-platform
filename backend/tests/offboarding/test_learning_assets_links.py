"""Learning and Assets, connected end to end:
- a course assigned to chosen employees enrolls them (Enrollments), puts them in the course's open training programs
  (Training Programs), reaches them with the course's assessments (Assessments) and notifies them;
- adding someone to a program built around a course enrolls them in it;
- offboarding: a leaver's open learning shows on the exit case and stops when they exit; an asset handed to a leaver joins
  Asset recovery at once, and one taken back on the Assets page is recorded there (the clearance item can tick)."""
from datetime import date, datetime, timedelta

import pytest

from app.modules.hr.models import (Asset, AssetStatus, LearningAssessment, LearningCourse, LearningEnrollment,
                                   LearningTrainingProgram, LearningTrainingProgramAssignment)
from app.modules.hr.offboarding import service as svc
from app.modules.hr.offboarding.models import OffboardingAssetReturn, OffboardingCase

TODAY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    box = {"today": TODAY}
    monkeypatch.setattr(svc, "today", lambda: box["today"])
    return box


def _course(api, name="Security Basics", status="active", org=1):
    c = LearningCourse(course_name=name, description="d", course_type="online", category="Compliance", provider="Internal",
                       duration_hours=2, status=status, organization_id=org)
    api.db.add(c)
    api.db.commit()
    return c


def _program(api, course=None, name="Security Bootcamp", status="planned", seats=10, org=1):
    p = LearningTrainingProgram(name=name, description="d", instructor_id=api.people["hr"].id, start_date=TODAY,
                                end_date=TODAY + timedelta(days=7), status=status, max_participants=seats,
                                course_id=course.id if course else None, organization_id=org)
    api.db.add(p)
    api.db.commit()
    return p


def _titles(api, who) -> list:
    from app.modules.super_admin.models import Notification, NotificationTarget
    return [n.title for n in api.db.query(Notification).join(NotificationTarget, NotificationTarget.notification_id == Notification.id)
            .filter(NotificationTarget.kind == "user", NotificationTarget.ref == str(api.people[who].id))]


# ── assigning a course ───────────────────────────────────────────────────────────────────────────────────────────────

def test_assigning_a_course_enrolls_joins_its_programs_and_reaches_its_assessments(api):
    course = _course(api)
    prog = _program(api, course)
    closed = _program(api, course, name="Last year's bootcamp", status="completed")
    api.db.add(LearningAssessment(course_id=course.id, title="Security quiz", passing_score=70, is_active=True))
    api.db.commit()
    emp, emp2 = api.people["emp"].id, api.people["emp2"].id

    api.as_("hr")
    r = api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": [emp, emp2, emp]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(x["employee_id"] for x in body["enrolled"]) == sorted([emp, emp2])
    assert {(j["employee_id"], j["program_id"]) for j in body["programs_joined"]} == {(emp, prog.id), (emp2, prog.id)}

    # Enrollments
    rows = api.get("/hr/learning/enrollments", params={"course_id": course.id}).json()["items"]
    assert sorted(e["employee_id"] for e in rows) == sorted([emp, emp2]) and {e["status"] for e in rows} == {"enrolled"}
    # Training Programs (the closed program is left alone)
    assert {a.program_id for a in api.db.query(LearningTrainingProgramAssignment)} == {prog.id}
    assert closed.id not in {a.program_id for a in api.db.query(LearningTrainingProgramAssignment)}
    # Courses list and Assessments say how many it reaches
    listed = {c["id"]: c for c in api.get("/hr/learning/courses").json()["items"]}
    assert listed[course.id]["learners_count"] == 2
    quiz = api.get("/hr/learning/assessments").json()
    quiz = quiz["items"] if isinstance(quiz, dict) else quiz
    assert [q["learners_count"] for q in quiz if q["course_id"] == course.id] == [2]
    # the learner is told, and sees the program as theirs
    assert "New course assigned" in _titles(api, "emp")
    api.as_("emp")
    mine = {p["id"]: p for p in api.get("/hr/learning/programs").json()["items"]}
    assert mine[prog.id]["my_status"] == "assigned" and mine[prog.id]["course_name"] == "Security Basics"

    # assigning again changes nothing and says who already had it
    api.as_("hr")
    again = api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": [emp]}).json()
    assert again["enrolled"] == [] and [x["employee_id"] for x in again["already_enrolled"]] == [emp]
    assert api.db.query(LearningEnrollment).count() == 2


def test_assigning_is_for_admins_an_active_course_and_people_of_the_organisation(api):
    course = _course(api)
    api.as_("emp")
    assert api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": [api.people["emp2"].id]}).status_code == 403
    api.as_("hr")
    assert api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": [api.people["other"].id]}).status_code == 404
    assert api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": []}).status_code == 422
    draft = _course(api, name="Draft", status="inactive")
    r = api.post(f"/hr/learning/courses/{draft.id}/assign", json={"employee_ids": [api.people["emp"].id]})
    assert r.status_code == 400 and "active" in r.json()["message"]
    other_org = _course(api, name="Theirs", org=2)
    assert api.post(f"/hr/learning/courses/{other_org.id}/assign", json={"employee_ids": [api.people["emp"].id]}).status_code == 404
    assert api.db.query(LearningEnrollment).count() == 0


def test_a_full_program_is_reported_not_overfilled(api):
    course = _course(api)
    prog = _program(api, course, seats=1)
    api.as_("hr")
    body = api.post(f"/hr/learning/courses/{course.id}/assign",
                    json={"employee_ids": [api.people["emp"].id, api.people["emp2"].id]}).json()
    assert len(body["enrolled"]) == 2 and len(body["programs_joined"]) == 1
    assert [f["program_id"] for f in body["programs_full"]] == [prog.id]


def test_adding_someone_to_a_program_built_on_a_course_enrolls_them(api):
    course = _course(api)
    prog = _program(api, course)
    api.as_("hr")
    r = api.post(f"/hr/learning/programs/{prog.id}/assignments", json={"employee_id": api.people["emp"].id})
    assert r.status_code == 201, r.text
    e = api.db.query(LearningEnrollment).filter_by(course_id=course.id, employee_id=api.people["emp"].id).one()
    assert e.status == "enrolled"
    assert "Added to a training program" in _titles(api, "emp")


def test_a_program_links_only_a_course_of_its_organisation(api):
    mine, theirs = _course(api), _course(api, name="Theirs", org=2)
    api.as_("hr")
    base = {"name": "P1", "description": "d", "instructor_id": api.people["hr"].id, "start_date": str(TODAY),
            "end_date": str(TODAY + timedelta(days=3)), "max_participants": 5}
    assert api.post("/hr/learning/programs", json={**base, "course_id": theirs.id}).status_code == 404
    ok = api.post("/hr/learning/programs", json={**base, "course_id": mine.id})
    assert ok.status_code == 201 and ok.json()["course_name"] == "Security Basics"
    pid = ok.json()["id"]
    assert api.put(f"/hr/learning/programs/{pid}", json={"course_id": ""}).json()["course_id"] is None


# ── offboarding ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _approved_case(api, who="emp"):
    api.as_(who)
    r = api.post("/hr/me/offboarding/resignation", json={"reason_category": "better_opportunity", "reason": "New role"})
    assert r.status_code == 201, r.text
    cid = r.json()["case"]["id"]
    api.as_("hr")
    assert api.post(f"/hr/offboarding/cases/{cid}/approve", json={}).status_code == 200
    return cid


def test_the_exit_case_lists_open_learning_and_the_exit_stops_it(api, _clock):
    course, done = _course(api), _course(api, name="Done course")
    prog = _program(api, course)
    api.as_("hr")
    api.post(f"/hr/learning/courses/{course.id}/assign", json={"employee_ids": [api.people["emp"].id]})
    api.db.add(LearningEnrollment(course_id=done.id, employee_id=api.people["emp"].id, organization_id=1, status="completed"))
    api.db.commit()
    cid = _approved_case(api)
    learning = api.get(f"/hr/offboarding/cases/{cid}").json()["learning"]
    assert [c["course_name"] for c in learning["open_courses"]] == ["Security Basics"]
    assert [p["program_name"] for p in learning["open_programs"]] == ["Security Bootcamp"]
    assert learning["completed_courses"] == 1

    # the last day passes: the nightly run finishes the exit
    assert api.patch(f"/hr/offboarding/cases/{cid}", json={"last_working_day": str(TODAY)}).status_code == 200
    _clock["today"] = TODAY + timedelta(days=1)
    from app.modules.hr.offboarding.jobs import run_org
    run_org(api.db, 1, datetime.utcnow())
    assert api.db.get(OffboardingCase, cid).status in ("exited", "closed")
    api.db.expire_all()
    statuses = {e.course_id: e.status for e in api.db.query(LearningEnrollment).filter_by(employee_id=api.people["emp"].id)}
    assert statuses == {course.id: "dropped", done.id: "completed"}, "completed learning stays on record"
    place = api.db.query(LearningTrainingProgramAssignment).filter_by(program_id=prog.id, employee_id=api.people["emp"].id).one()
    assert place.status == "withdrawn"


def test_nothing_new_is_given_to_a_leaver_and_returning_what_they_hold_on_the_assets_page_records_it(api):
    """User rule (2026-12-01): an offboarded person (exit approved) is never handed anything new. What they already hold is
    on their Asset recovery list, and a Return on the Assets page records it there."""
    held = Asset(organization_id=1, name="Laptop", asset_tag="LT-1", status=AssetStatus.ASSIGNED, employee_id=api.people["emp"].id)
    spare = Asset(organization_id=1, name="Monitor", asset_tag="MON-1", status=AssetStatus.AVAILABLE)
    api.db.add_all([held, spare])
    api.db.commit()
    cid = _approved_case(api)
    api.as_("hr")
    r = api.put(f"/hr/assets/{spare.id}/assign", json={"employee_id": api.people["emp"].id})
    assert r.status_code == 409 and "leaving the organization" in r.text
    assert api.db.query(OffboardingAssetReturn).filter_by(case_id=cid, asset_id=spare.id).count() == 0
    row = api.db.query(OffboardingAssetReturn).filter_by(case_id=cid, asset_id=held.id).one()
    assert row.status == "pending", "what they hold is listed for recovery"

    assert api.put(f"/hr/assets/{held.id}/return", json={"reason": "Leaving", "condition": "good"}).status_code == 200
    api.db.expire_all()
    row = api.db.get(OffboardingAssetReturn, row.id)
    assert row.status == "returned" and row.resolved_at is not None
    assert api.get("/hr/offboarding/assets").json()["items"] == [], "nothing left to recover"


def test_marking_a_leavers_asset_lost_on_the_assets_page_records_it_as_lost(api):
    a = Asset(organization_id=1, name="Phone", asset_tag="PH-9", status=AssetStatus.ASSIGNED, employee_id=api.people["emp"].id)
    api.db.add(a)
    api.db.commit()
    cid = _approved_case(api)
    api.as_("hr")
    assert api.put(f"/hr/assets/{a.id}", json={"status": "lost"}).status_code == 200
    api.db.expire_all()
    assert api.db.query(OffboardingAssetReturn).filter_by(case_id=cid, asset_id=a.id).one().status == "lost"
