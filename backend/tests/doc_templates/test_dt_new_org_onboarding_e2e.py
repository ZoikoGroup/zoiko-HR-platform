"""A newly registered organisation, end to end: Onboarding Settings → offer → new hire → all 10 package documents sent →
the hire signs. The company's uploaded signature is on every document it signs before anything is sent, and the hire's own
signature and date are stamped in their cells of the document (never on a separate page)."""
import base64
import io
from datetime import date, timedelta

import fitz
import pytest

from app.modules.doc_templates.models import GeneratedDocument
from app.modules.employee.models import Employee
from app.modules.hr.models import OnboardingDocument, OnboardingNewHire, Organization, RecruitmentCandidate
from tests.doc_templates.p2_support import code
from tests.privacy.support import token_for

START = (date.today() + timedelta(days=30)).isoformat()


def _png(draw, w=300, h=90):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    draw(ImageDraw.Draw(im))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


SIG_ADMIN = _png(lambda d: d.line([(10, 70), (60, 20), (110, 65), (160, 15), (220, 60), (290, 30)], fill=(10, 20, 120, 255), width=4))
SIG_HIRE = _png(lambda d: d.line([(10, 40), (70, 75), (130, 15), (190, 70), (290, 25)], fill=(0, 0, 0, 255), width=4))


def _ok(r, *codes):
    assert r.status_code in (codes or (200, 201)), f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:500]}"
    return r.json() if r.headers.get("content-type", "").startswith("application/json") else r


def _sign(world, raw, name):
    view = _ok(world.client.get(f"/public/documents/sign/{raw}"))
    _ok(world.client.post(f"/public/documents/sign/{raw}/otp"))
    _ok(world.client.post(f"/public/documents/sign/{raw}/sign", json={
        "typed_name": name, "consent_version": view["consent"]["version"], "otp_code": code(world), "method": "DRAWN",
        "drawn_signature": "data:image/png;base64," + base64.b64encode(SIG_HIRE).decode()}))


@pytest.fixture
def org(world):
    from app.modules.employee import service as employee_service
    from app.modules.employee.schema import RegisterRequest
    reg = employee_service.register_enterprise(world.db, RegisterRequest(
        name="Ishaan Rao", email="ishaan.rao@blueheron.example.com", password="SecurePass123!", organization="Blue Heron Labs",
        plan_code="advanced", billing_cycle="monthly"))
    o = world.db.get(Organization, reg["organization_id"])
    o.country, o.currency = "India", "INR"
    world.db.commit()
    admin = world.db.query(Employee).filter_by(email="ishaan.rao@blueheron.example.com").one()
    h = token_for(admin)

    class API:
        id = o.id
        employee = admin
        get = staticmethod(lambda url: world.client.get(url, headers=h))
        post = staticmethod(lambda url, **kw: world.client.post(url, headers=h, **kw))
        put = staticmethod(lambda url, **kw: world.client.put(url, headers=h, **kw))
    api = API()
    _ok(api.put("/hr/onboarding/company-profile", json={
        "legal_name": "Blue Heron Labs Private Limited", "address_line1": "4th Floor, Prestige Tech Park", "address_line2": "Outer Ring Road",
        "city": "Bengaluru", "state": "Karnataka", "postal_code": "560103", "country": "IN", "cin": "U72200KA2019PTC123456",
        "hr_contact_name": "Neha Kulkarni", "hr_contact_email": "people@blueheron.example.com", "signatory_name": "Ishaan Rao",
        "signatory_title": "Director", "jurisdiction_country": "IN", "jurisdiction_city": "Bengaluru",
        "notice_rules": [{"employee_type": "all", "applies_when": "any", "value": 30, "unit": "calendar_days", "active": True}]}))
    docs = _ok(api.get("/hr/onboarding/package/documents"))["documents"]
    _ok(api.put("/hr/onboarding/package/documents", json={"documents": [{**d, "enabled": True} for d in docs]}))
    _ok(api.post("/hr/recruitment/offer-letter-setup", json={
        "country": "IN", "entity": {"legal_name": "Blue Heron Labs Private Limited", "country": "IN", "region": "Karnataka",
                                    "city": "Bengaluru", "postal_code": "560103", "address": "4th Floor, Prestige Tech Park\nOuter Ring Road",
                                    "tax_id": "U72200KA2019PTC123456"},
        "signatory_employee_id": admin.id, "signatory_title": "Director", "offers_without_approval": True,
        "attestation_accepted": True, "signed_name": "Ishaan Rao"}))
    gaps = _ok(api.get("/hr/onboarding/settings-gaps"))
    keys = {f["key"] for f in gaps["fields"]} | {g["key"] for g in gaps["links"]}
    # the NDA's period is the same setting as the contract's; the company's signature is uploaded in Offer package
    assert keys == {"company.reports_email", "company.non_solicit_months", "employer.signature"}, keys
    sig = next(g for g in gaps["links"] if g["key"] == "employer.signature")
    assert sig["settings_path"].endswith("#signatory-signature") and set(sig["documents"]) >= {"Non-Disclosure Agreement", "Employment Contract"}
    from app.modules.hr import onboarding_package_content as C
    _ok(api.put("/hr/onboarding/settings-gaps", json={
        "profile": {"reports_email": "reports@blueheron.example.com", "non_solicit_post_termination_months": 12},
        "clauses": {c["key"]: f"Counsel wording for {C.CLAUSES[c['key']][0].lower()}." for c in gaps["clauses"]}}))
    left = _ok(api.get("/hr/onboarding/settings-gaps"))
    assert [g["key"] for g in left["links"]] == ["employer.signature"] and not left["fields"] and not left["clauses"]
    return api


def _offer(world, api, sign_offer=True):
    name = "Ananya Iyer"
    cand = _ok(api.post("/hr/recruitment/candidates", json={"name": name, "email": "ananya.iyer@example.com",
                                                             "phone": "+91 98450 12345", "position": "Data Analyst"}))
    offer = _ok(api.post("/hr/recruitment/offers", json={
        "candidate_id": cand["id"], "candidate_name": name, "position": "Data Analyst", "salary": 1200000, "currency": "INR",
        "pay_period": "annual", "employment_type": "full_time", "work_country": "IN", "joining_date": START,
        "work_location": "Bengaluru office", "work_arrangement": "hybrid", "hours_per_week": 40}))
    return name, cand, offer


def _pdf_text(store, key):
    return " ".join(" ".join(p.get_text() for p in fitz.open(stream=store.get(key), filetype="pdf")).split())


def test_new_org_sends_all_ten_documents_signed_in_place(world, org):
    from app.modules.doc_templates import storage
    from app.modules.hr import onboarding_flow
    from app.modules.hr.offer_letter_signing import anchored_parties
    _ok(org.post("/hr/onboarding/package/signature", files={"file": ("sig.png", SIG_ADMIN, "image/png")}))
    name, cand, offer = _offer(world, org)
    _ok(org.post(f"/hr/recruitment/offers/{offer['id']}/letter/issue"))
    raw = [c for (_, t, c) in world.mail if t == "candidate_document_sign.html"][-1]["action_url"].rsplit("/", 1)[1]
    _sign(world, raw, name)
    world.db.expire_all()
    hire_id = world.db.get(RecruitmentCandidate, cand["id"]).onboarding_new_hire_id
    pkg = _ok(org.get(f"/hr/onboarding/new-hires/{hire_id}/package"))
    asks = {f["key"] for d in pkg["documents"] if d.get("state") != "completed" for f in d["missing_fields"]}
    assert asks == {"worker.postal_address", "employment.probation_months"}, asks   # no probation anywhere: HR is asked
    _ok(org.put(f"/hr/onboarding/new-hires/{hire_id}/package/inputs", json={"values": {
        "worker.postal_address": "Flat 12B, Lake View Apartments, HSR Layout, Bengaluru 560102", "employment.probation_months": "6"}}))
    sent = _ok(org.post(f"/hr/onboarding/new-hires/{hire_id}/send-package"))
    assert sent["held"] == [] and len(sent["issued"]) == 9, sent["held"]
    store = storage.get_store()
    world.db.expire_all()
    contract = world.db.query(GeneratedDocument).filter_by(subject_type="new_hire", subject_id=hire_id, canonical_id="HR-CON-001").one()
    issued = store.get(contract.pdf_path)
    text = _pdf_text(store, contract.pdf_path)
    assert "(Per)" not in text and "For and on behalf of Blue Heron Labs Private Limited" in text
    assert "The first 6 months are the Probation" in text and "6 months" in text
    assert "reporting to a line manager who will be confirmed before the start date." in text
    assert "see execution certificate" not in text
    assert {"candidate"} <= anchored_parties(issued), "the hire's cell is marked for the signature"
    # the hire declares and signs every document
    hire = world.db.get(OnboardingNewHire, hire_id)
    token = onboarding_flow.current_portal_url(world.db, hire).rsplit("/", 1)[1]
    _ok(world.client.post(f"/public/onboarding/{token}/outside-activities", json={"none": True}))
    world.db.expire_all()
    for gen_id, raw in (world.db.get(OnboardingNewHire, hire_id).profile_details or {}).get("_signing_tokens", {}).items():
        if world.db.get(GeneratedDocument, int(gen_id)).status == "ISSUED":
            _sign(world, raw, name)
    world.db.expire_all()
    signed = {r.category: world.db.get(GeneratedDocument, r.document_id)
              for r in world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=hire_id).all() if r.document_id}
    assert {k for k, g in signed.items() if g.status == "EXECUTED"} >= {"offer_letter", "nda", "employment_contract", "exclusivity_affidavit"}
    for cat in ("nda", "employment_contract"):
        g = signed[cat]
        before = fitz.open(stream=store.get(g.pdf_path), filetype="pdf").page_count
        after = fitz.open(stream=store.get(g.executed_pdf_path), filetype="pdf")
        assert after.page_count == before + 1, f"{cat}: only the evidence certificate is added (no separate signature page)"
        # the drawn signature is on the signatures page, inside the hire's Signature cell
        page = after[before - 1]
        words = page.get_text("words")
        cell = next(w for w in words if w[4] == "Ananya" and w[1] > 300)          # the hire's name in the table
        sig_x = next(w for w in words if w[4] == "Signature")[0]
        date_x = next(w for w in words if w[4] == "Date" and abs(w[1] - next(x for x in words if x[4] == "Signature")[1]) < 2)[0]
        stamped = [im for im in page.get_image_info() if abs(im["bbox"][1] - cell[1]) < 30 and im["bbox"][0] >= sig_x - 2]
        assert stamped and all(im["bbox"][2] <= date_x for im in stamped), f"{cat}: signature inside its cell"
    offer_text = _pdf_text(store, signed["offer_letter"].executed_pdf_path)
    assert "Issued electronically" in offer_text
    first = fitz.open(stream=store.get(signed["offer_letter"].pdf_path), filetype="pdf")
    assert any(first[i].get_images() for i in range(first.page_count)), "the company's signature is on the issued letter"


def test_without_the_company_signature_nothing_it_signs_is_sent(world, org):
    name, cand, offer = _offer(world, org)
    r = org.post(f"/hr/recruitment/offers/{offer['id']}/letter/issue")
    assert r.status_code in (409, 422), r.text
    assert "signature" in r.text.lower()
    _ok(org.post("/hr/onboarding/package/signature", files={"file": ("sig.png", SIG_ADMIN, "image/png")}))
    _ok(org.post(f"/hr/recruitment/offers/{offer['id']}/letter/issue"))
    raw = [c for (_, t, c) in world.mail if t == "candidate_document_sign.html"][-1]["action_url"].rsplit("/", 1)[1]
    _sign(world, raw, name)
    world.db.expire_all()
    hire_id = world.db.get(RecruitmentCandidate, cand["id"]).onboarding_new_hire_id
    _ok(org.put(f"/hr/onboarding/new-hires/{hire_id}/package/inputs", json={"values": {
        "worker.postal_address": "Flat 12B, HSR Layout, Bengaluru 560102", "employment.probation_months": "6"}}))
    _ok(world.client.delete("/hr/onboarding/package/signature", headers=token_for(org.employee)))
    pkg = _ok(org.get(f"/hr/onboarding/new-hires/{hire_id}/package"))
    held = {d["category"] for d in pkg["documents"] if d.get("state") != "completed"
            and any(f["key"] == "employer.signature" for f in d["missing_fields"])}
    assert held == {"nda", "employment_contract"}, held
    gap = next(f for d in pkg["documents"] if d["category"] == "nda" for f in d["missing_fields"] if f["key"] == "employer.signature")
    assert gap.get("settings_path", "").endswith("#signatory-signature")
