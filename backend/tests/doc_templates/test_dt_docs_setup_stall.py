"""BUG-11/12: an analysis can never look like it is running for ever; it can be stopped; the AI pass has a time budget."""
from datetime import datetime, timedelta

from app.modules.hr import docs_setup as DS
from app.modules.hr.docs_setup_models import DocsSetupSession
from tests.doc_templates.test_dt_docs_setup import _docx, _on, _session, _upload, no_ai  # noqa: F401


def _running(world, minutes_ago):
    s = _session(world)
    assert _upload(world, s["id"], "policy.docx", _docx(["Leave policy", "Annual leave is 18 days."]), label="handbook").status_code == 200
    row = world.db.get(DocsSetupSession, s["id"])
    seen = (datetime.utcnow() - timedelta(minutes=minutes_ago)).replace(microsecond=0).isoformat() + "Z"
    row.status, row.progress = "analysing", {"message": "Read 20 of 20 file(s).", "started_at": seen, "at": seen}
    world.db.commit()
    return s["id"]


def test_a_run_that_stopped_responding_is_shown_as_stopped_with_try_again(world, no_ai):
    sid = _running(world, minutes_ago=30)
    s = world.get("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}").json()
    assert s["status"] == "failed"
    assert "stopped before it finished" in s["error"] and "Read 20 of 20 file(s)" in s["error"] and "Try again" in s["error"]
    again = world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/analyse")
    assert again.status_code == 200 and again.json()["status"] == "review"


def test_a_run_that_is_still_moving_is_left_alone(world, no_ai):
    sid = _running(world, minutes_ago=1)
    assert world.get("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}").json()["status"] == "analysing"
    r = world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/analyse")
    assert r.status_code == 409 and "already running" in r.json()["detail"]


def test_stop_analysis_keeps_the_files_and_the_setup_open(world, no_ai):
    sid = _running(world, minutes_ago=1)
    s = world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/stop-analysis").json()
    assert s["status"] == "uploading" and len(s["files"]) == 1 and "stopped" in s["progress"]["message"]
    assert world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/stop-analysis").status_code == 409
    assert world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/analyse").json()["status"] == "review"


def test_a_finished_run_records_progress_times(world, no_ai):
    s = _session(world)
    _upload(world, s["id"], "policy.docx", _docx(["Leave policy", "Annual leave is 18 days."]), label="handbook")
    done = world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{s['id']}/analyse").json()
    assert done["status"] == "review" and done["progress"]["started_at"] and done["progress"]["at"]
    assert done["progress"]["message"] == "Ready for review."


def test_the_ai_pass_stops_starting_files_once_its_time_budget_is_spent(world, monkeypatch):
    calls = []
    monkeypatch.setattr(DS, "AI_TOTAL_SECONDS", -1)            # the budget is already spent
    monkeypatch.setattr(DS, "llm_call", lambda messages: calls.append(1) or {"proposals": []})
    monkeypatch.setattr(DS, "ai_status", lambda db, org: {"on": True, "reason": None})
    s = _session(world)
    for i in range(3):
        _upload(world, s["id"], f"p{i}.docx", _docx([f"Policy {i}", "Annual leave is 18 days."]), label="handbook")
    done = world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{s['id']}/analyse").json()
    assert done["status"] == "review" and calls == []          # finished without AI instead of waiting
