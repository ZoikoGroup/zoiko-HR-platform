"""Offer package (10 onboarding documents): content standards, readiness, issuing, candidate actions, completion gate."""
import io
import json
from datetime import date, timedelta

import pytest

from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr import onboarding_package as P
from app.modules.hr import onboarding_package_content as C
from app.modules.hr import onboarding_package_render as R
from app.modules.hr.models import OnboardingDocument, OnboardingNewHire
from tests.doc_templates.p2_support import code

GOVERNING_LAW = "This Agreement is governed by the law of the jurisdiction confirmed by counsel (test wording)."
REMEDIES = "Remedies wording confirmed by counsel (test wording)."


def _pages(pdf: bytes) -> int:
    from pypdf import PdfReader
    return len(PdfReader(io.BytesIO(pdf)).pages)


def _text(pdf: bytes) -> str:
    return " ".join(renderer.pdf_text(pdf).split())


# ── content and format standards ─────────────────────────────────────────────────────────────────────────────────────

def test_every_placeholder_is_in_the_dictionary_and_every_hook_has_a_drafting_note():
    for cat in C.CATEGORIES:
        for tok in C.tokens_in(cat):
            ck = C.clause_key(tok)
            if ck:
                assert ck in C.CLAUSES and C.CLAUSES[ck][1], tok
            else:
                assert tok in C.FIELDS, f"{tok} used in {cat} is missing from the Placeholder Dictionary"
    listed = {r["placeholder"] for r in C.dictionary()}
    used = {"{{%s}}" % t for c in C.CATEGORIES for t in C.tokens_in(c)}
    assert listed == used
    assert not any("ZOIKO" in r["source"].upper() for r in C.dictionary())


def test_package_order_ids_and_modes():
    assert [d["title"] for d in C.documents()] == [
        "Offer Letter", "Job Description", "Daily Key Performance Indicators", "Non-Disclosure Agreement", "Employment Contract",
        "Affidavit of Employment Exclusivity", "Self-Disclosure Declaration", "Job Application Form", "Daily Work Report (DWR)",
        "Project Velocity Report"]
    assert C.DOCS["offer_letter"]["template_id"] == "HR-HIR-011" and C.DOCS["employment_contract"]["template_id"] == "HR-CON-001"
    assert (C.DOCS["self_disclosure"]["sensitivity"], C.DOCS["self_disclosure"]["mode"]) == ("C3", "COMPLETE")
    assert {c for c, d in C.DOCS.items() if d["mode"] == "SIGN"} == {"offer_letter", "nda", "employment_contract",
                                                                     "exclusivity_affidavit"}


# v2: Noto Sans (needed for the rupee sign) sets slightly wider than Helvetica; the offer letter's budget is the v2 target of
# 2–3 pages (onboarding package v2 spec §6.1)
@pytest.mark.parametrize("cat,low,high", [
    # the contract's template set is 5 pages once §2 stopped printing the conversion wording twice; issued contracts are 6+
    ("offer_letter", 1, 3), ("job_description", 1, 2), ("daily_kpi", 1, 2), ("nda", 3, 4), ("employment_contract", 5, 10),
    ("exclusivity_affidavit", 1, 2), ("self_disclosure", 1, 2), ("job_application", 3, 4), ("daily_work_report", 1, 2),
    ("velocity_report", 1, 2)])
def test_page_budget_and_running_header_footer(cat, low, high):
    pdf = R.render_pdf(cat, R.RenderContext(mode="template", org_label="EXAMPLE HOLDINGS", effective_date="10 November 2026"))
    n = _pages(pdf)
    assert low <= n <= high, f"{cat}: {n} pages"
    text = _text(pdf)
    d = C.DOCS[cat]
    assert "EXAMPLE HOLDINGS | HR" in text and f"{d['template_id']} | v{C.PACKAGE_VERSION}" in text and "Private and Confidential" in text
    assert f"Page {n} of {n}" in text and "insert approved asset" in text
    assert R.DRAFT_STATUS in text and "DRAFT – NOT FOR ISSUE" in text


def test_rupee_sign_renders_in_the_embedded_noto_sans_font():
    """Helvetica has no U+20B9 and printed a box; v2 renders with the bundled Noto Sans, embedded in the PDF."""
    from pypdf import PdfReader
    ctx = R.RenderContext(mode="issue", values={"employment.pay_statement": "₹12,000 per month (gross)"}, org_label="EXAMPLE",
                          effective_date="6 July 2026")
    pdf = R.render_pdf("offer_letter", ctx)
    assert "₹12,000 per month (gross)" in _text(pdf)
    reader = PdfReader(io.BytesIO(pdf))
    for page in reader.pages:
        fonts = {k: str(v.get_object()["/BaseFont"]) for k, v in (page["/Resources"].get("/Font") or {}).items()}
        assert any("NotoSans" in f for f in fonts.values()), fonts
        # ReportLab's page preamble and empty table cells name its base font, but no text is ever drawn in Helvetica
        helv = [k for k, v in fonts.items() if v.endswith("Helvetica")]
        if helv:
            import re as _re
            stream = page.get_contents().get_data().decode("latin-1")
            drawn = _re.findall(r"%s [\d.]+ Tf[^E]*?\((.*?)\) Tj" % _re.escape(helv[0]), stream)
            assert not [t for t in drawn if t.strip()], drawn


def test_template_set_has_cover_documents_and_dictionary_and_no_invented_law():
    pdf = R.render_template_set(R.RenderContext(mode="template"))
    text = _text(pdf)
    assert "Offer Package – Template Set" in text and "Appendix – Placeholder Dictionary" in text
    for d in C.documents():
        assert d["template_id"] in text
    for banned in ("E-SIGN", "Electronic Signatures in Global", "GDPR", "eIDAS", " v. ", "Act 19", "Act 20"):
        assert banned not in text, banned
    assert "{{clause:protected_disclosure_and_whistleblowing}}" in text, "whistleblowing carve-out hook in the NDA"
    assert "Include only if counsel confirms enforceability" in text


def test_forms_ask_nothing_unlawful_and_keep_ack_signature_and_consent_apart():
    app_text = _text(R.render_pdf("job_application", R.RenderContext(mode="template")))
    for banned in ("Date of birth", "Marital status", "Nationality", "Photo"):
        assert banned not in app_text
    assert "Do you have the right to work in" in app_text
    sd = _text(R.render_pdf("self_disclosure", R.RenderContext(mode="template")))
    assert "Do you work exclusively" in sd and "list every other business or employer" in sd
    assert "false documents or incorrect information" in sd and "HR / Management Use Only" in sd
    assert "{{worker.full_name}}" in sd
    offer = _text(R.render_pdf("offer_letter", R.RenderContext(mode="template")))
    assert "accept the terms of engagement set out in this letter" in offer
    assert "disciplin" not in _text(R.render_pdf("daily_work_report", R.RenderContext(mode="template"))).lower()


def test_supplied_clause_replaces_hook_and_us_spelling():
    # v2: governing law is Company Profile data (company.governing_law), the remaining legal wording stays in counsel hooks
    ctx = R.RenderContext(mode="issue", values={"company.governing_law": GOVERNING_LAW},
                          clauses={"remedies": {"text": REMEDIES}}, spelling="US", draft=False, status_text="ISSUED")
    html = R.render_html("nda", ctx)
    assert GOVERNING_LAW in html and REMEDIES in html and "{{clause:remedies}}" not in html
    # a place without wording is left out of a hire's document: neither a gap nor the raw "{{…}}" token (HR Admin BUG-28)
    assert "confidentiality_and_ip" in ctx.left_out
    assert "(clause wording)" not in html and "{{clause:confidentiality_and_ip}}" not in html
    assert "DRAFT – NOT FOR ISSUE" not in html
    assert "unless authorized" in html and "authorised" not in html
    app_form = R.render_html("job_application", ctx)
    assert "Driving license" in app_form and "licence" not in app_form


# ── the flow ─────────────────────────────────────────────────────────────────────────────────────────────────────────

SETTINGS = {"legal_name": "Tenant A Ltd", "registered_address": "1 Sample Street, Leeds LS1 1AA", "signatory_name": "Dana Director",
            "signatory_title": "Managing Director", "hr_contact_name": "Harper People", "hr_contact_email": "hr@tenant-a.example.com",
            "leave_entitlement": "25 days plus public holidays", "post_employment_period": "two years", "pay_frequency": "monthly"}
INPUTS = {"employment.work_location": "Leeds office", "employment.working_hours": "37.5 hours per week",
          "employment.base_pay": "GBP 42,000 per year", "job.role_purpose": "The Analyst turns data into decisions for the team.",
          "employment.employment_type": "Full-time", "employment.reports_to": "Morgan Manager",
          "employment.probation_months": "6"}


# v2: the terms the rebuilt documents print beyond the v1 settings, and the test hires' role (tenant A only — tenant B stays
# empty so the neutrality checks keep their meaning)
V2_PROFILE = {"jurisdiction_country": "GB", "jurisdiction_city": "Leeds", "notice_period_value": 4,
              "notice_period_unit": "weeks", "non_solicit_post_termination_months": 6, "nda_non_solicit_months": 6,
              "reports_email": "reports@tenant-a.example.com"}
ANALYST = {"title": "Analyst", "about": ["The Analyst turns data into decisions for the team."],
           "responsibility_groups": [{"heading": "Analysis", "bullets": ["Prepare weekly reports."]}],
           "offer_responsibilities": ["Analysis: prepare weekly reports for the team."],
           "contract_duties": "The Analyst prepares analysis and reports for the team.",
           "required_skills": ["SQL", "Spreadsheets"],
           "kpi_areas": [{"title": "Delivery", "bullets": ["Reports on time."], "success": "Every report is on time."}]}


@pytest.fixture(autouse=True)
def _v2_terms(world):
    from types import SimpleNamespace
    from app.modules.hr import company_profile, onboarding_profiles
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    company_profile.save_profile(world.db, actor, V2_PROFILE)
    onboarding_profiles.save_role(world.db, actor, "analyst", ANALYST)


def _all_clauses():
    return {k: {"text": f"Counsel wording for {k}.\nSecond line."} for k, (_t, _n, req) in C.CLAUSES.items() if req}


def _new_hire(world, employment_type=None, email="nora.newstarter@example.com"):
    h = OnboardingNewHire(organization_id=1, candidate_name="Nora Newstarter", email=email, position="Analyst",
                          joining_date=date.today() + timedelta(days=14), status="offer_accepted", work_country="GB",
                          manager_id=world.u["a_manager"].id, employment_type=employment_type)
    world.db.add(h)
    world.db.commit()
    from app.modules.hr import onboarding_flow
    url = onboarding_flow.issue_portal_link(world.db, h, send=False)["url"]
    return h, url.rsplit("/", 1)[1]


def _states(world, h):
    return {d["category"]: d for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"]}


def test_without_company_details_only_documents_that_need_none_are_sent(world):
    h, token = _new_hire(world)
    docs = _states(world, h)
    assert not docs["nda"]["ready"] and docs["nda"]["missing_fields"] and docs["nda"]["missing_clauses"] == [], \
        "it waits for company details, never for clause wording"
    r = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {i["category"] for i in body["issued"]} == {"daily_kpi", "daily_work_report", "job_application"}, \
        "documents without missing company data go out; the rest wait"
    held = {x["category"]: x for x in body["held"]}
    assert set(held) >= {"offer_letter", "nda", "employment_contract", "velocity_report"}
    assert "company.group_name_caps" in held["velocity_report"]["missing_fields"], "no company name saved yet"
    rows = {r.category: r.status for r in world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id)}
    assert rows == {"daily_kpi": "requested", "daily_work_report": "available", "job_application": "requested"}
    from app.modules.hr import onboarding_flow
    assert onboarding_flow.progress(world.db, h)["documents_total"] == 2, "information documents never block completion"
    preview = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/nda/preview.pdf")
    assert preview.status_code == 200 and "DRAFT – NOT FOR ISSUE" not in _text(preview.content), \
        "a hire's preview has no draft watermark (an incomplete document is simply not sendable)"


def test_settings_validation_and_tenant_isolation(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={"brand_primary": "blue"}).status_code == 422
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={"clauses": {"made_up": {"text": "x"}}}).status_code == 422
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={"paper": "A3"}).status_code == 422
    r = world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": {"probation": {"text": "Six months."}}})
    assert r.status_code == 200
    assert next(c for c in r.json()["clauses"] if c["key"] == "probation")["text"] == "Six months."
    h, _ = _new_hire(world)
    assert world.get("b_admin", f"/hr/onboarding/new-hires/{h.id}/package").status_code == 404
    other = world.get("b_admin", "/hr/onboarding/package/settings").json()
    assert next(c for c in other["clauses"] if c["key"] == "probation")["text"] is None
    t = world.get("a_admin", "/hr/onboarding/package/template.pdf")
    assert t.status_code == 200 and "Placeholder Dictionary" in _text(t.content)


def test_full_package_journey(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": {
        **_all_clauses(), "governing_law": {"text": GOVERNING_LAW}}}).status_code == 200
    h, token = _new_hire(world)
    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    assert r.status_code == 200, r.text
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs",
                     json={"values": {"employer.legal_name": "x"}}).status_code == 422

    body = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()
    issued = {i["category"] for i in body["issued"]}
    assert issued == {"offer_letter", "job_description", "daily_kpi", "self_disclosure", "job_application",
                      "daily_work_report", "velocity_report"}
    held = {x["category"]: x for x in body["held"]}
    assert set(held) == {"nda", "employment_contract", "exclusivity_affidavit"}
    assert "worker.address_inline" in held["nda"]["missing_fields"]
    assert held["exclusivity_affidavit"]["missing_fields"] == ["worker.address_inline"], "Schedule A is completed at signing"
    assert body["email_sent"] is True
    again = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()
    assert again["issued"] == [], "a live document is never issued twice"

    offer = world.db.query(GeneratedDocument).filter_by(subject_type="new_hire", subject_id=h.id, canonical_id="HR-HIR-011").one()
    pdf = _text(storage.get_store().get(offer.pdf_path))
    assert "Tenant A Ltd" in pdf and "GBP 42,000 per year, paid monthly" in pdf
    assert "Legal risk level" not in pdf and "insert approved asset" not in pdf, "no internal control block or logo box"
    assert "{{" not in pdf and "DRAFT – NOT FOR ISSUE" not in pdf

    # candidate: portal shows modes; address releases NDA + contract; declaration releases the affidavit
    portal = world.client.get(f"/public/onboarding/{token}").json()
    modes = {d["category"]: d["package_mode"] for d in portal["documents"]}
    assert modes["job_description"] == "ACKNOWLEDGE" and modes["self_disclosure"] == "COMPLETE"
    assert set(portal["package"]["needs"]) == {"address", "outside_activities"}
    r = world.client.put(f"/public/onboarding/{token}/details",
                         json={"address": "5 River Road", "city": "York", "postal_code": "YO1 1AA", "country": "United Kingdom"})
    assert r.status_code == 200, r.text
    docs_now = {d["category"]: d for d in r.json()["documents"]}
    assert {"nda", "employment_contract", "exclusivity_affidavit"} <= set(docs_now), "the address releases all three"
    assert docs_now["exclusivity_affidavit"]["needs_declaration"] and docs_now["exclusivity_affidavit"]["sign_url"],         "the affidavit can be opened for signing straight away; its page asks for Schedule A first"
    aff = world.db.query(GeneratedDocument).filter_by(subject_id=h.id, canonical_id="HR-CON-101").one()
    world.db.refresh(aff)
    assert aff.status == "ISSUED" and "Schedule A" in _text(storage.get_store().get(aff.pdf_path))
    # signing is refused until Schedule A is declared
    from app.modules.doc_templates import signing as _signing
    raw, _ = _signing.issue_candidate_token(world.db, aff)
    world.db.commit()
    v = world.client.get(f"/public/documents/sign/{raw}").json()
    world.client.post(f"/public/documents/sign/{raw}/otp")
    refused = world.client.post(f"/public/documents/sign/{raw}/sign", json={"typed_name": "Nora Newstarter",
                                "consent_version": v["consent"]["version"], "otp_code": code(world)})
    assert refused.status_code == 409 and "Schedule A" in refused.text
    assert v["needs_declaration"] is True, "the signing page asks for Schedule A itself"
    assert world.client.post(f"/public/documents/sign/{raw}/declaration", json={"none": False, "rows": []}).status_code == 422
    assert world.client.post(f"/public/onboarding/{token}/outside-activities", json={"none": False, "rows": []}).status_code == 422
    r = world.client.post(f"/public/onboarding/{token}/outside-activities",
                          json={"rows": [{"organisation": "Chess Club", "role": "Treasurer", "hours": 2, "paid": "unpaid"}]})
    assert r.status_code == 200, r.text
    aff_row = next(d for d in r.json()["documents"] if d["category"] == "exclusivity_affidavit")
    assert aff_row["sign_url"] and not aff_row["needs_declaration"]
    aff_tok = aff_row["sign_url"].rsplit("/", 1)[1]
    v = world.client.get(f"/public/documents/sign/{aff_tok}").json()
    world.client.post(f"/public/documents/sign/{aff_tok}/otp")
    assert world.client.post(f"/public/documents/sign/{aff_tok}/sign", json={"typed_name": "Nora Newstarter",
                             "consent_version": v["consent"]["version"], "otp_code": code(world)}).status_code == 200
    world.db.refresh(aff)
    executed = _text(storage.get_store().get(aff.executed_pdf_path))
    assert aff.status == "EXECUTED" and "Chess Club" in executed and "Schedule A" in executed, "the declaration is part of the signed affidavit"
    assert "Chess Club" not in _text(storage.get_store().get(aff.pdf_path)), "the sent document itself is unchanged"

    # sign the NDA: the signing page shows the real document, with counsel's wording
    nda_row = next(d for d in r.json()["documents"] if d["category"] == "nda")
    sign_token = nda_row["sign_url"].rsplit("/", 1)[1]
    view = world.client.get(f"/public/documents/sign/{sign_token}").json()
    assert "Non-Disclosure Agreement" in view["html"] and GOVERNING_LAW in view["html"] and "5 River Road" in view["html"]
    world.client.post(f"/public/documents/sign/{sign_token}/otp")
    s = world.client.post(f"/public/documents/sign/{sign_token}/sign",
                          json={"typed_name": "Nora Newstarter", "consent_version": view["consent"]["version"], "otp_code": code(world)})
    assert s.status_code == 200, s.text
    world.db.expire_all()
    assert world.db.get(OnboardingDocument, nda_row["id"]).status == "approved"
    # the success page offers the next document of the package that still needs the signature (never the one just signed)
    nx = world.client.get(f"/public/documents/sign/{sign_token}/next")
    assert nx.status_code == 200, nx.text
    nx = nx.json()
    assert nx["in_package"] and nx["remaining"] >= 1 and nx["next"], nx
    assert nx["next"]["title"] not in ("Non-Disclosure Agreement", "Affidavit of Employment Exclusivity")
    assert world.client.get(f"/public/documents/sign/{nx['next']['token']}").json()["can_sign"] is True

    # acknowledge the job description (receipt, not signature)
    jd = next(d for d in r.json()["documents"] if d["category"] == "job_description")
    assert world.client.post(f"/public/onboarding/{token}/documents/{jd['id']}/acknowledge",
                             json={"text_version": "old"}).status_code == 422
    a = world.client.post(f"/public/onboarding/{token}/documents/{jd['id']}/acknowledge",
                          json={"text_version": P.ACK_TEXT_VERSION})
    assert a.status_code == 200 and next(d for d in a.json()["documents"] if d["id"] == jd["id"])["acknowledged_at"]

    # The application form and numbered self-disclosure declaration are completed in the portal.
    f = world.client.get(f"/public/onboarding/{token}/package/job_application/file")
    assert f.status_code == 200 and "Job Application Form" in _text(f.content)
    states = _states(world, h)
    assert states["nda"]["state"] == "completed" and states["job_description"]["state"] == "completed"
    assert states["self_disclosure"]["state"] == "awaiting_upload" and states["job_application"]["state"] == "awaiting_upload"
    from app.modules.hr import onboarding_flow
    prog = onboarding_flow.progress(world.db, h)
    assert prog["documents_total"] == 8, "information documents are not counted"
    items = [i.title for c in h.checklists for i in c.items if not i.is_deleted]
    assert "Sign Non-Disclosure Agreement" in items and "Complete and return Self-Disclosure Declaration" in items
    assert not any("Velocity" in t or "Daily Work Report" in t for t in items), "information documents are not checklist items"


def test_the_admin_sends_only_the_documents_they_choose(world):
    """Onboarding › Documents: HR ticks how many of the 10 documents go now; the others stay unsent, and a document held for
    the new hire's address keeps its automatic release when a later send covers other documents."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, _token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    url = f"/hr/onboarding/new-hires/{h.id}/send-package"

    first = world.post("a_admin", url, json={"categories": ["daily_kpi", "nda"]}).json()
    assert [i["category"] for i in first["issued"]] == ["daily_kpi"]
    assert [x["category"] for x in first["held"]] == ["nda"], "waiting for the new hire's address"

    second = world.post("a_admin", url, json={"categories": ["job_description"]}).json()
    assert [i["category"] for i in second["issued"]] == ["job_description"]
    world.db.refresh(h)
    assert h.profile_details["_package"]["held"] == ["nda"], "the earlier hold is kept"

    states = {d["category"]: d["state"] for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"]}
    assert states["offer_letter"] == "not_sent" and states["velocity_report"] == "not_sent", "documents not chosen are not sent"
    assert states["daily_kpi"] != "not_sent" and states["job_description"] != "not_sent"


def test_old_upload_requests_are_replaced_and_deleting_revokes_the_signing_link(world):
    from app.modules.hr import onboarding_flow
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    assert onboarding_flow.request_documents(world.db, h, ["offer_letter", "id_proof"], notify=False)[0].category == "id_proof", \
        "package categories are never created as upload requests"
    stale = OnboardingDocument(organization_id=1, onboarding_new_hire_id=h.id, title="Offer Letter", category="offer_letter",
                               status="requested")
    world.db.add(stale)
    world.db.commit()
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    issued = {i["category"] for i in world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()["issued"]}
    assert "offer_letter" in issued, "a pre-package upload request is issued over, not mistaken for a sent document"
    world.db.refresh(stale)
    assert stale.document_id, "the old row now carries the issued offer letter"
    sign_url = next(d for d in world.client.get(f"/public/onboarding/{token}").json()["documents"] if d["id"] == stale.id)["sign_url"]
    sign_token = sign_url.rsplit("/", 1)[1]
    assert world.client.get(f"/public/documents/sign/{sign_token}").status_code == 200
    assert world.client.delete(f"/hr/onboarding/documents/{stale.id}", headers=world._h("a_admin")).status_code in (200, 204)
    assert world.client.get(f"/public/documents/sign/{sign_token}").status_code == 404, "the deleted letter can no longer be signed"
    again = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()
    assert "offer_letter" in {i["category"] for i in again["issued"]}, "HR can reissue after deleting"


def test_a_signing_code_that_could_not_be_emailed_is_reported_not_claimed(world, monkeypatch):
    from app.services import email_service
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    offer = next(d for d in world.client.get(f"/public/onboarding/{token}").json()["documents"] if d["category"] == "offer_letter")
    sign_token = offer["sign_url"].rsplit("/", 1)[1]
    monkeypatch.setattr(email_service, "send_document_sign_code_email", lambda *a, **k: False)
    r = world.client.post(f"/public/documents/sign/{sign_token}/otp")
    assert r.status_code == 503 and "could not e-mail" in r.text, r.text
    from app.modules.doc_templates.models import DocumentSignOtp
    assert all(o.consumed_at for o in world.db.query(DocumentSignOtp).all()), "the undelivered code cannot be used"


def test_company_logo_upload_validation_and_rendering(world):
    import io as _io
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (1800, 600), (11, 61, 145)).save(buf, "PNG")
    assert world.client.post("/hr/onboarding/package/logo", headers=world._h("a_admin"),
                             files={"file": ("logo.txt", b"not an image", "text/plain")}).status_code == 422
    assert world.client.post("/hr/onboarding/package/logo", headers=world._h("a_emp"),
                             files={"file": ("logo.png", buf.getvalue(), "image/png")}).status_code == 403
    r = world.client.post("/hr/onboarding/package/logo", headers=world._h("a_admin"),
                          files={"file": ("logo.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and r.json()["settings"]["has_logo"] is True, r.text
    stored = world.get("a_admin", "/hr/onboarding/package/logo")
    assert stored.status_code == 200 and stored.headers["content-type"] == "image/png"
    assert Image.open(_io.BytesIO(stored.content)).size[0] <= 900, "scaled down"
    assert world.get("b_admin", "/hr/onboarding/package/logo").status_code == 404, "another tenant has no logo"
    # every generated document carries it instead of the placeholder box
    h, _token = _new_hire(world)
    pdf = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/offer_letter/preview.pdf").content
    assert "insert approved asset" not in _text(pdf)
    from pypdf import PdfReader
    assert len(PdfReader(_io.BytesIO(pdf)).pages[0].images) >= 1, "the logo is embedded as an image"
    assert world.client.delete("/hr/onboarding/package/logo", headers=world._h("a_admin")).json()["settings"]["has_logo"] is False
    pdf = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/offer_letter/preview.pdf").content
    assert "insert approved asset" not in _text(pdf), "no logo: no placeholder box on a document for a real employee"


def test_the_documents_list_api_carries_the_package_mode(world):
    """The Documents screen hides Approve/Reject and labels acknowledgements from this field (the response model must keep it)."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, _token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    body = world.get("a_admin", "/hr/onboarding/documents", params={"onboarding_record_id": h.id}).json()
    items = body if isinstance(body, list) else body["items"]
    modes = {d["category"]: d.get("package_mode") for d in items}
    assert modes["offer_letter"] == "SIGN" and modes["job_description"] == "ACKNOWLEDGE" and modes["daily_work_report"] == "INFO"


def test_a_completion_that_cannot_create_the_employee_leaves_the_hire_as_it_was(world, monkeypatch):
    from app.core.exceptions import BadRequestException
    from app.modules.hr import service
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}", json={"status": "in_progress"})

    def refuse(*a, **k):
        raise BadRequestException("Your plan has no free seats.")
    monkeypatch.setattr(service, "_create_employee_from_onboarding", refuse)
    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}", json={"status": "completed", "force_complete": True, "force_reason": "Starts Monday; HR will chase the rest."})
    assert r.status_code == 400 and "seats" in r.text
    world.db.expire_all()
    hire = world.db.get(OnboardingNewHire, h.id)
    assert hire.status == "in_progress" and hire.completed_at is None and hire.employee_id is None, "not stranded as completed"
    assert world.client.get(f"/public/onboarding/{token}").status_code == 200, "the portal link still works"
    monkeypatch.undo()
    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}", json={"status": "completed", "force_complete": True, "force_reason": "Starts Monday; HR will chase the rest."})
    assert r.status_code == 200 and r.json()["status"] == "completed", "HR can complete once the cause is fixed"


def test_settings_changes_apply_to_new_documents_only_sent_ones_are_final(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": {
        **_all_clauses(), "governing_law": {"text": "Old governing law wording."}}}).status_code == 200
    first, token = _new_hire(world)
    from app.modules.hr import company_profile
    company_profile.save_profile(world.db, world.u["a_admin"], {"governing_law_text": "Old governing law wording."})
    world.put("a_admin", f"/hr/onboarding/new-hires/{first.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{first.id}/send-package")
    world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York", "country": "UK"})
    nda = next(d for d in world.client.get(f"/public/onboarding/{token}").json()["documents"] if d["category"] == "nda")
    tok = nda["sign_url"].rsplit("/", 1)[1]

    # the org admin edits the wording again; the hire's own details change too
    r = world.put("a_admin", "/hr/onboarding/company-profile", json={"governing_law_text": "New governing law wording."})
    assert r.status_code == 200 and r.json()["profile"]["governing_law_text"] == "New governing law wording."
    world.put("a_admin", f"/hr/onboarding/new-hires/{first.id}", json={"position": "Senior Analyst"})
    html = world.client.get(f"/public/documents/sign/{tok}").json()["html"]
    assert "Old governing law wording." in html and "New governing law wording." not in html, "a sent document never changes"
    assert "Senior Analyst" not in html
    assert "reissue" not in world.client.get("/openapi.json").text, "there is no way to regenerate a sent document"

    # a new employee gets the new wording
    second = OnboardingNewHire(organization_id=1, candidate_name="Sam Second", email="sam.second@example.com", position="Analyst",
                               joining_date=date.today() + timedelta(days=20), status="offer_accepted", work_country="GB")
    world.db.add(second)
    world.db.commit()
    world.put("a_admin", f"/hr/onboarding/new-hires/{second.id}/package/inputs", json={"values": INPUTS})
    preview = world.get("a_admin", f"/hr/onboarding/new-hires/{second.id}/package/nda/preview.pdf").content
    assert "New governing law wording." in _text(preview)


def test_documents_left_by_the_earlier_generator_count_as_not_sent_until_hr_presses_send(world):
    """The pre-package generator created all 10 by itself. They must not show as sent: HR's Send replaces them (a signed one stays)."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": {**INPUTS, "worker.postal_address": "1 Lane, York"}})
    from app.modules.doc_templates.models import TemplateDefinition
    from app.modules.doc_templates import state as _state
    legacy_nda = GeneratedDocument(document_number="ONB-NDA-OLD-1", organization_id=1, canonical_id="HR-CON-017", family_id="HR-CON",
                                   title="Non-Disclosure Agreement (NDA)", kind="AGREEMENT", legal_risk="L1", sensitivity="C2",
                                   output_mode="DOCUMENT", execution_mode="SIGN_EMPLOYEE", audience="COUNTERPARTY", approval_policy="L1",
                                   subject_type="new_hire", subject_id=h.id, recipient_name=h.candidate_name, recipient_email=h.email,
                                   requested_by=world.u["a_admin"].id, pdf_path="x")
    _state._set(legacy_nda, "ISSUED")
    world.db.add(legacy_nda)
    world.db.flush()
    for cat in C.CATEGORIES:                      # what the old generator left behind
        world.db.add(OnboardingDocument(organization_id=1, onboarding_new_hire_id=h.id, title=cat, category=cat, created_by="system",
                                        file_path="old.pdf", status="requested" if cat == "nda" else "approved",
                                        document_id=legacy_nda.id if cat == "nda" else None))
    world.db.commit()
    pkg = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()
    assert all(d["state"] == "not_sent" for d in pkg["documents"]), [(d["category"], d["state"]) for d in pkg["documents"]]
    assert len(pkg["ready_to_send"]) == 10
    sent = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()
    assert len(sent["issued"]) == 10 and sent["held"] == []
    world.db.refresh(legacy_nda)
    assert legacy_nda.status == "SUPERSEDED", "the old document is replaced, its link revoked"
    pkg = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()
    assert not any(d["state"] == "not_sent" for d in pkg["documents"])


def test_a_new_hire_who_became_an_employee_signs_the_package_from_self_service(world):
    """Package documents are candidate documents; once linked to the employee they are signed from self-service, and the
    affidavit's Schedule A can be declared there (the portal may be gone by then)."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    assert world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                            "postal_code": "YO1 1AA", "country": "United Kingdom"}).status_code == 200
    world.db.expire_all()
    P.link_documents_to_employee(world.db, world.db.get(OnboardingNewHire, h.id), world.u["a_emp"])

    mine = {d["canonical_id"]: d for d in world.get("a_emp", "/hr/me/generated-documents?per_page=50").json()["items"]}
    aff = mine["HR-CON-101"]
    assert aff["my_action"] == "sign" and aff["needs_declaration"] is True, aff
    assert all(d["my_action"] == "sign" for d in mine.values() if d["execution_mode"] == "SIGN_CANDIDATE" and d["status"] == "ISSUED")

    base = f"/hr/me/generated-documents/{aff['id']}"
    consent = world.get("a_emp", "/hr/me/generated-documents/statements").json()["consent"]["version"]
    body = lambda: {"typed_name": "Nora Newstarter", "method": "TYPED", "consent_version": consent, "otp_code": code(world)}  # noqa: E731
    assert world.post("a_emp", f"{base}/sign/otp").status_code == 200
    refused = world.post("a_emp", f"{base}/sign", json=body())
    assert refused.status_code == 409 and "Schedule A" in refused.text
    d = world.post("a_emp", f"{base}/declaration", json={"none": True, "rows": []})
    assert d.status_code == 200 and d.json()["needs_declaration"] is False, d.text
    assert world.post("a_emp", f"{base}/sign/otp").status_code == 200
    signed = world.post("a_emp", f"{base}/sign", json=body())
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "EXECUTED" and signed.json()["my_action"] is None
    world.db.expire_all()
    row = world.db.query(OnboardingDocument).filter_by(document_id=aff["id"]).one()
    assert row.status == "approved"
    assert world.post("a_emp2", f"{base}/declaration", json={"none": True}).status_code == 404, "only the recipient"


def _png() -> str:
    import base64
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (300, 90), (255, 255, 255, 0))
    ImageDraw.Draw(img).line([(10, 70), (80, 20), (150, 65), (290, 15)], fill=(20, 40, 120, 255), width=5)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_admins_see_every_signed_document_with_the_signature_itself(world):
    """Org admins list each new hire's signed documents with the signatures (drawn image or typed name), and the executed
    PDF now shows the signatures on their own page before the evidence certificate."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    view = world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                            "postal_code": "YO1 1AA", "country": "United Kingdom"}).json()
    docs = {d["category"]: d for d in view["documents"]}

    def sign(cat, method):
        tok = docs[cat]["sign_url"].rsplit("/", 1)[1]
        v = world.client.get(f"/public/documents/sign/{tok}").json()
        world.client.post(f"/public/documents/sign/{tok}/otp")
        body = {"typed_name": "Nora Newstarter", "method": method, "consent_version": v["consent"]["version"], "otp_code": code(world)}
        if method == "DRAWN":
            body["drawn_signature"] = _png()
        r = world.client.post(f"/public/documents/sign/{tok}/sign", json=body)
        assert r.status_code == 200, r.text

    sign("nda", "DRAWN")
    sign("employment_contract", "TYPED")

    r = world.get("a_admin", "/hr/onboarding/signed-documents")
    assert r.status_code == 200, r.text
    group = next(g for g in r.json()["items"] if g["new_hire_id"] == h.id)
    by_title = {d["title"]: d for d in group["documents"]}
    nda, contract = by_title["Non-Disclosure Agreement"], by_title["Employment Contract"]
    assert [d["title"] for d in group["documents"]].index("Non-Disclosure Agreement") < \
        [d["title"] for d in group["documents"]].index("Employment Contract"), "package order"
    s_nda, s_con = nda["signatures"][0], contract["signatures"][0]
    assert (s_nda["party"], s_nda["name"], s_nda["method"], s_nda["has_image"]) == ("Employee", "Nora Newstarter", "DRAWN", True)
    assert (s_con["method"], s_con["has_image"]) == ("TYPED", False) and nda["fully_signed"] and s_nda["otp_verified"]
    assert "Job Description" not in by_title, "only signed documents are listed"

    img = world.get("a_admin", f"/hr/onboarding/signatures/{s_nda['id']}/image")
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
    assert world.get("a_admin", f"/hr/onboarding/signatures/{s_con['id']}/image").status_code == 404, "typed: no image"
    assert world.get("b_admin", f"/hr/onboarding/signatures/{s_nda['id']}/image").status_code == 404, "other organisation"
    assert all(g["new_hire_id"] != h.id for g in world.get("b_admin", "/hr/onboarding/signed-documents").json()["items"])
    assert world.get("a_emp", "/hr/onboarding/signed-documents").status_code == 403
    only = world.get("a_admin", f"/hr/onboarding/signed-documents?new_hire_id={h.id}").json()["items"]
    assert [g["new_hire_id"] for g in only] == [h.id]

    # the executed PDF: the original pages with the drawn signature stamped in the hire's own signature box (no separate
    # signatures page), then the evidence certificate
    from pypdf import PdfReader
    gen = world.db.get(GeneratedDocument, nda["id"])
    executed = storage.get_store().get(gen.executed_pdf_path)
    original_pages = _pages(storage.get_store().get(gen.pdf_path))
    reader = PdfReader(io.BytesIO(executed))
    pages = [" ".join((pg.extract_text() or "").split()) for pg in reader.pages]
    assert not any(t.startswith("Signatures") for t in pages), "the signature goes in its box, not on an added page"
    cert_page = next(i for i, t in enumerate(pages) if "Electronic Signature Evidence Certificate" in t)
    assert cert_page == original_pages == len(pages) - 1
    assert any(reader.pages[i].images for i in range(original_pages)), "the drawn signature image is inside the document"
    assert "Nora Newstarter" in pages[cert_page]
    typed_pdf = storage.get_store().get(world.db.get(GeneratedDocument, contract["id"]).executed_pdf_path)
    typed_text = " ".join(" ".join((pg.extract_text() or "").split()) for pg in PdfReader(io.BytesIO(typed_pdf)).pages)
    assert "TYPED" in typed_text and "Nora Newstarter" in typed_text, "the certificate records the typed signature"


def test_previews_show_the_document_as_sent_and_the_signed_copy_once_signed(world):
    """HR's Documents-page preview, the package panel's Preview and the new hire's portal download all serve the document
    from the document store: the issued original before signing, the signed copy (signatures page + certificate) after."""
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    view = world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                            "postal_code": "YO1 1AA", "country": "United Kingdom"}).json()
    nda = next(d for d in view["documents"] if d["category"] == "nda")
    listed = next(d for d in world.get("a_admin", f"/hr/onboarding/documents?onboarding_record_id={h.id}").json()
                  if d["id"] == nda["id"])
    assert listed["file_url"] == f"/hr/onboarding/documents/{nda['id']}/file"

    def views():
        return (world.get("a_admin", f"/hr/onboarding/documents/{nda['id']}/file"),
                world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/nda/preview.pdf"),
                world.client.get(f"/public/onboarding/{token}/documents/{nda['id']}/file"))

    for r in views():                                       # sent, not signed yet: the issued original
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text[:200]
        assert "Non-Disclosure Agreement" in _text(r.content) and "Electronic Signature Evidence Certificate" not in _text(r.content)

    tok = nda["sign_url"].rsplit("/", 1)[1]
    v = world.client.get(f"/public/documents/sign/{tok}").json()
    world.client.post(f"/public/documents/sign/{tok}/otp")
    assert world.client.post(f"/public/documents/sign/{tok}/sign", json={"typed_name": "Nora Newstarter", "method": "TYPED",
                             "consent_version": v["consent"]["version"], "otp_code": code(world)}).status_code == 200

    for r in views():                                       # signed: the executed copy with the signatures
        assert r.status_code == 200, r.text[:200]
        text = _text(r.content)
        assert "Signatures" in text and "Nora Newstarter" in text and "Electronic Signature Evidence Certificate" in text
        assert "(signed).pdf" in r.headers["content-disposition"] or "preview" in r.headers["content-disposition"]
    assert world.get("b_admin", f"/hr/onboarding/documents/{nda['id']}/file").status_code == 404, "other organisation"


def test_only_the_onboarding_settings_supply_company_information(world):
    """Real hires: every employer detail comes from Onboarding › Settings › Offer package, never from the organisation
    record (here "Tenant A Ltd"); issued documents carry no template furniture (logo box, control block) and the forms
    have real empty tick boxes."""
    from pypdf import PdfReader
    h0, _t0 = _new_hire(world)
    held = P.readiness(P.render_context(world.db, h0, "offer_letter", final=True), "offer_letter")
    assert not held["ready"] and {"company.legal_name", "employer.signatory_name", "employer.hr_contact"} <= set(held["missing_fields"]), \
        "nothing saved yet: held, never filled from the organisation record"
    assert P.get_config(world.db, 1)["legal_name"] == "" and P.header_label(P.get_config(world.db, 1)) == ""

    company = {**SETTINGS, "legal_name": "Brightwave Analytics Ltd", "registered_address": "22 Market Street, Manchester M1 1AA",
               "hr_contact_email": "people@brightwave.example.com"}
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**company, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                     "postal_code": "YO1 1AA", "country": "United Kingdom"})
    world.db.refresh(h)
    for cat in C.CATEGORIES:
        ctx = P.render_context(world.db, h, cat, final=True, secure_link="https://app.example.com/p", contract_id="HR-CON-001-2026-000001")
        assert not ctx.draft, (cat, P.readiness(ctx, cat))
        pdf = R.render_pdf(cat, ctx)
        text = " ".join(_text(pdf).split())
        html = R.render_html(cat, ctx)
        for out, what in ((text, "pdf"), (html, "html")):
            if cat in R.LETTERHEAD_CATEGORIES:     # the offer letter is printed on the organisation's branded letterhead
                assert "Brightwave Analytics Ltd" in out and "| HR" not in out, (cat, what)
            else:
                assert "BRIGHTWAVE ANALYTICS LTD | HR" in out, (cat, what)
            for banned in ("Tenant A", "TENANT A", "ZOIKO", "Zoiko Group", "ZG-ENG", "ZHR-1042", "insert approved asset",
                           "Legal risk level", "Sensitivity level", "{{"):
                assert banned not in out, (cat, what, banned)
        if cat in ("self_disclosure", "job_application", "daily_work_report"):
            assert any(pg.images for pg in PdfReader(io.BytesIO(pdf)).pages), f"{cat}: tick boxes are drawn as empty squares"
            assert "ZapfDingbats" not in pdf.decode("latin-1"), f"{cat}: the old shadowed-box glyph printed as a black square"
    assert "Brightwave Analytics Ltd" in _text(R.render_pdf("offer_letter", P.render_context(world.db, h, "offer_letter", final=True)))


def test_a_revoked_link_cannot_reach_the_hires_other_documents(world):
    """HR re-issuing a link revokes the old one (marked used). The follow-up endpoints (next document, PDF, submit) accept a
    used link only when the candidate signed or declined with it, so a leaked old link gets nothing."""
    from app.modules.doc_templates import signing as _signing
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    view = world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                            "postal_code": "YO1 1AA", "country": "United Kingdom"}).json()
    nda = next(d for d in view["documents"] if d["category"] == "nda")
    leaked = nda["sign_url"].rsplit("/", 1)[1]
    gen = world.db.get(GeneratedDocument, nda["document_id"])
    _signing.issue_candidate_token(world.db, gen)          # HR re-issues: the old link is revoked
    world.db.commit()
    for path in ("next", "pdf"):
        assert world.client.get(f"/public/documents/sign/{leaked}/{path}").status_code == 404, path
    assert world.client.post(f"/public/documents/sign/{leaked}/submit-package").status_code == 404
    assert world.client.get(f"/public/documents/sign/{leaked}").status_code == 404


def test_the_hire_cannot_submit_while_documents_are_held_or_declined(world):
    # a detail only the contract uses is not entered yet: the contract is held (not the hire's doing)
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs",
              json={"values": {k: v for k, v in INPUTS.items() if k != "employment.base_pay"}})
    world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package")
    world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                     "postal_code": "YO1 1AA", "country": "United Kingdom"})
    out = world.client.get(f"/public/onboarding/{token}").json()["submission"]["outstanding"]
    assert {"title": "Employment Contract", "action": "wait for HR to send"} in out, out
    assert world.client.post(f"/public/onboarding/{token}/submit-signed-package").status_code == 409

    # a declined agreement blocks the submission too
    nda = next(d for d in world.client.get(f"/public/onboarding/{token}").json()["documents"] if d["category"] == "nda")
    tok = nda["sign_url"].rsplit("/", 1)[1]
    assert world.client.post(f"/public/documents/sign/{tok}/decline", json={"reason": "Wrong address"}).status_code == 200
    out = world.client.get(f"/public/onboarding/{token}").json()["submission"]["outstanding"]
    assert {"title": "Non-Disclosure Agreement", "action": "contact HR about"} in out, out


def test_submit_details_treats_an_explicit_null_as_missing(world):
    _h, token = _new_hire(world)
    r = world.client.put(f"/public/onboarding/{token}/details", json={"phone": "+44 7700 900123", "address": None, "city": "York",
                         "country": "United Kingdom", "postal_code": "YO1 1AA", "submit": True})
    assert r.status_code == 422 and "address" in r.text, r.text


def test_the_package_panel_and_send_build_the_hires_values_once(world, monkeypatch):
    """Opening the panel used to rebuild the values once per document (~100 queries), which timed out against a distant
    database. Within one request each hire's values are built once (and once more per contract number when sending)."""
    from app.modules.hr import onboarding_package as P
    h, _token = _new_hire(world)
    calls = []
    real = P.build_values
    monkeypatch.setattr(P, "build_values", lambda *a, **k: calls.append(k) or real(*a, **k))
    assert world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").status_code == 200
    assert len(calls) == 1
    calls.clear()
    assert world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").status_code == 200
    assert len(calls) <= 2, calls
    assert P._CACHE_KEY not in world.db.info, "the cache never outlives the request"


def test_without_a_role_profile_the_role_is_generated_from_the_hires_records(world):
    """No saved Role Profile matches: the documents use one built from the job description / requisition / position, the
    panel says so, and the role no longer holds documents back. A short requisition note is never printed."""
    from app.modules.hr import onboarding_package as P
    from app.modules.hr.models import JobDescription, RecruitmentCandidate, RecruitmentRequisition
    h, _token = _new_hire(world)
    h.position = "Backend developer"
    req = RecruitmentRequisition(title="Backend developer", department="Engineering", organization_id=1,
                                 description="need a backend developer", requirements="Python\nPostgreSQL")
    world.db.add(req)
    world.db.flush()
    world.db.add(RecruitmentCandidate(name="Nora Newstarter", email=h.email, position="Backend developer", organization_id=1,
                                      requisition_id=req.id, onboarding_new_hire_id=h.id))
    world.db.commit()
    role = P.generated_role(world.db, h)
    assert role["generated"] and role["title"] == "Backend developer"
    assert "need a backend developer" not in str(role), "an internal note is not printed"
    assert role["about"][0].startswith("The Backend developer in the Engineering team")
    assert role["required_skills"] == [] or all(len(s.split()) >= 2 for s in role["required_skills"])
    assert len(role["kpi_areas"]) >= 4 and role["contract_duties"].startswith("The main duties of the role are to ")
    docs = _states(world, h)
    assert not any(m["key"].startswith(("role.", "kpi.")) or m["key"] == "employment.duties_paragraph"
                   for d in docs.values() for m in d["missing_fields"])
    pkg = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()
    assert any(w["code"] == "role_profile_generated" for w in pkg["warnings"])

    # a job description with the position's title is preferred, and a saved role profile always wins
    world.db.add(JobDescription(organization_id=1, title="Backend developer", status="APPROVED",
                                purpose="Builds and runs the services behind our products, keeping them fast, secure and reliable.",
                                key_responsibilities=["Design and build APIs", "Keep services monitored and reliable"],
                                requirements_essential=["Python", "SQL databases"]))
    world.db.commit()
    role = P.generated_role(world.db, h)
    assert role["generated_from"] == "the job description"
    assert role["responsibility_groups"][0]["bullets"] == ["Design and build APIs.", "Keep services monitored and reliable."]
    assert role["offer_responsibilities"][0] == "Design and build APIs."


def test_conflict_of_opportunities_and_non_solicitation_print_standard_wording_until_counsel_adds_their_own(world):
    from types import SimpleNamespace
    from app.modules.hr import onboarding_package as P
    h, _token = _new_hire(world)
    ctx = P.render_context(world.db, h, "nda", final=True)
    kind, text = ctx.clause_value("non_solicitation")
    assert kind == "text" and "will not, directly or indirectly, solicit" in text and "{party}" not in text
    assert ctx.clause_value("conflict_of_opportunities")[0] == "text"
    assert not {"non_solicitation", "conflict_of_opportunities"} & set(P.readiness(ctx, "nda")["missing_clauses"])
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    P.save_config(world.db, actor, {"clauses": {"non_solicitation": {"text": "Counsel's own wording."}}})
    assert P.render_context(world.db, h, "nda", final=True).clause_value("non_solicitation") == ("text", "Counsel's own wording.")
    listed = {c["key"]: c for c in world.get("a_admin", "/hr/onboarding/package/settings").json()["clauses"]}
    assert listed["conflict_of_opportunities"]["standard_text"] and listed["conflict_of_opportunities"]["required"] is False


def test_new_hire_fills_in_the_complete_and_return_forms_online_and_hr_sees_the_filled_document(world):
    from app.modules.hr.models import OnboardingDocument
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": {
        **_all_clauses(), "governing_law": {"text": GOVERNING_LAW}}}).status_code == 200
    h, token = _new_hire(world)
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS}).status_code == 200
    issued = {i["category"] for i in world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package").json()["issued"]}
    assert {"self_disclosure", "job_application"} <= issued

    form = world.client.get(f"/public/onboarding/{token}/package-forms/self_disclosure").json()
    assert form["editable"] and form["status"] == "requested"
    types = [i["type"] for i in form["items"]]
    assert "choice" in types and "table" in types and "text" in types and types.count("signature") == 1
    assert not any("Use Only" in (i.get("text") or "") for i in form["items"]), "the HR-only section is not on the form"
    q1, q3 = [i for i in form["items"] if i["type"] == "choice"][:2]
    assert "Tenant A Ltd" in q1["label"] and q1["options"] == ["Yes", "No"]
    table = next(i for i in form["items"] if i["type"] == "table")
    text = next(i for i in form["items"] if i["type"] == "text")
    sig = next(i for i in form["items"] if i["type"] == "signature")

    answers = form["answers"]
    answers[q1["id"]] = "No"
    answers[table["id"]][0] = ["Riverside Tutors", "Maths tutor", "Weekend tutoring", "4"]
    answers[q3["id"]] = "No"
    answers[text["id"]] = "Nothing to correct."
    # a draft is saved without submitting; the signature is still needed to submit
    saved = world.client.put(f"/public/onboarding/{token}/package-forms/self_disclosure", json={"answers": answers})
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["answers"][q1["id"]] == "No" and saved["status"] == "requested"
    r = world.client.post(f"/public/onboarding/{token}/package-forms/self_disclosure/submit", json={"answers": answers})
    assert r.status_code == 422 and sig["id"] in r.json()["detail"]["errors"]
    answers[sig["id"]] = {"name": "Nora Newstarter", "confirmed": True}
    r = world.client.post(f"/public/onboarding/{token}/package-forms/self_disclosure/submit", json={"answers": answers})
    assert r.status_code == 200, r.text
    doc = {d["category"]: d for d in r.json()["documents"]}["self_disclosure"]
    assert doc["status"] == "pending" and doc["uploaded"], "in HR's review queue like an upload"
    assert world.client.put(f"/public/onboarding/{token}/package-forms/self_disclosure", json={"answers": answers}).status_code == 400

    # HR: the answers, and the full filled document (PDF and Word)
    view = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/self_disclosure/form").json()
    assert view["answers"][q1["id"]] == "No" and view["signed_name"] == "Nora Newstarter"
    pdf = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/self_disclosure/download")
    assert pdf.status_code == 200
    text_pdf = _text(pdf.content)
    for expected in ("Riverside Tutors", "Maths tutor", "Nothing to correct.", "Answer: No", "Nora Newstarter",
                     "Signed electronically"):
        assert expected in text_pdf, expected
    assert "DRAFT" not in text_pdf
    row = world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id, category="self_disclosure").one()
    assert "Riverside Tutors" in _text(storage.get_store().get(row.file_path)), "the returned document HR reviews is the filled form"
    docx = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/self_disclosure/download?format=docx")
    assert docx.status_code == 200 and docx.content[:2] == b"PK"

    # HR rejects: the form opens again with the answers kept, and can be submitted again
    r = world.put("a_admin", f"/hr/onboarding/documents/{row.id}", json={"status": "rejected", "rejection_reason": "Add the hours."})
    assert r.status_code == 200, r.text
    again = world.client.get(f"/public/onboarding/{token}/package-forms/self_disclosure").json()
    assert again["editable"] and again["rejection_reason"] == "Add the hours." and again["answers"][q1["id"]] == "No"
    assert world.client.post(f"/public/onboarding/{token}/package-forms/self_disclosure/submit", json={"answers": again["answers"]}).status_code == 200

    # the job application form works the same way
    app_form = world.client.get(f"/public/onboarding/{token}/package-forms/job_application").json()
    assert any(i["type"] == "table" and "Institution" in i["headers"] for i in app_form["items"])
    assert world.client.get(f"/public/onboarding/{token}/package-forms/offer_letter").status_code == 404
    ans = app_form["answers"]
    for item in app_form["items"]:
        if item["type"] == "choice":
            ans[item["id"]] = item["options"][0]
        if item["type"] == "table" and "Institution" in item["headers"]:
            ans[item["id"]][0] = ["University of York", "2015", "2018", "BSc Computer Science", "2018", "2:1"]
        if item["type"] == "signature":
            ans[item["id"]] = {"name": "Nora Newstarter", "confirmed": True}
        if item["type"] == "answer":
            ans[item["id"]] = "No convictions."
    r = world.client.post(f"/public/onboarding/{token}/package-forms/job_application/submit", json={"answers": ans})
    assert r.status_code == 200, r.text
    filled = _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/job_application/download").content)
    assert "University of York" in filled and "BSc Computer Science" in filled and "nora.newstarter@example.com" in filled
    assert "Not provided" not in filled, "a missing prefill is left blank, not filled with printed fallback text"
    assert not any(i["type"] == "answer" for i in app_form["items"]), "the privacy notice is read, not answered"
    panel = {d["category"]: d for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"]}
    assert panel["job_application"]["filled_online"] and panel["job_application"]["state"] == "needs_review"
    preview = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/job_application/preview.pdf")
    assert "University of York" in _text(preview.content), "Preview shows the filled form"


def test_merge_fields_in_counsel_wording_are_filled_and_never_printed_raw(world):
    """2026-11-18: counsel wording written with merge fields ({{conflict_disclosure_channel}}, {{ip_assignment_term}}, ...)
    printed the braces in the NDA the new hire signs. They are filled from the hire's records, the HR contact or standard
    wording; one with no value at all holds the document instead of printing "{{…}}"."""
    clauses = _all_clauses()
    clauses["conflict_of_opportunities"] = {"text": "The employee should seek guidance through {{conflict_disclosure_channel}}."}
    clauses["confidentiality_and_ip"] = {"text": "Rights pass for {{ip_assignment_term}} and within {{ip_assignment_territory}}; "
                                                 "pre-existing works are declared in {{pre_existing_ip_schedule}}. Employer: "
                                                 "{{legal_employer_name}}; role: {{job_title}}."}
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": clauses}).status_code == 200
    h, _token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    world.db.expire_all()
    with P.values_cache(world.db):
        ctx = P.render_context(world.db, h, "nda", final=True)
        conflict = ctx.clause_value("conflict_of_opportunities")[1]
        ip = ctx.clause_value("confidentiality_and_ip")[1]
    assert conflict == "The employee should seek guidance through the HR team at hr@tenant-a.example.com."
    assert "the full term of each right" in ip and "all countries of the world" in ip and "Analyst" in ip and "{{" not in ip
    assert "a written list given to the Employer before the start date" in ip

    # an organisation-specific merge field nobody entered holds the document, it is not printed raw
    clauses["confidentiality_and_ip"] = {"text": "See the notice at {{employee_privacy_notice_url}}."}
    world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": clauses})
    nda = next(d for d in world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()["documents"] if d["category"] == "nda")
    assert not nda["ready"]
    missing = {f["key"]: f for f in nda["missing_fields"]}
    assert missing["clause.employee_privacy_notice_url"]["meaning"] == "Employee privacy notice link"
    assert "Clause details" in missing["clause.employee_privacy_notice_url"]["source"]
    # entered once in Company Profile › Clause details: the NDA prints it
    r = world.put("a_admin", "/hr/onboarding/company-profile", json={"clause_employee_privacy_notice_url": "https://tenant-a.example.com/privacy"})
    assert r.status_code == 200, r.text
    world.db.expire_all()
    with P.values_cache(world.db):
        ctx = P.render_context(world.db, h, "nda", final=True)
        assert ctx.clause_value("confidentiality_and_ip")[1] == "See the notice at https://tenant-a.example.com/privacy."
        assert "clause.employee_privacy_notice_url" not in P.readiness(ctx, "nda")["missing_fields"]


def test_the_nda_prints_the_one_non_solicitation_period_and_a_real_non_competition_clause(world):
    from types import SimpleNamespace
    from app.modules.hr import company_profile
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    company_profile.save_profile(world.db, actor, {"non_solicit_post_termination_months": 24, "nda_non_solicit_months": 12,
                                                   "nda_non_compete_months": 6})
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, _token = _new_hire(world)
    world.db.expire_all()
    with P.values_cache(world.db):
        ctx = P.render_context(world.db, h, "nda", final=True)
        assert ctx.field_value("company.nda_non_solicit_months") == "24", "the period set under Legal & policy defaults"
        kind, text = ctx.clause_value("non_competition")
    assert kind == "text" and "For 6 months after the" in text and "only to the extent the law" in text
    spec = {f["key"] for f in company_profile.fields_spec()}
    assert "nda_non_solicit_months" not in spec and "clause_speak_up_channel" in spec


# ── 2026-11-18: offer type, typed pay, where held documents are fixed ─────────────────────────────────────────────────

def _profiles(world):
    from types import SimpleNamespace
    from app.modules.hr import company_profile, onboarding_profiles
    actor = SimpleNamespace(id=world.u["a_admin"].id, organization_id=1)
    onboarding_profiles.save_engagement(world.db, actor, "ascend-associate", {
        "name": "Ascend Associate", "remuneration_type": "stipend", "remuneration_label": "Monthly Stipend",
        "assessment_months": 6, "default": True})
    onboarding_profiles.save_engagement(world.db, actor, "full-time-employee", {
        "name": "Full-time Employee", "employment_type": "Full-time, permanent", "remuneration_type": "salary",
        "remuneration_label": "Salary", "assessment_months": 3})
    company_profile.save_profile(world.db, actor, {"employment_types": [
        {"id": "et_full_time", "name": "Full-time employees", "basis": "full_time", "active": True}], "notice_rules": [
        {"employee_type": "all", "applies_when": "any", "value": 15, "unit": "business_days", "active": True},
        {"employee_type": "et_full_time", "applies_when": "any", "value": 1, "unit": "months", "active": True}]})
    return actor


def test_a_full_time_hire_gets_the_full_time_profile_and_its_notice_not_the_programme_default(world):
    _profiles(world)
    # each hire is created with its employment type (changing it afterwards could be read stale by the API's session)
    h, _token = _new_hire(world, "full_time")
    pkg = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()
    assert pkg["engagement"] == {"slug": "full-time-employee", "name": "Full-time Employee", "source": "employment_type"}
    with P.values_cache(world.db):
        values = P._values_for(world.db, h, P._config_for(world.db, 1))
    assert values["employment.notice_text"] == "1 month's written notice"
    assert values["engagement.remuneration_label"] == "Salary"

    # an internship hire keeps the programme (the organisation default)
    intern, _token = _new_hire(world, "internship", email="ian.intern@example.com")
    assert world.get("a_admin", f"/hr/onboarding/new-hires/{intern.id}/package").json()["engagement"]["slug"] == "ascend-associate"


def test_the_offer_type_chosen_on_the_offer_decides_the_hires_documents(world):
    from app.modules.hr.models import RecruitmentCandidate, RecruitmentOffer
    _profiles(world)
    h, _token = _new_hire(world)
    cand = RecruitmentCandidate(organization_id=1, name=h.candidate_name, email=h.email, position="Analyst",
                                onboarding_new_hire_id=h.id)
    world.db.add(cand)
    world.db.commit()
    r = world.post("a_admin", "/hr/recruitment/offers", json={
        "candidate_id": cand.id, "candidate_name": h.candidate_name, "position": "Analyst",
        "engagement_profile_slug": "full-time-employee", "salary": "12000", "pay_period": "monthly", "work_country": "IN"})
    assert r.status_code in (200, 201), r.text
    body = r.json()
    assert body["engagement_profile_slug"] == "full-time-employee"
    assert body["employment_type"] == "full_time" and body["probation_months"] == 3, "terms filled from the offer type"
    bad = world.post("a_admin", "/hr/recruitment/offers", json={"candidate_name": "X Person", "position": "Analyst",
                                                                "engagement_profile_slug": "no-such-type"})
    assert bad.status_code in (400, 422)
    world.db.expire_all()
    pkg = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package").json()
    assert pkg["engagement"]["source"] == "offer" and pkg["engagement"]["slug"] == "full-time-employee"
    with P.values_cache(world.db):
        values = P._values_for(world.db, h, P._config_for(world.db, 1))
    assert values["employment.pay_statement"].startswith("₹12,000 per month"), values["employment.pay_statement"]
    assert world.db.get(RecruitmentOffer, body["id"]).engagement_profile_slug == "full-time-employee"


def test_a_missing_salary_is_typed_in_the_panel_and_printed_formatted(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, _token = _new_hire(world)
    inputs = {k: v for k, v in INPUTS.items() if k != "employment.base_pay"}
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": inputs})
    offer = _states(world, h)["offer_letter"]
    pay = next(f for f in offer["missing_fields"] if f["key"] == "employment.base_pay")
    assert pay["editable"] is True, "the salary gap is offered as a box HR can type in (it was a computed, untypeable value)"
    assert not any(f["key"] == "employment.pay_statement" for f in offer["missing_fields"])

    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": {"employment.base_pay": "42000"}})
    assert r.status_code == 200, r.text
    world.db.expire_all()
    with P.values_cache(world.db):
        values = P._values_for(world.db, h, P._config_for(world.db, 1))
    assert values["employment.pay_statement"] == "£42,000.00 per month"
    assert values["employment.base_pay"] == "£42,000.00 per month", "the contract's base pay prints the same formatted amount"
    offer = next(d for d in r.json()["documents"] if d["category"] == "offer_letter")
    assert not any(f["key"] == "employment.base_pay" for f in offer["missing_fields"])


def test_clause_details_can_be_filled_from_the_panel_and_settings_gaps_say_where_to_go(world):
    clauses = _all_clauses()
    clauses["confidentiality_and_ip"] = {"text": "See the notice at {{employee_privacy_notice_url}}."}
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": clauses}).status_code == 200
    h, _token = _new_hire(world)
    nda = _states(world, h)["nda"]
    f = next(x for x in nda["missing_fields"] if x["key"] == "clause.employee_privacy_notice_url")
    assert f["editable"] and f["org_wide"] and f["settings_path"].endswith("#company-profile-clauses")
    r = world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs",
                  json={"values": {"clause.employee_privacy_notice_url": "https://tenant-a.example.com/privacy"}})
    assert r.status_code == 200, r.text
    nda = next(d for d in r.json()["documents"] if d["category"] == "nda")
    assert not any(x["key"] == "clause.employee_privacy_notice_url" for x in nda["missing_fields"])
    from app.modules.hr import company_profile
    assert company_profile.get_profile(world.db, 1)["clause_employee_privacy_notice_url"] == "https://tenant-a.example.com/privacy"
    assert world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs",
                     json={"values": {"clause.made_up": "x"}}).status_code == 422


# ── "Edit / Fill missing gaps": a whole-document wording fix for one unsent document ───────────────────────────────

SENTINEL = "EDIT-SENTINEL-7731"
UNSAVED = "UNSAVED-PREVIEW-7731"
DECLINED_EDIT = "DECLINED-EDIT-7731"


def test_per_hire_edit_validates_saves_previews_and_freezes_when_issued(world):
    h, _token = _new_hire(world)
    path = f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/edit"
    view = world.get("a_admin", path)
    assert view.status_code == 200, view.text
    view = view.json()
    assert view["editable"] is True and view["edited"] is False and view["content"]
    assert view["placeholders"]["fields"] and "paragraph" in {b["type"] for b in view["content"]}
    assert world.get("b_admin", path).status_code == 404, "another organisation cannot open this hire's document"

    content = view["content"] + [{"type": "paragraph", "text": f"{SENTINEL} {{{{worker.full_name}}}}"}]
    assert world.put("b_admin", path, json={"content": content}).status_code == 404
    assert world.delete("b_admin", path).status_code == 404
    assert world.post("b_admin", path + "/preview.pdf", json={"content": content}).status_code == 404

    bad = world.put("a_admin", path, json={"content": [{"type": "paragraph", "text": "x", "style": "huge"}]})
    assert bad.status_code == 422 and "style" in bad.text
    assert world.get("a_admin", path).json()["edited"] is False, "an invalid edit is never saved"

    saved = world.put("a_admin", path, json={"content": content, "values": {"employment.base_pay": "GBP 51,000 per year"}})
    assert saved.status_code == 200, saved.text
    kpi = next(d for d in saved.json()["documents"] if d["category"] == "daily_kpi")
    assert kpi["edited"] is True
    assert saved.json()["inputs"]["employment.base_pay"] == "GBP 51,000 per year", "gaps and wording save together"

    preview = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/preview.pdf")
    assert preview.status_code == 200 and SENTINEL in _text(preview.content)
    download = world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/download?format=pdf")
    assert download.status_code == 200 and SENTINEL in _text(download.content)

    # an unsaved preview shows the typed wording and values without changing the saved document
    draft = world.post("a_admin", path + "/preview.pdf", json={
        "content": view["content"] + [{"type": "paragraph", "text": UNSAVED}],
        "values": {"employment.base_pay": "GBP 99,000 per year"}})
    assert draft.status_code == 200, draft.text
    assert UNSAVED in _text(draft.content)
    assert SENTINEL not in _text(draft.content)
    assert SENTINEL in _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/preview.pdf").content)

    sent = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package", json={"categories": ["daily_kpi"]})
    assert sent.status_code == 200, sent.text
    assert [x["category"] for x in sent.json()["issued"]] == ["daily_kpi"]
    row = world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id, category="daily_kpi").one()
    source = P.issued_meta(row)["source"]
    assert source["kind"] == "hire_edit" and SENTINEL in json.dumps(source["content"]), \
        "the issued copy freezes the exact wording, so later edits cannot rewrite it"
    issued_pdf = storage.get_store().get(row.file_path)
    assert SENTINEL in _text(issued_pdf)

    locked = world.get("a_admin", path).json()
    assert locked["editable"] is False and SENTINEL in json.dumps(locked["content"]), "the editor shows the sent wording read-only"
    assert world.put("a_admin", path, json={"content": content}).status_code == 409
    assert world.delete("a_admin", path).status_code == 409
    assert world.post("a_admin", path + "/preview.pdf", json={"content": content}).status_code == 409


def test_per_hire_edit_can_be_reset_to_the_standard_wording(world):
    h, _token = _new_hire(world)
    path = f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/edit"
    view = world.get("a_admin", path).json()
    content = view["content"] + [{"type": "paragraph", "text": SENTINEL}]
    assert world.put("a_admin", path, json={"content": content}).status_code == 200
    assert SENTINEL in _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/preview.pdf").content)
    reset = world.delete("a_admin", path)
    assert reset.status_code == 200, reset.text
    assert next(d for d in reset.json()["documents"] if d["category"] == "daily_kpi")["edited"] is False
    assert SENTINEL not in _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/daily_kpi/preview.pdf").content)
    assert world.get("a_admin", path).json()["content"] == view["content"]


def test_a_declined_document_previews_the_replacement_draft_and_freezes_it_on_resend(world):
    assert world.put("a_admin", "/hr/onboarding/package/settings", json={**SETTINGS, "clauses": _all_clauses()}).status_code == 200
    h, token = _new_hire(world)
    world.put("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/inputs", json={"values": INPUTS})
    assert world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package", json={"categories": ["nda"]}).status_code == 200
    world.client.put(f"/public/onboarding/{token}/details", json={"address": "5 River Road", "city": "York",
                                                                  "postal_code": "YO1 1AA", "country": "United Kingdom"})
    nda = next(d for d in world.client.get(f"/public/onboarding/{token}").json()["documents"] if d["category"] == "nda")
    tok = nda["sign_url"].rsplit("/", 1)[1]
    assert world.client.post(f"/public/documents/sign/{tok}/decline", json={"reason": "Wrong address"}).status_code == 200

    path = f"/hr/onboarding/new-hires/{h.id}/package/nda/edit"
    view = world.get("a_admin", path).json()
    assert view["state"] == "declined" and view["editable"] is True
    assert world.put("a_admin", path, json={"content": view["content"] + [{"type": "paragraph", "text": DECLINED_EDIT}]}).status_code == 200
    # the refused copy is no longer what HR previews or downloads: the replacement draft is
    assert DECLINED_EDIT in _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/nda/preview.pdf").content)
    assert DECLINED_EDIT in _text(world.get("a_admin", f"/hr/onboarding/new-hires/{h.id}/package/nda/download?format=pdf").content)
    assert DECLINED_EDIT in json.dumps(world.get("a_admin", path).json()["content"])

    sent = world.post("a_admin", f"/hr/onboarding/new-hires/{h.id}/send-package", json={"categories": ["nda"]})
    assert sent.status_code == 200 and [x["category"] for x in sent.json()["issued"]] == ["nda"], sent.text
    row = world.db.query(OnboardingDocument).filter_by(onboarding_new_hire_id=h.id, category="nda").one()
    source = P.issued_meta(row)["source"]
    assert source["kind"] == "hire_edit" and DECLINED_EDIT in json.dumps(source["content"])
    assert DECLINED_EDIT in _text(storage.get_store().get(row.file_path))
    assert world.put("a_admin", path, json={"content": view["content"]}).status_code == 409, "the replacement is now sent and frozen"
