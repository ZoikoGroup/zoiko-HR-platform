"""Onboarding Settings audit (2026-12-21): the problems found, each pinned by a test.

H1 a switched-off upload category stayed in "Documents requested": every automation save failed and starting a new hire's
   onboarding rolled back (no documents, no pre-onboarding link).
H2 a deleted checklist template stayed in "Assign automatically": every automation save failed.
H3 saving the terms card with every clause as loaded wiped wording saved since in Missing details (frontend sends only
   changes now; the server side of it is covered here: an empty clause still clears, an unsent one is kept).
M2 clause wording is an organisation admin's; finance viewers report who may change them.
M3 "Clear all details" is an organisation admin's and is recorded.
L1 the welcome preview says the real link lifetime.
L3 categories reorder in one save.
L5 a welcome preview does not empty the response cache.
"""
from datetime import date, timedelta

from app.modules.hr import onboarding_flow
from app.modules.hr.models import OnboardingChecklist, OnboardingDocument, OnboardingNewHire, OnboardingSettings

CATS = "/hr/onboarding/request-categories"
SETTINGS = "/hr/onboarding/settings"


def _cat_id(world, key):
    view = world.get("a_admin", CATS).json()
    return next(c["id"] for c in view["categories"] if c["key"] == key)


def _template(world, name="Day one"):
    t = OnboardingChecklist(organization_id=1, name=name, onboarding_new_hire_id=None, is_deleted=False)
    world.db.add(t)
    world.db.commit()
    return t


def _settings_row(world):
    world.db.expire_all()
    return world.db.query(OnboardingSettings).filter(OnboardingSettings.organization_id == 1).first()


# ── H1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_switched_off_category_leaves_documents_requested_and_saves_still_work(world):
    r = world.put("a_admin", SETTINGS, json={"required_document_categories": ["id_proof", "education_certificates"]})
    assert r.status_code == 200, r.text
    cid = _cat_id(world, "education_certificates")
    assert world.put("a_admin", f"{CATS}/{cid}", json={"active": False}).status_code == 200
    assert _settings_row(world).required_document_categories == ["id_proof"], "removed when it was switched off"
    # a page loaded before the switch still sends it: dropped quietly, the rest of the save goes through
    r = world.put("a_admin", SETTINGS, json={"required_document_categories": ["id_proof", "education_certificates"],
                                             "reminder_days": 5})
    assert r.status_code == 200, r.text
    assert r.json()["required_document_categories"] == ["id_proof"] and r.json()["reminder_days"] == 5
    # a key the organisation never had is still refused
    assert world.put("a_admin", SETTINGS, json={"required_document_categories": ["no_such_thing"]}).status_code == 400


def test_stale_settings_already_saved_are_cleaned_on_read_and_a_new_hire_still_gets_the_link(world, monkeypatch):
    world.put("a_admin", SETTINGS, json={"required_document_categories": ["id_proof", "bank_details"]})
    row = _settings_row(world)
    row.required_document_categories = ["id_proof", "bank_details", "gone_category"]   # left behind by an older version
    world.db.commit()
    sent = []
    monkeypatch.setattr(onboarding_flow, "issue_portal_link", lambda db, hire, send=True: sent.append(hire.id))
    hire = OnboardingNewHire(organization_id=1, candidate_name="Asha Rao", email="asha.rao@example.com", position="Analyst",
                             joining_date=date.today() + timedelta(days=10), status="offer_accepted", work_country="IN")
    world.db.add(hire)
    world.db.commit()
    onboarding_flow.start_onboarding(world.db, hire)
    cats = {d.category for d in world.db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id)}
    assert {"id_proof", "bank_details"} <= cats
    assert sent == [hire.id], "the pre-onboarding link still goes out"
    assert "gone_category" not in (_settings_row(world).required_document_categories or [])


def test_a_failing_document_request_does_not_stop_the_invite(world, monkeypatch):
    world.put("a_admin", SETTINGS, json={"required_document_categories": ["id_proof"], "auto_send_portal_invite": True})
    sent = []
    monkeypatch.setattr(onboarding_flow, "issue_portal_link", lambda db, hire, send=True: sent.append(hire.id))

    def boom(*a, **k):
        raise RuntimeError("storage down")

    monkeypatch.setattr(onboarding_flow, "request_documents", boom)
    hire = OnboardingNewHire(organization_id=1, candidate_name="Ben Ode", email="ben.ode@example.com", position="Analyst",
                             joining_date=date.today() + timedelta(days=10), status="offer_accepted", work_country="IN")
    world.db.add(hire)
    world.db.commit()
    onboarding_flow.start_onboarding(world.db, hire)
    assert sent == [hire.id]


# ── H2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_deleted_template_leaves_auto_assign_and_saves_still_work(world):
    keep, gone = _template(world, "Keep"), _template(world, "Gone")
    r = world.put("a_admin", SETTINGS, json={"auto_template_ids": [keep.id, gone.id]})
    assert r.status_code == 200, r.text
    from app.modules.hr import service
    service.delete_checklist(world.db, gone.id, 1)
    assert _settings_row(world).auto_template_ids == [keep.id]
    r = world.put("a_admin", SETTINGS, json={"auto_template_ids": [keep.id, gone.id], "reminder_days": 4})
    assert r.status_code == 200, r.text
    assert r.json()["auto_template_ids"] == [keep.id]
    assert world.put("a_admin", SETTINGS, json={"auto_template_ids": [999999]}).status_code == 400, "never existed: refused"


# ── H3 / M2: clause wording ────────────────────────────────────────────────────────────────────────────────────────────
def _clause_key():
    from app.modules.hr import onboarding_package_content as C
    return next(iter(C.CLAUSES))


def test_unsent_clauses_are_kept_and_only_org_admins_are_offered_the_pending_decision(world):
    key = _clause_key()
    r = world.put("a_admin", "/hr/onboarding/package/settings", json={"clauses": {key: {"text": "Counsel wording."}}})
    assert r.status_code == 200, r.text
    assert r.json()["can_decide_clauses"] is True
    # saving only the terms keeps the clause (the card no longer sends every clause as it was loaded)
    r = world.put("a_hr", "/hr/onboarding/package/settings", json={"response_days": 9})
    assert r.status_code == 200, r.text
    assert r.json()["can_decide_clauses"] is False, "an HR admin is not offered Approve (the server refuses it)"
    clause = next(c for c in r.json()["clauses"] if c["key"] == key)
    assert clause["text"] == "Counsel wording.", "a clause that was not sent is left alone"
    # clearing one on purpose still clears it
    r = world.put("a_admin", "/hr/onboarding/package/settings", json={"clauses": {key: {"text": ""}}})
    assert next(c for c in r.json()["clauses"] if c["key"] == key)["text"] in ("", None)


def test_finance_viewers_come_with_names_and_who_may_change_them(world):
    emp = world.u["a_emp"]
    r = world.put("a_admin", "/hr/onboarding/finance-viewers", json={"employee_ids": [emp.id]})
    assert r.status_code == 200, r.text
    body = world.get("a_hr", "/hr/onboarding/finance-viewers").json()
    assert body["employee_ids"] == [emp.id] and body["can_edit"] is False
    assert body["viewers"][0]["id"] == emp.id and body["viewers"][0]["name"]
    assert world.get("a_admin", "/hr/onboarding/finance-viewers").json()["can_edit"] is True
    assert world.put("a_hr", "/hr/onboarding/finance-viewers", json={"employee_ids": []}).status_code == 403


# ── M3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_clear_all_is_an_org_admins_and_is_recorded(world, monkeypatch):
    assert world.post("a_hr", f"{SETTINGS}/reset").status_code == 403
    recorded = []
    from app.modules.hr import onboarding_package_org as ORG
    monkeypatch.setattr(ORG, "audit", lambda db, actor, action, details: recorded.append(action))
    r = world.post("a_admin", f"{SETTINGS}/reset")
    assert r.status_code == 200, r.text
    assert "onboarding_settings_cleared" in recorded


# ── L1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_welcome_preview_says_the_real_link_lifetime(world):
    world.put("a_admin", SETTINGS, json={"portal_link_days": 14, "auto_send_portal_invite": True})
    r = world.post("a_admin", f"{SETTINGS}/welcome-preview", json={"welcome_message": ""})
    assert r.status_code == 200, r.text
    assert "14 days" in r.text and "30 days" not in r.text
    r = world.post("a_admin", f"{SETTINGS}/welcome-preview", json={"welcome_message": "", "portal_link_days": 21})
    assert "21 days" in r.text, "the value typed but not saved yet"


# ── L3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_categories_reorder_in_one_save(world):
    view = world.get("a_admin", CATS).json()
    ids = [c["id"] for c in view["categories"]]
    new = list(reversed(ids))
    r = world.put("a_admin", f"{CATS}/order", json={"ids": new})
    assert r.status_code == 200, r.text
    assert [c["id"] for c in r.json()["categories"]] == new
    assert world.put("a_admin", f"{CATS}/order", json={"ids": new[:-1]}).status_code == 422, "every category, once"
    assert world.put("b_admin", f"{CATS}/order", json={"ids": new}).status_code == 422, "another organisation's ids"


# ── L5 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_welcome_preview_does_not_empty_the_response_cache():
    from app.core import cache_middleware as CM
    assert CM._get_invalidation_prefixes("/hr/onboarding/settings/welcome-preview") == []
    assert CM._get_invalidation_prefixes("/hr/onboarding/settings/welcome-test") == []
    assert CM._get_invalidation_prefixes("/hr/onboarding/settings"), "a real save still invalidates"
