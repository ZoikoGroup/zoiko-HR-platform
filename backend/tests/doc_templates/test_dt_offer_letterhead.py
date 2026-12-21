"""Offer letters print on the organisation's branded letterhead: logo and name in the header, a faint logo/name mark behind
the text, contact rows and bands in the footer — for the recruitment offer letter (engine) and the onboarding package's."""
import io
import pathlib
from types import SimpleNamespace

from pypdf import PdfReader

from app.modules.doc_templates import letterhead_design as LD
from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr import company_profile as CP
from app.modules.hr import onboarding_package as P
from app.modules.hr import onboarding_package_render as R

LOGO = (pathlib.Path(__file__).resolve().parents[2] / "app" / "email_templates" / "assets" / "zoikohr-logo-email@2x.png").read_bytes()
CONTACTS = {"phone": "+1-800-484-5574", "website": "https://www.example-industries.com/",
            "general_email": "info@example-industries.com"}


def _brand(**kw):
    base = dict(name="Example Industries Pvt. Limited", logo=LOGO, phone="+1-800-484-5574", email="info@example-industries.com",
                website="www.example-industries.com", address="17, 7th Main Road, Bengaluru 560038, India")
    return LD.Brand(**{**base, **kw})


def _text(pdf: bytes) -> str:
    return " ".join(renderer.pdf_text(pdf).split())


def _images_per_page(pdf: bytes) -> list:
    return [len(p.images) for p in PdfReader(io.BytesIO(pdf)).pages]


def _offer_input(brand, blocks=None):
    blocks = blocks or ([{"type": "letterhead"}, {"type": "paragraph", "text": "30 November 2026 · Reference OFR-1"},
                         {"type": "paragraph", "text": "Casey Candidate, 1 Road, Leeds"},
                         {"type": "heading", "text": "Conditional offer of employment", "level": 1},
                         {"type": "heading", "text": "Main terms", "level": 2}]
                        + [{"type": "paragraph", "text": f"Term {i}: the wording of this offer."} for i in range(60)])
    return renderer.RenderInput(blocks=blocks, value_of=lambda k: "", raw_values={}, clause_text=lambda k: None,
                                required_clause_keys=[], document_number="TA-2026-000001", title="Offer",
                                letterhead={"legal_name": "Example Industries Pvt. Limited"}, visual_profile="offer_letter",
                                brand=brand)


# ── the design itself ────────────────────────────────────────────────────────────────────────────────────────────────

def test_platform_default_colours_become_the_letterhead_colours_and_own_colours_are_kept():
    assert LD.colours("#0B3D91", "#00A3E0") == (LD.LETTERHEAD_PRIMARY, LD.LETTERHEAD_ACCENT)
    assert LD.colours(None, "") == (LD.LETTERHEAD_PRIMARY, LD.LETTERHEAD_ACCENT)
    assert LD.colours("#0a7c3e", "#ffb400") == ("#0A7C3E", "#FFB400")
    assert LD.colours("green", "#12345") == (LD.LETTERHEAD_PRIMARY, LD.LETTERHEAD_ACCENT)
    assert LD.display_website("HTTPS://www.example.com/") == "www.example.com"


def test_contact_rows_hold_only_what_was_entered_and_the_text_area_grows_without_them():
    full = _brand()
    assert [[k for k, _ in row] for row in full.contact_rows()] == [["phone"], ["email", "web"], ["pin"]]
    bare = _brand(phone="", email="", website="", address="")
    assert bare.contact_rows() == [] and bare.bottom_space() < full.bottom_space()
    assert [[k for k, _ in row] for row in _brand(phone="", website="").contact_rows()] == [["email"], ["pin"]]


def test_every_page_of_the_pdf_carries_the_letterhead_and_the_letterhead_block_is_not_printed_twice():
    pdf = renderer.render_pdf(_offer_input(_brand()))
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) >= 2, "long enough to check the later pages too"
    for i, page in enumerate(pages, 1):
        text = " ".join((page.extract_text() or "").split())
        for expected in ("Example Industries Pvt. Limited", "+1-800-484-5574", "info@example-industries.com",
                         "www.example-industries.com", "Bengaluru 560038", f"Page {i} of {len(pages)}"):
            assert expected in text, (i, expected)
        assert text.count("Example Industries Pvt. Limited") == 1, "the content's letterhead block is not printed as well"
    assert all(n >= 2 for n in _images_per_page(pdf)), "logo in the header and the faint mark behind the text"
    assert "ZapfDingbats" not in pdf.decode("latin-1"), "icons are drawn, not font glyphs"


def test_without_a_logo_the_name_alone_heads_the_letter_and_marks_the_background():
    pdf = renderer.render_pdf(_offer_input(_brand(logo=None, phone="", email="", website="", address="")))
    assert "Example Industries Pvt. Limited" in _text(pdf)
    assert all(n == 1 for n in _images_per_page(pdf)), "only the background mark (the name) is an image"
    unreadable = renderer.render_pdf(_offer_input(_brand(logo=b"not an image")))
    assert "Example Industries Pvt. Limited" in _text(unreadable), "a broken logo never stops the letter"


def test_the_html_letter_has_the_same_letterhead():
    html = renderer.render_html(_offer_input(_brand()))
    assert html.count("<body>") == 1 and "<svg" in html and "data:image/png;base64," in html
    for expected in ("Example Industries Pvt. Limited", "+1-800-484-5574", "info@example-industries.com",
                     "www.example-industries.com", "Document TA-2026-000001"):
        assert expected in html, expected
    assert "#0f4c5c" not in html, "the fixed teal is replaced by the organisation's colour"
    assert "<script" not in html.lower()


def test_letters_other_than_offer_letters_keep_the_standard_layout():
    inp = _offer_input(_brand())
    inp.visual_profile = "standard"
    assert "+1-800-484-5574" not in _text(renderer.render_pdf(inp))
    assert "<svg" not in renderer.render_html(inp)


# ── wired into both offer letters ────────────────────────────────────────────────────────────────────────────────────

def _profile(world, **extra):
    CP.save_profile(world.db, SimpleNamespace(id=world.u["a_admin"].id, organization_id=1), {**CONTACTS, **extra})
    P.save_logo(world.db, world.u["a_admin"], LOGO)
    world.db.commit()


def test_the_recruitment_offer_letter_is_issued_on_the_letterhead(world):
    from tests.doc_templates.test_dt_recruitment import _issue, _ready_offer
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    _profile(world, brand_primary="#0A7C3E", brand_accent="#FFB400")
    _cand, o = _ready_offer(world)
    letter, _token = _issue(world, o)
    row = world.db.get(GeneratedDocument, letter["id"])
    store = storage.get_store()
    pdf = store.get(row.pdf_path)
    text = _text(pdf)
    for expected in ("Tenant A Employer Ltd", "+1-800-484-5574", "info@example-industries.com", "www.example-industries.com",
                     "Conditional offer of employment", "Dear Casey"):
        assert expected in text, expected
    assert all(n >= 2 for n in _images_per_page(pdf))
    html = store.get(row.rendered_html_path).decode("utf-8")
    assert "#0a7c3e" in html.lower() and "www.example-industries.com" in html, "the organisation's own colour and contacts"


def test_the_package_offer_letter_is_on_the_letterhead_and_the_other_documents_are_not(world):
    from tests.doc_templates.test_dt_template_fill import _complete_hire
    h = _complete_hire(world)
    _profile(world)
    ctx = P.render_context(world.db, h, "offer_letter", final=True, secure_link="https://app.example.com/p/t", contract_id="C-1",
                           fresh=True)
    assert ctx.brand is not None and ctx.primary == LD.LETTERHEAD_PRIMARY, "default colours: the letterhead's navy throughout"
    pdf = R.render_pdf("offer_letter", ctx)
    text = _text(pdf)
    for expected in ("Zoiko Test Industries Private Limited", "+1-800-484-5574", "www.example-industries.com",
                     "17, 2nd Floor, 7th Main Road", "HR-HIR-011 | v"):
        assert expected in text, expected
    assert "| HR" not in text and all(n >= 2 for n in _images_per_page(pdf))
    html = R.render_html("offer_letter", ctx)
    assert "<svg" in html and "+1-800-484-5574" in html
    nda_ctx = P.render_context(world.db, h, "nda", final=True, fresh=True)
    assert nda_ctx.brand is None
    assert "| HR" in _text(R.render_pdf("nda", nda_ctx)), "the agreements keep the running header"
    template_set = _text(P.template_set_pdf(world.db, 1))
    assert "+1-800-484-5574" in template_set, "the blank template set shows the offer letter on the letterhead too"


# ── letters made before the letterhead ───────────────────────────────────────────────────────────────────────────────

def _old_design_letter(world, monkeypatch):
    """An approved offer whose letter was generated before offer letters were printed on the letterhead."""
    from app.modules.doc_templates import service as doc_service
    from tests.doc_templates.test_dt_recruitment import _ready_offer
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": False}).status_code == 200
    _profile(world)
    _cand, o = _ready_offer(world)
    assert world.post("a_admin", f"/hr/recruitment/offers/{o['id']}/approve", json={"comment": "ok"}).status_code == 200
    with monkeypatch.context() as m:
        m.setattr(doc_service, "offer_brand", lambda ctx, info: None)
        assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter").status_code == 201
    old = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document")
    return o, old


def test_an_unsent_letter_from_before_the_letterhead_is_replaced_when_hr_opens_the_offer(world, monkeypatch):
    from app.modules.doc_templates import service as doc_service
    o, view = _old_design_letter(world, monkeypatch)
    assert view.status_code == 200, view.text
    letter = view.json()["letter"]
    new = world.db.get(GeneratedDocument, letter["id"])
    assert LD.HTML_MARK.encode() in doc_service.file_bytes(new, "html"), "the preview HR opens is on the letterhead"
    assert letter["status"] == "HUMAN_APPROVED", "the offer's approval still covers the fresh letter"
    replaced = [d for d in world.db.query(GeneratedDocument).filter(GeneratedDocument.source_ref == f"recruitment_offer:{o['id']}",
                                                                   GeneratedDocument.status == "CANCELLED").all()
                if "letterhead" in (d.cancel_reason or "")]
    assert len(replaced) == 1, "the old-design letter is cancelled (it was never sent) and replaced"
    assert LD.HTML_MARK.encode() not in doc_service.file_bytes(replaced[0], "html")
    again = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]
    assert again["id"] == letter["id"], "a letter already on the letterhead is not regenerated again"
    sent = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send")
    assert sent.status_code == 200, sent.text
    issued = world.db.get(GeneratedDocument, world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"])
    assert issued.status == "ISSUED" and LD.HTML_MARK.encode() in doc_service.file_bytes(issued, "html")
    assert "+1-800-484-5574" in _text(doc_service.file_bytes(issued, "pdf"))
    # resending the letter mails a fresh link and records it (it used to fail after the mail went out: `state` was not imported)
    resent = world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/resend")
    assert resent.status_code == 200, resent.text
    world.db.expire_all()
    assert world.db.get(GeneratedDocument, issued.id).delivered_via == "email"


def test_sending_an_old_design_letter_sends_it_on_the_letterhead_and_sent_letters_are_never_replaced(world, monkeypatch):
    from app.modules.doc_templates import service as doc_service
    from app.modules.hr import recruitment_documents as RD
    from app.modules.hr.models import RecruitmentOffer
    o, _view = _old_design_letter(world, monkeypatch)
    # the dialog was opened before the upgrade: make the stored letter old again, then send straight away
    offer = world.db.get(RecruitmentOffer, o["id"])
    current = world.db.get(GeneratedDocument, offer.document_id)
    monkeypatch.setattr(RD, "_on_letterhead", lambda db, doc: doc.id != current.id)
    assert world.post("a_hr", f"/hr/recruitment/offers/{o['id']}/letter/send").status_code == 200
    world.db.expire_all()
    offer = world.db.get(RecruitmentOffer, o["id"])
    issued = world.db.get(GeneratedDocument, offer.document_id)
    assert issued.id != current.id and issued.status == "ISSUED"
    # once sent, an old-design letter stays exactly as it is
    monkeypatch.setattr(RD, "_on_letterhead", lambda db, doc: False)
    before = issued.pdf_sha256
    assert world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document").json()["letter"]["id"] == issued.id
    world.db.expire_all()
    assert world.db.get(GeneratedDocument, issued.id).pdf_sha256 == before


def test_if_the_fresh_letter_cannot_be_made_now_the_old_one_is_kept(world, monkeypatch):
    from app.modules.doc_templates import preflight
    from app.modules.hr import recruitment_documents as RD
    o, view = _old_design_letter(world, monkeypatch)
    letter_id = view.json()["letter"]["id"]
    monkeypatch.setattr(RD, "_on_letterhead", lambda db, doc: False)            # the stored letter counts as old
    real = preflight.run_preflight
    monkeypatch.setattr(preflight, "run_preflight", lambda *a, **k: SimpleNamespace(**{**vars(real(*a, **k)), "allowed": False}))
    after = world.get("a_hr", f"/hr/recruitment/offers/{o['id']}/document")
    assert after.status_code == 200 and after.json()["letter"]["id"] == letter_id
    assert after.json()["letter"]["status"] == "HUMAN_APPROVED", "kept as it was, never left cancelled"
