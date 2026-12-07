"""Documents Phase 4: Admin → Employee Documents (read-only drill-down, completion, reminders, ZIP, category settings)
and the end of admin uploads on an employee's behalf."""
import io
import zipfile
from datetime import datetime, timedelta

import pytest

from app.modules.hr.documents.category_service import employee_category_by_key
from app.modules.hr.documents.models import HrDocumentAuditLog, HrDocumentReminder, HrDocumentReminderRequest
from test_docs_phase2_flows import _cat, _notified, _pdf, _upload, api  # noqa: F401


def _approve(api, body):
    api.as_("hr")
    api.post(f"/hr/documents/{body['id']}/decision/approve", json={})


def _all_required(api, who="emp"):
    for key, name in (("identity_proof", "p.pdf"), ("address_proof", "a.pdf"), ("education", "e.pdf"), ("bank_details", "b.pdf")):
        _approve(api, _upload(api, key=key, who=who, name=name).json())


def test_the_list_shows_completion_and_status(api):
    _all_required(api, "emp")
    _upload(api, who="emp2")
    api.as_("hr")
    page = api.get("/hr/documents/employees").json()
    rows = {r["name"]: r for r in page["items"]}
    assert rows["Emp User"]["completion"]["approved"] == rows["Emp User"]["completion"]["required"] == 4
    assert rows["Emp User"]["status"] == "complete" and rows["Emp User"]["completion"]["percent"] == 100
    assert rows["Emp2 User"]["status"] == "needs_review"
    assert rows["Mgr User"]["status"] == "pending" and rows["Mgr User"]["completion"]["approved"] == 0
    assert page["total"] == 5                                         # active people in organization 1, nobody from org 2
    counts = api.get("/hr/documents/employees/summary").json()
    assert counts["complete"] == 1 and counts["needs_review"] == 1


@pytest.mark.parametrize("params,names", [
    ({"search": "emp2"}, ["Emp2 User"]), ({"search": "C-1-hr"}, ["Hr User"]),
    ({"status": "complete"}, ["Emp User"]), ({"status": "needs_review"}, ["Emp2 User"]),
])
def test_search_and_status_filters(api, params, names):
    _all_required(api, "emp")
    _upload(api, who="emp2")
    api.as_("hr")
    assert [r["name"] for r in api.get("/hr/documents/employees", params=params).json()["items"]] == names


def test_drill_down_to_one_employee_and_one_container(api):
    body = _upload(api).json()
    api.as_("admin")
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    cats = {c["key"]: c for c in detail["categories"]}
    assert cats["identity_proof"]["status"] == "pending_approval" and cats["education"]["status"] == "not_uploaded"
    files = api.get(f"/hr/documents/employees/{api.people['emp'].id}/categories/{cats['identity_proof']['id']}/files").json()
    assert [f["id"] for f in files["files"]] == [body["id"]]
    assert api.get(f"/hr/documents/employees/{api.people['other'].id}").status_code == 404     # another organization


@pytest.mark.parametrize("who", ["emp", "mgr"])
def test_employee_documents_are_for_admins_only(api, who):
    api.as_(who)
    assert api.get("/hr/documents/employees").status_code == 403
    assert api.get(f"/hr/documents/employees/{api.people['emp2'].id}").status_code == 403
    assert api.post(f"/hr/documents/employees/{api.people['emp2'].id}/reminders", json={}).status_code == 403


def test_reminders_name_what_is_missing_and_wait_24_hours(api):
    api.as_("hr")
    r = api.post(f"/hr/documents/employees/{api.people['emp'].id}/reminders", json={"message": "Before Friday please"})
    assert r.status_code == 200 and sorted(r.json()["categories"]) == ["address_proof", "bank_details", "education", "identity_proof"]
    assert "Reminder: documents to upload" in _notified(api, "emp")
    again = api.post(f"/hr/documents/employees/{api.people['emp'].id}/reminders", json={})
    assert again.status_code == 429 and again.json()["error"] == "DOC_REMINDER_COOLDOWN"
    assert api.db.query(HrDocumentReminder).filter_by(employee_id=api.people["emp"].id, kind="upload_missing").count() == 1
    row = api.db.query(HrDocumentReminderRequest).filter_by(employee_id=api.people["emp"].id, status="sent").one()
    row.sent_at = datetime.utcnow() - timedelta(hours=25)
    api.db.commit()
    assert api.post(f"/hr/documents/employees/{api.people['emp'].id}/reminders", json={}).status_code == 200
    assert api.db.query(HrDocumentAuditLog).filter_by(action="reminder_sent").count() == 2


def test_bulk_reminders_skip_people_with_nothing_missing(api):
    _all_required(api, "emp")
    api.as_("hr")
    r = api.post("/hr/documents/reminders/bulk", json={"employee_ids": [api.people["emp"].id, api.people["emp2"].id]})
    assert {k: r.json()[k] for k in ("sent", "skipped", "scheduled")} == {"sent": 1, "skipped": 1, "scheduled": 0}
    assert r.json()["skipped_why"]["nothing_to_fix"] == 1


# ── QA R1-16: the cooldown is per person AND per document ────────────────────────────────────────────────────────────

def _remind(api, who="emp", **body):
    api.as_("hr")
    return api.post(f"/hr/documents/employees/{api.people[who].id}/reminders", json=body)


def test_the_cooldown_applies_per_document_not_per_person(api):
    education, identity = _cat(api, "education").id, _cat(api, "identity_proof").id
    assert _remind(api, category_ids=[education]).json()["categories"] == ["education"]
    # another document of the same person: not blocked by the reminder about Education
    assert _remind(api, category_ids=[identity]).json()["categories"] == ["identity_proof"]
    again = _remind(api, category_ids=[education])
    assert again.status_code == 429 and again.json()["error"] == "DOC_REMINDER_COOLDOWN" and "Education" in again.json()["message"]
    # "remind about everything missing" leaves out the documents still cooling down and sends the rest
    r = _remind(api).json()
    assert sorted(r["categories"]) == ["address_proof", "bank_details"]
    assert sorted(r["cooling_down"]) == ["education", "identity_proof"]
    # another person is not affected at all
    assert _remind(api, who="emp2", category_ids=[education]).status_code == 200
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    reminded = {c["key"]: c["reminded_at"] for c in detail["categories"]}
    assert reminded["education"] and reminded["identity_proof"] and reminded["payslips"] is None


# ── QA R1-15: a reminder sent at a chosen date and time ──────────────────────────────────────────────────────────────

def _iso(dt):
    return dt.replace(microsecond=0).isoformat() + "Z"


def test_a_scheduled_reminder_waits_for_its_time_and_is_sent_once(api):
    from app.modules.hr.documents.employee_docs_service import send_due_reminders
    when = datetime.utcnow() + timedelta(hours=3)
    r = _remind(api, scheduled_for=_iso(when), message="By Friday")
    assert r.status_code == 200 and r.json()["scheduled"] is True and r.json()["sent"] == 0
    assert "Reminder: documents to upload" not in _notified(api, "emp")
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    assert [x["id"] for x in detail["scheduled_reminders"]] == [r.json()["id"]]
    assert send_due_reminders(api.db, 1, datetime.utcnow()) == 0                    # not yet
    assert send_due_reminders(api.db, 1, when + timedelta(minutes=1)) == 1
    api.db.commit()
    assert "Reminder: documents to upload" in _notified(api, "emp")
    row = api.db.get(HrDocumentReminderRequest, r.json()["id"])
    assert row.status == "sent" and row.sent_at is not None and sorted(row.sent_category_ids)
    assert send_due_reminders(api.db, 1, when + timedelta(minutes=2)) == 0          # never twice
    assert api.db.query(HrDocumentAuditLog).filter_by(action="reminder_scheduled").count() == 1
    # the scheduled send started the per-document cooldown
    assert _remind(api).status_code == 429


def test_a_time_in_the_past_is_refused_and_an_empty_one_sends_now(api):
    past = _remind(api, scheduled_for=_iso(datetime.utcnow() - timedelta(hours=1)))
    assert past.status_code == 422 and "future" in past.json()["message"]
    assert _remind(api, scheduled_for=_iso(datetime.utcnow() + timedelta(days=400))).status_code == 422
    now = _remind(api, scheduled_for="")
    assert now.status_code == 200 and now.json()["sent"] == 1 and not now.json().get("scheduled")
    assert _remind(api, who="emp2", scheduled_for="not a date").status_code == 422


def test_a_scheduled_time_with_an_offset_is_stored_in_utc(api):
    from datetime import timezone as tz
    local = (datetime.now(tz(timedelta(hours=5, minutes=30))) + timedelta(hours=2)).replace(microsecond=0)
    r = _remind(api, scheduled_for=local.isoformat())
    row = api.db.get(HrDocumentReminderRequest, r.json()["id"])
    assert row.scheduled_for == local.astimezone(tz.utc).replace(tzinfo=None)


def test_a_scheduled_reminder_can_be_cancelled_and_is_then_never_sent(api):
    from app.modules.hr.documents.employee_docs_service import send_due_reminders
    when = datetime.utcnow() + timedelta(hours=1)
    rid = _remind(api, scheduled_for=_iso(when)).json()["id"]
    assert api.delete(f"/hr/documents/reminders/{rid}").json()["status"] == "cancelled"
    assert api.delete(f"/hr/documents/reminders/{rid}").status_code == 409
    assert send_due_reminders(api.db, 1, when + timedelta(minutes=5)) == 0
    assert "Reminder: documents to upload" not in _notified(api, "emp")
    api.as_("emp")
    assert api.delete(f"/hr/documents/reminders/{rid}").status_code == 403


def test_a_scheduled_reminder_for_someone_who_left_is_skipped(api):
    from app.modules.hr.documents.employee_docs_service import send_due_reminders
    when = datetime.utcnow() + timedelta(hours=1)
    rid = _remind(api, scheduled_for=_iso(when)).json()["id"]
    api.people["emp"].is_active = False
    api.db.commit()
    assert send_due_reminders(api.db, 1, when + timedelta(minutes=1)) == 0
    row = api.db.get(HrDocumentReminderRequest, rid)
    assert row.status == "skipped" and "no longer active" in row.detail


def test_bulk_reminders_can_be_scheduled(api):
    api.as_("hr")
    when = _iso(datetime.utcnow() + timedelta(hours=2))
    r = api.post("/hr/documents/reminders/bulk", json={"employee_ids": [api.people["emp"].id, api.people["emp2"].id],
                                                      "scheduled_for": when})
    assert {k: r.json()[k] for k in ("sent", "skipped", "scheduled")} == {"sent": 0, "skipped": 0, "scheduled": 2}
    past = api.post("/hr/documents/reminders/bulk", json={"employee_ids": [api.people["emp"].id],
                                                         "scheduled_for": _iso(datetime.utcnow() - timedelta(hours=2))})
    assert past.status_code == 422


def test_zip_export_holds_approved_files_by_category_and_is_audited(api):
    _approve(api, _upload(api).json())
    _upload(api, key="education", name="degree.pdf")                  # pending: not in an approved-only export
    api.as_("admin")
    r = api.get(f"/hr/documents/employees/{api.people['emp'].id}/export.zip")
    assert r.status_code == 200 and "Emp-User-documents.zip" in r.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == ["Identity Proof/passport.pdf"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).read(names[0]).startswith(b"%PDF")
    assert api.db.query(HrDocumentAuditLog).filter_by(action="exported", employee_id=api.people["emp"].id).count() == 1
    everything = api.get(f"/hr/documents/employees/{api.people['emp'].id}/export.zip", params={"approved_only": "false"})
    assert len(zipfile.ZipFile(io.BytesIO(everything.content)).namelist()) == 2


def test_category_settings(api):
    api.as_("hr")
    listing = api.get("/hr/documents/employee-categories").json()
    assert {c["key"] for c in listing["id_number_checks"]} >= {"in.aadhaar", "in.pan", "passport"}
    bank = next(c for c in listing["items"] if c["key"] == "bank_details")
    assert api.patch(f"/hr/documents/employee-categories/{bank['id']}", json={"is_required": False}).json()["is_required"] is False
    assert api.patch(f"/hr/documents/employee-categories/{bank['id']}", json={"id_number_field": "nope"}).status_code == 422
    assert api.patch(f"/hr/documents/employee-categories/{bank['id']}",
                     json={"escalation_ladder": [{"after_days": 3, "to": "assignee"}, {"after_days": 1, "to": "manager"}]}).status_code == 422
    assert api.delete(f"/hr/documents/employee-categories/{bank['id']}").status_code == 409            # built-in
    new = api.post("/hr/documents/employee-categories", json={"name": "Visa", "is_required": True, "requires_expiry": True}).json()
    assert new["key"] == "custom_visa" and new["uploader"] == "employee"
    _upload(api, key="custom_visa", name="visa.pdf", expiry_date="2031-01-01")
    api.as_("hr")
    assert api.delete(f"/hr/documents/employee-categories/{new['id']}").status_code == 204
    assert employee_category_by_key(api.db, 1, "custom_visa").is_active is False                       # held files: turned off


def test_category_settings_are_admin_only(api):
    api.as_("emp")
    assert api.post("/hr/documents/employee-categories", json={"name": "X"}).status_code == 403


# ── no more uploads on an employee's behalf ────────────────────────────────────────────────────────────────────────

def test_admins_cannot_upload_for_an_employee(api):
    api.as_("admin")
    files = {"file": ("p.pdf", _pdf(), "application/pdf")}
    r = api.post("/hr/documents/upload", data={"title": "Passport", "category": "employee", "employee_id": str(api.people["emp"].id)},
                 files=files)
    assert r.status_code == 403 and "My Files" in r.json()["detail"]
    r = api.post("/hr/documents/upload", data={"title": "Payslip", "category": "payslip"}, files={"file": ("p.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 403


def test_a_company_upload_joins_the_new_model_admin_only(api):
    api.as_("admin")
    r = api.post("/hr/documents/upload", data={"title": "Leave policy", "category": "company"},
                 files={"file": ("policy.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 201, r.text
    from app.modules.hr.documents.models import HrDocumentAccessRule
    from app.modules.hr.models import HrDocument
    doc = api.db.get(HrDocument, r.json()["id"])
    assert (doc.scope, doc.employee_id, doc.approved_version_id is not None) == ("company", None, True)
    rule = api.db.query(HrDocumentAccessRule).filter_by(target_type="document", target_id=doc.id).one()
    assert rule.visibility == "admin_only"
    api.as_("emp")
    assert api.get(f"/hr/documents/{doc.id}/file").status_code == 404      # not shared yet


def test_admins_cannot_replace_an_employees_file(api):
    body = _upload(api).json()
    api.as_("admin")
    r = api.post(f"/hr/documents/{body['id']}/versions", files={"file": ("p2.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 403


def test_rows_say_who_is_a_manager_and_who_is_an_employee(api):
    """BUG-3: the Role column tells managers, HR and admins apart from employees; someone with direct reports is a Manager."""
    api.people["emp2"].reporting_manager_id = api.people["emp"].id
    api.db.commit()
    api.as_("hr")
    rows = {r["name"]: r for r in api.get("/hr/documents/employees").json()["items"]}
    assert (rows["Mgr User"]["role"], rows["Mgr User"]["role_label"]) == ("manager", "Manager")
    assert (rows["Hr User"]["role"], rows["Hr User"]["role_label"]) == ("hr_admin", "HR Admin")
    assert (rows["Emp2 User"]["role"], rows["Emp2 User"]["role_label"]) == ("employee", "Employee")
    assert rows["Emp User"]["role_label"] == "Manager"                       # an employee others report to
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    assert detail["employee"]["role_label"] == "Manager"
    filtered = api.get("/hr/documents/employees", params={"status": "pending"}).json()["items"]
    assert all("role_label" in r for r in filtered)


def test_role_filter_lists_managers_and_employees_separately(api):
    """BUG-3: the Role filter shows managers, HR and admins apart from employees, and pages after filtering."""
    api.people["emp2"].reporting_manager_id = api.people["emp"].id
    api.db.commit()
    api.as_("hr")
    everyone = api.get("/hr/documents/employees").json()
    managers = api.get("/hr/documents/employees", params={"role_group": "managers"}).json()
    employees = api.get("/hr/documents/employees", params={"role_group": "employees"}).json()
    assert {r["role_group"] for r in managers["items"]} == {"managers"}
    assert {r["role_group"] for r in employees["items"]} == {"employees"}
    assert "Emp User" in {r["name"] for r in managers["items"]}            # has a direct report
    assert "Emp2 User" in {r["name"] for r in employees["items"]}
    assert managers["total"] + employees["total"] == everyone["total"]
    both = api.get("/hr/documents/employees", params={"role_group": "employees", "status": "pending"}).json()["items"]
    assert all(r["role_group"] == "employees" and r["status"] == "pending" for r in both)
    assert api.get("/hr/documents/employees", params={"role_group": "bosses"}).status_code == 422


def test_dashboard_cards_match_the_lists_they_open_and_owners_are_all_listed(api):
    """BUG-6/7: each dashboard card counts what the Approval Workflow shows for that status; the owner breakdown lists
    Employees, Managers, HR & Admins and Company every time, 0 included."""
    _approve(api, _upload(api, key="identity_proof", who="emp").json())
    _upload(api, key="address_proof", who="emp")
    _upload(api, key="education", who="mgr")
    api.as_("hr")
    stats = api.get("/hr/documents/dashboard/stats").json()
    cards = stats["cards"]
    listed = lambda **p: api.get("/hr/documents/approvals", params=p).json()["total"]   # noqa: E731
    assert cards["total"] == listed(tab="all") == 3
    assert cards["pending_review"] == listed(tab="pending") == 2
    assert cards["approved"] == listed(tab="all", status="approved") == 1
    assert cards["rejected"] == listed(tab="all", status="rejected") == 0
    assert cards["completion_rate"] == 33
    owners = {o["key"]: o["count"] for o in stats["by_owner"]}
    assert owners == {"employee": 2, "manager": 1, "hr_admin": 0, "company": 0}
