"""QA BUG-27 (the dashboard's status breakdown matches the Recently Added list) and BUG-28 (an approved employee document
can have its approval revoked, or be deleted, with a reason and an audit row)."""
from app.modules.hr.models import HrDocument, HrDocumentVersion
from test_docs_phase2_flows import _upload, api  # noqa: F401  (fixture re-used)

REASON = {"reason_code": "wrong_document", "note": "This is a utility bill, not an identity proof"}


def _approved(api):
    doc = _upload(api).json()
    api.as_("hr")
    assert api.post(f"/hr/documents/{doc['id']}/decision/approve", json={}).status_code == 200
    return doc


def test_revoking_an_approval_makes_it_rejected_with_the_reason_and_audits_it(api, world):
    doc = _approved(api)
    api.as_("admin")
    r = api.post(f"/hr/documents/{doc['id']}/decision/revoke", json=REASON)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected" and r.json()["rejection_reason"] == REASON["note"]
    row = world.db.get(HrDocument, doc["id"])
    world.db.refresh(row)
    assert row.approved_version_id is None and str(getattr(row.status, "value", row.status)) == "rejected"
    audit = api.get("/hr/documents/audit", params={"action": ["approval_revoked"]}).json()["items"]
    assert len(audit) == 1 and audit[0]["after"]["note"] == REASON["note"] and audit[0]["actor"]["name"] == "Admin User"
    # the employee sees it needs a new copy, with the reason
    api.as_("emp")
    mine = api.get("/hr/me/documents").json()
    items = mine if isinstance(mine, list) else mine.get("items", [])
    assert any(i["id"] == doc["id"] and i["status"] == "rejected" for i in items)


def test_revoke_needs_a_reason_an_approved_copy_and_an_approver(api):
    pending = _upload(api).json()
    api.as_("hr")
    assert api.post(f"/hr/documents/{pending['id']}/decision/revoke", json=REASON).json()["error"] == "DOC_NOT_APPROVED"
    doc = _approved(api)
    api.as_("admin")
    assert api.post(f"/hr/documents/{doc['id']}/decision/revoke", json={"reason_code": "other", "note": "x"}).status_code == 422
    api.as_("emp")
    assert api.post(f"/hr/documents/{doc['id']}/decision/revoke", json=REASON).status_code == 403


def test_an_approved_document_can_be_deleted_with_a_reason_and_is_audited(api, world):
    doc = _approved(api)
    api.as_("admin")
    assert api.post(f"/hr/documents/{doc['id']}/remove", json={"reason_code": "duplicate", "note": "x"}).status_code == 422
    assert api.post(f"/hr/documents/{doc['id']}/remove", json={"reason_code": "bogus", "note": "Uploaded twice"}).status_code == 422
    r = api.post(f"/hr/documents/{doc['id']}/remove", json={"reason_code": "duplicate", "note": "Uploaded twice by mistake"})
    assert r.status_code == 200, r.text
    row = world.db.get(HrDocument, doc["id"])
    world.db.refresh(row)
    assert row.is_deleted is True
    audit = api.get("/hr/documents/audit", params={"action": ["deleted"]}).json()["items"]
    assert audit[0]["document_id"] == doc["id"] and audit[0]["after"]["note"] == "Uploaded twice by mistake"
    assert audit[0]["before"]["status"] == "approved"
    # gone from the lists
    assert all(i["document_id"] != doc["id"] for i in api.get("/hr/documents/approvals", params={"tab": "all"}).json()["items"])
    api.as_("emp")
    assert api.post(f"/hr/documents/{doc['id']}/remove", json={"reason_code": "duplicate", "note": "Uploaded twice"}).status_code == 403


def test_nobody_deletes_a_document_about_themselves(api):
    own = _upload(api, who="hr").json()
    api.as_("hr")
    assert api.post(f"/hr/documents/{own['id']}/remove", json={"reason_code": "duplicate", "note": "Uploaded twice"}).status_code == 409


def test_the_dashboard_lists_recent_documents_with_the_same_status_the_chart_counts(api, world):
    a = _approved(api)
    b = _upload(api, key="education", name="degree.pdf").json()
    api.as_("hr")
    api.post(f"/hr/documents/{a['id']}/request-reupload", json={"reason_code": "illegible", "note": "Too blurry to read"})
    stats = api.get("/hr/documents/dashboard/stats").json()
    recent = {d["id"]: d["status"] for d in stats["recent"]}
    assert recent[b["id"]] == "pending" and recent[a["id"]] in ("approved", "reupload_requested")
    cards = stats["cards"]
    counted = {"pending": cards["pending_review"], "approved": cards["approved"], "rejected": cards["rejected"],
               "reupload_requested": cards["reupload_requested"], "expired": cards["expired"]}
    for status in recent.values():                      # every status in the list is a slice of the chart
        assert counted[status] >= 1, (status, counted)
    assert sum(counted.values()) == cards["total"]
