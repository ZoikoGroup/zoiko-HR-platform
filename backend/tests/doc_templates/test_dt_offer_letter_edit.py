"""Offer documents window: one offer's letter edited on the page (its details stay linked, the company's letter does not change)
and signed with an uploaded signature."""
import io

import docx
import fitz
import pytest
from PIL import Image, ImageDraw

from app.modules.doc_templates import renderer, storage
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.hr import offer_letter_edit as E, offer_letter_template as T
from app.modules.hr.models import RecruitmentOffer
from tests.doc_templates.p2_support import activate
from tests.doc_templates.test_dt_offer_letter_template import BASE, _upload
from tests.doc_templates.test_dt_recruitment import _candidate, _offer

PROFILE = "/hr/onboarding/company-profile"
LINES = ("OFFER OF EMPLOYMENT", "Dear [Candidate Name],", "We are pleased to offer you the position of [Job Title].",
         "You will receive a joining bonus of [Bonus Percentage] percent.", "Your laptop is provided on the first day.",
         "For Tenant A Ltd,", "[Authorised Signatory Name]", "[Authorised Signatory Designation]")


def _letter(lines=LINES) -> bytes:
    d = docx.Document()
    for t in lines:
        d.add_paragraph(t)
        if t.startswith("For "):
            d.add_paragraph("")
            d.add_paragraph("")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _ink(size=(900, 500), paper=(236, 233, 226), fmt="JPEG", mode="RGB") -> bytes:
    """A photographed signature: blue ink in the middle of a sheet of off-white paper."""
    img = Image.new(mode, size, paper)
    d = ImageDraw.Draw(img)
    d.line([(300, 260), (380, 180), (430, 300), (520, 190), (610, 270)], fill=(20, 30, 120), width=9)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _setup(world, approval=False, lines=LINES):
    assert world.put("a_admin", "/hr/recruitment/privacy-settings", json={"offer_letters_without_approval": not approval}).status_code == 200
    assert world.put("a_admin", PROFILE, json={"signatory_name": "Morgan Signer", "signatory_title": "Head of People"}).status_code == 200
    assert _upload(world, data=_letter(lines), name="Offer.docx").status_code == 200
    assert world.post("a_admin", f"{BASE}/activate").status_code == 200
    activate(world.db, "HR-HIR-011")
    activate(world.db, "HR-HIR-019")
    return _offer(world, _candidate(world))


@pytest.fixture
def offer(world):
    return _setup(world)


def _url(offer, tail=""):
    return f"/hr/recruitment/offers/{offer['id']}/{tail}"


def _doc(world, offer):
    r = world.get("a_hr", _url(offer, "document"))
    assert r.status_code == 200, r.text
    return r.json()


def _pdf(world, offer) -> bytes:
    letter = _doc(world, offer)["letter"]
    world.db.expire_all()
    return storage.get_store().get(world.db.get(GeneratedDocument, letter["id"]).pdf_path)


def _text(world, offer):
    return " ".join(renderer.pdf_text(_pdf(world, offer)).split())


def _pictures(pdf: bytes):
    with fitz.open("pdf", pdf) as d:
        return [(p.number, i["bbox"]) for p in d for i in p.get_image_info()]


def _edit(world, offer, change, user="a_hr"):
    got = world.get(user, _url(offer, "letter-edit"))
    assert got.status_code == 200, got.text
    blocks = [{**b, "text": change(b["text"])} if isinstance(b.get("text"), str) else b for b in got.json()["blocks"]]
    return world.put(user, _url(offer, "letter-edit"), json={"blocks": blocks, "version": got.json()["version"]})


def _sign(world, offer, user="a_hr", image=None, **data):
    files = {"file": ("sign.jpg", image, "image/jpeg")} if image else None
    return world.post(user, _url(offer, "letter-signature"), data=data, files=files)


# ── the wording ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_editor_shows_the_offers_own_details(world, offer):
    d = world.get("a_hr", _url(offer, "letter-edit")).json()
    text = " ".join(b.get("text") or "" for b in d["blocks"])
    assert "{{candidate.full_name}}" in text and "{{employment.position_title}}" in text and "[Bonus Percentage]" in text
    assert d["values"]["candidate.full_name"] and d["values"]["employment.position_title"] == offer["position"]
    assert d["can_edit"] is True and d["edited"] is False


def test_an_edit_changes_this_letter_only_and_keeps_its_details_linked(world, offer):
    before = world.get("a_admin", BASE).json()["active"]
    r = _edit(world, offer, lambda t: t.replace("Your laptop is provided on the first day.", "Your phone is provided on 5 April 2027."))
    assert r.status_code == 200, r.text
    assert r.json()["edited"] is True and r.json()["edited_by_name"]
    text = _text(world, offer)
    assert "Your phone is provided on 5 April 2027." in text and "laptop" not in text, "typed words are printed as typed"
    assert offer["position"] in text and "{{" not in text
    assert world.get("a_admin", BASE).json()["active"] == before, "the company's letter does not change"

    other = _offer(world, _candidate(world))
    assert "laptop" in _text(world, other) and "phone" not in _text(world, other)

    r = world.put("a_hr", f"/hr/recruitment/offers/{offer['id']}", json={"position": "Principal Engineer"})
    assert r.status_code == 200, r.text
    text = _text(world, offer)
    assert "Principal Engineer" in text and "phone" in text, "a changed offer reaches the edited letter, the edit stays"


def test_a_spot_typed_over_or_filled_in(world, offer):
    key = next(g["spot"]["key"] for g in world.get("a_hr", _url(offer, "letter/readiness")).json()["missing_details"] if g.get("spot"))
    assert world.put("a_hr", _url(offer, "letter-values"), json={"values": {key: "12"}}).status_code == 200
    d = world.get("a_hr", _url(offer, "letter-edit")).json()
    assert d["values"][f"ask:{key}"] == "12", "what was typed on the offer shows in the editor"
    assert _edit(world, offer, lambda t: t.replace("laptop", "tablet")).status_code == 200
    assert "joining bonus of 12 percent" in _text(world, offer) and "tablet" in _text(world, offer)
    assert _edit(world, offer, lambda t: t.replace("{{ask:%s}} percent" % key, "20 percent")).status_code == 200
    assert "joining bonus of 20 percent" in _text(world, offer)


def test_a_detail_put_in_is_filled(world, offer):
    assert _edit(world, offer, lambda t: t.replace("Your laptop", "{{candidate.full_name}}, your laptop")).status_code == 200
    name = world.get("a_hr", _url(offer, "letter-edit")).json()["values"]["candidate.full_name"]
    assert f"{name}, your laptop" in _text(world, offer)


def test_back_to_the_company_letter(world, offer):
    assert _edit(world, offer, lambda t: t.replace("laptop", "phone")).status_code == 200
    r = world.delete("a_hr", _url(offer, "letter-edit"))
    assert r.status_code == 200 and r.json()["edited"] is False
    assert "laptop" in _text(world, offer)


def test_word_file_both_ways(world, offer):
    r = world.get("a_hr", _url(offer, "letter-edit/word"))
    assert r.status_code == 200 and r.content[:2] == b"PK"
    d = docx.Document(io.BytesIO(r.content))
    next(p for p in d.paragraphs if "laptop" in p.text).runs[0].text = "Your desk is ready."
    buf = io.BytesIO()
    d.save(buf)
    r = world.post("a_hr", _url(offer, "letter-edit/word"), files={"file": ("mine.docx", buf.getvalue(), T.WORD_TYPE)})
    assert r.status_code == 200, r.text
    text = _text(world, offer)
    assert "Your desk is ready." in text and offer["position"] in text
    assert world.post("a_hr", _url(offer, "letter-edit/word"), files={"file": ("x.docx", b"nope", T.WORD_TYPE)}).status_code in (400, 415, 422)


def test_an_edit_made_somewhere_else_is_not_overwritten(world, offer):
    old = world.get("a_hr", _url(offer, "letter-edit")).json()
    assert _edit(world, offer, lambda t: t.replace("laptop", "phone")).status_code == 200
    r = world.put("a_hr", _url(offer, "letter-edit"), json={"blocks": old["blocks"], "version": old["version"]})
    assert r.status_code == 409 and "phone" in _text(world, offer)


def test_who_may_edit_and_sign(world, offer):
    assert world.get("a_emp", _url(offer, "letter-edit")).status_code == 403
    assert _sign(world, offer, "a_emp", _ink()).status_code == 403
    for user in ("b_admin",):
        assert world.get(user, _url(offer, "letter-edit")).status_code == 404
        assert world.get(user, _url(offer, "letter-signature")).status_code == 404
        assert world.get(user, _url(offer, "letter-signature/image")).status_code == 404
        assert world.delete(user, _url(offer, "letter-edit")).status_code == 404
        assert _sign(world, offer, user, _ink()).status_code == 404


def test_new_wording_is_approved_again_where_offers_need_approval(world):
    offer = _setup(world, approval=True)
    r = world.post("a_admin", _url(offer, "approve"), json={})
    assert r.status_code == 200, r.text
    row = lambda: (world.db.expire_all(), world.db.get(RecruitmentOffer, offer["id"]))[1]   # noqa: E731
    assert row().status.value == "approved"
    assert _sign(world, offer, image=_ink()).status_code == 200
    assert row().status.value == "approved", "a signature is not a change of the terms"
    r = _edit(world, offer, lambda t: t.replace("laptop", "phone"))
    assert r.status_code == 200 and r.json()["needs_approval"] is True
    assert row().status.value == "draft"
    preview = world.get("a_hr", _url(offer, "letter/draft-preview"))
    assert preview.status_code == 200, preview.text


# ── the signature ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_an_uploaded_signature_is_printed_above_the_signatory(world):
    assert world.delete("a_admin", "/hr/onboarding/package/signature").status_code == 200, "the company has none"
    offer = _setup(world)
    card = world.get("a_hr", _url(offer, "letter-signature")).json()
    assert card["signatory_name"] == "Morgan Signer" and card["has_signature"] is False and card["has_place"] is True
    assert not _pictures(_pdf(world, offer))
    r = _sign(world, offer, image=_ink(), signatory_name="Riley Director", signatory_title="Director")
    assert r.status_code == 200, r.text
    assert r.json()["own_signature"] and r.json()["signatory_name"] == "Riley Director"
    pdf = _pdf(world, offer)
    text = " ".join(renderer.pdf_text(pdf).split())
    assert "Riley Director" in text and "Morgan" not in text
    (page, box), = _pictures(pdf)
    with fitz.open("pdf", pdf) as d:
        name = d[page].search_for("Riley Director")[0]
        above = d[page].search_for("For ")[-1]
    assert above.y1 - 1 <= box[1] and box[3] <= name.y0 + 1, (above, box, name)
    assert world.get("a_hr", _url(offer, "letter-signature/image")).content[:4] == b"\x89PNG"
    profile = world.get("a_admin", PROFILE).json()
    assert "Riley" not in str(profile), "this letter only"
    assert not world.get("a_hr", _url(_offer(world, _candidate(world)), "letter-signature")).json()["has_signature"]

    r = world.delete("a_hr", _url(offer, "letter-signature"))
    assert r.status_code == 200 and r.json()["signatory_name"] == "Morgan Signer" and not r.json()["own_signature"]
    assert not _pictures(_pdf(world, offer)) and "Morgan Signer" in _text(world, offer)


def test_a_signature_for_every_letter_goes_to_the_company_profile(world):
    assert world.delete("a_admin", "/hr/onboarding/package/signature").status_code == 200, "the company has none"
    offer = _setup(world)
    r = _sign(world, offer, image=_ink(), signatory_name="Riley Director", signatory_title="Director", every_letter="true")
    assert r.status_code == 200, r.text
    assert r.json()["company_signature"] and not r.json()["own_signature"] and not r.json()["own_signatory"]
    other = _offer(world, _candidate(world))
    assert "Riley Director" in _text(world, other) and _pictures(_pdf(world, other))
    assert _pictures(_pdf(world, offer))


def test_the_signature_stays_when_the_letter_is_edited(world):
    assert world.delete("a_admin", "/hr/onboarding/package/signature").status_code == 200, "the company has none"
    offer = _setup(world)
    assert _sign(world, offer, image=_ink(), signatory_name="Riley Director").status_code == 200
    assert _edit(world, offer, lambda t: t.replace("laptop", "phone")).status_code == 200
    assert _pictures(_pdf(world, offer)) and "Riley Director" in _text(world, offer)
    assert world.delete("a_hr", _url(offer, "letter-edit")).status_code == 200
    assert _pictures(_pdf(world, offer)), "going back to the company's wording keeps the signature"


def test_nothing_changes_after_it_was_sent(world, offer):
    row = world.db.get(RecruitmentOffer, offer["id"])
    row.issued_at = __import__("datetime").datetime.utcnow()
    world.db.commit()
    assert world.get("a_hr", _url(offer, "letter-edit")).status_code == 409
    assert _sign(world, offer, image=_ink()).status_code == 409
    assert _doc(world, offer)["letter_edit"]["can_edit"] is False


@pytest.mark.parametrize("fmt,mode,paper", [("JPEG", "RGB", (236, 233, 226)), ("PNG", "RGB", (255, 255, 255)), ("WEBP", "RGB", (200, 198, 190)),
                                            ("GIF", "RGB", (255, 255, 255)), ("PNG", "RGBA", (0, 0, 0, 0))])
def test_any_picture_of_a_signature_is_cut_out_of_its_paper(fmt, mode, paper):
    out = Image.open(io.BytesIO(E.tidy_signature(_ink(paper=paper, fmt=fmt, mode=mode))))
    assert out.format == "PNG" and out.mode == "RGBA" and out.width <= 600 and out.height <= 200
    alpha = out.getchannel("A")
    assert alpha.getpixel((2, 2)) == 0 and alpha.getextrema()[1] > 200, "see-through paper, solid ink"
    assert 1.8 < out.width / out.height < 3.5, "cut to the ink"


def test_a_shadow_over_the_photo_is_not_ink():
    img = Image.open(io.BytesIO(_ink(fmt="PNG"))).convert("RGB")
    dark = Image.linear_gradient("L").resize(img.size).point(lambda v: 130 + v // 2)
    img = Image.composite(img, Image.new("RGB", img.size, (90, 88, 84)), dark)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = Image.open(io.BytesIO(E.tidy_signature(buf.getvalue())))
    assert 1.8 < out.width / out.height < 3.5


@pytest.mark.parametrize("data", [b"", b"not a picture", _ink()[:300]])
def test_what_is_not_a_signature_is_refused(world, offer, data):
    r = _sign(world, offer, image=data or None, signatory_name="Candidate Signature") if not data else _sign(world, offer, image=data)
    assert r.status_code == 422, r.text


def test_blank_paper_is_refused():
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "white").save(buf, "PNG")
    with pytest.raises(Exception) as e:
        E.tidy_signature(buf.getvalue())
    assert "No signature could be seen" in str(e.value.detail)


@pytest.mark.parametrize("line", ["For Bluewave Holdings,", "For and on behalf of Bluewave Holdings"])
def test_the_sign_off_keeps_its_for(line):
    from app.modules.hr import offer_letter_company as C
    found = [m["text"] for m in C.detect(["BLUEWAVE HOLDINGS", "Dear [Candidate Name],", "We are pleased to offer you a job.", line,
                                          "[Authorised Signatory Name]"], taken=set(), org_names=[])]
    assert found and not any(t.lower().startswith("for") for t in found), found


def _sent_pdf(world, offer) -> bytes:
    r = world.post("a_hr", _url(offer, "letter/send"))
    assert r.status_code == 200, r.text
    world.db.expire_all()
    doc = world.db.get(GeneratedDocument, r.json()["letter"]["id"])
    assert doc.status == "ISSUED"
    return storage.get_store().get(doc.pdf_path)


def _no_bonus(t):
    return t.replace("[Bonus Percentage]", "10").replace("laptop", "phone")


def test_what_is_sent_is_the_edited_and_signed_letter(world):
    assert world.delete("a_admin", "/hr/onboarding/package/signature").status_code == 200
    offer = _setup(world)
    assert _edit(world, offer, _no_bonus).status_code == 200
    assert _sign(world, offer, image=_ink(), signatory_name="Riley Director", signatory_title="Director").status_code == 200
    pdf = _sent_pdf(world, offer)
    text = " ".join(renderer.pdf_text(pdf).split())
    assert "phone" in text and "bonus of 10 percent" in text and "Riley Director" in text and _pictures(pdf)
    assert _edit_refused(world, offer)


def _edit_refused(world, offer):
    return world.get("a_hr", _url(offer, "letter-edit")).status_code == 409


def test_a_company_signature_added_after_the_letter_was_made_is_on_what_is_sent(world):
    assert world.delete("a_admin", "/hr/onboarding/package/signature").status_code == 200
    offer = _setup(world, lines=tuple("Sincerely," if t.startswith("For ") else t for t in LINES))
    assert _edit(world, offer, _no_bonus).status_code == 200
    r = world.post("a_admin", "/hr/onboarding/package/signature", files={"file": ("s.png", _ink(fmt="PNG"), "image/png")})
    assert r.status_code == 200, r.text
    assert _pictures(_sent_pdf(world, offer))
