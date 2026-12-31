"""An offer letter takes its signatory from the Company Profile: what is missing there is asked for there, and an unsent letter
is made again with it as soon as it is saved."""
import io

import docx
import pytest

from app.core.cache_middleware import _get_invalidation_prefixes
from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import AuthorisedSignatory, GeneratedDocument
from tests.doc_templates.p2_support import activate
from tests.doc_templates.test_dt_offer_letter_template import BASE, _upload
from tests.doc_templates.test_dt_recruitment import _candidate, _offer

KEYS = {"employer.signatory_name", "employer.signatory_title"}
PROFILE = "/hr/onboarding/company-profile"


def _letter() -> bytes:
    d = docx.Document()
    for t in ("OFFER OF EMPLOYMENT", "Dear [Candidate Name],", "We are pleased to offer you the position of [Job Title].",
              "Sincerely,", "[Authorised Signatory Name]", "[Authorised Signatory Designation]"):
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _own_letter_offer(world):
    """Tenant A uses its own letter and has no authorised signatory record, only a Company Profile."""
    assert world.db.query(AuthorisedSignatory).filter_by(organization_id=1).count() == 0
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": True}).status_code == 200
    assert _upload(world, data=_letter(), name="Offer.docx").status_code == 200
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    activate(world.db, "HR-HIR-011")
    activate(world.db, "HR-HIR-019")
    return _offer(world, _candidate(world))


@pytest.fixture
def offer(world):
    return _own_letter_offer(world)


def _gaps(world, offer):
    r = world.get("a_hr", f"/hr/recruitment/offers/{offer['id']}/letter/readiness")
    assert r.status_code == 200, r.text
    return {g["key"]: g for g in r.json()["missing_details"]}


def _text(world, offer):
    letter = world.get("a_hr", f"/hr/recruitment/offers/{offer['id']}/document").json()["letter"]
    world.db.expire_all()
    doc = world.db.get(GeneratedDocument, letter["id"])
    return " ".join(renderer.pdf_text(storage.get_store().get(doc.pdf_path)).split())


def test_a_missing_signatory_is_asked_for_in_the_company_profile_and_then_printed(world, offer):
    gaps = _gaps(world, offer)
    assert KEYS <= set(gaps), gaps
    for key in KEYS:
        gap = gaps[key]
        assert gap["where"] == "Company Profile" and gap["action"] is None
        assert gap["href"] == f"/zoiko-hr/onboarding/settings#cp-{key.split('.')[1]}", "opens the field itself"

    r = world.put("a_admin", PROFILE, json={"signatory_name": "Morgan Signer", "signatory_title": "Head of People"})
    assert r.status_code == 200, r.text
    assert not KEYS & set(_gaps(world, offer))
    text = _text(world, offer)
    assert "Morgan Signer" in text and "Head of People" in text and "[" not in text, text


def test_a_profile_filled_in_before_the_offer_is_used_without_asking(world):
    r = world.put("a_admin", PROFILE, json={"signatory_name": "Morgan Signer", "signatory_title": "Head of People"})
    assert r.status_code == 200, r.text
    offer = _own_letter_offer(world)
    assert not KEYS & set(_gaps(world, offer))
    assert "Morgan Signer" in _text(world, offer)


def test_saving_the_company_profile_drops_the_cached_offer_reads():
    assert "/hr/recruitment" in _get_invalidation_prefixes(PROFILE)
    assert "/hr/recruitment" in _get_invalidation_prefixes("/hr/onboarding/package/signature")
