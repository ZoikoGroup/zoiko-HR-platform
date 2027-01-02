"""The branded letterhead offer letters are printed on, for every organisation.

One design, drawn from the organisation's own branding:

* top: a slanted band in the primary colour across the top edge, an accent triangle and a primary chevron at the left margin,
  two thin slanted strips at the top right; the organisation's logo with its name beside it (and a registration line under
  the name when the employer has one);
* background: the logo and the organisation's name, very faint, in the middle of every page, behind the text;
* bottom: contact rows with square icons (phone; e-mail and website; registered address), then slanted bands along the
  bottom edge and a chevron in the bottom-right corner.

Colours: the Company Profile's primary and accent colours. An organisation that never changed them (the platform defaults)
gets the letterhead's own navy and orange. Every value is optional: no logo -> the name alone (larger); no contact details
-> no contact rows (the text area grows to use the space).

PDF pages draw the letterhead in the page template's onPage hook, so the text is printed on top of it. HTML gets the same
furniture as inline SVG and inline styles only (it is shown in a sandboxed iframe and stored with the document).
"""
from __future__ import annotations

import base64
import hashlib
import html as _html
import io
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from app.modules.doc_templates import logo_size

logger = logging.getLogger("zoiko.doc_templates")

FONT_DIR = Path(__file__).parent / "fonts"

# the letterhead's own colours, used when the organisation kept the platform's default brand colours
LETTERHEAD_PRIMARY = "#1B4D7A"
LETTERHEAD_ACCENT = "#E07A2E"
PLATFORM_DEFAULT_PRIMARY = "#0B3D91"
PLATFORM_DEFAULT_ACCENT = "#00A3E0"
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")

TEXT_COLOUR = "#1F2933"
# carried by every letterhead HTML page: tells an offer letter rendered on the letterhead from one rendered before it existed
HTML_MARK = 'data-zhr-letterhead="1"'
WATERMARK_ALPHA = 0.1        # how strongly the background logo shows (0..1)

# geometry, in points, for a portrait page (A4 595 x 842; US Letter 612 x 792)
TOP_SPACE = 150                # the text starts this far below the top edge
SIDE_LEFT = 0.115              # text margins, as a fraction of the page width
SIDE_RIGHT = 0.095
ROW_STEP = 28.5                # distance between contact rows
FIRST_ROW_Y = 57               # centre of the lowest contact row, above the bottom edge
LOGO_MAX_SHARE = 0.58          # the widest a large logo gets, as a share of the room it has with the name
ICON = 21                      # side of a contact icon square


@dataclass(frozen=True)
class Brand:
    name: str = ""
    logo: Optional[bytes] = None
    primary: str = LETTERHEAD_PRIMARY
    accent: str = LETTERHEAD_ACCENT
    phone: str = ""
    email: str = ""
    website: str = ""
    address: str = ""
    registration: str = ""

    # ── contact rows (only what the organisation entered) ──
    def contact_rows(self) -> list[list[tuple[str, str]]]:
        """Top to bottom. Each row holds one or two (icon, text) items: phone; e-mail + website; address."""
        rows = []
        if self.phone:
            rows.append([("phone", self.phone)])
        pair = [(k, v) for k, v in (("email", self.email), ("web", self.website)) if v]
        if pair:
            rows.append(pair)
        if self.address:
            rows.append([("pin", self.address)])
        return rows

    def bottom_space(self) -> float:
        """Distance from the bottom edge to where the text must stop."""
        n = len(self.contact_rows())
        if not n:
            return 62
        return FIRST_ROW_Y + (n - 1) * ROW_STEP + ICON / 2 + 18


def colours(primary: Optional[str], accent: Optional[str]) -> tuple[str, str]:
    """The organisation's brand colours, or the letterhead's own where it kept the platform defaults (or has none)."""
    p = (primary or "").strip().upper()
    a = (accent or "").strip().upper()
    p = p if _HEX.match(p) and p != PLATFORM_DEFAULT_PRIMARY else LETTERHEAD_PRIMARY
    a = a if _HEX.match(a) and a != PLATFORM_DEFAULT_ACCENT else LETTERHEAD_ACCENT
    return p, a


def display_website(url: str) -> str:
    """'https://www.example.com/' -> 'www.example.com' (how a letterhead prints it)."""
    u = re.sub(r"^https?://", "", (url or "").strip(), flags=re.I)
    return u.rstrip("/")


def brand_for_organization(db, organization_id: Optional[int], *, name: str = "", logo: Optional[bytes] = None,
                           registration: str = "", address: str = "") -> Brand:
    """The letterhead of an organisation: name, logo and contacts from its Company Profile and the logo uploaded in Onboarding
    settings. Explicit arguments win (an employer entity's own legal name, registration or logo)."""
    profile: dict = {}
    if db is not None and organization_id:
        try:
            from app.modules.hr import company_profile as CP
            profile = CP.get_profile(db, organization_id)
            address = address or CP.registered_address(profile)
        except Exception:
            logger.warning("letterhead: company profile of org %s could not be read", organization_id)
        if logo is None:
            try:
                from app.modules.hr import onboarding_package
                logo = onboarding_package.logo_bytes(db, organization_id)
            except Exception:
                logger.warning("letterhead: logo of org %s could not be read", organization_id)
    primary, accent = colours(profile.get("brand_primary"), profile.get("brand_accent"))
    return Brand(name=(name or profile.get("legal_name") or "").strip(), logo=logo or None, primary=primary, accent=accent,
                 phone=(profile.get("phone") or "").strip(),
                 email=(profile.get("general_email") or profile.get("hr_contact_email") or "").strip(),
                 website=display_website(profile.get("website") or ""), address=(address or "").strip(),
                 registration=(registration or "").strip())


# ── images ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _open_logo(data: Optional[bytes]):
    if not data:
        return None
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


@lru_cache(maxsize=64)
def _watermark_cached(logo_digest: str, logo: Optional[bytes], name: str, primary: str, page_tile: bool) -> Optional[bytes]:
    from PIL import Image, ImageDraw, ImageFont
    W = 1200
    parts = []
    src = _open_logo(logo)
    if src is not None:
        scale = min(900 / src.width, 520 / src.height)
        parts.append(src.resize((max(1, int(src.width * scale)), max(1, int(src.height * scale))), Image.LANCZOS))
    text = (name or "").strip().upper()
    if text:
        size = 150 if src is None else 82
        try:
            font = ImageFont.truetype(str(FONT_DIR / "NotoSans-Bold.ttf"), size)
        except Exception:
            font = ImageFont.load_default()
        while size > 24:
            box = font.getbbox(text)
            if box[2] - box[0] <= W - 60:
                break
            size -= 6
            try:
                font = ImageFont.truetype(str(FONT_DIR / "NotoSans-Bold.ttf"), size)
            except Exception:
                break
        box = font.getbbox(text)
        tw, th = box[2] - box[0], box[3] - box[1]
        layer = Image.new("RGBA", (tw + 8, th + 8), (255, 255, 255, 0))
        ImageDraw.Draw(layer).text((4 - box[0], 4 - box[1]), text, font=font, fill=_rgb(primary) + (255,))
        parts.append(layer)
    if not parts:
        return None
    gap = 36
    H = sum(p.height for p in parts) + gap * (len(parts) - 1)
    out = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    y = 0
    for p in parts:
        out.alpha_composite(p, ((W - p.width) // 2, y))
        y += p.height + gap
    alpha = out.getchannel("A").point(lambda v: int(v * WATERMARK_ALPHA))
    out.putalpha(alpha)
    if page_tile:                     # HTML: one faint mark per A4-sized stretch of the page
        tile = Image.new("RGBA", (W, int(W * 1.414)), (255, 255, 255, 0))
        tile.alpha_composite(out, (0, max(0, (tile.height - H) // 2)))
        out = tile.resize((600, int(600 * 1.414)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def watermark_png(brand: Brand, *, page_tile: bool = False) -> Optional[bytes]:
    """The faint background mark: the logo with the organisation's name under it (the name alone without a logo)."""
    digest = hashlib.sha256(brand.logo).hexdigest() if brand.logo else ""
    try:
        return _watermark_cached(digest, brand.logo, brand.name, brand.primary, page_tile)
    except Exception:
        logger.warning("letterhead: background mark could not be drawn", exc_info=True)
        return None


def _logo_png(brand: Brand) -> Optional[bytes]:
    """The logo as PNG (ReportLab and data URIs both take it), or None when there is none or it cannot be read."""
    img = _open_logo(brand.logo)
    if img is None:
        return None
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def pdf_margins(brand: Brand, pagesize) -> dict:
    w, _h = pagesize
    return {"left": w * SIDE_LEFT, "right": w * SIDE_RIGHT, "top": TOP_SPACE, "bottom": brand.bottom_space()}


def _poly(c, pts, colour, h=None):
    """Filled polygon; pts are (x, y-from-top) when h is given, else (x, y) in page space."""
    p = c.beginPath()
    xy = [(x, h - y) if h is not None else (x, y) for x, y in pts]
    p.moveTo(*xy[0])
    for q in xy[1:]:
        p.lineTo(*q)
    p.close()
    c.setFillColor(colour)
    c.drawPath(p, stroke=0, fill=1)


def _fonts():
    from app.modules.doc_templates import renderer
    return renderer._fonts()


def draw_pdf_page(c, brand: Brand, pagesize) -> None:
    """Everything the letterhead prints on a page. Call it before the page's text (a page template's onPage)."""
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader, simpleSplit

    w, h = pagesize
    f = _fonts()
    primary, accent = colors.HexColor(brand.primary), colors.HexColor(brand.accent)
    m = w * SIDE_LEFT
    c.saveState()

    # background mark, centred in the text area
    mark = watermark_png(brand)
    if mark:
        try:
            r = ImageReader(io.BytesIO(mark))
            iw, ih = r.getSize()
            top, bottom = TOP_SPACE, brand.bottom_space()
            scale = min(w * 0.66 / iw, (h - top - bottom) * 0.62 / ih)
            dw, dh = iw * scale, ih * scale
            c.drawImage(r, (w - dw) / 2, bottom + (h - top - bottom - dh) / 2, width=dw, height=dh, mask="auto")
        except Exception:
            logger.warning("letterhead: background mark could not be placed", exc_info=True)

    # top band, strips and chevron
    _poly(c, [(w * 0.125, 14), (w, 14), (w, 27), (w * 0.205, 47), (w * 0.17, 47)], primary, h)
    _poly(c, [(w * 0.862, 36), (w, 31), (w, 38), (w * 0.876, 43)], accent, h)
    _poly(c, [(w * 0.915, 48), (w, 45), (w, 52), (w * 0.929, 55)], primary, h)
    _poly(c, [(m, 21), (m + w * 0.058, 47), (m, 80)], accent, h)
    c.setStrokeColor(primary)
    c.setLineWidth(1.1)
    c.lines([(m, h - 54, m + w * 0.058, h - 83), (m + w * 0.058, h - 83, m, h - 116)])

    # logo and name
    x0 = w * 0.215
    box_top, box_h = 64, 62
    right_edge = w - w * SIDE_RIGHT
    logo_png = _logo_png(brand)
    name_x = x0
    if logo_png:
        try:
            r = ImageReader(io.BytesIO(logo_png))
            iw, ih = r.getSize()
            scale = min((right_edge - x0) * 0.48 / iw, box_h / ih)
            zone = right_edge - x0
            lw, lh = logo_size.resized(iw * scale, ih * scale, logo_size.scale_of(brand.logo), zone * LOGO_MAX_SHARE)
            c.drawImage(r, x0, h - box_top - (box_h + lh) / 2, width=lw, height=lh, mask="auto")
            name_x = x0 + lw + 16
        except Exception:
            logger.warning("letterhead: logo could not be drawn", exc_info=True)
    if brand.name:
        avail = right_edge - name_x
        size = 15 if logo_png else 21
        lines = simpleSplit(brand.name, f["bold"], size, avail)
        while len(lines) > 2 and size > 9:
            size -= 1
            lines = simpleSplit(brand.name, f["bold"], size, avail)
        lines = lines[:2]
        reg = simpleSplit(brand.registration, f["regular"], 7.5, avail)[:1] if brand.registration else []
        lead = size * 1.2
        block = lead * len(lines) + (11 if reg else 0)
        y = h - box_top - box_h / 2 + block / 2 - size * 0.9
        c.setFillColor(primary)
        c.setFont(f["bold"], size)
        for ln in lines:
            c.drawString(name_x, y, ln)
            y -= lead
        if reg:
            c.setFont(f["regular"], 7.5)
            c.setFillColor(colors.HexColor("#52606D"))
            c.drawString(name_x, y + lead - size - 3, reg[0])

    # contact rows
    rows = brand.contact_rows()
    ix = w * 0.058
    tx = ix + ICON + 9
    for i, row in enumerate(rows):
        cy = FIRST_ROW_Y + (len(rows) - 1 - i) * ROW_STEP
        slots = [(ix, tx, w - w * SIDE_RIGHT)] if len(row) == 1 else [(ix, tx, w * 0.46), (w * 0.475, w * 0.475 + ICON + 9, w - w * SIDE_RIGHT)]
        for (kind, text), (icon_x, text_x, limit) in zip(row, slots):
            _icon(c, kind, icon_x, cy - ICON / 2, primary)
            size = 11
            while size > 7 and c.stringWidth(text, f["regular"], size) > limit - text_x:
                size -= 0.5
            c.setFont(f["regular"], size)
            c.setFillColor(colors.HexColor(TEXT_COLOUR))
            c.drawString(text_x, cy - size * 0.35, text)

    # bottom bands and corner chevron
    _poly(c, [(0, 0), (w, 0), (w, 30), (w * 0.27, 11), (0, 11)], primary)
    _poly(c, [(0, 17), (w * 0.225, 22), (w * 0.255, 13), (0, 12)], accent)
    _poly(c, [(0, 27), (w * 0.19, 31), (w * 0.205, 25), (0, 21)], primary)
    _poly(c, [(w, 66), (w - w * 0.052, 30), (w, 4)], accent)
    c.setStrokeColor(primary)
    c.setLineWidth(1.1)
    c.lines([(w, 112, w - w * 0.065, 72), (w - w * 0.065, 72, w, 30)])
    c.restoreState()


_SVG_PATHS = {
    "phone": "M7.6 4.5c.4-.4 1-.4 1.4 0l1.9 2.2c.3.4.3.9 0 1.3l-1 1.2c.8 1.8 2.2 3.2 4 4l1.2-1c.4-.3.9-.3 1.3 0l2.2 1.9"
             "c.4.4.4 1 0 1.4l-1.3 1.4c-.6.6-1.5.8-2.3.5C10.9 16 7.9 13 6.6 9.1c-.3-.8-.1-1.7.5-2.3z",
    "pin": "M12 4.5C9.1 4.5 6.8 6.8 6.8 9.7C6.8 13.6 12 19.5 12 19.5S17.2 13.6 17.2 9.7C17.2 6.8 14.9 4.5 12 4.5Z",
}
_PATH_TOKEN = re.compile(r"[MmLlCcSsZz]|-?(?:\d+\.?\d*|\.\d+)")


def _svg_path(c, d: str, x: float, y: float, size: float) -> None:
    """Fill a small SVG path (24 x 24 box, y down; commands M L C S Z) at (x, y) with the current fill colour."""
    k = size / 24.0
    tx = lambda X: x + X * k                          # noqa: E731
    ty = lambda Y: y + size - Y * k                   # noqa: E731
    toks = _PATH_TOKEN.findall(d)
    p = c.beginPath()
    i, cmd, cx, cy, sx, sy, lc = 0, "", 0.0, 0.0, 0.0, 0.0, None
    nums = lambda n: [float(t) for t in toks[i:i + n]]  # noqa: E731
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                p.close()
                cx, cy = sx, sy
                continue
        rel = cmd.islower()
        C = cmd.upper()
        if C == "M":
            a, b = nums(2); i += 2
            cx, cy = (cx + a, cy + b) if rel else (a, b)
            sx, sy = cx, cy
            p.moveTo(tx(cx), ty(cy))
            cmd = "l" if rel else "L"
        elif C == "L":
            a, b = nums(2); i += 2
            cx, cy = (cx + a, cy + b) if rel else (a, b)
            p.lineTo(tx(cx), ty(cy))
        elif C in "CS":
            if C == "C":
                v = nums(6); i += 6
                if rel:
                    v = [v[0] + cx, v[1] + cy, v[2] + cx, v[3] + cy, v[4] + cx, v[5] + cy]
            else:
                v = nums(4); i += 4
                if rel:
                    v = [v[0] + cx, v[1] + cy, v[2] + cx, v[3] + cy]
                rx, ry = (2 * cx - lc[0], 2 * cy - lc[1]) if lc else (cx, cy)
                v = [rx, ry] + v
            p.curveTo(tx(v[0]), ty(v[1]), tx(v[2]), ty(v[3]), tx(v[4]), ty(v[5]))
            lc = (v[2], v[3])
            cx, cy = v[4], v[5]
            continue
        lc = None
    c.drawPath(p, stroke=0, fill=1)

def _icon(c, kind: str, x: float, y: float, fill) -> None:
    """A square icon in the primary colour with a white pictogram (phone, envelope, globe, map pin)."""
    from reportlab.lib import colors
    s = ICON
    c.saveState()
    c.setFillColor(fill)
    c.rect(x, y, s, s, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.white)
    cx, cy = x + s / 2, y + s / 2
    if kind in ("phone", "pin"):
        _svg_path(c, _SVG_PATHS[kind], x, y, s)
        if kind == "pin":                               # the pin's hole
            c.setFillColor(fill)
            c.circle(x + 12 * s / 24, y + s - 9.7 * s / 24, 2.1 * s / 24, stroke=0, fill=1)
    elif kind == "email":
        c.setLineWidth(1)
        c.rect(cx - 6.5, cy - 4.5, 13, 9, stroke=1, fill=0)
        c.lines([(cx - 6.5, cy + 4.5, cx, cy - 0.5), (cx, cy - 0.5, cx + 6.5, cy + 4.5)])
    elif kind == "web":
        c.setLineWidth(0.9)
        c.circle(cx, cy, 6.5, stroke=1, fill=0)
        c.ellipse(cx - 2.8, cy - 6.5, cx + 2.8, cy + 6.5, stroke=1, fill=0)
        c.lines([(cx - 6.5, cy, cx + 6.5, cy), (cx - 5.6, cy + 3.2, cx + 5.6, cy + 3.2), (cx - 5.6, cy - 3.2, cx + 5.6, cy - 3.2)])
    c.restoreState()


# ── HTML ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

_E = _html.escape

_ICON_SVG = {
    "phone": '<path fill="#fff" d="{phone}"/>',
    "email": '<rect x="5" y="7" width="14" height="10" fill="none" stroke="#fff" stroke-width="1.4"/><path d="M5 7l7 6 7-6" fill="none" stroke="#fff" stroke-width="1.4"/>',
    "web": '<g fill="none" stroke="#fff" stroke-width="1.2"><circle cx="12" cy="12" r="7"/><ellipse cx="12" cy="12" rx="3" ry="7"/><path d="M5 12h14M6 8.5h12M6 15.5h12"/></g>',
    "pin": '<path fill="#fff" d="{pin}"/><circle cx="12" cy="9.7" r="2.1" fill="{primary}"/>',
}


def _data_uri(png: Optional[bytes]) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii") if png else ""


def _icon_html(kind: str, primary: str) -> str:
    return (f'<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="flex:none;display:block;">'
            f'<rect width="24" height="24" fill="{primary}"/>'
            f'{_ICON_SVG[kind].format(phone=_SVG_PATHS["phone"], pin=_SVG_PATHS["pin"], primary=primary)}</svg>')


def html_page(brand: Brand, body: str, *, title: str = "", lang: str = "en", direction: str = "ltr", footnote: str = "") -> str:
    """A whole HTML document: the letterhead around `body` (already-escaped HTML)."""
    p, a = brand.primary, brand.accent
    # top furniture, drawn in a 595 x 150 box (the PDF's points, so both outputs match)
    top_svg = (
        '<svg viewBox="0 0 595 150" preserveAspectRatio="none" aria-hidden="true" '
        'style="position:absolute;left:0;top:0;width:100%;height:150px;display:block;">'
        f'<polygon fill="{p}" points="74.4,14 595,14 595,27 122,47 101,47"/>'
        f'<polygon fill="{a}" points="512.9,36 595,31 595,38 521.2,43"/>'
        f'<polygon fill="{p}" points="544.4,48 595,45 595,52 552.8,55"/>'
        f'<polygon fill="{a}" points="68.4,21 102.9,47 68.4,80"/>'
        f'<polyline fill="none" stroke="{p}" stroke-width="1.1" points="68.4,54 102.9,83 68.4,116"/>'
        '</svg>')
    logo = _data_uri(_logo_png(brand))
    name_size = "20px" if logo else "28px"
    size = logo_size.scale_of(brand.logo)
    logo_css = f"max-height:{62 * size:.0f}px;max-width:{min(48 * size, LOGO_MAX_SHARE * 100):.0f}%"
    head = ('<div style="position:relative;height:150px;">' + top_svg
            + '<div style="position:absolute;left:21.5%;right:9.5%;top:64px;height:62px;display:flex;align-items:center;gap:16px;">'
            + (f'<img src="{logo}" alt="{_E(brand.name)} logo" style="{logo_css};height:auto;display:block;">' if logo else "")
            + ('<div style="min-width:0;">'
               + (f'<div style="font-size:{name_size};line-height:1.2;font-weight:700;color:{p};">{_E(brand.name)}</div>' if brand.name else "")
               + (f'<div style="font-size:10px;color:#52606D;margin-top:2px;">{_E(brand.registration)}</div>' if brand.registration else "")
               + '</div>')
            + '</div></div>')
    rows = []
    for row in brand.contact_rows():
        cells = "".join(
            f'<div style="display:flex;align-items:center;gap:10px;min-width:0;flex:{"1 1 46%" if len(row) > 1 else "1 1 100%"};">'
            f'{_icon_html(kind, p)}<span style="font-size:14px;color:{TEXT_COLOUR};overflow-wrap:anywhere;">{_E(text)}</span></div>'
            for kind, text in row)
        rows.append(f'<div style="display:flex;flex-wrap:wrap;gap:8px 16px;margin:0 0 10px;">{cells}</div>')
    contacts = (f'<div style="padding:0 9.5% 0 5.8%;">{"".join(rows)}</div>') if rows else ""
    bottom_svg = (
        '<div style="position:relative;height:112px;margin-top:-58px;pointer-events:none;">'
        '<svg viewBox="0 0 595 112" preserveAspectRatio="none" aria-hidden="true" '
        'style="position:absolute;left:0;bottom:0;width:100%;height:112px;display:block;">'
        f'<polygon fill="{p}" points="0,112 595,112 595,82 160.7,101 0,101"/>'
        f'<polygon fill="{a}" points="0,95 133.9,90 151.7,99 0,100"/>'
        f'<polygon fill="{p}" points="0,85 113,81 122,87 0,91"/>'
        f'<polygon fill="{a}" points="595,46 564,82 595,108"/>'
        f'<polyline fill="none" stroke="{p}" stroke-width="1.1" points="595,0 556.3,40 595,82"/>'
        '</svg></div>')
    note = (f'<div style="padding:0 9.5% 4px 11.5%;text-align:right;font-size:10px;color:#7B8794;">{_E(footnote)}</div>'
            if footnote else "")
    tile = _data_uri(watermark_png(brand, page_tile=True))
    bg = (f"background-image:url('{tile}');background-repeat:repeat-y;background-position:center 0;background-size:100% auto;"
          if tile else "")
    return (f'<!DOCTYPE html><html lang="{_E(lang)}" dir="{_E(direction)}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_E(title)}</title></head>'
            '<body><div style="margin:-8px;padding:0;background:#EEF1F4;min-height:100vh;">'
            f'<div {HTML_MARK} style="max-width:794px;margin:0 auto;background:#ffffff;position:relative;overflow:hidden;'
            "font-family:'Noto Sans',Arial,Helvetica,sans-serif;color:#1F2933;\">"
            + head
            + f'<div dir="{_E(direction)}" style="{bg}padding:4px 9.5% 24px 11.5%;font-size:14px;line-height:1.6;min-height:560px;">'
            + body + '</div>'
            + note + contacts + bottom_svg
            + '</div></div></body></html>')
