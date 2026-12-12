"""HR Admin BUG-18: a role read from the documents without a title ("[Role]" → id "role") never makes Apply fail with
"Give the role a title. (title: Required.)". A readable id becomes the title; a generic one is asked for on the review page,
and the typed title is used by Apply."""
from datetime import datetime

import pytest

from app.modules.hr import docs_setup as DS
from app.modules.hr import onboarding_profiles as PR
from app.modules.hr.docs_setup_models import DocsSetupFile, DocsSetupProposal, DocsSetupSession


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "ONBOARDING_DOCS_SETUP", True)
    monkeypatch.setattr(settings, "ONBOARDING_DOCS_SETUP_ORGS", "")
    DS._RATE.clear()


def _review_session(world, role_keys):
    r = world.post("a_admin", "/hr/onboarding/docs-setup/sessions")
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    s = world.db.get(DocsSetupSession, sid)
    s.status = "review"
    for key, value in role_keys:
        world.db.add(DocsSetupProposal(session_id=sid, organization_id=s.organization_id, target="role_profile", target_key=key,
                                       label=key, proposed_value=value, final_value=value, confidence=0.9, sources=[],
                                       origin="ai", decision="accepted", decided_at=datetime.utcnow()))
    world.db.commit()
    return sid


def _apply(world, sid, key, body=None):
    return world.post("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/apply", headers={"Idempotency-Key": key}, json=body)


def test_titles_come_from_readable_ids_and_generic_ids_are_not_guessed():
    assert DS.role_title_from_slug("ui-developer") == "UI Developer"
    assert DS.role_title_from_slug("software-tester") == "Software Tester"
    for generic in ("role", "role-slug", "role-2", "position", "job-title", ""):
        assert DS.role_title_from_slug(generic) == ""
    assert DS.check_role_title("  Software   Tester ") == ("Software Tester", "")
    assert DS.check_role_title("1234")[1] and DS.check_role_title("x")[1]


def test_a_role_without_a_title_is_asked_for_before_anything_changes(world):
    sid = _review_session(world, [("<role-slug>.about", "Tests the product before release.")])
    res = world.get("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/summary")
    assert res.status_code == 200, res.text
    summary = res.json()
    assert [r["slug"] for r in summary["roles_needing_title"]] == ["role"]
    assert summary["roles_needing_title"][0]["fields"] == ["About the role"]

    r = _apply(world, sid, "k1")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "ROLE_TITLE_REQUIRED" and detail["roles"][0]["slug"] == "role"
    assert "needs a title" in detail["message"] and "title:" not in detail["message"] and "step 3" not in detail["message"]
    world.db.expire_all()
    assert world.db.get(DocsSetupSession, sid).status == "review"
    assert PR.role_profiles(world.db, 1) == [] or all(p.get("slug") != "role" for p in PR.role_profiles(world.db, 1))

    bad = _apply(world, sid, "k2", {"role_titles": {"role": "12"}})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "ROLE_TITLE_INVALID"

    ok = _apply(world, sid, "k3", {"role_titles": {"role": "Software Tester"}})
    assert ok.status_code == 200, ok.text
    world.db.expire_all()
    role = next(p for p in PR.role_profiles(world.db, 1) if p.get("slug") == "role")
    assert role["title"] == "Software Tester" and role.get("about")


def test_a_readable_role_id_is_applied_with_its_own_title(world):
    sid = _review_session(world, [("UI Developer.about", "Builds the screens.")])
    res = world.get("a_admin", f"/hr/onboarding/docs-setup/sessions/{sid}/summary")
    assert res.status_code == 200, res.text
    summary = res.json()
    assert summary["roles_needing_title"] == []
    r = _apply(world, sid, "k4")
    assert r.status_code == 200, r.text
    world.db.expire_all()
    role = next(p for p in PR.role_profiles(world.db, 1) if p.get("slug") == "ui-developer")
    assert role["title"] == "UI Developer"
