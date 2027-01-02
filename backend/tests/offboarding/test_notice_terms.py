"""Which notice applies when someone leaves: their record, their accepted offer, the company's rules (category, legal entity,
location), then the offboarding default."""
from types import SimpleNamespace

import pytest

from app.modules.employee.models import EmploymentType
from app.modules.hr import company_profile as CP
from app.modules.hr import onboarding_profiles as PR
from app.modules.hr.offboarding import service as svc


def _rule(etype="all", value=30, unit="calendar_days", stage="any", **place):
    return {"employee_type": etype, "applies_when": stage, "value": value, "unit": unit, "active": True, **place}


def _save(api, rules):
    actor = SimpleNamespace(id=api.people["hr"].id, organization_id=1)
    CP.save_profile(api.db, actor, {"notice_rules": rules})


def _profile(api, slug, **data):
    PR.save_engagement(api.db, SimpleNamespace(id=api.people["hr"].id, organization_id=1), slug, data)


def _types(api, *rows):
    actor = SimpleNamespace(id=api.people["hr"].id, organization_id=1)
    CP.save_profile(api.db, actor, {"employment_types": [{"id": i, "name": n, "basis": b, "active": True} for i, n, b in rows]})


FULL, PART = ("et_full_time", "Full-time employees", "full_time"), ("et_part_time", "Part-time employees", "part_time")
DIRECTOR = ("et_c_director", "Board members", "full_time")


def _notice(api):
    api.db.refresh(api.people["emp"])
    n = svc.notice_for_employee(api.db, api.people["emp"])
    return n["value"], n["unit"], n["source"]


def _entity(api, name, **kw):
    from app.modules.doc_templates.models import EmployerEntity
    e = EmployerEntity(organization_id=kw.pop("organization_id", 1), legal_name=name, country="IN", status="active", **kw)
    api.db.add(e)
    api.db.commit()
    return e


def _accepted_offer(api, **offer):
    from app.modules.hr.models import OfferStatus, OnboardingNewHire, RecruitmentCandidate, RecruitmentOffer
    emp = api.people["emp"]
    hire = OnboardingNewHire(organization_id=1, candidate_name="E", email=emp.email, position="Analyst", employee_id=emp.id)
    api.db.add(hire)
    api.db.flush()
    cand = RecruitmentCandidate(organization_id=1, name="E", email=emp.email, position="Analyst", onboarding_new_hire_id=hire.id)
    api.db.add(cand)
    api.db.flush()
    o = RecruitmentOffer(organization_id=1, candidate_id=cand.id, candidate_name="E", position="Analyst", status=OfferStatus.ACCEPTED, **offer)
    api.db.add(o)
    api.db.commit()
    return o


def test_the_order_is_record_then_offer_then_rule_then_default(api):
    assert _notice(api) == (30, "calendar_days", "default")
    _save(api, [_rule(value=20)])
    assert _notice(api) == (20, "calendar_days", "rule")
    _accepted_offer(api, notice_period_days=45)
    assert _notice(api) == (45, "calendar_days", "offer")
    emp = api.people["emp"]
    emp.notice_period_value, emp.notice_period_unit = 2, "months"
    api.db.commit()
    assert _notice(api) == (2, "months", "employee")
    emp.notice_period_value = 0                              # no notice is an agreed term, not a blank
    api.db.commit()
    assert _notice(api) == (0, "months", "employee")


def test_an_employment_type_rule_reaches_the_exit(api):
    _types(api, FULL, PART)
    emp = api.people["emp"]
    _save(api, [_rule(value=20), _rule("et_full_time", 60), _rule("et_part_time", 10)])
    assert _notice(api)[0] == 60                             # the only type that counts as full-time
    emp.employment_type = EmploymentType.PART_TIME
    api.db.commit()
    assert _notice(api)[0] == 10
    emp.employment_type = EmploymentType.FULL_TIME
    _types(api, FULL, PART, DIRECTOR)                        # two full-time types now: nobody is guessed into one
    assert _notice(api)[0] == 20
    _save(api, [_rule(value=20), _rule("et_full_time", 60), _rule("et_c_director", 6, "months")])
    emp.employment_type_key = "et_c_director"
    api.db.commit()
    assert _notice(api) == (6, "months", "rule")


def test_the_most_specific_place_wins_and_unknown_places_never_match(api):
    uk, home = _entity(api, "Acme UK Ltd"), _entity(api, "Acme India Ltd", is_default=True)
    _save(api, [_rule(value=30), _rule(value=31, country="in"), _rule(value=32, country="IN", region="karnataka"),
                _rule(value=33, entity_id=uk.id)])
    emp = api.people["emp"]
    emp.work_country = emp.work_region = emp.employing_entity_id = None
    api.db.commit()
    n = svc.notice_for_employee(api.db, emp)
    assert n["value"] == 30 and "No work country" in n["warnings"][0]
    for country, region, entity, want in (("GB", None, None, 30), ("IN", None, None, 31), ("IN", "Karnataka", home.id, 32),
                                          ("IN", "Karnataka", uk.id, 33)):
        emp.work_country, emp.work_region, emp.employing_entity_id = country, region, entity
        api.db.commit()
        assert _notice(api)[0] == want, (country, region, entity)
    # no legal entity on the record means the default one
    _save(api, [_rule(value=30), _rule(value=40, entity_id=home.id)])
    emp.employing_entity_id = None
    api.db.commit()
    assert _notice(api)[0] == 40


def test_the_employee_type_wins_over_the_place():
    p = {"notice_rules": [_rule(value=30, country="GB"), _rule("director", 90)]}
    assert CP.notice_for(p, "director", {"country": "GB"})["after"] == (90, "calendar_days")
    assert CP.notice_for(p, "other", {"country": "GB"})["after"] == (30, "calendar_days")
    # a director rule only for India does not apply in the UK: the all-employees rule does
    p = {"notice_rules": [_rule(value=30), _rule("director", 90, country="IN")]}
    assert CP.notice_for(p, "director", {"country": "GB"})["after"] == (30, "calendar_days")


def test_a_rule_for_one_place_never_becomes_everyones_notice(api):
    _save(api, [_rule(value=90, country="GB")])
    assert CP.get_profile(api.db, 1)["notice_period_value"] is None
    assert _notice(api) == (30, "calendar_days", "default")


@pytest.mark.parametrize("place, message", [({"country": "ZZ"}, "country"), ({"region": "Karnataka"}, "country"),
                                            ({"country": "IN", "region": "Texas"}, "not a region")])
def test_bad_places_are_named(place, message):
    errors = {}
    CP._clean("notice_rules", [_rule(**place)], errors)
    assert message in errors["notice_rules"]


def test_duplicates_are_judged_per_place_and_entities_must_be_ours(api):
    from fastapi import HTTPException
    errors = {}
    CP._clean("notice_rules", [_rule(), _rule(country="GB"), _rule(country="IN")], errors)
    assert errors == {}
    CP._clean("notice_rules", [_rule(country="GB"), _rule(country="gb")], errors)
    assert "already an active rule" in errors["notice_rules"]
    other = _entity(api, "Someone Else Ltd", organization_id=2)
    with pytest.raises(HTTPException) as e:
        _save(api, [_rule(), _rule(entity_id=other.id)])
    assert "legal entity" in e.value.detail["errors"]["notice_rules"]


def test_hr_sets_the_notice_on_the_record_and_it_is_kept_in_the_history(api):
    from app.modules.doc_templates import entities
    from app.modules.hr.models import EmployeeHistory
    _types(api, FULL)
    emp = api.people["emp"]
    out = entities.update_jurisdiction(api.db, api.people["hr"], emp, {"notice_period_value": 3, "notice_period_unit": "months",
                                                                       "employment_type_key": "et_full_time", "change_reason": "Promotion"})
    assert out["effective_notice"]["label"] == "3 months" and out["effective_notice"]["source"] == "employee"
    fields = {h.field_name for h in api.db.query(EmployeeHistory).filter_by(employee_id=emp.id)}
    assert {"notice_period_value", "notice_period_unit", "employment_type_key"} <= fields
    out = entities.update_jurisdiction(api.db, api.people["hr"], emp, {"notice_period_value": None})
    assert out["notice_period_unit"] is None and out["effective_notice"]["source"] == "default"


def test_the_accepted_offer_fills_the_new_employee_record_and_hrs_edit_survives_completion(api):
    from app.modules.doc_templates import entities
    from app.modules.hr import service as HS
    from app.modules.hr.models import OfferStatus, OnboardingNewHire, RecruitmentCandidate, RecruitmentOffer
    _profile(api, "director", name="Director")
    hire = OnboardingNewHire(organization_id=1, candidate_name="Nia New", email="nia.new@example.com", position="Analyst")
    api.db.add(hire)
    api.db.flush()
    cand = RecruitmentCandidate(organization_id=1, name="Nia New", email=hire.email, position="Analyst", onboarding_new_hire_id=hire.id)
    api.db.add(cand)
    api.db.flush()
    api.db.add(RecruitmentOffer(organization_id=1, candidate_id=cand.id, candidate_name="Nia New", position="Analyst",
                                status=OfferStatus.ACCEPTED, notice_period_days=60, engagement_profile_slug="director"))
    api.db.commit()
    emp = HS.create_pending_employee_for_hire(api.db, hire, 1)
    assert (emp.notice_period_value, emp.notice_period_unit, emp.engagement_profile_slug) == (60, "calendar_days", "director")
    entities.update_jurisdiction(api.db, api.people["hr"], emp, {"notice_period_value": 75})
    done, _ = HS._create_employee_from_onboarding(api.db, hire, 1)
    assert done.id == emp.id and done.notice_period_value == 75
