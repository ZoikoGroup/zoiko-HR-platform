"""Recruitment insights: every KPI, panel and list on the redesigned Recruitment screens comes from the organization's rows."""
from datetime import date, datetime, timedelta

from app.modules.hr.models import (InterviewStatus, OfferStatus, RecruitmentCandidate, RecruitmentCandidateStatus,
                                   RecruitmentInterview, RecruitmentInterviewFeedback, RecruitmentOffer, RecruitmentRequisition,
                                   RequisitionStatus)
from tests.test_recruitment_flow import env  # noqa: F401  (fixture)

TODAY = date.today()
NOW = datetime.utcnow()


def _seed(e):
    db = e.db
    reqs = [RecruitmentRequisition(title="Engineer", department="Engineering", location="Pune", openings=2, filled=0, priority="high",
                                   status=RequisitionStatus.OPEN, organization_id=1, created_at=NOW - timedelta(days=3),
                                   hiring_manager_id=e.interviewer.id),
            RecruitmentRequisition(title="Designer", department="Design", openings=1, filled=1, status=RequisitionStatus.OPEN,
                                   organization_id=1, created_at=NOW - timedelta(days=40)),
            RecruitmentRequisition(title="PM", department="Product", openings=1, filled=0, status=RequisitionStatus.PENDING,
                                   organization_id=1, created_at=NOW - timedelta(days=1))]
    db.add_all(reqs)
    db.flush()
    cands = [RecruitmentCandidate(name="Ana", email="ana@x.test", position="Engineer", source="LinkedIn", organization_id=1,
                                  status=RecruitmentCandidateStatus.INTERVIEW, requisition_id=reqs[0].id, applied_at=NOW - timedelta(days=5),
                                  created_at=NOW - timedelta(days=5)),
             RecruitmentCandidate(name="Ben", email="ben@x.test", position="Engineer", source="LinkedIn", organization_id=1,
                                  status=RecruitmentCandidateStatus.APPLIED, applied_at=NOW - timedelta(days=45), created_at=NOW - timedelta(days=45)),
             RecruitmentCandidate(name="Cy", email="cy@x.test", position="Designer", source=None, organization_id=1,
                                  status=RecruitmentCandidateStatus.HIRED, requisition_id=reqs[1].id,
                                  applied_at=NOW - timedelta(days=20), hired_at=NOW - timedelta(days=2), created_at=NOW - timedelta(days=20))]
    db.add_all(cands)
    db.flush()
    ivs = [RecruitmentInterview(candidate_id=cands[0].id, candidate_name="Ana", position="Engineer", interview_type="technical",
                                interview_date=TODAY, start_time="10:00", end_time="11:00", interviewer_id=e.interviewer.id,
                                status=InterviewStatus.SCHEDULED, organization_id=1, meeting_link="https://meet.example/x",
                                created_at=NOW - timedelta(days=1)),
           RecruitmentInterview(candidate_id=cands[0].id, candidate_name="Ana", position="Engineer", interview_type="hr",
                                interview_date=TODAY - timedelta(days=5), start_time="09:00", interviewer_id=e.interviewer.id,
                                status=InterviewStatus.COMPLETED, organization_id=1, created_at=NOW - timedelta(days=6)),
           RecruitmentInterview(candidate_id=cands[0].id, candidate_name="Ana", position="Engineer", interview_type="panel",
                                interview_date=TODAY - timedelta(days=1), interviewer_id=e.interviewer.id,
                                status=InterviewStatus.COMPLETED, organization_id=1, created_at=NOW - timedelta(days=3))]
    db.add_all(ivs)
    db.flush()
    db.add(RecruitmentInterviewFeedback(interview_id=ivs[2].id, interviewer_id=e.hr.id, rating=4, organization_id=1, feedback="good"))
    db.add_all([RecruitmentOffer(candidate_id=cands[0].id, candidate_name="Ana", position="Engineer", salary=100, status=OfferStatus.DRAFT,
                                 organization_id=1, entity_name="Acme India", created_at=NOW - timedelta(days=2)),
                RecruitmentOffer(candidate_id=cands[2].id, candidate_name="Cy", position="Designer", salary=100, status=OfferStatus.ACCEPTED,
                                 organization_id=1, issued_at=NOW - timedelta(days=6), accepted_at=NOW - timedelta(days=4),
                                 created_at=NOW - timedelta(days=8)),
                RecruitmentOffer(candidate_id=cands[1].id, candidate_name="Ben", position="Engineer", salary=100, status=OfferStatus.APPROVED,
                                 organization_id=1, approved_at=NOW - timedelta(days=1), created_at=NOW - timedelta(days=3))])
    db.commit()
    return reqs, cands, ivs


def _get(e, section):
    r = e.c.get("/hr/recruitment/insights", params={"section": section})
    assert r.status_code == 200, r.text
    return r.json()


def test_dashboard_numbers_come_from_the_rows(env):
    _seed(env)
    d = _get(env, "dashboard")
    k = d["kpis"]
    assert k["open_requisitions"]["value"] == 2 and k["active_candidates"]["value"] == 2
    assert k["interviews_this_week"]["window"] == "week" and k["interviews_this_week"]["value"] >= 1
    assert k["offers_in_progress"]["value"] == 2                         # draft + approved
    assert k["time_to_hire"]["value"] == 18.0 and k["time_to_hire"]["better"] == "down"
    assert k["offer_acceptance_rate"]["value"] == 100.0
    assert all(len(v["series"]) == 8 for v in k.values())
    assert k["active_candidates"]["previous"] == 1 and k["active_candidates"]["current"] == 2
    # HR Admin BUG-13: Ana (interview) and Ben (applied) each have an offer in progress, so they are at the Offer stage and
    # the Offer stage matches the "Offers in progress" card
    assert {p["key"]: p["count"] for p in d["pipeline"]} == {"sourced": 3, "applied": 0, "screening": 0, "interview": 0, "offer": 2, "hired": 1}
    assert next(p["count"] for p in d["pipeline"] if p["key"] == "offer") == k["offers_in_progress"]["value"]
    health = {h["department"]: h for h in d["requisition_health"]}
    assert health["Engineering"]["in_progress"] == 1 and health["Design"]["filled"] == 1
    assert d["upcoming_interviews"][0]["candidate_name"] == "Ana" and d["upcoming_interviews"][0]["interviewer"] == "Lee T"
    assert {s["source"]: s["count"] for s in d["top_sources"]} == {"LinkedIn": 2, "Other": 1}
    assert {a["type"] for a in d["recent_activity"]} >= {"offer_accepted", "candidate_added", "interview_scheduled", "requisition_created"}


def test_no_percentage_is_invented_when_there_is_nothing_to_compare_with(env):
    d = _get(env, "dashboard")
    assert all(v["change_pct"] is None for v in d["kpis"].values())
    assert d["kpis"]["time_to_hire"]["value"] is None and d["kpis"]["offer_acceptance_rate"]["value"] is None


def test_requisitions_interviews_and_offers_sections(env):
    _seed(env)
    r = _get(env, "requisitions")
    assert r["kpis"]["open"]["value"] == 2 and r["kpis"]["pending_approval"]["value"] == 1
    assert r["kpis"]["positions_to_fill"]["value"] == 2 and r["kpis"]["filled_this_month"]["window"] == "month"
    assert r["status_counts"]["all"] == 3 and r["status_counts"]["open"] == 2
    assert r["hiring_managers"] == [{"id": env.interviewer.id, "name": "Lee T"}]

    i = _get(env, "interviews")
    assert i["kpis"]["scheduled_today"]["value"] == 1
    assert i["kpis"]["pending_feedback"]["value"] == 2                     # today's (no feedback yet) and 5 days ago
    assert i["feedback_completion"]["completed"] == 1 and i["feedback_completion"]["overdue"] == 1
    assert i["today_agenda"][0]["candidate_name"] == "Ana"
    assert i["interviewer_workload"][0] == {"interviewer": "Lee T", "count": 3, "pct": 100}
    panel = next(v for v in i["panels"].values() if v["feedback_count"] == 1)
    assert panel["members"] == ["Lee T", "Hana T"]

    o = _get(env, "offers")
    k = o["kpis"]
    assert (k["drafts"]["value"], k["ready_to_send"]["value"], k["sent"]["value"], k["accepted"]["value"]) == (1, 1, 1, 1)
    assert o["entities"] == ["Acme India"]
    assert all("last_activity" in v and "delivery" in v for v in o["activity"].values())


def test_unknown_section_is_refused(env):
    assert env.c.get("/hr/recruitment/insights", params={"section": "salaries"}).status_code == 422


def test_candidates_section_counts_the_whole_pool_by_stage(env):
    _seed(env)
    c = _get(env, "candidates")
    k = c["kpis"]
    assert (k["total"]["value"], k["active"]["value"], k["interview"]["value"], k["hired"]["value"]) == (3, 2, 1, 1)
    assert k["hired"]["change_pct"] is None and k["hired"]["window"] is None      # no trend is claimed for a stage count
    assert c["sources"] == ["LinkedIn"]


def test_every_candidate_stage_card_has_a_weekly_line_from_dated_records(env):
    """QA bug 8: only Total Candidates drew a graph. Each stage card now gets an 8-week line from real dated records:
    interviews scheduled, offers made, hires, rejections, and the size of the pipeline at each week's end."""
    _seed(env)
    rejected = RecruitmentCandidate(name="Di", email="di@x.test", position="Engineer", organization_id=1,
                                    status=RecruitmentCandidateStatus.REJECTED, applied_at=NOW - timedelta(days=10),
                                    created_at=NOW - timedelta(days=10), updated_at=NOW)
    env.db.add(rejected)
    env.db.commit()
    k = _get(env, "candidates")["kpis"]
    for key in ("total", "active", "interview", "offer", "hired", "rejected"):
        assert isinstance(k[key]["series"], list) and len(k[key]["series"]) == 8, key
    assert sum(k["interview"]["series"]) == 3          # all three interviews were scheduled within the 8 weeks
    assert sum(k["offer"]["series"]) == 3
    assert sum(k["hired"]["series"]) == 1 and k["hired"]["series"][-1] + k["hired"]["series"][-2] == 1
    assert k["rejected"]["series"][-1] == 1 and sum(k["rejected"]["series"]) == 1
    # the pipeline this week: Ana and Ben (Cy is hired, Di rejected)
    assert k["active"]["series"][-1] == 2 == k["active"]["value"]
    # the stage counts still claim no trend
    assert k["interview"]["window"] is None and k["interview"]["change_pct"] is None


def test_onboarding_section_counts_new_hires_tasks_documents_and_checklists(env):
    from app.modules.hr.models import (OnboardingChecklist, OnboardingChecklistItem, OnboardingDocument, OnboardingNewHire,
                                       OnboardingPreboardingTask)
    db = env.db
    a = OnboardingNewHire(organization_id=1, candidate_name="Nia New", email="nia@x.test", position="Engineer", status="in_progress",
                          joining_date=TODAY + timedelta(days=5), manager_id=env.interviewer.id, created_at=NOW - timedelta(days=2))
    # completed this calendar month (the card counts the current month): on the 1st, "yesterday" was last month
    done_at = datetime.combine(TODAY.replace(day=1), datetime.min.time()) + timedelta(hours=12)
    b = OnboardingNewHire(organization_id=1, candidate_name="Old Joiner", email="old@x.test", position="Analyst", status="completed",
                          joining_date=TODAY - timedelta(days=40), completed_at=done_at, created_at=NOW - timedelta(days=50))
    db.add_all([a, b]); db.flush()
    cl = OnboardingChecklist(organization_id=1, onboarding_new_hire_id=a.id, name="Day one")
    db.add(cl); db.flush()
    db.add_all([OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title="Laptop", completed=True, completed_at=NOW),
                OnboardingChecklistItem(organization_id=1, checklist_id=cl.id, title="Badge", completed=False, due_date=TODAY - timedelta(days=1)),
                OnboardingPreboardingTask(organization_id=1, onboarding_new_hire_id=a.id, title="Sign NDA", completed=False),
                OnboardingDocument(organization_id=1, onboarding_new_hire_id=a.id, title="ID proof", category="identity", status="pending")])
    db.commit()
    d = _get(env, "onboarding")
    k = d["kpis"]
    assert (k["active_new_hires"]["value"], k["preboarding_open"]["value"], k["documents_pending"]["value"]) == (1, 1, 1)
    # seen failing once in a full run (completed 0) and never reproduced: if it happens again, say what the screen saw
    seen = [(h.candidate_name, h.status, h.completed_at) for h in db.query(OnboardingNewHire).all()]
    assert k["checklist_completion"]["value"] == 50.0, k["checklist_completion"]
    assert k["completed"]["value"] == 1, f"completed {k['completed']}; as_of {d.get('as_of')}; test today {TODAY}; hires {seen}"
    # every Onboarding card draws a line, the payroll forms card included (QA bug 8)
    assert all(isinstance(v.get("series"), list) and len(v["series"]) == 8 for v in k.values() if isinstance(v, dict)), k.keys()
    assert k["payroll_to_verify"]["window"] is None
    assert {s["key"]: s["count"] for s in d["stages"]}["in_progress"] == 1
    j = d["upcoming_joiners"][0]
    assert (j["name"], j["manager"], j["pct"], j["overdue"], j["open_tasks"], j["pending_documents"]) == ("Nia New", "Lee T", 50, 1, 1, 1)
    assert d["overdue"]["checklist_items"] == 1


def test_requisition_health_lists_every_department_with_every_state(env):
    """BUG-6: every active department appears (even with nothing yet); pending approval and on hold are counted too."""
    from app.modules.hr.models import Department
    env.db.add_all([Department(name="Marketing", code="MKT", organization_id=1, is_active=True),
                    Department(name="Old team", code="OLD", organization_id=1, is_active=False),
                    Department(name="Elsewhere", code="ELS", organization_id=2, is_active=True)])
    env.db.commit()
    _seed(env)
    d = _get(env, "dashboard")
    health = {h["department"]: h for h in d["requisition_health"]}
    assert health["Marketing"] == {"department": "Marketing", "open": 0, "in_progress": 0, "filled": 0, "pending": 0, "on_hold": 0, "total": 0}
    assert "Old team" not in health and "Elsewhere" not in health
    assert health["Product"]["pending"] == 1 and health["Product"]["total"] == 1
    assert health["Engineering"]["in_progress"] == 1 and health["Design"]["filled"] == 1
    totals = [h["total"] for h in d["requisition_health"]]
    assert totals == sorted(totals, reverse=True)


def test_requisition_department_filter_offers_every_active_department(env):
    """BUG-7: not only the departments that already have requisitions."""
    from app.modules.hr.models import Department
    env.db.add_all([Department(name="marketing", code="MKT", organization_id=1, is_active=True),
                    Department(name="engineering", code="ENX", organization_id=1, is_active=True),
                    Department(name="Old team", code="OLX", organization_id=1, is_active=False),
                    Department(name="Elsewhere", code="ELX", organization_id=2, is_active=True)])
    env.db.commit()
    _seed(env)
    names = _get(env, "requisitions")["departments"]
    assert {"Design", "marketing", "Product"} <= set(names)                   # departments without requisitions too
    assert [n.lower() for n in names].count("engineering") == 1                # one entry per name, whatever its case
    assert "Old team" not in names and "Elsewhere" not in names
    assert names == sorted(names, key=str.lower)


def test_offers_in_progress_and_the_offer_stage_agree_and_the_candidates_list_shows_the_offer_stage(env):
    """HR Admin BUG-13: the card said 1 offer in progress while the pipeline's Offer stage said 0, because creating an offer
    left the candidate at Interview. Creating an offer now moves them to Offer, and older rows are put right on reading."""
    _reqs, cands, _ivs = _seed(env)
    listed = {c["name"]: c["status"] for c in env.c.get("/hr/recruitment/candidates", params={"per_page": 100}).json()["items"]}
    assert listed["Ana"] == "offer" and listed["Ben"] == "offer" and listed["Cy"] == "hired", "existing rows are put right"
    assert env.c.get("/hr/recruitment/candidates", params={"status": "offer"}).json()["total"] == 2

    fresh = RecruitmentCandidate(name="Dee", email="dee@x.test", position="Engineer", organization_id=1,
                                 status=RecruitmentCandidateStatus.SCREENING, applied_at=NOW, created_at=NOW)
    env.db.add(fresh)
    env.db.commit()
    from app.modules.hr import recruitment_service as S
    S.promote_offer_candidates(env.db, 1)
    env.db.refresh(fresh)
    assert fresh.status == RecruitmentCandidateStatus.SCREENING, "no offer, no move"
    env.db.add(RecruitmentOffer(candidate_id=fresh.id, candidate_name="Dee", position="Engineer", salary=100,
                                status=OfferStatus.PENDING, organization_id=1, created_at=NOW))
    env.db.commit()
    d = _get(env, "dashboard")
    stage = {p["key"]: p["count"] for p in d["pipeline"]}
    assert stage["offer"] == d["kpis"]["offers_in_progress"]["value"] == 3
    # promotion is scoped to the organisation asked about
    assert S.promote_offer_candidates(env.db, 2) == 0, "another organisation's candidates are never touched"
