"""A Word (.docx) file drawn as a PDF without Microsoft Word or LibreOffice (2026-12-03).

Used when neither converter is on the machine (the live servers have neither), so an organisation's own Word offer letter
still keeps its design. It reproduces what letter templates use:

* the page size and margins of the first section;
* the header and footer on every page (text, logos and pictures), at the header / footer distance Word uses;
* pictures placed on the page (letterhead backgrounds, watermarks, side bands): at their position and size, behind or in
  front of the text as Word has them; those in the header repeat on every page;
* the body: paragraphs with their alignment, spacing, indents and line height, runs with font, size, bold, italic,
  underline and colour, line and page breaks, simple bullets and numbers, inline pictures and tables (cell shading and
  borders).

Text is laid out with PyMuPDF's HTML engine (fitz.Story), so long letters flow over several pages. It is not a full Word
layout engine (no text boxes, columns or footnotes): LibreOffice or Word are still used first wherever they are installed.
"""
from __future__ import annotations

import base64
import html
import io
import logging
from typing import Optional

logger = logging.getLogger(__name__)

EMU_PER_PT = 12700
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "v": "urn:schemas-microsoft-com:vml",
}
W = "{%s}" % NS["w"]


def _pt(length, default: float = 0.0) -> float:
    """A python-docx Length (EMU) in points."""
    try:
        return float(length) / EMU_PER_PT if length is not None else default
    except (TypeError, ValueError):
        return default


# a font family → its files (regular, bold, italic, bold italic), then metric-compatible stand-ins (same widths)
FONT_FILES = {
    "calibri": [("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
                ("Carlito-Regular.ttf", "Carlito-Bold.ttf", "Carlito-Italic.ttf", "Carlito-BoldItalic.ttf")],
    "cambria": [("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
                ("Caladea-Regular.ttf", "Caladea-Bold.ttf", "Caladea-Italic.ttf", "Caladea-BoldItalic.ttf")],
    "arial": [("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
              ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf")],
    "helvetica": [("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
                  ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf")],
    "times new roman": [("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
                        ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSerif-Italic.ttf", "LiberationSerif-BoldItalic.ttf")],
    "courier new": [("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
                    ("LiberationMono-Regular.ttf", "LiberationMono-Bold.ttf", "LiberationMono-Italic.ttf", "LiberationMono-BoldItalic.ttf")],
    "georgia": [("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf")],
    "verdana": [("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
                ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf")],
    "tahoma": [("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf")],
    "segoe ui": [("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf")],
    "garamond": [("GARA.TTF", "GARABD.TTF", "GARAIT.TTF", "GARABD.TTF")],
    "trebuchet ms": [("trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf")],
}
_FONT_DIRS = ("C:/Windows/Fonts", "/usr/share/fonts", "/usr/local/share/fonts", "/Library/Fonts", "/System/Library/Fonts")
_font_index: Optional[dict] = None


def fonts_on_machine() -> dict:
    """lower-case file name → path, for every font file in the usual font folders (looked up once)."""
    global _font_index
    if _font_index is None:
        import os
        found = {}
        for root in _FONT_DIRS + (os.path.expanduser("~/.fonts"),):
            if os.path.isdir(root):
                for folder, _dirs, files in os.walk(root):
                    for f in files:
                        if f.lower().endswith((".ttf", ".otf", ".ttc")):
                            found.setdefault(f.lower(), os.path.join(folder, f))
        _font_index = found
    return _font_index


class _Fonts:
    """The document's fonts as @font-face rules over an archive of their files (only the families the letter uses)."""

    def __init__(self):
        import fitz
        self.archive = fitz.Archive()
        self.css: list[str] = []
        self.known: dict[str, Optional[str]] = {}

    def family(self, name: Optional[str]) -> str:
        key = (name or "").strip().lower()
        if key not in self.known:
            self.known[key] = self._load(key)
        own = self.known[key]
        return f"'{own}', {_family(name)}" if own else _family(name)

    def _load(self, key: str) -> Optional[str]:
        index = fonts_on_machine()
        for files in FONT_FILES.get(key, []):
            paths = [index.get(f.lower()) for f in files]
            if not paths[0]:
                continue
            face = "doc-" + "".join(ch for ch in key if ch.isalnum())
            for (weight, style), path in zip((("normal", "normal"), ("bold", "normal"), ("normal", "italic"), ("bold", "italic")), paths):
                if not path:
                    continue
                name = f"{face}-{weight}-{style}{path[-4:].lower()}"
                with open(path, "rb") as fh:
                    self.archive.add(fh.read(), name)
                self.css.append(f'@font-face{{font-family:"{face}";font-weight:{weight};font-style:{style};src:url({name})}}')
            return face
        return None


def theme_fonts(doc) -> dict:
    """{"minor": body font, "major": heading font} of the document's theme ({} when it has none)."""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    try:
        theme = doc.part.part_related_by(RT.THEME)
        from lxml import etree
        root = etree.fromstring(theme.blob)
        a = "{%s}" % NS["a"]
        out = {}
        for kind in ("minor", "major"):
            latin = root.find(f".//{a}{kind}Font/{a}latin")
            if latin is not None and latin.get("typeface"):
                out[kind] = latin.get("typeface")
        return out
    except Exception:
        return {}


def _run_font_name(rpr, theme: dict) -> Optional[str]:
    """The font a run's own properties name, directly or through the theme (asciiTheme="majorHAnsi")."""
    fonts = rpr.find(W + "rFonts") if rpr is not None else None
    if fonts is None:
        return None
    if fonts.get(W + "ascii"):
        return fonts.get(W + "ascii")
    t = fonts.get(W + "asciiTheme") or ""
    return theme.get("major") if t.startswith("major") else theme.get("minor") if t.startswith("minor") else None


def _serif(name: str) -> bool:
    low = (name or "").lower()
    return any(k in low for k in ("times", "georgia", "garamond", "cambria", "serif", "book antiqua", "palatino")) and "sans" not in low


def _family(name: Optional[str]) -> str:
    if not name:
        return "sans-serif"
    if "courier" in name.lower() or "mono" in name.lower() or "consolas" in name.lower():
        return "monospace"
    return "serif" if _serif(name) else "sans-serif"


# ── pictures ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _blob(part, rid: Optional[str]) -> Optional[bytes]:
    try:
        return part.related_parts[rid].blob if rid else None
    except (KeyError, AttributeError):
        return None


def _data_uri(data: bytes) -> str:
    kind = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "gif" if data[:4] == b"GIF8" else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode(data).decode('ascii')}"


def _anchor_box(anchor, page_w: float, page_h: float, margins: dict) -> Optional[tuple]:
    """(x, y, w, h, behind) of a picture placed on the page (wp:anchor), in points from the page's top left."""
    ext = anchor.find("wp:extent", NS)
    if ext is None:
        return None
    w, h = int(ext.get("cx", 0)) / EMU_PER_PT, int(ext.get("cy", 0)) / EMU_PER_PT

    def axis(tag: str, size: float, page: float, lo: float, hi: float) -> float:
        pos = anchor.find(f"wp:{tag}", NS)
        if pos is None:
            return lo
        rel = pos.get("relativeFrom", "page")
        start, span = (0.0, page) if rel == "page" else (lo, page - lo - hi)
        off = pos.find("wp:posOffset", NS)
        if off is not None and off.text:
            return start + int(off.text) / EMU_PER_PT
        align = (pos.find("wp:align", NS).text or "") if pos.find("wp:align", NS) is not None else ""
        if align in ("center",):
            return start + (span - size) / 2
        if align in ("right", "bottom", "outside"):
            return start + span - size
        return start

    x = axis("positionH", w, page_w, margins["left"], margins["right"])
    y = axis("positionV", h, page_h, margins["top"], margins["bottom"])
    return x, y, w, h, anchor.get("behindDoc") == "1"


def _anchored_pictures(element, part, page_w, page_h, margins) -> list:
    """[(x, y, w, h, behind, bytes)] for every picture placed on the page inside `element`."""
    out = []
    for anchor in element.iter("{%s}anchor" % NS["wp"]):
        box = _anchor_box(anchor, page_w, page_h, margins)
        blip = anchor.find(".//a:blip", NS)
        data = _blob(part, blip.get("{%s}embed" % NS["r"]) if blip is not None else None)
        if box and data:
            out.append((*box, data))
    return out


# ── text to HTML ────────────────────────────────────────────────────────────────────────────────────────────────────
class _Styles:
    def __init__(self, doc):
        normal = doc.styles["Normal"] if "Normal" in [s.name for s in doc.styles] else None
        f = normal.font if normal is not None else None
        self.theme = theme_fonts(doc)
        defaults = doc.styles.element.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr")
        size_default = defaults.find(W + "sz") if defaults is not None else None
        self.size = (_pt(f.size) if f is not None and f.size else
                     (int(size_default.get(W + "val")) / 2 if size_default is not None else 11.0))
        self.font = ((f.name if f is not None else None) or _run_font_name(defaults, self.theme)
                     or self.theme.get("minor") or "Calibri")
        self.fonts = _Fonts()
        pf = normal.paragraph_format if normal is not None else None
        # the document's defaults (w:docDefaults): Word's own "after 10pt, 1.15 lines" and the like
        spacing = doc.styles.element.find(f"{W}docDefaults/{W}pPrDefault/{W}pPr/{W}spacing")
        d_after = int(spacing.get(W + "after")) / 20 if spacing is not None and spacing.get(W + "after") else 0.0
        d_line = (int(spacing.get(W + "line")) / 240 if spacing is not None and spacing.get(W + "line")
                  and spacing.get(W + "lineRule", "auto") == "auto" else 1.0)
        self.after = _pt(pf.space_after) if pf is not None and pf.space_after is not None else d_after
        self.line = pf.line_spacing if pf is not None and isinstance(pf.line_spacing, float) else d_line


def _style_pf(par, name):
    """A paragraph-format attribute from the paragraph itself, else its style chain (None when nothing sets it)."""
    value = getattr(par.paragraph_format, name, None)
    style = getattr(par, "style", None)
    while value is None and style is not None:
        value = getattr(style.paragraph_format, name, None)
        style = style.base_style
    return value


def _style_color(par) -> Optional[str]:
    """The text colour the paragraph's style chain gives (hex), or None."""
    style = getattr(par, "style", None)
    while style is not None:
        try:
            if style.font.color is not None and style.font.color.type is not None and style.font.color.rgb is not None:
                return str(style.font.color.rgb)
        except Exception:
            pass
        style = style.base_style
    return None


def _style_attr(par, name):
    """A font attribute from the paragraph's style chain (None when no style sets it)."""
    style = getattr(par, "style", None)
    while style is not None:
        value = getattr(style.font, name, None)
        if value is not None:
            return value
        style = style.base_style
    return None


def _style_font(par, styles: _Styles) -> Optional[str]:
    """A theme font named by the paragraph's style chain (headings use the theme's heading font)."""
    style = getattr(par, "style", None)
    while style is not None:
        name = _run_font_name(style.element.find(W + "rPr"), styles.theme)
        if name:
            return name
        style = style.base_style
    return None


def _run_html(run, par, part, styles: _Styles) -> str:
    out = []
    for child in run._element.iterchildren():
        tag = child.tag
        if tag == W + "t":
            out.append(html.escape(child.text or ""))
        elif tag == W + "tab":
            out.append("&emsp;")
        elif tag == W + "br":
            out.append('<div style="page-break-before:always"></div>' if child.get(W + "type") == "page" else "<br/>")
        elif tag == W + "drawing":
            inline = child.find("wp:inline", NS)
            if inline is not None:
                ext = inline.find("wp:extent", NS)
                blip = inline.find(".//a:blip", NS)
                data = _blob(part, blip.get("{%s}embed" % NS["r"]) if blip is not None else None)
                if data and ext is not None:
                    w, h = int(ext.get("cx", 0)) / EMU_PER_PT, int(ext.get("cy", 0)) / EMU_PER_PT
                    out.append(f'<img src="{_data_uri(data)}" style="width:{w:.1f}pt;height:{h:.1f}pt"/>')
    text = "".join(out)
    if not text:
        return ""
    f = run.font
    bold = f.bold if f.bold is not None else _style_attr(par, "bold")
    italic = f.italic if f.italic is not None else _style_attr(par, "italic")
    underline = f.underline if f.underline is not None else _style_attr(par, "underline")
    size = _pt(f.size) or _pt(_style_attr(par, "size")) or styles.size
    name = (f.name or _run_font_name(run._element.find(W + "rPr"), styles.theme) or _style_attr(par, "name")
            or _style_font(par, styles) or styles.font)
    css = [f"font-size:{size:.1f}pt", f"font-family:{styles.fonts.family(name)}"]
    if bold:
        css.append("font-weight:bold")
    if italic:
        css.append("font-style:italic")
    if underline:
        css.append("text-decoration:underline")
    try:
        rgb = f.color.rgb if f.color is not None and f.color.type is not None else None
    except Exception:
        rgb = None
    if rgb is None:
        rgb = _style_color(par)
    if rgb is not None:
        css.append(f"color:#{rgb}")
    highlight = run._element.find(f"{W}rPr/{W}shd")
    if highlight is not None and highlight.get(W + "fill") not in (None, "auto"):
        css.append(f"background-color:#{highlight.get(W + 'fill')}")
    return f'<span style="{";".join(css)}">{text}</span>'


_ALIGN = {"CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify", "DISTRIBUTE": "justify", "BOTH": "justify"}


def _list_key(par) -> Optional[str]:
    """Which list a paragraph belongs to (its numbering id, or its list style), or None."""
    num = par._element.find(f"{W}pPr/{W}numPr/{W}numId")
    if num is not None:
        return num.get(W + "val")
    name = (par.style.name if par.style is not None else "") or ""
    return name if "list" in name.lower() else None


def _paragraph_html(par, part, styles: _Styles, numbering: dict, in_table: bool = False, list_continues: bool = False) -> str:
    pf = par.paragraph_format
    alignment = _style_pf(par, "alignment")
    align = _ALIGN.get(getattr(alignment, "name", "") or "", None)
    space_before, space_after = _style_pf(par, "space_before"), _style_pf(par, "space_after")
    line_spacing = _style_pf(par, "line_spacing")
    before = _pt(space_before) if space_before is not None else 0.0
    after = _pt(space_after) if space_after is not None else (0.0 if in_table else styles.after)
    line = line_spacing if isinstance(line_spacing, float) else (1.0 if in_table else styles.line)
    left = _pt(_style_pf(par, "left_indent")) if _style_pf(par, "left_indent") is not None else 0.0
    first = _pt(_style_pf(par, "first_line_indent")) if _style_pf(par, "first_line_indent") is not None else 0.0
    css = [f"margin:{before:.1f}pt 0 {after:.1f}pt {left:.1f}pt", f"line-height:{max(line, 1.0) * 1.17:.2f}",
           f"text-align:{align or 'left'}", f"font-size:{styles.size:.1f}pt"]
    if first:
        css.append(f"text-indent:{first:.1f}pt")
    style_name = (par.style.name if par.style is not None else "") or ""
    if style_name.lower().startswith("heading"):
        css.append("font-weight:bold")
    marker = ""
    num = par._element.find(f"{W}pPr/{W}numPr")
    if num is not None or "list" in style_name.lower():
        key = (num.find(f"{W}numId").get(W + "val") if num is not None and num.find(f"{W}numId") is not None else style_name)
        bullet = "bullet" in style_name.lower() or (num is not None and numbering.get(key) == "bullet")
        numbering.setdefault(f"count:{key}", 0)
        numbering[f"count:{key}"] += 1
        marker = "&bull;&ensp;" if bullet else f"{numbering[f'count:{key}']}.&ensp;"
        gap = 2.0 if (list_continues and pf.space_after is None) else after   # items of one list sit together
        css[0] = f"margin:{before:.1f}pt 0 {gap:.1f}pt {left + 18:.1f}pt"
        css.append("text-indent:-12pt")
    inner = "".join(_run_html(r, par, part, styles) for r in par.runs) or "&nbsp;"
    return f'<p style="{";".join(css)}">{marker}{inner}</p>'


def _numbering_kinds(doc) -> dict:
    """numId → "bullet" for the document's bullet lists (others are numbered)."""
    out = {}
    try:
        root = doc.part.numbering_part.element
    except Exception:
        return out
    abstract_kind = {}
    for a in root.findall(f"{W}abstractNum"):
        fmt = a.find(f"{W}lvl/{W}numFmt")
        abstract_kind[a.get(W + "abstractNumId")] = fmt.get(W + "val") if fmt is not None else ""
    for n in root.findall(f"{W}num"):
        ref = n.find(f"{W}abstractNumId")
        if ref is not None and abstract_kind.get(ref.get(W + "val")) == "bullet":
            out[n.get(W + "numId")] = "bullet"
    return out


def _table_html(table, part, styles, numbering) -> str:
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            shade = cell._tc.find(f"{W}tcPr/{W}shd")
            fill = shade.get(W + "fill") if shade is not None else None
            bg = f"background-color:#{fill};" if fill and fill != "auto" else ""
            body = "".join(_paragraph_html(p, part, styles, numbering, in_table=True) for p in cell.paragraphs)
            cells.append(f'<td style="{bg}border:0.5pt solid #000;padding:0 5pt;vertical-align:top">{body}</td>')
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return f'<table style="border-collapse:collapse;width:100%;margin:0 0 6pt 0">{"".join(rows)}</table>'


def _blocks_html(container, part, styles, numbering, compact: bool = False) -> str:
    """The container's paragraphs and tables, in document order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from docx.document import Document as _Document
    root = container.element.body if isinstance(container, _Document) else container._element
    out = []
    children = list(root.iterchildren())
    for i, child in enumerate(children):
        if child.tag == W + "p":
            par = Paragraph(child, container)
            nxt = children[i + 1] if i + 1 < len(children) else None
            key = _list_key(par)
            continues = bool(key) and nxt is not None and nxt.tag == W + "p" and _list_key(Paragraph(nxt, container)) == key
            out.append(_paragraph_html(par, part, styles, numbering, in_table=compact, list_continues=continues))
        elif child.tag == W + "tbl":
            out.append(_table_html(Table(child, container), part, styles, numbering))
    return "".join(out)


# ── the PDF ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def to_pdf(data: bytes) -> Optional[bytes]:
    """The Word file drawn as a PDF that keeps its design, or None when it cannot be read. docx_layout sets it line by line;
    the HTML drawing below is for text that needs shaping (Hindi, …) and for a file the layout cannot read."""
    from app.modules.hr import docx_layout
    try:
        return docx_layout.to_pdf(data)
    except docx_layout.Unsupported:
        pass
    except Exception:
        logger.warning("the Word file could not be laid out: drawn the simpler way", exc_info=True)
    try:
        return _to_pdf(data)
    except Exception:
        logger.warning("the Word file could not be drawn as a PDF", exc_info=True)
        return None


def _to_pdf(data: bytes) -> bytes:
    import docx
    import fitz

    doc = docx.Document(io.BytesIO(data))
    sec = doc.sections[0]
    page_w, page_h = _pt(sec.page_width, 595.3), _pt(sec.page_height, 841.9)
    margins = {"left": _pt(sec.left_margin, 72), "right": _pt(sec.right_margin, 72),
               "top": _pt(sec.top_margin, 72), "bottom": _pt(sec.bottom_margin, 72)}
    header_d, footer_d = _pt(sec.header_distance, 36), _pt(sec.footer_distance, 36)
    styles = _Styles(doc)
    numbering = _numbering_kinds(doc)
    base_family = styles.fonts.family(styles.font)

    body_html = _blocks_html(doc, doc.part, styles, numbering)
    header_part, footer_part = sec.header, sec.footer
    # Word's header and footer styles carry no paragraph spacing
    header_html = _blocks_html(header_part, header_part.part, styles, numbering, compact=True)
    footer_html = _blocks_html(footer_part, footer_part.part, styles, numbering, compact=True)

    # pictures placed on the page: the header's repeat on every page, the body's sit on the first page
    on_every_page = _anchored_pictures(header_part._element, header_part.part, page_w, page_h, margins) if header_part is not None else []
    on_every_page += _anchored_pictures(footer_part._element, footer_part.part, page_w, page_h, margins)
    on_first_page = _anchored_pictures(doc.element.body, doc.part, page_w, page_h, margins)
    base_css = ("".join(styles.fonts.css) + f"body{{font-family:{base_family};font-size:{styles.size:.1f}pt;color:#000}}"
                "p{margin:0}table{border-collapse:collapse}")
    archive = styles.fonts.archive

    def height_of(fragment: str, width: float) -> float:
        """How far down the fragment's last ink reaches when drawn from the top of a box (text and pictures)."""
        scratch = fitz.open()
        page = scratch.new_page(width=width + 20, height=2000)
        page.insert_htmlbox(fitz.Rect(0, 0, width, 2000), fragment, css=base_css, archive=archive)
        bottoms = [b["bbox"][3] for b in page.get_text("dict")["blocks"]]
        scratch.close()
        return max(bottoms) if bottoms else 0.0

    # 1. the body, flowed over as many pages as it needs inside the margins
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    story = fitz.Story(html=body_html, user_css=base_css, archive=archive)
    mediabox = fitz.Rect(0, 0, page_w, page_h)
    where = fitz.Rect(margins["left"], margins["top"], page_w - margins["right"], page_h - margins["bottom"])
    more = True
    pages = 0
    while more and pages < 50:
        device = writer.begin_page(mediabox)
        more, _filled = story.place(where)
        story.draw(device)
        writer.end_page()
        pages += 1
    writer.close()

    # 2. header, footer and placed pictures on each page
    out = fitz.open("pdf", buf.getvalue())
    text_w = page_w - margins["left"] - margins["right"]
    footer_h = height_of(footer_html, text_w) if footer_html.strip() else 0.0
    for i, page in enumerate(out):
        for x, y, w, h, behind, img in on_every_page + (on_first_page if i == 0 else []):
            try:
                page.insert_image(fitz.Rect(x, y, x + w, y + h), stream=img, overlay=not behind, keep_proportion=False)
            except Exception:
                logger.debug("a placed picture could not be drawn", exc_info=True)
        if header_html.strip():
            page.insert_htmlbox(fitz.Rect(margins["left"], header_d, page_w - margins["right"], max(margins["top"], header_d + 20)),
                                header_html, css=base_css, archive=archive)
        if footer_html.strip():
            bottom = page_h - footer_d
            page.insert_htmlbox(fitz.Rect(margins["left"], bottom - footer_h, page_w - margins["right"], bottom + 4),
                                footer_html, css=base_css, archive=archive)
    result = out.tobytes(garbage=3, deflate=True)
    out.close()
    return result
