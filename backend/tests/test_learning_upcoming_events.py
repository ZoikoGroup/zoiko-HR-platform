"""Learning QA BUG-20: a training program that starts later (Planned) counts as an upcoming event on the dashboard."""
from datetime import date, timedelta

from app.modules.hr.learning_service import get_learning_dashboard
from app.modules.hr.models import LearningTrainingProgram
from tests.test_recruitment_flow import env  # noqa: F401  (fixture)


def test_planned_programs_starting_later_are_upcoming(env):
    db = env.db
    t = date.today()
    db.add_all([
        LearningTrainingProgram(name="Bootcamp", start_date=t + timedelta(days=1), status="planned", organization_id=1),
        LearningTrainingProgram(name="Starts today", start_date=t, status="planned", organization_id=1),
        LearningTrainingProgram(name="Started", start_date=t - timedelta(days=3), status="active", organization_id=1),
        LearningTrainingProgram(name="Called off", start_date=t + timedelta(days=5), status="cancelled", organization_id=1),
        LearningTrainingProgram(name="No date", start_date=None, status="planned", organization_id=1),
        LearningTrainingProgram(name="Other org", start_date=t + timedelta(days=2), status="planned", organization_id=2),
    ])
    db.commit()
    d = get_learning_dashboard(db, 1)
    assert d["upcoming_programs"] == 2 and d["upcoming_events"] == d["upcoming_calendar_events"] + 2
