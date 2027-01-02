"""The organisation's own employment types: what can be saved, who a type's notice rule covers, and how an organisation from
before the list gets its first types without anybody's notice period changing."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.employee.models import Employee, EmploymentType
from app.modules.hr import company_profile as CP
from app.modules.hr import employment_types as ET
from app.modules.hr import onboarding_profiles as PR
from app.modules.hr.models import OnboardingNewHire, OrganizationConfig
from app.modules.hr.offboarding import service as svc

URL = "/hr/onboarding/company-profile"


def _t(type_id, name, basis, active=True):
    return {"id": type_id, "name": name, "basis": basis, "active": active}


FULL, PART = _t("et_full_time", "Full-time employees", "full_time"), _t("et_part_time", "Part-time employees", "part_time")
TEMP = _t("et_temporary", "Temporary employees", "contract")


def _rule(who="all", value=30, stage="any", **kw):
    return {"employee_type": who, "applies_when": stage, "value": value, "unit": "calendar_days", "active": True, **kw}


def _actor(api, org=1):
    return SimpleNamespace(id=api.people["hr" if org == 1 else "other"].id, organization_id=org)


def _save(api, org=1, **data):
    return CP.save_profile(api.db, _actor(api, org), data)


def _error(api, **data):
    with pytest.raises(HTTPException) as e:
        _save(api, **data)
    return e.value.detail["errors"]


def _notice(api, who="emp"):
    api.db.refresh(api.people[who])
    return svc.notice_for_employee(api.db, api.people[who])["value"]


def _before_the_list(api, profiles, rules):
    """An organisation as it is stored today: engagement profiles, and rules written for their slugs."""
    api.db.query(OrganizationConfig).filter_by(organization_id=1).delete()
    api.db.add_all([
        OrganizationConfig(organization_id=1, key=CP.PROFILE_KEY, value=json.dumps({"legal_name": "Org1 Ltd", "notice_rules": rules})),
        OrganizationConfig(organization_id=1, key=PR.PROFILES_KEY, value=json.dumps({"engagement_profiles": profiles}))])
    api.db.commit()


FT_PROFILE = {"slug": "full-time-permanent", "name": "Full-time permanent employee", "category": "full_time_permanent",
              "employment_type": "Full-time, permanent"}
JANE = {"slug": "jane-hr", "name": "Jane HR", "employment_type": ""}


# ── the list ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_page_offers_the_types_and_a_new_one_can_be_used_by_a_rule_in_the_same_save(api):
    api.as_("hr")
    view = api.get(URL).json()
    assert view["profile"]["employment_types"] == []
    assert [s["name"] for s in view["employment_type_options"]["suggestions"]] == [
        "Full-time employees", "Part-time employees", "Fixed-term employees", "Contract employees", "Temporary employees", "Interns"]
    r = api.put(URL, json={"employment_types": [FULL, _t("et_c_ab12", "Seasonal staff", "contract")],
                           "notice_rules": [_rule(), _rule("et_c_ab12", 7)]})
    assert r.status_code == 200, r.text
    view = api.get(URL).json()
    assert [t["name"] for t in view["profile"]["employment_types"]] == ["Full-time employees", "Seasonal staff"]
    assert view["employment_type_options"]["usage"]["et_c_ab12"]["rules"] == 1


def test_each_organisation_has_its_own_types(api):
    _save(api, employment_types=[FULL])
    _save(api, org=2, employment_types=[TEMP])
    assert [t["id"] for t in ET.for_org(api.db, 1)] == ["et_full_time"] and [t["id"] for t in ET.for_org(api.db, 2)] == ["et_temporary"]
    assert "choose All employees" in _error(api, notice_rules=[_rule("et_temporary", 5)])["notice_rules"]
    with pytest.raises(HTTPException):
        ET.check_key(api.db, 1, "et_temporary")


def test_only_hr_manages_them(api):
    for who in ("mgr", "emp"):
        api.as_(who)
        assert api.put(URL, json={"employment_types": [FULL]}).status_code == 403


@pytest.mark.parametrize("rows, message", [
    ([_t("et_a", "", "full_time")], "enter a name"),
    ([_t("et_a", "Staff", "full_time"), _t("et_b", " staff ", "contract")], "two employment types"),
    ([_t("et_a", "All employees", "full_time")], "whole workforce"),
    ([_t("et_a", "Staff", "robot")], "counts as"),
    ([_t("jane-hr", "Staff", "full_time")], "could not be read"),
    ([_t("et_a", "x" * 61, "full_time")], "60 characters"),
    ([_t("et_a", "emp USER", "full_time")], "is a person's name"),
    ([_t("et_a", "Engineer", "full_time")], "job title"),
    ([_t("et_a", "HR Admin", "full_time")], "job title or role"),
])
def test_names_must_be_kinds_of_employment(api, rows, message):
    assert message in _error(api, employment_types=rows)["employment_types"]
    assert ET.for_org(api.db, 1) == [], "nothing is saved"


def test_a_type_named_like_a_kind_of_employment_is_fine_even_when_somebody_has_it_as_a_job_title(api):
    api.people["emp"].job_title = "Contractor"
    api.db.commit()
    _save(api, employment_types=[_t("et_a", "Contractor", "contract")])


def test_a_used_type_is_deactivated_not_removed_and_keeps_its_people_and_rule(api):
    _save(api, employment_types=[FULL, PART], notice_rules=[_rule(), _rule("et_full_time", 60)])
    api.people["emp"].employment_type_key = "et_full_time"
    api.db.commit()
    assert "1 employee record, 1 notice rule" in _error(api, employment_types=[PART])["employment_types"]
    assert "cannot change" in _error(api, employment_types=[{**FULL, "basis": "contract"}, PART])["employment_types"]
    _save(api, employment_types=[{**FULL, "name": "Permanent staff"}])           # unused one removed, used one renamed
    assert _notice(api) == 60 and svc.notice_for_employee(api.db, api.people["emp"])["source_label"].endswith("Permanent staff")
    _save(api, employment_types=[{**FULL, "active": False}])
    assert _notice(api) == 60, "people already on it keep their rule"
    _save(api, notice_rules=[_rule(), _rule("et_full_time", 45)])                # the saved rule can still be edited
    _save(api, notice_rules=[_rule()])
    assert "active employment types" in _error(api, notice_rules=[_rule(), _rule("et_full_time", 45)])["notice_rules"]


def test_a_rule_can_never_be_for_a_name_or_an_engagement_profile(api):
    PR.save_engagement(api.db, _actor(api), "jane-hr", {"name": "Jane HR"})
    for who in ("jane-hr", "standard-employee", "et_unknown", "Emp User"):
        assert "choose All employees" in _error(api, notice_rules=[_rule(who)])["notice_rules"]


# ── who a rule covers ────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_record_decides_then_the_only_matching_type_and_probation_is_a_stage(api):
    _save(api, employment_types=[FULL, PART, TEMP, _t("et_contract", "Contract employees", "contract")],
          notice_rules=[_rule(), _rule("et_full_time", 60, "post_probation"), _rule("et_full_time", 7, "probation"), _rule("et_temporary", 3)])
    emp = api.people["emp"]
    assert _notice(api) == 60
    emp.employment_type, emp.employment_type_key = EmploymentType.PROBATION, "et_full_time"
    api.db.commit()
    assert _notice(api) == 7
    emp.employment_type, emp.employment_type_key = EmploymentType.CONTRACT, None
    api.db.commit()
    n = svc.notice_for_employee(api.db, emp)
    assert n["value"] == 30 and "No single employment type fits" in n["warnings"][0]
    emp.employment_type_key = "et_temporary"
    api.db.commit()
    assert _notice(api) == 3
    emp.employment_type = EmploymentType.PART_TIME               # changed on another screen: the old choice no longer fits
    api.db.commit()
    assert _notice(api) == 30


def test_nobody_is_guessed_into_a_type_because_only_one_has_an_engagement_profile(api):
    """Two contract types, an engagement profile for one of them: a contract employee with nothing chosen is on neither."""
    from app.modules.hr import onboarding_package as P
    _save(api, employment_types=[TEMP, _t("et_fixed_term", "Fixed-term employees", "contract")], notice_rules=[_rule(), _rule("et_temporary", 3)])
    PR.add_for_types(api.db, _actor(api), ["et_temporary"])
    emp = api.people["emp"]
    emp.employment_type = EmploymentType.CONTRACT
    hire = OnboardingNewHire(organization_id=1, candidate_name="Ned New", email="ned.new@example.com", position="Analyst", employment_type="contract")
    api.db.add(hire)
    api.db.commit()
    assert _notice(api) == 30
    assert P.hire_terms(api.db, hire, None, CP.get_profile(api.db, 1))["type"] is None
    emp.engagement_profile_slug = "temporary-employees"          # agreed for this person
    api.db.commit()
    assert _notice(api) == 3


def test_choosing_a_type_on_the_record_is_checked_recorded_and_keeps_the_fixed_type_in_step(api):
    from app.modules.doc_templates import entities
    from app.modules.hr.models import EmployeeHistory
    _save(api, employment_types=[FULL, PART, {**TEMP, "active": False}])
    emp, hr = api.people["emp"], api.people["hr"]
    assert entities.serialize_jurisdiction(api.db, emp)["effective_employment_type"] == {
        "id": "et_full_time", "name": "Full-time employees", "source": "basis"}
    out = entities.update_jurisdiction(api.db, hr, emp, {"employment_type_key": "et_part_time", "change_reason": "Reduced hours"})
    assert out["effective_employment_type"]["source"] == "record" and emp.employment_type == EmploymentType.PART_TIME
    rows = {h.field_name: (h.old_value, h.new_value) for h in api.db.query(EmployeeHistory).filter_by(employee_id=emp.id)}
    assert rows == {"employment_type_key": (None, "Part-time employees"), "employment_type": ("full_time", "part_time")}
    for bad in ("et_temporary", "et_nope", "jane-hr"):
        with pytest.raises(HTTPException):
            entities.update_jurisdiction(api.db, hr, emp, {"employment_type_key": bad})


def test_offer_to_employee_keeps_the_type_and_documents_and_exit_agree(api):
    from app.modules.hr import onboarding_package as P
    from app.modules.hr import recruitment_service as RS
    from app.modules.hr import service as HS
    from app.modules.hr.models import OfferStatus, RecruitmentCandidate
    from app.modules.hr.schemas import OfferCreate, OfferUpdate
    _save(api, employment_types=[FULL, TEMP, _t("et_contract", "Contract employees", "contract")],
          notice_rules=[_rule(), _rule("et_temporary", 5)])
    cand = RecruitmentCandidate(organization_id=1, name="Nia New", email="nia.new@example.com", position="Analyst")
    api.db.add(cand)
    api.db.commit()
    offer = RS.create_offer(api.db, OfferCreate(candidate_id=cand.id, candidate_name="Nia New", position="Analyst", salary=1000,
                                                employment_type="full_time", employment_type_key="et_temporary"), 1, api.people["hr"])
    assert (offer.employment_type, offer.employment_type_key) == ("contract", "et_temporary")
    offer = RS.update_offer(api.db, offer.id, OfferUpdate(employment_type="full_time"), 1, api.people["hr"])
    assert offer.employment_type_key is None, "a contradicting fixed type drops the choice"
    offer = RS.update_offer(api.db, offer.id, OfferUpdate(employment_type_key="et_temporary"), 1, api.people["hr"])
    offer.status = OfferStatus.ACCEPTED
    hire = OnboardingNewHire(organization_id=1, candidate_name="Nia New", email=cand.email, position="Analyst",
                             employment_type=offer.employment_type, employment_type_key=offer.employment_type_key)
    api.db.add(hire)
    api.db.flush()
    cand.onboarding_new_hire_id = hire.id
    api.db.commit()
    profile = CP.get_profile(api.db, 1)
    eng, _ = P.engagement_with_source(api.db, hire)
    printed = P._employee_notice_text(profile, eng, P.notice_where(api.db, hire, offer), **P.notice_type_args(api.db, hire, offer, profile))
    emp = HS.create_pending_employee_for_hire(api.db, hire, 1)
    assert emp.employment_type_key == "et_temporary" and emp.employment_type == EmploymentType.CONTRACT
    assert printed.startswith("5 days") and svc.notice_for_employee(api.db, emp)["value"] == 5


def test_profiles_are_made_from_the_organisations_types(api):
    api.as_("hr")
    _save(api, employment_types=[FULL, TEMP, {**PART, "active": False}])
    url = "/hr/onboarding/profiles/for-employment-types"
    view = api.post(url, json={"employment_types": ["et_full_time", "et_temporary"]}).json()
    made = {p["slug"]: p for p in view["engagement_profiles"]}
    assert made["full-time-employees"]["employment_type_ref"]["id"] == "et_full_time"
    assert made["temporary-employees"]["remuneration_type"] == "salary" and PR.offer_employment_type(made["temporary-employees"]) == "contract"
    _save(api, employment_types=[FULL, TEMP, {**PART, "active": False}, _t("et_c_season", "Seasonal staff", "contract"),
                                 _t("et_c_consult", "Advisers", "freelance")])
    view = api.post(url, json={"employment_types": ["et_c_season", "et_c_consult"]}).json()
    made = {p["slug"]: (p["party_term"], p["remuneration_type"]) for p in view["engagement_profiles"]}
    assert made["seasonal-staff"] == ("Employee", "salary") and made["advisers"] == ("Contractor", "fee")
    again = api.post(url, json={"employment_types": ["et_full_time"]}).json()
    assert len(again["engagement_profiles"]) == len(view["engagement_profiles"])
    for bad in (["et_part_time"], ["astronaut"], []):
        assert api.post(url, json={"employment_types": bad}).status_code == 422


# ── organisations from before the list ───────────────────────────────────────────────────────────────────────────────

def test_a_clear_rule_moves_to_its_type_and_an_unclear_one_waits_for_hr(api):
    emp, emp2 = api.people["emp"], api.people["emp2"]
    emp2.engagement_profile_slug = "jane-hr"
    api.db.commit()
    _before_the_list(api, [FT_PROFILE, JANE], [_rule(value=20), _rule("full-time-permanent", 60), _rule("jane-hr", 45)])
    assert (_notice(api), _notice(api, "emp2")) == (60, 45)      # no list yet: as today
    CP.backfill_all(api.db)
    p = CP.get_profile(api.db, 1)
    assert [t["name"] for t in p["employment_types"]] == ["Full-time employees"]
    assert [r["employee_type"] for r in p["notice_rules"]] == ["all", "et_full_time", "jane-hr"]
    assert (_notice(api), _notice(api, "emp2")) == (60, 45)
    assert p["legal_name"] == "Org1 Ltd"
    stored = api.db.query(OrganizationConfig).filter_by(organization_id=1, key=CP.PROFILE_KEY).one().value
    CP.backfill_all(api.db)
    assert api.db.query(OrganizationConfig).filter_by(organization_id=1, key=CP.PROFILE_KEY).one().value == stored
    # other edits are not blocked by the waiting rule; HR then chooses a type for it
    _save(api, short_name="Org1", notice_rules=[*p["notice_rules"][:2], {**p["notice_rules"][2], "value": 50}])
    assert _notice(api, "emp2") == 50
    emp2.employment_type_key = "et_full_time"
    api.db.commit()
    assert _notice(api, "emp2") == 60, "a type chosen for the person wins over the old rule"


def test_a_rule_does_not_move_when_somebodys_notice_would_change(api):
    """People on the built-in profile are full-time too, but the old rule never covered them."""
    api.people["emp2"].engagement_profile_slug = PR.STANDARD_SLUG
    api.db.commit()
    _before_the_list(api, [FT_PROFILE], [_rule(value=20), _rule("full-time-permanent", 60)])
    before = (_notice(api), _notice(api, "emp2"))
    CP.backfill_all(api.db)
    assert before == (60, 20) == (_notice(api), _notice(api, "emp2"))
    assert [r["employee_type"] for r in CP.get_profile(api.db, 1)["notice_rules"]] == ["all", "full-time-permanent"]


def test_two_profiles_of_one_type_with_different_rules_both_wait(api):
    other = {**FT_PROFILE, "slug": "senior", "name": "Senior"}
    api.people["emp2"].engagement_profile_slug = "senior"
    api.people["emp"].engagement_profile_slug = "full-time-permanent"
    api.db.commit()
    _before_the_list(api, [FT_PROFILE, other], [_rule("full-time-permanent", 60), _rule("senior", 90)])
    CP.backfill_all(api.db)
    assert {r["employee_type"] for r in CP.get_profile(api.db, 1)["notice_rules"]} == {"full-time-permanent", "senior"}
    assert (_notice(api), _notice(api, "emp2")) == (60, 90)


def test_a_failed_set_up_changes_nothing_and_is_tried_again(api, monkeypatch):
    _before_the_list(api, [FT_PROFILE], [_rule("full-time-permanent", 60)])
    with monkeypatch.context() as m:
        m.setattr(ET, "_first_types", lambda *_: 1 / 0)
        CP.backfill_all(api.db)
        _save(api, short_name="Org1")
        assert _notice(api) == 60 and CP.get_profile(api.db, 1)["employment_types"] == []
    CP.backfill_all(api.db)
    assert [r["employee_type"] for r in CP.get_profile(api.db, 1)["notice_rules"]] == ["et_full_time"] and _notice(api) == 60


def test_employees_count_is_per_organisation(api):
    _save(api, employment_types=[FULL])
    _save(api, org=2, employment_types=[FULL])
    api.people["other"].employment_type_key = "et_full_time"
    api.db.commit()
    assert ET.usage(api.db, 1, CP.get_profile(api.db, 1))["et_full_time"]["employees"] == 0
    assert api.db.query(Employee).filter(Employee.employment_type_key.isnot(None)).count() == 1
    _save(api, employment_types=[])                              # another organisation's people never block this one
