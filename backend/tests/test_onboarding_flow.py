"""Onboarding end to end: offer accepted -> new hire with settings applied (checklists, document requests, invite) ->
the new hire's pre-onboarding page (upload, details) -> HR review (rejection asks again) -> checklists with owners and
dates from the joining date -> orientation invites and attendance -> completion only when the work is done ->
employee account (with the offer's employment type and the details the new hire entered) and emails."""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db

JOIN = date.today() + timedelta(days=14)


@pytest.fixture
def env(monkeypatch, tmp_path):
    from app.main import app
    from app.core.dependencies import get_current_admin, get_current_user
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
    from app.modules.hr.models import Department, Organization, OrganizationStatus

    monkeypatch.setattr("app.modules.hr.router._ONBOARDING_DOC_UPLOAD_DIR", str(tmp_path))
    # plans are not what this suite tests
    from app.core import entitlements as _ent
    monkeypatch.setattr(_ent, "check_entitlement", lambda db, org_id, key: {"state": _ent.ENTITLED_AVAILABLE})
    monkeypatch.setattr("app.core.code_generation.generate_employee_code", lambda db, organization_id=None: f"ACM-{organization_id}-{id(db) % 9999}")
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add(Organization(id=1, name="Acme", organization_name="Acme", status=OrganizationStatus.ACTIVE, country="India", currency="INR"))
    s.add(Organization(id=2, name="Other", organization_name="Other", status=OrganizationStatus.ACTIVE))
    s.commit()
    s.add(Department(id=1, name="Engineering", code="ENG", organization_id=1))
    s.commit()

    def emp(email, role, first, org=1):
        e = Employee(email=email, hashed_password="x", employee_code=f"C-{email}", role=role, first_name=first, last_name="T", job_title="t",
                     employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=org,
                     is_active=True)
        s.add(e)
        s.commit()
        return e

    hr = emp("hr@acme.com", UserRole.HR_ADMIN, "Hana")
    it = emp("it@acme.com", UserRole.EMPLOYEE, "Ivan")
    mgr = emp("mgr@acme.com", UserRole.MANAGER, "Mona")
    stranger = emp("x@other.com", UserRole.EMPLOYEE, "Xavi", org=2)

    sent = []
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_approval_email",
                        lambda email, template, context, **kw: sent.append({"to": email, "template": template, "ctx": context}) or True)
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: hr
    app.dependency_overrides[get_current_admin] = lambda: hr
    from app.core.rate_limiter import limiter
    limiter.enabled = False
    c = TestClient(app, raise_server_exceptions=False)

    class Env:
        pass
    e = Env()
    e.c, e.db, e.sent, e.hr, e.it, e.mgr, e.stranger = c, s, sent, hr, it, mgr, stranger
    yield e
    limiter.enabled = True
    for dep in (get_db, get_current_user, get_current_admin):
        app.dependency_overrides.pop(dep, None)
    s.close()
    engine.dispose()


def _ok(r):
    assert r.status_code in (200, 201), r.text
    return r.json()


def _token(env):
    invite = [m for m in env.sent if m["template"] in ("onboarding_invite.html", "onboarding_document_request.html",
                                                       "offer_accepted_welcome.html")][-1]
    url = invite["ctx"]["portal_url"]
    return url.rsplit("/", 1)[1]


def _setup_template_and_settings(env):
    tpl = _ok(env.c.post("/hr/onboarding/checklist-templates", json={"name": "IT setup", "category": "IT", "items": [
        {"title": "Laptop", "due_offset_days": -2, "assignee_employee_id": env.it.id},
        {"title": "Email account", "due_offset_days": 0},
    ]}))
    _ok(env.c.put("/hr/onboarding/settings", json={"auto_template_ids": [tpl["id"]], "required_document_categories": ["id_proof", "bank_details"],
                                                    "auto_send_portal_invite": True, "welcome_message": "See you soon!"}))
    return tpl


def test_full_onboarding_flow_from_offer_to_employee(env):
    tpl = _setup_template_and_settings(env)
    # the template edit keeps its items (they used to be dropped)
    tpl2 = _ok(env.c.put(f"/hr/onboarding/checklist-templates/{tpl['id']}", json={"items": [
        {"id": tpl["items"][0]["id"], "title": "Laptop", "due_offset_days": -2, "assignee_employee_id": env.it.id},
        {"id": tpl["items"][1]["id"], "title": "Email account + Slack", "due_offset_days": 0}]}))
    assert [i["title"] for i in tpl2["items"]] == ["Laptop", "Email account + Slack"]

    # recruitment: offer accepted -> onboarding starts on its own
    req = _ok(env.c.post("/hr/recruitment/requisitions", json={"title": "Intern", "department": "Engineering", "status": "pending"}))
    _ok(env.c.put(f"/hr/recruitment/requisitions/{req['id']}/approve"))
    cand = _ok(env.c.post("/hr/recruitment/candidates", json={"name": "Sam Rivera", "email": "sam@mail.com", "position": "Intern", "requisition_id": req["id"]}))
    offer = _ok(env.c.post("/hr/recruitment/offers", json={"candidate_id": cand["id"], "candidate_name": "Sam Rivera", "position": "Intern",
                                                            "employment_type": "internship", "salary": 20000, "joining_date": JOIN.isoformat()}))
    _ok(env.c.put(f"/hr/recruitment/offers/{offer['id']}", json={"status": "pending"}))     # a pre-engine offer, answered by hand
    _ok(env.c.put(f"/hr/recruitment/offers/{offer['id']}/accept"))

    hires = _ok(env.c.get("/hr/onboarding/new-hires"))
    assert len(hires) == 1
    hire = hires[0]
    assert hire["employment_type"] == "internship" and hire["department_id"] == 1 and hire["joining_date"] == JOIN.isoformat()
    assert hire["status"] == "offer_accepted" and hire["portal_invited_at"]

    checklist = _ok(env.c.get(f"/hr/onboarding/checklist-assignments?onboarding_record_id={hire['id']}"))[0]
    laptop = next(i for i in checklist["items"] if i["title"] == "Laptop")
    assert laptop["due_date"] == (JOIN - timedelta(days=2)).isoformat() and laptop["assignee_name"] == "Ivan T"
    assert any(m["template"] == "onboarding_task_assigned.html" and m["to"] == "it@acme.com" for m in env.sent)
    # accepting the offer sends one welcome email that carries the pre-onboarding link (no separate invite)
    assert not [m for m in env.sent if m["template"] == "onboarding_invite.html"]
    invite = next(m for m in env.sent if m["template"] == "offer_accepted_welcome.html")
    assert invite["to"] == "sam@mail.com" and invite["ctx"]["portal_url"]
    assert {"title": "Upload 2 documents", "detail": "ID proof, Bank details"} in invite["ctx"]["next_steps"]

    # the new hire's page: no account needed
    token = _token(env)
    page = _ok(env.c.get(f"/public/onboarding/{token}"))
    assert page["organization_name"] == "Acme" and {d["category"] for d in page["documents"]} == {"id_proof", "bank_details"}
    assert env.c.get("/public/onboarding/not-a-real-token-at-all-xxxxxxxx").status_code == 404
    _ok(env.c.put(f"/public/onboarding/{token}/details", json={"address": "12 MG Road", "city": "Pune", "emergency_contact_name": "Ana",
                                                                "emergency_contact_phone": "+91 9876543210"}))
    # "Submit details": required fields, the shared field rules (per field), then the submission time is recorded
    missing = env.c.put(f"/public/onboarding/{token}/details", json={"address": "12 MG Road", "submit": True})
    assert missing.status_code == 422 and "phone" in missing.text and "postal_code" in missing.text, missing.text
    bad = env.c.put(f"/public/onboarding/{token}/details", json={"phone": "+91 9876543210", "address": "12 MG Road", "city": "Pune",
                                                                   "country": "India", "postal_code": "12", "submit": True})
    assert bad.status_code == 422 and "postal_code" in bad.text, bad.text
    sub = _ok(env.c.put(f"/public/onboarding/{token}/details", json={"phone": "+91 9876543210", "address": "12 MG Road", "city": "Pune",
                                                                      "state": "Maharashtra", "country": "India", "postal_code": "411001",
                                                                      "submit": True}))
    assert sub["details"]["details_submitted_at"] and sub["details"]["postal_code"] == "411001" and sub["phone"].startswith("+91")
    for d in page["documents"]:
        _ok(env.c.post(f"/public/onboarding/{token}/documents/{d['id']}", files={"file": ("id.pdf", b"%PDF-1.4 test", "application/pdf")}))
    assert _ok(env.c.get(f"/hr/onboarding/new-hires/{hire['id']}"))["status"] == "pre_joining"

    # HR review: one approved, one rejected -> the new hire is asked again with the same link
    docs = _ok(env.c.get(f"/hr/onboarding/documents?onboarding_record_id={hire['id']}"))
    assert all(d["status"] == "pending" for d in docs)
    _ok(env.c.put(f"/hr/onboarding/documents/{docs[0]['id']}", json={"status": "approved"}))
    _ok(env.c.put(f"/hr/onboarding/documents/{docs[1]['id']}", json={"status": "rejected", "rejection_reason": "Blurry"}))
    ask = [m for m in env.sent if m["template"] == "onboarding_document_request.html"][-1]
    assert ask["to"] == "sam@mail.com" and ask["ctx"]["portal_url"].endswith(token)          # earlier links keep working

    # completion is blocked while work is open
    _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "in_progress"}))
    r = env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "completed"})
    assert r.status_code == 400 and "checklist" in r.json()["message"] and "document" in r.json()["message"]
    prog = _ok(env.c.get(f"/hr/onboarding/new-hires/{hire['id']}/progress"))
    # the two document items are mirrored into the checklist alongside the two template items (Laptop, etc.)
    assert prog["checklist_total"] == 4 and prog["documents_approved"] == 1 and prog["blockers"]

    # the new hire re-uploads, HR approves, the checklist is done (items keep their ids; status follows)
    _ok(env.c.post(f"/public/onboarding/{token}/documents/{docs[1]['id']}", files={"file": ("bank.pdf", b"%PDF-1.4 again", "application/pdf")}))
    _ok(env.c.put(f"/hr/onboarding/documents/{docs[1]['id']}", json={"status": "approved"}))
    ids_before = sorted(i["id"] for i in checklist["items"])
    done = _ok(env.c.put(f"/hr/onboarding/checklist-assignments/{checklist['id']}", json={"items": [
        {"id": i["id"], "title": i["title"], "completed": True, "due_offset_days": i["due_offset_days"], "assignee_employee_id": i["assignee_employee_id"]}
        for i in checklist["items"]]}))
    assert sorted(i["id"] for i in done["items"]) == ids_before and done["status"] == "completed"

    # orientation: invite on add, attendance only on/after the day
    sess = _ok(env.c.post("/hr/onboarding/orientation-sessions", json={"title": "Welcome day", "date": JOIN.isoformat(), "time": "10:00"}))
    att = _ok(env.c.post("/hr/onboarding/orientation-attendees", json={"session_id": sess["id"], "onboarding_record_id": hire["id"]}))
    assert any(m["template"] == "orientation_invite.html" and m["ctx"]["kind_label"] == "Invitation" for m in env.sent)
    assert env.c.put(f"/hr/onboarding/orientation-attendees/{att['id']}", json={"status": "attended"}).status_code == 400
    _ok(env.c.put(f"/hr/onboarding/orientation-sessions/{sess['id']}", json={"time": "11:00"}))
    assert any(m["template"] == "orientation_invite.html" and m["ctx"]["kind_label"] == "Updated" for m in env.sent)

    # complete -> employee account with the offer's type and the new hire's details; admins + manager told
    _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"manager_id": env.mgr.id}))
    finished = _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "completed"}))
    assert finished["status"] == "completed" and finished["joining_status"] == "joined" and finished["completed_at"]
    assert "temp_password" not in finished
    from app.modules.employee.models import Employee, EmploymentType
    emp = env.db.query(Employee).filter(Employee.email == "sam@mail.com").one()
    assert emp.employment_type == EmploymentType.INTERN                      # an internship offer stays an intern
    assert emp.current_address == "12 MG Road" and emp.emergency_contacts[0]["name"] == "Ana"
    # pay arrives the way an employee import fills it: country (decides the currency shown) and annual CTC
    assert emp.country == "India" and float(emp.ctc) == 240000.0                 # INR 20,000 stipend per month
    assert {m["to"] for m in env.sent if m["template"] == "onboarding_completed.html"} >= {"hr@acme.com", "mgr@acme.com"}
    assert env.c.get(f"/public/onboarding/{token}").status_code == 404                     # the link dies with completion
    assert env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "in_progress"}).status_code == 400
    assert env.c.delete(f"/hr/onboarding/new-hires/{hire['id']}").status_code == 400


def test_rules_and_tenant_boundaries(env):
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "Lee Park", "email": "lee@mail.com", "position": "Dev",
                                                             "start_onboarding": False}))
    assert env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "Lee", "email": "LEE@mail.com", "position": "Dev"}).status_code == 400
    assert env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "bogus"}).status_code == 422
    assert env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"manager_id": env.stranger.id}).status_code == 400
    # forced completion is possible when HR decides so
    _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "in_progress"}))
    _ok(env.c.post(f"/hr/onboarding/new-hires/{hire['id']}/document-requests", json={"categories": ["id_proof"]}))
    assert env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "completed"}).status_code == 400
    assert _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "completed", "force_complete": True, "force_reason": "Joined; HR collects the rest."}))["status"] == "completed"
    # tasks belong to a new hire of this organization
    assert env.c.post("/hr/onboarding/preboarding-tasks", json={"title": "x", "onboarding_new_hire_id": 99999}).status_code == 404


def test_dashboard_and_report_numbers(env):
    _setup_template_and_settings(env)
    _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "A B", "email": "a@mail.com", "position": "Designer", "joining_date": JOIN.isoformat()}))
    dash = _ok(env.c.get("/hr/onboarding/dashboard"))
    assert dash["documentsPending"] == 2 and dash["checklistsPending"] == 2 and dash["upcomingJoinersTotal"] == 1
    rep = _ok(env.c.get("/hr/onboarding/reports/joining"))
    assert rep["totalJoiners"] == 1 and rep["monthlyTrend"][0]["count"] == 1


def test_reminders_go_to_new_hires_who_still_owe_documents(env):
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire
    _setup_template_and_settings(env)
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "R M", "email": "r@mail.com", "position": "Designer"}))
    row = env.db.get(OnboardingNewHire, hire["id"])
    before = len(env.sent)
    assert onboarding_flow.run_document_reminders(env.db, today=row.portal_invited_at.date() + timedelta(days=3)) == 1
    reminder = env.sent[before]
    assert reminder["template"] == "onboarding_document_request.html" and reminder["ctx"]["is_reminder"] is True


def test_an_imported_employee_is_linked_to_their_onboarding_and_not_duplicated(env):
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
    from app.modules.employee.service import _link_imported_to_onboarding
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "Lee Park", "email": "lee@mail.com", "position": "Dev",
                                                             "start_onboarding": False}))
    imported = Employee(email="lee@mail.com", hashed_password="x", employee_code="IMP-1", role=UserRole.EMPLOYEE, first_name="Lee",
                        last_name="Park", job_title="Dev", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                        date_of_joining=date.today(), organization_id=1, is_active=True, country="United Kingdom", ctc=50000)
    env.db.add(imported)
    env.db.commit()
    # raw rows as the file parser returns them: keyed by the file's own headings
    assert _link_imported_to_onboarding(env.db, 1, [{"Email": "LEE@mail.com", "__row": 2}, {"E-mail": "nobody@mail.com", "__row": 3}]) == 1
    assert _ok(env.c.get(f"/hr/onboarding/new-hires/{hire['id']}"))["employee_id"] == imported.id
    _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "in_progress"}))
    _ok(env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": "completed"}))
    assert env.db.query(Employee).filter(Employee.email == "lee@mail.com").count() == 1      # no second account
    env.db.refresh(imported)
    assert imported.country == "United Kingdom" and float(imported.ctc) == 50000            # the import's values are kept


def test_clear_all_details_resets_settings_but_keeps_hires(env):
    from app.modules.hr import welcome_message as WM
    from app.modules.hr.models import OnboardingChecklist, OnboardingNewHire, OrganizationConfig

    tpl = _setup_template_and_settings(env)
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "Keep Me", "email": "keep@mail.com", "position": "Dev"}))
    row = (env.db.query(OrganizationConfig)
           .filter(OrganizationConfig.organization_id == 1, OrganizationConfig.key == "company_profile.config").first())
    if row is None:
        row = OrganizationConfig(organization_id=1, key="company_profile.config", category="company_profile")
        env.db.add(row)
    row.value = json.dumps({"legal_name": "Old Co"})
    env.db.commit()

    # it also removes finance viewers and checklist templates: an organisation admin's decision, not an HR admin's
    assert env.c.post("/hr/onboarding/settings/reset").status_code == 403
    from app.modules.employee.models import UserRole
    env.hr.role = UserRole.ADMIN
    try:
        out = _ok(env.c.post("/hr/onboarding/settings/reset"))
    finally:
        env.hr.role = UserRole.HR_ADMIN
    assert out["reset"] is True and out["removed"]["checklist_templates"] == 1
    settings = _ok(env.c.get("/hr/onboarding/settings"))
    assert settings["auto_template_ids"] == [] and settings["required_document_categories"] == ["id_proof", "bank_details"]
    assert settings["welcome_message"] == WM.DEFAULT_WELCOME_MESSAGE
    assert env.db.get(OnboardingNewHire, hire["id"]) is not None
    assert env.db.get(OnboardingChecklist, tpl["id"]).is_deleted is True
    keys = {k for (k,) in env.db.query(OrganizationConfig.key).filter(OrganizationConfig.organization_id == 1).all()}
    assert "company_profile.config" not in keys and "onboarding_package.starter" in keys



# ── a revoked or expired link stays dead; forced completion is explained ──────────────────────────────────────────────────

def test_a_revoked_link_is_never_sent_again_until_hr_sends_a_new_one(env):
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire
    _setup_template_and_settings(env)
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "R M", "email": "r@mail.com", "position": "Designer"}))
    row = env.db.get(OnboardingNewHire, hire["id"])
    onboarding_flow.revoke_portal_link(env.db, row)
    before = len(env.sent)
    assert onboarding_flow.current_portal_url(env.db, row) is None
    assert onboarding_flow.notify_document_request(env.db, row, [{"category": "id_proof", "label": "ID"}]) is False
    assert onboarding_flow.run_document_reminders(env.db, today=date.today() + timedelta(days=3)) == 0
    assert len(env.sent) == before and row.portal_token_hash is None          # nothing went out, no working link
    onboarding_flow.issue_portal_link(env.db, row, send=False)                 # HR sends a new link: revocation ends
    assert onboarding_flow.current_portal_url(env.db, row)


def test_an_expired_link_is_not_renewed_by_a_reminder_and_hr_is_told_once(env, monkeypatch):
    from datetime import datetime
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire
    told = []
    monkeypatch.setattr("app.modules.super_admin.admin_notifications.notify_org_admins", lambda db, **kw: told.append(kw))
    _setup_template_and_settings(env)
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "R M", "email": "r@mail.com", "position": "Designer"}))
    row = env.db.get(OnboardingNewHire, hire["id"])
    old_hash = row.portal_token_hash
    row.portal_expires_at = datetime.utcnow() - timedelta(days=1)
    env.db.commit()
    before = len(env.sent)
    docs = [{"category": "id_proof", "label": "ID"}]
    assert onboarding_flow.notify_document_request(env.db, row, docs, is_reminder=True) is False
    assert onboarding_flow.notify_document_request(env.db, row, docs, is_reminder=True) is False
    assert len(env.sent) == before and row.portal_token_hash == old_hash      # no silent new link
    assert [t["title"] for t in told] == ["Pre-onboarding link expired"]       # once per expired link
    assert onboarding_flow.notify_document_request(env.db, row, docs) is True  # HR's own request does renew it
    assert row.portal_token_hash != old_hash


def test_force_complete_needs_a_reason_and_is_recorded(env):
    from app.modules.hr.models import OnboardingActivity
    _setup_template_and_settings(env)
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "R M", "email": "r@mail.com", "position": "Designer"}))
    for status in ("pre_joining", "in_progress"):
        env.c.put(f"/hr/onboarding/new-hires/{hire['id']}", json={"status": status})
    url = f"/hr/onboarding/new-hires/{hire['id']}"
    assert env.c.put(url, json={"status": "completed"}).status_code == 400                       # open items
    r = env.c.put(url, json={"status": "completed", "force_complete": True})
    assert r.status_code == 422 and "FORCE_REASON_REQUIRED" in r.text
    _ok(env.c.put(url, json={"status": "completed", "force_complete": True, "force_reason": "Starts Monday; documents follow"}))
    acts = env.db.query(OnboardingActivity).filter(OnboardingActivity.onboarding_new_hire_id == hire["id"]).all()
    forced = [a for a in acts if a.action == "Onboarding completed with open items"]
    assert forced and "Starts Monday; documents follow" in forced[0].description
