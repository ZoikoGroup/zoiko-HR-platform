"""Job Requisitions QA: BUG-5 the list says who may approve (and why not), BUG-6 the requester is told in the app when it is
approved or rejected, BUG-7 the "Filled This Month" card has the requisitions it counts, BUG-8 a record that could not be made
is explained in plain words (no reason codes) next to the decision that was recorded."""
from app.modules.hr import recruitment_documents as RD


def _ok(r, *codes):
    assert r.status_code in (codes or (200, 201)), f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:400]}"
    return r.json()


def _req(world, who="a_hr", title="Backend Engineer"):
    world.department("Engineering")
    return _ok(world.post(who, "/hr/recruitment/requisitions", json={
        "title": title, "department": "Engineering", "location": "Hyderabad", "openings": 1, "priority": "high",
        "employment_type": "full_time", "currency": "INR", "status": "pending",
        "description": "Builds and runs the payroll APIs that thousands of employees rely on every month."}))


def _items(r):
    data = _ok(r)
    return data["items"] if isinstance(data, dict) else data


def test_bug5_the_list_says_who_may_approve_and_why_not(world):
    req = _req(world, who="a_admin")
    mine = next(r for r in _items(world.get("a_admin", "/hr/recruitment/requisitions")) if r["id"] == req["id"])
    assert mine["can_approve"] is False and mine["approve_blocked_reason"].startswith("You raised this requisition")
    other = next(r for r in _items(world.get("a_admin2", "/hr/recruitment/requisitions")) if r["id"] == req["id"])
    assert other["can_approve"] is True and not other["approve_blocked_reason"]
    one = _ok(world.get("a_admin", f"/hr/recruitment/requisitions/{req['id']}"))
    assert one["can_approve"] is False
    r = world.put("a_admin", f"/hr/recruitment/requisitions/{req['id']}/approve", json={"comment": "ok"})
    assert r.status_code == 403 and "another admin or HR admin must approve it" in r.text


def test_bug6_the_requester_is_told_in_the_app(world, monkeypatch):
    from app.modules.hr import hr_notifications
    sent = []
    monkeypatch.setattr(hr_notifications, "notify_employee",
                        lambda db, org, ids, event, **kw: sent.append((list(ids) if isinstance(ids, (list, tuple, set)) else [ids], event, kw)))
    approved = _req(world)
    _ok(world.put("a_admin", f"/hr/recruitment/requisitions/{approved['id']}/approve", json={"comment": "Budget agreed"}))
    rejected = _req(world, title="Frontend Engineer")
    _ok(world.put("a_admin", f"/hr/recruitment/requisitions/{rejected['id']}/reject", json={"comment": "No budget this quarter"}))
    events = [(ids, ev, kw) for ids, ev, kw in sent if ev.startswith("requisition.")]
    assert [ev for _, ev, _ in events] == ["requisition.approved", "requisition.rejected"]
    hr = world.u["a_hr"].id
    assert all(ids == [hr] for ids, _, _ in events), "the person who raised it"
    assert "was approved by Avery Admin" in events[0][2]["message"] and events[0][2]["link"].endswith(f"?open={approved['id']}")
    assert "No budget this quarter" in events[1][2]["message"]


def test_bug8_a_missing_record_is_explained_in_plain_words_with_the_decision(world):
    req = _req(world)
    _ok(world.put("a_admin", f"/hr/recruitment/requisitions/{req['id']}/approve", json={"comment": "Budget agreed"}))
    out = _ok(world.get("a_admin", f"/hr/recruitment/requisitions/{req['id']}/authorization"))
    assert out["decision"]["decided_by_name"] == "Avery Admin" and out["decision"]["comment"] == "Budget agreed"
    for item in out["blocked"]:
        assert "NO_" not in item["message"] and "HR-HIR" not in item["message"]
        assert "The approval itself is recorded on the requisition." in item["message"]


def test_bug8_plain_words_for_each_reason_code():
    b = RD.plain_block(["HR-HIR-001: NO_ACTIVE_VARIANT"], "hiring authorization record")
    assert b["message"].startswith("The hiring authorization record template is not released") and b["fix"]["href"].endswith("jurisdiction-packs")
    assert RD.plain_block(["HR-HIR-001: NO_EMPLOYER_ENTITY"], "x")["fix"]["label"] == "Open Company Profile"
    unknown = RD.plain_block(["SOMETHING_NEW"], "hiring authorization record")
    assert unknown["fix"] is None and "could not be made yet" in unknown["message"]


def test_bug7_filled_this_month_lists_the_requisitions_it_counts(world):
    from datetime import datetime
    from app.modules.hr.models import RecruitmentCandidate
    req = _req(world)
    _ok(world.put("a_admin", f"/hr/recruitment/requisitions/{req['id']}/approve", json={"comment": "ok"}))
    cand = _ok(world.post("a_hr", "/hr/recruitment/candidates", json={"name": "Meera Joshi", "email": "meera.joshi@example.com",
                                                                       "position": "Backend Engineer", "requisition_id": req["id"]}))
    row = world.db.get(RecruitmentCandidate, cand["id"])
    row.status = "hired"
    if hasattr(row, "hired_at"):
        row.hired_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    world.db.commit()
    ins = _ok(world.get("a_admin", "/hr/recruitment/insights?section=requisitions"))
    assert req["id"] in ins["filled_this_month_ids"]


def test_bug8_the_record_is_made_after_approval_once_starters_may_be_released(world):
    from tests.doc_templates.test_dt_hire_to_employee_e2e import SETUP
    _ok(world.post("a_admin", "/hr/recruitment/offer-letter-setup", json={**SETUP(world), "all_countries": True}))  # standing attestation
    req = _req(world)
    _ok(world.put("a_admin", f"/hr/recruitment/requisitions/{req['id']}/approve", json={"comment": "Budget agreed"}))
    out = _ok(world.get("a_admin", f"/hr/recruitment/requisitions/{req['id']}/authorization"))
    assert [d["canonical_id"] for d in out["documents"]] == ["HR-HIR-001"], out["blocked"]
    assert out["blocked"] == []
