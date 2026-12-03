"""QA BUG-31 (nobody reminds themselves; only people with something to upload or fix can be picked) and BUG-32 (ask one
employee for one document, with a message and a due date; the request shows in the list and closes on upload)."""
from app.modules.hr.documents.automation.models import DocumentTask
from app.modules.hr.documents.models import HrDocumentAuditLog
from test_docs_phase2_flows import _cat, _notified, _upload, api  # noqa: F401
from test_docs_phase4_employee_docs import _all_required


def _rows(api):
    return {r["name"]: r for r in api.get("/hr/documents/employees").json()["items"]}


def test_the_list_says_who_can_be_reminded_and_never_the_admin_themselves(api):
    _all_required(api, "emp")
    api.as_("hr")
    rows = _rows(api)
    assert rows["Hr User"]["is_me"] is True and rows["Hr User"]["can_remind"] is False and rows["Hr User"]["remind_blocked"] == "self"
    assert rows["Emp User"]["can_remind"] is False and rows["Emp User"]["remind_blocked"] == "nothing_to_fix"
    assert rows["Emp2 User"]["can_remind"] is True and rows["Emp2 User"]["remind_blocked"] is None


def test_a_reminder_to_yourself_is_refused_and_bulk_skips_you(api):
    api.as_("hr")
    me = api.people["hr"].id
    r = api.post(f"/hr/documents/employees/{me}/reminders", json={})
    assert r.status_code == 409 and r.json()["error"] == "DOC_REMIND_SELF"
    bulk = api.post("/hr/documents/reminders/bulk", json={"employee_ids": [me, api.people["emp2"].id]}).json()
    assert bulk["sent"] == 1 and bulk["skipped"] == 1 and bulk["skipped_why"]["self"] == 1
    assert "Reminder: documents to upload" not in _notified(api, "hr")


def test_request_a_missing_document_notifies_shows_in_the_list_and_closes_on_upload(api):
    cat = _cat(api, "bank_details")
    api.as_("admin")
    r = api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests",
                 json={"category_id": cat.id, "message": "Needed for payroll", "due_in_days": 3})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "upload_required" and body["status"] == "open" and body["due_at"]
    assert "Document requested" in _notified(api, "emp")
    row = _rows(api)["Emp User"]
    assert [(q["category"], q["state"]) for q in row["requests"]] == [("Bank Details", "waiting")]
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    asked = next(c for c in detail["categories"] if c["id"] == cat.id)["request"]
    assert asked["state"] == "waiting" and asked["message"] == "Needed for payroll"
    assert api.db.query(HrDocumentAuditLog).filter_by(action="document_requested").count() == 1
    again = api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests", json={"category_id": cat.id})
    assert again.status_code == 409 and again.json()["error"] == "DOC_ALREADY_REQUESTED"
    _upload(api, key="bank_details", name="bank.pdf")                    # the employee uploads it
    api.as_("admin")
    assert _rows(api)["Emp User"]["requests"] == []
    detail = api.get(f"/hr/documents/employees/{api.people['emp'].id}").json()
    assert next(c for c in detail["categories"] if c["id"] == cat.id)["request"]["state"] == "uploaded"


def test_request_a_new_copy_of_an_approved_document(api):
    _all_required(api, "emp")
    cat = _cat(api, "identity_proof")
    api.as_("admin")
    r = api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests", json={"category_id": cat.id, "message": "Photo is cut off"})
    assert r.status_code == 201 and r.json()["kind"] == "reupload"
    task = api.db.get(DocumentTask, r.json()["task_id"])
    assert task.source == "request" and task.employee_id == api.people["emp"].id


def test_requests_are_refused_when_they_make_no_sense(api):
    cat = _cat(api, "identity_proof")
    api.as_("hr")
    assert api.post(f"/hr/documents/employees/{api.people['hr'].id}/requests", json={"category_id": cat.id}).json()["error"] == "DOC_REQUEST_SELF"
    assert api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests", json={"category_id": cat.id, "due_in_days": 2}).status_code == 422
    assert api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests", json={"category_id": 999999}).status_code == 422
    _upload(api, key="identity_proof")                                    # a copy waits for review: decide on it instead
    api.as_("hr")
    assert api.post(f"/hr/documents/employees/{api.people['emp'].id}/requests", json={"category_id": cat.id}).json()["error"] == "DOC_PENDING_EXISTS"
    api.as_("emp")
    assert api.post(f"/hr/documents/employees/{api.people['emp2'].id}/requests", json={"category_id": cat.id}).status_code == 403
