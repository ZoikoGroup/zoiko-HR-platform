"""Careers page (Phase 1): publishing a requisition, the public page and job page, the apply form, LinkedIn sharing."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db

DESC = "Build and run our payments APIs in Python, with a small friendly team."


@pytest.fixture
def env(monkeypatch, tmp_path):
    from app.main import app
    from app.core.dependencies import get_current_admin, get_current_user
    from app.core import entitlements as ent
    from app.core.rate_limiter import limiter
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
    from app.modules.hr.models import Department, Organization, OrganizationStatus

    monkeypatch.setenv("CANDIDATE_RESUME_UPLOAD_DIR", str(tmp_path))
    entitled = {"on": True}
    monkeypatch.setattr(ent, "check_entitlement",
                        lambda db, org_id, key: {"state": ent.ENTITLED_AVAILABLE if entitled["on"] else "NOT_ENTITLED"})
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add(Organization(id=1, name="Acme Labs", organization_name="Acme Labs", status=OrganizationStatus.ACTIVE, country="India",
                       currency="INR"))
    s.add(Organization(id=2, name="Other", organization_name="Other", status=OrganizationStatus.ACTIVE))
    s.commit()
    s.add(Department(name="Eng", code="ENG", organization_id=1, is_active=True))
    s.commit()

    def emp(email, role, first):
        e = Employee(email=email, hashed_password="x", employee_code=f"C-{email}", role=role, first_name=first, last_name="T",
                     job_title="t", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                     date_of_joining=date.today(), organization_id=1, is_active=True)
        s.add(e)
        s.commit()
        return e

    hr = emp("hr@example.com", UserRole.HR_ADMIN, "Hana")
    admin = emp("admin@example.com", UserRole.ADMIN, "Alex")
    sent, told = [], []
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_approval_email",
                        lambda email, template, context, **kw: sent.append({"to": email, "template": template, "ctx": context}) or True)
    monkeypatch.setattr("app.modules.super_admin.admin_notifications.notify_org_admins", lambda db, **kw: told.append(kw))
    who = {"user": hr}
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: who["user"]
    app.dependency_overrides[get_current_admin] = lambda: who["user"]
    limiter.enabled = False
    c = TestClient(app, raise_server_exceptions=False)

    class Env:
        pass
    e = Env()
    e.c, e.db, e.sent, e.told, e.who, e.hr, e.admin, e.entitled, e.tmp = c, s, sent, told, who, hr, admin, entitled, tmp_path
    yield e
    limiter.enabled = True
    for dep in (get_db, get_current_user, get_current_admin):
        app.dependency_overrides.pop(dep, None)
    s.close()
    engine.dispose()


def _ok(r):
    assert r.status_code in (200, 201), r.text
    return r.json()


def _open_requisition(env, title="Backend Engineer"):
    req = _ok(env.c.post("/hr/recruitment/requisitions", json={"title": title, "department": "Eng", "openings": 1, "priority": "high",
                                                                "status": "pending", "location": "Pune", "description": DESC}))
    env.who["user"] = env.admin
    _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/approve"))
    env.who["user"] = env.hr
    return req


def _publish(env, req, **extra):
    return _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/careers-posting",
                         json={"published": True, "work_mode": "hybrid", "range_min": 1200000, "range_max": 1800000,
                               "range_currency": "INR", "range_period": "year", **extra}))


def _apply(env, site, job, **over):
    form = {"name": "Sam Rivera", "email": "Sam@Example.com", "phone": "+91 98765 43210", "consent": "true", "source": "linkedin"}
    form.update({k: v for k, v in over.items() if k != "file"})
    files = over.get("file", {"resume": ("sam_cv.pdf", b"%PDF-1.4 Sam Rivera sam@example.com", "application/pdf")})
    return env.c.post(f"/public/careers/{site}/jobs/{job}/apply", data=form, files=files)


def test_publishing_an_open_requisition_puts_it_on_the_public_careers_page(env):
    req = _open_requisition(env)
    posting = _publish(env, req)
    assert posting["live"] and posting["job_url"].endswith(f"/careers/acme-labs/jobs/backend-engineer-{req['id']}")
    assert posting["share_url"].endswith(f"/public/careers/acme-labs/jobs/backend-engineer-{req['id']}/share")
    page = _ok(env.c.get("/public/careers/acme-labs"))
    assert page["organization_name"] == "Acme Labs" and [j["title"] for j in page["jobs"]] == ["Backend Engineer"]
    job = page["jobs"][0]
    assert job["work_mode_label"] == "Hybrid" and job["location"] == "Pune" and job["pay_range"] == "INR 1,200,000 – 1,800,000 a year"
    detail = _ok(env.c.get(f"/public/careers/acme-labs/jobs/{job['slug']}"))
    assert detail["job"]["description"] == DESC and detail["captcha_site_key"] == ""
    _ok(env.c.get(f"/public/careers/acme-labs/jobs/{job['slug']}"))
    overview = _ok(env.c.get("/hr/recruitment/careers"))
    assert overview["site"]["slug"] == "acme-labs" and overview["jobs"][0]["views"] == 2


def test_only_an_open_requisition_with_a_description_can_be_published(env):
    draft = _ok(env.c.post("/hr/recruitment/requisitions", json={"title": "QA", "department": "Eng", "openings": 1,
                                                                  "priority": "low", "status": "draft", "description": DESC}))
    r = env.c.put(f"/hr/recruitment/requisitions/{draft['id']}/careers-posting", json={"published": True})
    assert r.status_code == 400 and "open requisition" in r.text
    req = _open_requisition(env, "Designer")
    r = env.c.put(f"/hr/recruitment/requisitions/{req['id']}/careers-posting", json={"published": True, "description": "Short"})
    assert r.status_code == 422 and "description" in r.text
    r = env.c.put(f"/hr/recruitment/requisitions/{req['id']}/careers-posting",
                  json={"published": True, "range_min": 10, "range_max": 5, "range_currency": "INR"})
    assert r.status_code == 422 and "range_max" in r.text


def test_holding_or_closing_the_requisition_takes_the_job_off(env):
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    env.who["user"] = env.admin
    _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/hold"))
    assert _ok(env.c.get("/public/careers/acme-labs"))["jobs"] == []
    assert env.c.get(f"/public/careers/acme-labs/jobs/{slug}").status_code == 404
    assert _apply(env, "acme-labs", slug).status_code == 404
    hr_view = _ok(env.c.get("/hr/recruitment/careers"))["jobs"][0]
    assert hr_view["published"] and not hr_view["live"] and "on hold" in hr_view["off_reason"]
    _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/resume"))
    assert len(_ok(env.c.get("/public/careers/acme-labs"))["jobs"]) == 1
    _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/close"))
    assert _ok(env.c.get("/public/careers/acme-labs"))["jobs"] == []


def test_an_application_creates_a_candidate_emails_them_and_tells_hr(env):
    from app.modules.hr.models import CareersApplication, RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    env.sent.clear()
    out = _ok(_apply(env, "acme-labs", slug))
    assert out["ok"] and "Backend Engineer" in out["message"] and out["repeat"] is False
    cand = env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "sam@example.com").one()
    assert cand.source == "Careers page" and str(getattr(cand.status, "value", cand.status)) == "applied"
    assert cand.requisition_id == req["id"] and cand.position == "Backend Engineer" and cand.resume_file_name == "sam_cv.pdf"
    assert cand.resume_file_path and open(cand.resume_file_path, "rb").read().startswith(b"%PDF")
    posting = _ok(env.c.get(f"/hr/recruitment/requisitions/{req['id']}/careers-posting"))
    assert posting["applications"] == 1 and posting["new_applications"] == 1
    app_row = env.db.query(CareersApplication).one()
    assert app_row.consent_at and app_row.source == "linkedin" and app_row.candidate_id == cand.id and not app_row.repeat
    templates = {(m["to"], m["template"]) for m in env.sent}
    assert ("sam@example.com", "careers_application_received.html") in templates
    assert ("hr@example.com", "careers_new_application.html") in templates          # who raised the requisition
    assert env.told and env.told[-1]["title"] == "New application: Backend Engineer"
    listed = _ok(env.c.get("/hr/recruitment/candidates", params={"source": "careers"}))
    assert [c["email"] for c in listed["items"]] == ["sam@example.com"]


def test_the_same_email_applying_again_for_the_same_job_is_not_a_duplicate(env):
    from app.modules.hr.models import CareersApplication, RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    _ok(_apply(env, "acme-labs", slug))
    again = _ok(_apply(env, "acme-labs", slug, email="sam@example.com", name="Sam R"))
    assert again["repeat"] is True
    assert env.db.query(RecruitmentCandidate).count() == 1
    assert [a.repeat for a in env.db.query(CareersApplication).order_by(CareersApplication.id)] == [False, True]
    assert env.told[-1]["title"] == "Repeat application: Backend Engineer"
    other = _open_requisition(env, "Data Engineer")                 # a different job is a separate application
    _ok(_apply(env, "acme-labs", _publish(env, other)["job_url"].rsplit("/", 1)[1]))
    assert env.db.query(RecruitmentCandidate).count() == 2


def test_the_form_says_what_is_missing_and_bots_are_dropped(env):
    from app.modules.hr.models import RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    r = _apply(env, "acme-labs", slug, name="", email="nope", consent="", phone="abc", file={})
    assert r.status_code == 422
    errs = r.json()["detail"]["errors"]
    assert set(errs) == {"name", "email", "consent", "phone", "resume"}
    r = _apply(env, "acme-labs", slug, file={"resume": ("cv.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 422 and "resume" in r.json()["detail"]["errors"]
    assert _ok(_apply(env, "acme-labs", slug, website="http://spam.example.com"))["ok"]    # honeypot: looks fine, does nothing
    assert env.db.query(RecruitmentCandidate).count() == 0


def test_captcha_is_checked_when_turnstile_is_set_up(env, monkeypatch):
    from app.config import settings
    from app.modules.hr import careers
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    monkeypatch.setattr(settings, "TURNSTILE_SITE_KEY", "site-key")
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", "secret")
    assert _ok(env.c.get(f"/public/careers/acme-labs/jobs/{slug}"))["captcha_site_key"] == "site-key"
    checked = []
    monkeypatch.setattr(careers, "_verify_captcha", lambda token, ip: checked.append(token) or token == "good")
    assert _apply(env, "acme-labs", slug, captcha_token="bad").status_code == 400
    assert _ok(_apply(env, "acme-labs", slug, captcha_token="good"))["ok"] and checked == ["bad", "good"]


def test_the_careers_page_settings_and_who_can_see_it(env):
    req = _open_requisition(env)
    _publish(env, req)
    assert env.c.put("/hr/recruitment/careers/site", json={"slug": "Bad Slug!"}).status_code == 422
    from app.modules.hr.models import CareersSite
    env.db.add(CareersSite(organization_id=2, slug="taken-name", enabled=True))
    env.db.commit()
    assert env.c.put("/hr/recruitment/careers/site", json={"slug": "taken-name"}).status_code == 409
    assert env.c.put("/hr/recruitment/careers/site", json={"privacy_url": "not a url"}).status_code == 422
    out = _ok(env.c.put("/hr/recruitment/careers/site", json={"slug": "acme", "headline": "Build with us", "intro": "We make labs.",
                                                                "privacy_url": "https://acme.example.com/privacy"}))
    assert out["site"]["public_url"].endswith("/careers/acme")
    page = _ok(env.c.get("/public/careers/acme"))
    assert page["headline"] == "Build with us" and page["privacy_url"] == "https://acme.example.com/privacy"
    assert env.c.get("/public/careers/acme-labs").status_code == 404                     # the old name no longer works
    _ok(env.c.put("/hr/recruitment/careers/site", json={"enabled": False}))
    assert env.c.get("/public/careers/acme").status_code == 404
    _ok(env.c.put("/hr/recruitment/careers/site", json={"enabled": True}))
    env.entitled["on"] = False                                                            # plan without recruitment
    assert env.c.get("/public/careers/acme").status_code == 404


def test_linkedin_share_page_has_the_job_preview_and_forwards_to_the_job(env):
    req = _open_requisition(env)
    posting = _publish(env, req)
    slug = posting["job_url"].rsplit("/", 1)[1]
    r = env.c.get(f"/public/careers/acme-labs/jobs/{slug}/share")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    body = r.text
    assert '<meta property="og:title" content="Backend Engineer at Acme Labs">' in body
    assert "Pune · Hybrid." in body and f"/careers/acme-labs/jobs/{slug}?source=linkedin" in body
    assert 'http-equiv="refresh"' in body


def test_deleting_the_candidate_removes_their_careers_application(env):
    from app.modules.hr.models import CareersApplication, RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    _ok(_apply(env, "acme-labs", slug))
    cand = env.db.query(RecruitmentCandidate).one()
    path = cand.resume_file_path
    assert env.c.delete(f"/hr/recruitment/candidates/{cand.id}").status_code == 200
    assert env.db.query(CareersApplication).count() == 0
    import os
    assert not os.path.exists(path)


def test_careers_emails_render():
    from app.services.email_service import render_email
    render_template = lambda name, ctx: render_email(name, ctx).html
    html = render_template("careers_application_received.html", {"subject": "s", "candidate_name": "Sam", "position": "Dev",
                                                                  "organization_name": "Acme"})
    assert "We've received your application" in html and "Dev" in html
    html = render_template("careers_new_application.html", {"subject": "s", "recipient_name": "Hana", "candidate_name": "Sam",
                                                            "candidate_email": "sam@example.com", "position": "Dev",
                                                            "organization_name": "Acme", "repeat": False,
                                                            "candidates_url": "https://app.example.com/x"})
    assert "New application for Dev" in html and "https://app.example.com/x" in html


# ── the organization's own application form ─────────────────────────────────────────────────────────────────────────────
def _form_parts(env, req_id_other=None):
    jobs = [{"id": "q_new1", "label": "Notice period", "type": "single_choice", "required": True,
             "options": ["Immediate", "30 days", "60 days", ""]},
            {"id": "x", "label": "Years with Python", "type": "number", "required": False},
            {"label": "Willing to relocate?", "type": "yes_no", "required": True}]
    if req_id_other is not None:
        jobs.append({"label": "Only on the other job", "type": "short_text", "required": True, "scope": "selected",
                     "requisition_ids": [req_id_other]})
    return {"standard": {"phone": "required", "resume": "optional", "cover_letter": "optional", "linkedin": "required"},
            "questions": jobs}


def test_admin_sets_the_application_form_and_the_job_page_shows_it(env):
    req = _open_requisition(env)
    other = _open_requisition(env, "Designer")
    _publish(env, req)
    out = _ok(env.c.put("/hr/recruitment/careers/application-form", json={"form": _form_parts(env, other["id"])}))
    qs = out["form"]["questions"]
    assert [q["label"] for q in qs] == ["Notice period", "Years with Python", "Willing to relocate?", "Only on the other job"]
    assert qs[0]["id"] == "q_new1" and qs[1]["id"].startswith("q_") and qs[1]["id"] != "x"
    assert qs[0]["options"] == ["Immediate", "30 days", "60 days"]               # blank choice dropped
    assert {j["title"] for j in out["jobs"]} == {"Backend Engineer", "Designer"}

    site = _ok(env.c.get("/hr/recruitment/careers"))["site"]["slug"]
    job = _ok(env.c.get(f"/public/careers/{site}"))["jobs"][0]["slug"]
    form = _ok(env.c.get(f"/public/careers/{site}/jobs/{job}"))["job"]["form"]
    assert form["standard"] == {"phone": "required", "resume": "optional", "cover_letter": "optional", "linkedin": "required"}
    assert [q["label"] for q in form["questions"]] == ["Notice period", "Years with Python", "Willing to relocate?"]


@pytest.mark.parametrize("bad, field", [
    ({"standard": {"resume": "off"}}, "standard.resume"),
    ({"questions": [{"label": "", "type": "short_text"}]}, "questions.0.label"),
    ({"questions": [{"label": "Pick", "type": "single_choice", "options": ["Only one"]}]}, "questions.0.options"),
    ({"questions": [{"label": "A", "type": "short_text"}, {"label": "a", "type": "number"}]}, "questions.1.label"),
    ({"questions": [{"label": "A", "type": "file"}]}, "questions.0.type"),
    ({"questions": [{"label": "A", "type": "short_text", "scope": "selected", "requisition_ids": []}]}, "questions.0.requisition_ids"),
    ({"questions": [{"label": "A", "type": "short_text", "requisition_ids": [99999]}]}, "questions.0.requisition_ids"),
])
def test_a_wrong_form_is_refused_naming_the_field(env, bad, field):
    r = env.c.put("/hr/recruitment/careers/application-form", json={"form": bad})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == field


def test_applicants_answer_the_form_and_hr_sees_the_answers(env):
    req = _open_requisition(env)
    _publish(env, req)
    _ok(env.c.put("/hr/recruitment/careers/application-form", json={"form": _form_parts(env)}))
    site = _ok(env.c.get("/hr/recruitment/careers"))["site"]["slug"]
    job = _ok(env.c.get(f"/public/careers/{site}"))["jobs"][0]["slug"]
    qs = _ok(env.c.get(f"/public/careers/{site}/jobs/{job}"))["job"]["form"]["questions"]
    ids = {q["label"]: q["id"] for q in qs}
    import json as _json

    # missing required answers, a wrong choice and a non-LinkedIn link are all named
    r = _apply(env, site, job, phone="", linkedin="https://example.com/me",
               answers=_json.dumps({ids["Notice period"]: "Tomorrow", ids["Years with Python"]: "lots"}))
    assert r.status_code == 422, r.text
    errs = r.json()["detail"]["errors"]
    assert set(errs) == {"phone", "linkedin", ids["Notice period"], ids["Years with Python"], ids["Willing to relocate?"]}

    # a complete application without a CV (the CV is optional on this form)
    r = _apply(env, site, job, file=None, linkedin="https://www.linkedin.com/in/sam", cover_letter="I love payments.",
               answers=_json.dumps({ids["Notice period"]: "30 days", ids["Years with Python"]: "4.5",
                                    ids["Willing to relocate?"]: "yes", "q_unknown": "ignored"}))
    assert r.status_code == 200, r.text
    from app.modules.hr.models import RecruitmentCandidate
    cand = env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "sam@example.com").one()
    assert cand.resume_file_path is None and cand.phone == "+91 98765 43210"
    apps = _ok(env.c.get(f"/hr/recruitment/careers/candidates/{cand.id}/applications"))
    got = {a["label"]: a["value"] for a in apps[0]["answers"]}
    assert got == {"Cover letter": "I love payments.", "LinkedIn profile": "https://www.linkedin.com/in/sam",
                   "Notice period": "30 days", "Years with Python": 4.5, "Willing to relocate?": "Yes"}
    assert apps[0]["job_title"] == "Backend Engineer"

    # editing the form later keeps what the applicant was asked
    _ok(env.c.put("/hr/recruitment/careers/application-form", json={"form": {"questions": []}}))
    again = _ok(env.c.get(f"/hr/recruitment/careers/candidates/{cand.id}/applications"))
    assert {a["label"] for a in again[0]["answers"]} >= {"Notice period", "Willing to relocate?"}


def test_turned_off_fields_are_ignored_and_the_default_form_still_needs_a_cv(env):
    req = _open_requisition(env)
    _publish(env, req)
    site = _ok(env.c.get("/hr/recruitment/careers"))["site"]["slug"]
    job = _ok(env.c.get(f"/public/careers/{site}"))["jobs"][0]["slug"]
    r = _apply(env, site, job, file=None)
    assert r.status_code == 422 and "resume" in r.json()["detail"]["errors"]
    _ok(env.c.put("/hr/recruitment/careers/application-form", json={"form": {"standard": {"phone": "off"}}}))
    _ok(_apply(env, site, job, cover_letter="ignored", linkedin="ignored"))
    from app.modules.hr.models import CareersApplication, RecruitmentCandidate
    cand = env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "sam@example.com").one()
    assert cand.phone in (None, "")                                              # phone turned off: not kept
    assert env.db.query(CareersApplication).one().answers in (None, [])


def test_another_organizations_candidate_is_not_found(env):
    from app.modules.hr.models import RecruitmentCandidate
    other = RecruitmentCandidate(organization_id=2, name="Zed", email="zed@example.com", position="X", source="Careers page")
    env.db.add(other)
    env.db.commit()
    assert env.c.get(f"/hr/recruitment/careers/candidates/{other.id}/applications").status_code == 404


def _docx_cv(lines):
    import io
    from docx import Document
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_a_skills_line_in_the_cv_is_never_taken_as_the_applicants_location(env):
    """HR Admin BUG-20: an applicant's Location showed "MySQL, MongoDB, Basic SQL", a line from the CV's skills."""
    from app.modules.hr.models import RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    cv = _docx_cv(["Yaswanth Babu", "yaswanth@example.com", "Manual Tester", "Skills", "MySQL, MongoDB, Basic SQL",
                   "Manual Testing, Selenium, Jira"])
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    _ok(_apply(env, "acme-labs", slug, name="Yaswanth Babu", email="yaswanth@example.com",
               file={"resume": ("Yaswanth_CV.docx", cv, docx)}))
    cand = env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "yaswanth@example.com").one()
    assert cand.location is None, "no place in the CV: left blank for HR or the candidate to fill in"

    cv2 = _docx_cv(["Priya Rao", "priya@example.com", "Bengaluru, Karnataka", "Skills", "Java, Python, React"])
    _ok(_apply(env, "acme-labs", slug, name="Priya Rao", email="priya@example.com", file={"resume": ("Priya_CV.docx", cv2, docx)}))
    priya = env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "priya@example.com").one()
    assert priya.location == "Bengaluru, Karnataka", "a real place is still read"


def test_an_applicant_name_with_digits_is_refused_with_a_message(env):
    """HR Admin BUG-21: "29 Yaswanth" became a candidate's name."""
    from app.modules.hr.models import RecruitmentCandidate
    req = _open_requisition(env)
    slug = _publish(env, req)["job_url"].rsplit("/", 1)[1]
    r = _apply(env, "acme-labs", slug, name="29 Yaswanth", email="y29@example.com")
    assert r.status_code == 422, r.text
    assert "Use letters only" in r.text and "name" in r.text, r.text
    assert env.db.query(RecruitmentCandidate).filter(RecruitmentCandidate.email == "y29@example.com").count() == 0
    _ok(_apply(env, "acme-labs", slug, name="Anne-Marie O'Neil", email="am@example.com"))
