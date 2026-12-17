"""HR Admin BUG-12: a CV imported (or uploaded) for a candidate is kept with them and can be viewed or downloaded."""
from app.modules.hr.models import RecruitmentCandidate
from tests.test_recruitment_flow import env  # noqa: F401  (fixture)


def test_the_cv_is_stored_and_served(env, tmp_path, monkeypatch):
    monkeypatch.setattr("app.modules.hr.recruitment_router._RESUME_DIR", str(tmp_path))
    cand = RecruitmentCandidate(name="Yaswanth Babu", email="yaswanth@northwind-traders.com", position="Manual Tester", organization_id=1)
    env.db.add(cand)
    env.db.commit()
    assert env.c.get(f"/hr/recruitment/candidates/{cand.id}/resume").status_code == 404

    pdf = b"%PDF-1.4 a small cv"
    r = env.c.post(f"/hr/recruitment/candidates/{cand.id}/resume",
                   files={"file": ("Yaswanth_Babu_Manual_Testing_Resume.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["resume_file_name"] == "Yaswanth_Babu_Manual_Testing_Resume.pdf"
    assert "resume_file_path" not in r.json(), "the server path is never sent"

    view = env.c.get(f"/hr/recruitment/candidates/{cand.id}/resume")
    assert view.status_code == 200 and view.content == pdf
    assert view.headers["content-disposition"].startswith("inline")
    assert env.c.get(f"/hr/recruitment/candidates/{cand.id}/resume", params={"download": 1}).headers["content-disposition"].startswith("attachment")
    assert env.c.get(f"/hr/recruitment/candidates/{cand.id}").json()["resume_file_name"].endswith(".pdf")


def test_only_cv_files_are_accepted(env, tmp_path, monkeypatch):
    monkeypatch.setattr("app.modules.hr.recruitment_router._RESUME_DIR", str(tmp_path))
    cand = RecruitmentCandidate(name="Asha Rao", email="asha@northwind-traders.com", position="QA", organization_id=1)
    env.db.add(cand)
    env.db.commit()
    r = env.c.post(f"/hr/recruitment/candidates/{cand.id}/resume", files={"file": ("run.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 422
    assert env.c.post("/hr/recruitment/candidates/999999/resume", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}).status_code == 404
