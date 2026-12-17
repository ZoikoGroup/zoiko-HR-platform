"""Performance, end to end:
- access: HR sees everyone, a manager their team, anyone else only themselves; nobody edits or approves their own appraisal;
  feedback is always given as yourself;
- review cycles: HR launches one, everyone in it gets an appraisal with their manager as reviewer and is notified; the
  appraisal moves self-assessment → manager assessment → final, each step telling the next person;
- My Performance: the employee sees their goals (and updates progress / adds their own), appraisals with what they have to
  do, the outcome once final (not before), probation reviews and improvement plans (and comments on a running plan)."""
from datetime import date, timedelta

from app.modules.hr.models import (Appraisal, PerformanceCycle, PerformanceFeedback, PerformanceGoal,
                                   PerformanceImprovementPlan)


def _titles(api, who) -> list:
    from app.modules.super_admin.models import Notification, NotificationTarget
    return [n.title for n in api.db.query(Notification).join(NotificationTarget, NotificationTarget.notification_id == Notification.id)
            .filter(NotificationTarget.kind == "user", NotificationTarget.ref == str(api.people[who].id))]


def _launch(api, **over):
    api.as_("hr")
    body = {"name": "2026 Annual Review", "kind": "annual", "self_review_due": str(date.today() + timedelta(days=14)),
            "manager_review_due": str(date.today() + timedelta(days=28)), "audience": {"type": "all"}, **over}
    r = api.post("/hr/performance-cycles", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _appraisal_of(api, who) -> Appraisal:
    return api.db.query(Appraisal).filter_by(employee_id=api.people[who].id).one()


# ── access ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_employee_sees_only_their_own_records_and_cannot_change_appraisals(api):
    p = api.people
    for who in ("emp", "emp2"):
        api.db.add(Appraisal(organization_id=1, employee_id=p[who].id, cycle="2025", status="draft", salary_hike=12))
        api.db.add(PerformanceGoal(organization_id=1, employee_id=p[who].id, title=f"Goal of {who}"))
    api.db.commit()
    api.as_("emp")
    apps = api.get("/hr/performance/appraisals").json()
    assert [a["employee_id"] for a in apps] == [p["emp"].id], "only my own appraisal"
    assert api.get("/hr/performance/appraisals", params={"employee_id": p["emp2"].id}).status_code == 404
    other = _appraisal_of(api, "emp2")
    assert api.get(f"/hr/performance/appraisals/{other.id}").status_code == 404
    mine = _appraisal_of(api, "emp")
    assert api.put(f"/hr/performance/appraisals/{mine.id}", json={"final_score": 5, "status": "approved"}).status_code == 403
    assert api.post("/hr/performance/appraisals", json={"employee_id": p["emp"].id, "cycle": "2026"}).status_code == 403
    assert api.delete(f"/hr/performance/appraisals/{mine.id}").status_code == 403
    goals = api.get("/hr/performance/goals").json()
    assert [g["title"] for g in goals] == ["Goal of emp"]
    theirs = api.db.query(PerformanceGoal).filter_by(employee_id=p["emp2"].id).one()
    assert api.put(f"/hr/performance/goals/{theirs.id}", json={"progress": 100}).status_code == 404
    dash = api.get("/hr/performance/dashboard").json()
    assert dash["total_appraisals"] == 1 and dash["total_goals"] == 1


def test_a_manager_sees_their_team_and_hr_sees_everyone(api):
    p = api.people
    for who in ("emp", "emp2", "it"):
        api.db.add(PerformanceGoal(organization_id=1, employee_id=p[who].id, title=f"Goal of {who}"))
    api.db.commit()
    api.as_("mgr")
    assert sorted(g["title"] for g in api.get("/hr/performance/goals").json()) == ["Goal of emp", "Goal of emp2"]
    assert api.get("/hr/performance/goals", params={"employee_id": p["it"].id}).status_code == 404
    r = api.post("/hr/performance/goals", json={"employee_id": p["emp"].id, "title": "Ship the new onboarding"})
    assert r.status_code == 200, r.text
    assert "New goal" in _titles(api, "emp")
    assert api.post("/hr/performance/goals", json={"employee_id": p["it"].id, "title": "Not my report"}).status_code == 403
    api.as_("hr")
    assert len(api.get("/hr/performance/goals").json()) == 4


def test_hr_cannot_put_performance_records_on_another_organization(api):
    p = api.people
    api.as_("hr")
    assert api.post("/hr/performance/goals", json={"employee_id": p["other"].id, "title": "Foreign goal"}).status_code == 403
    assert api.post("/hr/performance/kpis", json={"employee_id": p["other"].id, "name": "Foreign KPI"}).status_code == 403
    own = api.post("/hr/performance/goals", json={"employee_id": p["emp"].id, "title": "Our goal"})
    assert own.status_code == 200, own.text
    assert api.put(f"/hr/performance/goals/{own.json()['id']}", json={"employee_id": p["other"].id}).status_code == 403
    assert api.get("/hr/performance/goals", params={"employee_id": p["other"].id}).status_code == 404


def test_feedback_is_given_as_yourself_and_only_its_author_removes_it(api):
    p = api.people
    api.as_("emp2")
    r = api.post("/hr/performance/feedback", json={"employee_id": p["emp"].id, "reviewer_id": p["mgr"].id, "rating": 4,
                                                    "comments": "Great help on the release", "feedback_type": "peer"})
    assert r.status_code == 200, r.text
    fb = api.db.get(PerformanceFeedback, r.json()["id"])
    assert fb.reviewer_id == p["emp2"].id, "the reviewer is the person signed in, not who the body names"
    api.as_("it")
    assert api.delete(f"/hr/performance/feedback/{fb.id}").status_code == 404
    assert api.get("/hr/performance/feedback").json() == [], "feedback about others is not visible"
    api.as_("emp2")
    assert api.delete(f"/hr/performance/feedback/{fb.id}").status_code == 200


# ── review cycles ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_launching_a_cycle_gives_everyone_an_appraisal_with_their_manager_and_tells_them(api):
    out = _launch(api)
    working = 6                                                       # admin, hr, mgr, it, emp, emp2 in organisation 1
    assert out["created"] == working and out["cycle"]["stages"]["self_review"] == working
    a = _appraisal_of(api, "emp")
    assert a.reviewer_id == api.people["mgr"].id and a.cycle == "2026 Annual Review"
    assert api.db.query(Appraisal).filter_by(organization_id=2).count() == 0
    assert "Your self-assessment is open" in _titles(api, "emp")
    assert "Team reviews to complete" in _titles(api, "mgr")
    # the same name twice is refused; employees cannot launch
    assert api.post("/hr/performance-cycles", json={"name": "2026 annual review", "audience": {"type": "all"}}).status_code == 409
    api.as_("emp")
    assert api.post("/hr/performance-cycles", json={"name": "Mine", "audience": {"type": "all"}}).status_code == 403
    # a manager sees the cycle with only their team in it
    api.as_("mgr")
    cycles = api.get("/hr/performance-cycles").json()["items"]
    assert [c["total"] for c in cycles] == [3], "the manager themselves and their two reports"
    detail = api.get(f"/hr/performance-cycles/{cycles[0]['id']}").json()
    assert sorted(r["employee_name"] for r in detail["appraisals"]) == ["Emp User", "Emp2 User", "Mgr User"]


def test_a_cycle_for_chosen_people_only(api):
    out = _launch(api, name="Q4 check-in", kind="quarterly", audience={"type": "employees", "ids": [api.people["emp"].id]})
    assert out["created"] == 1
    assert api.post("/hr/performance-cycles", json={"name": "Nobody", "audience": {"type": "employees", "ids": []}}).status_code == 400


def test_the_appraisal_moves_through_each_step_and_the_employee_sees_the_outcome_only_when_final(api):
    cycle = _launch(api)["cycle"]
    a = _appraisal_of(api, "emp")
    api.as_("emp")
    me = api.get("/hr/me/performance/overview").json()
    mine = me["appraisals"][0]
    assert (mine["stage"], mine["action"]) == ("self_review", "self_review") and me["summary"]["to_do"] == 1
    r = api.post(f"/hr/me/performance/appraisals/{a.id}/self-assessment", json={"went_well": "Delivered the new portal", "difficult": "Hiring"})
    assert r.status_code in (200, 201), r.text
    assert "Self-assessment submitted" in _titles(api, "mgr")

    api.as_("mgr")
    row = next(x for x in api.get(f"/hr/performance-cycles/{cycle['id']}").json()["appraisals"] if x["employee_id"] == api.people["emp"].id)
    assert row["stage"] == "manager_review" and row["can_assess"]
    r = api.post(f"/hr/performance-documents/appraisals/{a.id}/manager-assessment", json={
        "goals": [{"goal": "Portal", "rating": "Exceeds", "evidence": "Shipped two weeks early"}],
        "overall_recommendation": "Promote", "strengths": "Ownership"})
    assert r.status_code in (200, 201), r.text
    assert "Appraisal ready to finalise" in _titles(api, "hr")
    api.as_("emp")
    still = api.get("/hr/me/performance/overview").json()["appraisals"][0]
    assert still["stage"] == "finalise" and still["overall_rating_label"] is None, "nothing of the outcome before it is final"
    cycle_row = next(x for x in api.get(f"/hr/performance-cycles/{cycle['id']}").json()["appraisals"]
                     if x["employee_id"] == api.people["emp"].id)
    assert cycle_row["manager_assessment"] is None and cycle_row["overall_rating_label"] is None, \
        "cycle detail must not leak the outcome before it is final"

    api.as_("hr")
    r = api.post(f"/hr/performance-documents/appraisals/{a.id}/finalise", json={"overall_rating_label": "Exceeds expectations",
                                                                                "manager_summary": "An outstanding year."})
    assert r.status_code in (200, 201), r.text
    api.as_("emp")
    done = api.get("/hr/me/performance/overview").json()
    final = done["appraisals"][0]
    assert final["stage"] == "completed" and final["overall_rating_label"] == "Exceeds expectations"
    assert done["summary"]["latest_rating"] == "Exceeds expectations"
    assert "Performance review shared" in _titles(api, "emp")
    shared = next(x for x in api.get(f"/hr/performance-cycles/{cycle['id']}").json()["appraisals"]
                  if x["employee_id"] == api.people["emp"].id)
    assert shared["overall_rating_label"] == "Exceeds expectations" and shared["manager_summary"] == "An outstanding year."
    api.as_("hr")
    assert api.get(f"/hr/performance-cycles/{cycle['id']}").json()["stages"]["completed"] == 1


# ── My Performance ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_my_goals_add_and_update_progress_only_on_my_own(api):
    api.as_("emp")
    r = api.post("/hr/me/performance/goals", json={"title": "Learn the billing module", "due_date": str(date.today() + timedelta(days=60))})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    assert "Goal added by your report" in _titles(api, "mgr")
    assert api.put(f"/hr/me/performance/goals/{gid}/progress", json={"progress": 40}).json()["status"] == "on_track"
    assert api.put(f"/hr/me/performance/goals/{gid}/progress", json={"progress": 100}).json()["status"] == "completed"
    theirs = PerformanceGoal(organization_id=1, employee_id=api.people["emp2"].id, title="Not mine")
    api.db.add(theirs)
    api.db.commit()
    assert api.put(f"/hr/me/performance/goals/{theirs.id}/progress", json={"progress": 50}).status_code == 404
    assert api.get("/hr/me/performance/overview").json()["summary"]["goals_completed"] == 1


def test_my_improvement_plan_is_visible_while_it_runs_and_takes_my_comments(api):
    p = api.people
    draft = PerformanceImprovementPlan(organization_id=1, employee_id=p["emp"].id, manager_id=p["mgr"].id, created_by=p["mgr"].id,
                                       start_date=date.today(), end_date=date.today() + timedelta(days=60), objectives=[{"objective": "x"}],
                                       status="DRAFT")
    active = PerformanceImprovementPlan(organization_id=1, employee_id=p["emp"].id, manager_id=p["mgr"].id, created_by=p["mgr"].id,
                                        hr_owner_id=p["hr"].id, start_date=date.today(), end_date=date.today() + timedelta(days=60),
                                        objectives=[{"objective": "Close tickets within SLA"}], status="ACTIVE")
    api.db.add_all([draft, active])
    api.db.commit()
    api.as_("emp")
    pips = api.get("/hr/me/performance/overview").json()["pips"]
    assert [x["id"] for x in pips] == [active.id], "a draft plan is not shown to the employee"
    assert api.post(f"/hr/me/performance/pips/{draft.id}/comments", json={"comments": "ok"}).status_code == 404
    r = api.post(f"/hr/me/performance/pips/{active.id}/comments", json={"comments": "I need access to the ticket queue."})
    assert r.status_code == 200
    assert "Comment on an improvement plan" in _titles(api, "mgr")


def test_bug7_an_employee_saves_comments_on_their_appraisal_while_the_manager_assesses(api):
    """Employee BUG-7: 'Save comments' on My Performance → Reviews saves (no 'Failed to fetch')."""
    p = api.people
    api.db.add(Appraisal(organization_id=1, employee_id=p["emp"].id, cycle="2026 Annual Review", status="submitted",
                         self_assessment={"went_well": "x"}))
    api.db.commit()
    api.as_("emp")
    mine = _appraisal_of(api, "emp")
    r = api.post(f"/hr/me/performance/appraisals/{mine.id}/comments", json={"comments": "good."})
    assert r.status_code == 200, r.text
    assert r.json()["employee_comments"] == "good."
