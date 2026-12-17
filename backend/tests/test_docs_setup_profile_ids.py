"""Onboarding QA BUG-32: profile ids taken from documents are made valid ("UI Developer" -> "ui-developer"), and a profile
that still cannot be saved is named in the Apply error instead of "Use a short id of lower-case letters…"."""
import pytest
from fastapi import HTTPException

from app.modules.hr import onboarding_profiles as PR
from app.modules.hr.docs_setup import _save_profile, profile_key, profile_slug


@pytest.mark.parametrize("raw,expected", [("UI Developer", "ui-developer"), ("ui_developer", "ui-developer"), ("<role-slug>", "role"),
                                          ("Sr. Engineer (Backend)", "sr-engineer-backend"), ("x", "role"), ("", "role"),
                                          ("employee", "employee"), ("A" * 80, "a" * 60)])
def test_profile_slugs_are_always_valid(raw, expected):
    slug = profile_slug(raw)
    assert slug == expected
    assert PR.SLUG.match(slug)


def test_profile_keys_keep_their_field():
    assert profile_key("role_profile", "UI Developer.title") == "ui-developer.title"
    assert profile_key("engagement_profile", "<x>.probation_months") == "employee.probation_months"
    assert profile_key("company_profile", "legal_name") == "legal_name"


def test_a_refused_profile_is_named_with_where_to_fix_it():
    def refuse(db, actor, slug, data):
        raise HTTPException(422, {"message": "Bad probation.", "errors": {"probation_months": "Use 0-24."}})
    with pytest.raises(HTTPException) as err:
        _save_profile(refuse, None, None, "ui-developer", {"title": "UI Developer"}, "Role profile")
    msg = err.value.detail["message"]
    assert "Role profile “UI Developer” could not be saved: Bad probation." in msg and "Review settings" in msg
    # BUG-18: no field codes, no "step 3"
    assert "probation_months:" not in msg and "step 3" not in msg


def test_a_field_only_refusal_reads_as_a_sentence():
    def refuse(db, actor, slug, data):
        raise HTTPException(422, {"errors": {"title": "Required."}})
    with pytest.raises(HTTPException) as err:
        _save_profile(refuse, None, None, "role", {}, "Role profile")
    msg = err.value.detail["message"]
    assert "the title required" in msg and "title:" not in msg


def test_the_id_rule_message_names_the_id():
    with pytest.raises(HTTPException) as err:
        PR._check_slug("UI Developer")
    assert "“UI Developer” is not a valid id" in err.value.detail["message"]
