"""Company logo: the size HR chooses applies to every document, and the empty margin around an uploaded logo is cut off."""
import io

import pytest
from PIL import Image, ImageDraw

from app.modules.doc_templates import letterhead_design as LD
from app.modules.doc_templates import logo_size
from app.modules.hr import offer_letter_company as CO
from app.modules.hr import onboarding_package as P
from app.modules.hr import onboarding_package_render as R


def _png(size=(600, 200), colour=(11, 61, 145, 255)):
    buf = io.BytesIO()
    Image.new("RGBA", size, colour).save(buf, "PNG")
    return buf.getvalue()


def _drawn(pdf: bytes, page=0):
    """Width of each picture drawn on a page, in points."""
    import fitz
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        return [fitz.Rect(i["bbox"]) for i in doc[page].get_image_info()]


def test_the_size_travels_with_the_logo_and_the_picture_stays_valid():
    png = _png()
    assert logo_size.tagged(png, "medium") == png and logo_size.scale_of(png) == 1.0
    for name in ("small", "large"):
        t = logo_size.tagged(png, name)
        assert logo_size.scale_of(t) == logo_size.SCALES[name]
        Image.open(io.BytesIO(t)).verify()
    assert logo_size.scale_of(None) == logo_size.scale_of(b"\xff\xd8 jpeg") == 1.0
    assert logo_size.tagged(None, "large") is None


@pytest.mark.parametrize("shape", [(600, 200), (200, 200), (1200, 100)])
def test_letterhead_logo_grows_and_shrinks_and_stays_in_its_band(shape):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    widths = {}
    for name in logo_size.SCALES:
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        LD.draw_pdf_page(c, LD.Brand(name="Example Industries Pvt Limited", logo=logo_size.tagged(_png(shape), name)), A4)
        c.save()
        box = min(_drawn(buf.getvalue()), key=lambda r: r.y0)
        assert box.y1 < LD.TOP_SPACE and box.y0 > 47, "clear of the top band and of the letter's text"
        widths[name] = box.width
    assert widths["small"] < widths["medium"] < widths["large"]


@pytest.mark.parametrize("category", ["nda", "offer_letter"])
def test_onboarding_documents_use_the_size(world, category):
    from app.modules.hr import onboarding_package_content as C
    if category not in C.DOCS:
        category = next(iter(C.DOCS))
    areas = []
    for name in ("small", "medium", "large"):
        ctx = R.RenderContext(mode="template", org_label="EXAMPLE", logo_png=logo_size.tagged(_png(), name))
        areas.append(max(r.width for r in _drawn(R.render_pdf(category, ctx))))
        html = R.render_html(category, ctx)
        assert f"max-height:{28 * logo_size.SCALES[name]:.0f}px" in html
    assert areas[0] < areas[1] < areas[2]


def test_own_uploaded_design_never_outgrows_its_logo_space():
    logo = _png()
    assert CO._own_design_scale(logo_size.tagged(logo, "large")) == 1.0
    small = CO.fitted((0, 0, 300, 100), (600, 200), 600, CO._own_design_scale(logo_size.tagged(logo, "small")))
    assert round(small[2] - small[0]) == 210


def test_hr_chooses_the_size_per_organisation(world):
    url = "/hr/onboarding/package/settings"
    put = lambda who, v: world.client.put(url, headers=world._h(who), json={"logo_size": v})  # noqa: E731
    assert world.get("a_admin", url).json()["settings"]["logo_size"] == "medium"
    assert put("a_admin", "huge").status_code == 422
    assert put("a_emp", "large").status_code == 403
    assert put("a_admin", "large").json()["settings"]["logo_size"] == "large"
    P.save_logo(world.db, world.u["a_admin"], _png())
    org = world.u["a_admin"].organization_id
    assert logo_size.scale_of(P.logo_bytes(world.db, org)) == 1.35, "kept when the logo is replaced"
    assert logo_size.scale_of(P.letterhead_brand(world.db, org).logo) == 1.35
    assert world.get("a_admin", "/hr/onboarding/company-profile").json()["logo_size"] == "large"
    assert world.get("b_admin", url).json()["settings"]["logo_size"] == "medium"


def test_empty_margin_is_cut_on_upload():
    def logo(background, mark):
        im = Image.new("RGBA", (800, 400), background)
        ImageDraw.Draw(im).rectangle((200, 150, 599, 249), fill=mark)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return Image.open(io.BytesIO(P._clean_png(buf.getvalue(), "a logo", P.LOGO_MAX_PX, trim=True))).size
    assert logo((255, 255, 255, 255), (11, 61, 145, 255)) == (400, 100)
    assert logo((0, 0, 0, 0), (255, 255, 255, 255)) == (400, 100), "white artwork on a transparent background is kept"
    assert logo((255, 255, 255, 255), (255, 255, 255, 255)) == (600, 300), "a blank picture is left as it is (only scaled)"
