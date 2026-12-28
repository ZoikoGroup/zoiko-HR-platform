"""HR Admin bugs 24-27, 32, 33 and 35: details read from a CV, past start dates, probation, leave types, accepted offers."""
from datetime import date, timedelta

import pytest

from app.modules.hr import docs_terms as T
from app.modules.hr.cv_parser import parse_cv
from tests.test_onboarding_flow import _ok, env  # noqa: F401  (env is the fixture)


@pytest.mark.parametrize("line, years, months", [
    ("6 months of experience in manual testing", 0, 6), ("Experience: 1 year 6 months", 1, 6), ("5+ years of experience", 5, 0),
    ("Total experience: 2 years 3 months", 2, 3), ("6 months course in Java", None, None), ("Notice period: 2 months", None, None)])
def test_experience_is_read_in_years_and_months(line, years, months):
    out = parse_cv(f"Asha Rao\nasha@mail.com\n{line}".encode(), "cv.txt")
    assert (out["experience"], out["experience_months"]) == (years, months)


def test_a_country_label_is_not_a_place_and_the_phone_keeps_its_country_code():
    out = parse_cv(b"Asha Rao\nasha@mail.com\n+91 8186820135\nCountry: India", "cv.txt")
    assert out["location"] == "India" and out["phone"].replace(" ", "") == "+918186820135"


def test_a_candidate_keeps_years_and_months(env):  # noqa: F811
    c = _ok(env.c.post("/hr/recruitment/candidates", json={"name": "Asha Rao", "email": "asha@mail.com", "position": "Dev",
                                                         "experience": 0, "experience_months": 6}))
    assert (c["experience"], c["experience_months"]) == (0, 6)
    assert env.c.put(f"/hr/recruitment/candidates/{c['id']}", json={"experience_months": 12}).status_code == 422


def test_a_past_start_date_is_asked_about_before_the_link_is_sent(env):  # noqa: F811
    from app.modules.hr.models import OnboardingNewHire
    hire = _ok(env.c.post("/hr/onboarding/new-hires", json={"candidate_name": "Nina Rao", "email": "nina@mail.com", "position": "Dev",
        "department_id": 1, "joining_date": (date.today() + timedelta(days=14)).isoformat()}))
    url = f"/hr/onboarding/new-hires/{hire['id']}/portal-invite"
    _ok(env.c.post(url))
    assert [m for m in env.sent if m["template"] == "onboarding_invite.html"][-1]["ctx"]["joining_date_display"]
    env.db.get(OnboardingNewHire, hire["id"]).joining_date = date.today() - timedelta(days=5)
    env.db.commit()
    env.sent.clear()
    r = env.c.post(url)
    assert r.status_code == 409 and "has passed" in r.text and "start_date_passed" in r.text and not env.sent
    _ok(env.c.post(url + "?confirm_past_start=true"))
    ctx = [m for m in env.sent if m["template"] == "onboarding_invite.html"][-1]["ctx"]
    from app.services.email_service import render_email
    html = render_email("onboarding_invite.html", ctx, db=env.db).html
    assert ctx["start_passed"] and "before your start date" not in html and "Start date" not in html


@pytest.mark.parametrize("text, months", [
    ("Probation: 6 months. Notice period: 15 days during probation.", 6), ("Probation Policy", None),
    ("You have completed your 6 month probation and are confirmed.", 6), ("Effective from 01 January 2027", None),
    ("Notice during probation is 15 days.", None), ("Probation may be extended by 3 months.", None), ("Probation | 90 days", 3)])
def test_only_the_probation_length_is_read(text, months):
    assert T.probation_months(text) == months


def test_each_leave_type_is_its_own_value():
    text = ("Casual leave: 12 days per year. Sick leave: 10 days per year. Earned leave: 18 days per year. Up to 30 days can be "
            "carried forward. Maternity leave: 26 weeks. Casual leave of 3 days or more needs approval.")
    assert [(t["key"], t["value"]) for t in T.leave_types(text)] == [
        ("casual", "12 days per year"), ("sick", "10 days per year"), ("earned", "18 days per year"), ("maternity", "26 weeks")]
    assert T.clean_leave_amount("12") == ("12 days", None) and T.clean_leave_amount("many")[1]


def test_the_setup_status_names_who_accepted_until_they_are_onboarded(env):  # noqa: F811
    from app.modules.hr import onboarding_setup_check as SC
    from app.modules.hr.models import (
        OfferStatus, OnboardingNewHire, OnboardingStatus, RecruitmentCandidate, RecruitmentOffer)
    assert SC.accepted_offers(env.db, 1) == {"count": 0, "latest": None}
    hire = OnboardingNewHire(candidate_name="laxman", email="l@mail.com", position="Dev", organization_id=1, joining_date=date.today())
    env.db.add(hire)
    env.db.commit()
    cand = RecruitmentCandidate(name="laxman", email="l@mail.com", position="Dev", organization_id=1, onboarding_new_hire_id=hire.id)
    env.db.add(cand)
    env.db.commit()
    offer = RecruitmentOffer(candidate_id=cand.id, candidate_name="laxman", position="Dev", organization_id=1, status=OfferStatus.APPROVED)
    env.db.add(offer)
    env.db.commit()
    assert SC.accepted_offers(env.db, 1)["count"] == 0, "an approved offer is not an accepted one"
    offer.status = OfferStatus.ACCEPTED
    env.db.commit()
    assert SC.accepted_offers(env.db, 1) == {"count": 1, "latest": {"offer_id": offer.id, "name": "laxman"}}
    assert SC.accepted_offers(env.db, 2)["count"] == 0
    hire.status = OnboardingStatus.COMPLETED
    env.db.commit()
    assert SC.accepted_offers(env.db, 1)["count"] == 0
