"""Recruitment QA BUG-12: after the interview is held the candidate no longer reads as "Interviewing"; the list carries
where their interviewing stands and the Interviewing count only holds interviews still to happen."""
from datetime import date, timedelta
from types import SimpleNamespace as NS

from app.modules.hr.models import InterviewStatus, RecruitmentCandidate, RecruitmentCandidateStatus, RecruitmentInterview
from app.modules.hr.recruitment_service import interview_stage
from tests.test_recruitment_flow import env  # noqa: F401  (fixture)

D = date(2026, 12, 7)


def iv(status, result=None, day=D, id=1):
    return NS(status=status, result=result, interview_date=day, id=id)


def test_stage_from_the_interviews():
    assert interview_stage([]) is None
    assert interview_stage([iv("cancelled")]) is None
    assert interview_stage([iv("scheduled")]) == "scheduled"
    assert interview_stage([iv("completed")]) == "completed"
    assert interview_stage([iv("completed", "cleared")]) == "cleared"
    assert interview_stage([iv("completed", "rejected")]) == "rejected"
    # a second round still to come wins over a cleared first round
    assert interview_stage([iv("completed", "cleared", D, 1), iv("scheduled", None, D + timedelta(days=3), 2)]) == "scheduled"
    # the latest held round decides
    assert interview_stage([iv("completed", "cleared", D, 1), iv("completed", None, D + timedelta(days=2), 2)]) == "completed"


def test_list_and_counts_follow_the_interview(env):
    db = env.db
    held = RecruitmentCandidate(name="Kiran Kumar", email="kiran@x.test", position="UI developer", organization_id=1,
                                status=RecruitmentCandidateStatus.INTERVIEW)
    upcoming = RecruitmentCandidate(name="Ana", email="ana@x.test", position="UI developer", organization_id=1,
                                    status=RecruitmentCandidateStatus.INTERVIEW)
    db.add_all([held, upcoming])
    db.flush()
    db.add_all([RecruitmentInterview(candidate_id=held.id, candidate_name="Kiran Kumar", position="UI developer", interview_type="video",
                                     interview_date=date.today(), status=InterviewStatus.COMPLETED, result="cleared", organization_id=1),
                RecruitmentInterview(candidate_id=upcoming.id, candidate_name="Ana", position="UI developer", interview_type="video",
                                     interview_date=date.today() + timedelta(days=2), status=InterviewStatus.SCHEDULED, organization_id=1)])
    db.commit()
    rows = {c["name"]: c for c in env.c.get("/hr/recruitment/candidates").json()["items"]}
    assert rows["Kiran Kumar"]["interview_stage"] == "cleared"
    assert rows["Ana"]["interview_stage"] == "scheduled"
    k = env.c.get("/hr/recruitment/insights", params={"section": "candidates"}).json()["kpis"]
    assert k["interview"]["value"] == 1, "only the interview still to happen counts as Interviewing"
    assert k["interviewed"]["value"] == 1
