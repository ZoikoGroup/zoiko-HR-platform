"""HR Admin BUG-36: the candidate answers an interview invitation, sees it confirmed, and HR sees the answer."""
from datetime import datetime, timedelta

from tests.test_recruitment_flow import FUTURE, LATER, _ok, env  # noqa: F401  (env is the fixture)


def _interview(env, **over):
    cand = _ok(env.c.post("/hr/recruitment/candidates", json={"name": "Sam Rivera", "email": "sam@mail.com", "position": "Dev"}))
    return _ok(env.c.post("/hr/recruitment/interviews", json={
        "candidate_id": cand["id"], "interviewer_id": env.interviewer.id, "interview_type": "video", "interview_date": FUTURE,
        "start_time": "10:00", "end_time": "11:00", "timezone": "Asia/Kolkata", "meeting_link": "https://meet.example.com/x", **over}))


def _mail(env, template, to):
    return [m for m in env.sent if m["template"] == template and m["to"] == to][-1]


def _path(env, template="interview_scheduled.html"):
    return "/public/interview-response/" + _mail(env, template, "sam@mail.com")["ctx"]["response_url"].rsplit("/", 1)[1]


def test_the_candidate_answers_and_hr_sees_it(env, monkeypatch):  # noqa: F811
    bells = []
    from app.modules.hr import hr_notifications
    monkeypatch.setattr(hr_notifications, "notify_employee", lambda db, org, ids, kind, **kw: bells.append((kind, kw["title"])))
    iv = _interview(env)
    assert "rsvp_token" not in iv and iv["rsvp_status"] is None
    path = _path(env)
    page = _ok(env.c.get(path))
    assert page["position"] == "Dev" and page["organization_name"] == "Acme" and page["answer"] is None and not page["closed"]
    assert _ok(env.c.get(f"/hr/recruitment/interviews/{iv['id']}"))["rsvp_status"] is None, "opening the link answers nothing"
    assert _ok(env.c.post(path, json={"answer": "accepted"}))["answer"] == "accepted"
    assert _ok(env.c.get(f"/hr/recruitment/interviews/{iv['id']}"))["rsvp_status"] == "accepted"
    _ok(env.c.post(path, json={"answer": "accepted"}))
    _ok(env.c.post(path, json={"answer": "declined"}))
    assert [t for k, t in bells if k == "interview.response"] == [
        "Sam Rivera accepted: Video call for Dev", "Sam Rivera declined: Video call for Dev"], "one notification per change"
    assert env.c.post(path, json={"answer": "later"}).status_code == 422
    assert env.c.get("/public/interview-response/" + "x" * 43).status_code == 404


def test_only_the_candidates_mail_has_the_buttons_and_no_calendar_reply(env):  # noqa: F811
    _interview(env)
    mine, theirs = (_mail(env, "interview_scheduled.html", to) for to in ("sam@mail.com", "lead@acme.com"))
    assert "METHOD:PUBLISH" in mine["attachments"][0][1] and "ATTENDEE" not in mine["attachments"][0][1]
    assert "METHOD:REQUEST" in theirs["attachments"][0][1] and theirs["ctx"]["response_url"] is None
    from app.services.email_service import render_email
    html = render_email("interview_scheduled.html", mine["ctx"], db=env.db).html
    assert all(f"?answer={a}" in html for a in ("accepted", "maybe", "declined"))


def test_a_new_time_asks_again_with_the_same_link(env):  # noqa: F811
    iv = _interview(env)
    path = _path(env)
    _ok(env.c.post(path, json={"answer": "accepted"}))
    assert _ok(env.c.put(f"/hr/recruitment/interviews/{iv['id']}", json={"notes": "Bring a laptop"}))["rsvp_status"] == "accepted"
    assert _ok(env.c.put(f"/hr/recruitment/interviews/{iv['id']}", json={"interview_date": LATER}))["rsvp_status"] is None
    assert _path(env, "interview_rescheduled.html") == path


def test_a_cancelled_or_past_interview_takes_no_answer(env):  # noqa: F811
    from app.modules.hr.models import RecruitmentInterview
    iv = _interview(env)
    path = _path(env)
    row = env.db.get(RecruitmentInterview, iv["id"])
    row.interview_date = (datetime.utcnow() - timedelta(days=2)).date()
    env.db.commit()
    assert "already started" in _ok(env.c.get(path))["closed"] and env.c.post(path, json={"answer": "accepted"}).status_code == 409
    row.interview_date = (datetime.utcnow() + timedelta(days=2)).date()
    env.db.commit()
    _ok(env.c.put(f"/hr/recruitment/interviews/{iv['id']}", json={"status": "cancelled"}))
    assert "cancelled" in _ok(env.c.get(path))["closed"] and env.c.post(path, json={"answer": "accepted"}).status_code == 409
