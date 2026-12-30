"""A Word (.docx) file laid out as Word lays it out and drawn as a PDF, for servers without LibreOffice or Microsoft Word.

The first built-in drawing (docx_pdf) turned the file into HTML, which has no tab stops, no exact line heights and no column
widths: an offer letter came out with its columns run together, signature lines a few points long, black boxes around every
table and the first page's artwork on the wrong page. Here each paragraph is set line by line from the file's own properties:

* page size, margins, header and footer (a different first page too), page numbers;
* paragraphs: alignment, indents, tab stops (left, centre, right, with leaders), spacing, exact / at-least / multiple line
  heights, borders and shading (a run of paragraphs with the same border is one box), keep with next, page breaks;
* lists with the file's own numbers and marks;
* tables: grid and cell widths, merged cells, borders from the cell, the table or its style, shading, cell margins, vertical
  alignment, row heights, a repeated heading row; a row taller than the page runs on;
* pictures in the line and pictures or filled shapes placed on the page, behind or in front of the text.

Text in scripts that need shaping (Hindi, Arabic, …) is not set here: `to_pdf` raises Unsupported and docx_pdf draws it.
"""
from __future__ import annotations

import io
import re
from typing import Optional

from app.modules.hr.docx_pdf import EMU_PER_PT, FONT_FILES, NS, W, fonts_on_machine, theme_fonts

WP, A, R = ("{%s}" % NS[k] for k in ("wp", "a", "r"))
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
MAX_PAGES = 60
_NEEDS_SHAPING = re.compile("[\u0590-\u08ff\u0900-\u0dff\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff]")
_PAGE, _PAGES = "\ue100", "\ue101"            # a page number / the number of pages, known when the page is drawn


class Unsupported(Exception):
    """The file holds something this layout cannot set (text that needs shaping)."""


# ── fonts ───────────────────────────────────────────────────────────────────────────────────────────────────────────
# a family without a file here: the built-in font nearest to it, and how much smaller or larger it is set to be as wide
_STAND_INS = {"calibri": ("sans", 0.91), "carlito": ("sans", 0.91), "cambria": ("serif", 1.04), "georgia": ("serif", 1.07),
              "verdana": ("sans", 1.12), "tahoma": ("sans", 0.97), "segoe ui": ("sans", 0.97), "garamond": ("serif", 0.93),
              "trebuchet ms": ("sans", 0.97), "aptos": ("sans", 0.98), "roboto": ("sans", 0.97)}
_BASE14 = {"sans": ("helv", "hebo", "heit", "hebi"), "serif": ("tiro", "tibo", "tiit", "tibi"), "mono": ("cour", "cobo", "coit", "cobi")}
# height of a line (times the size) and the part below the baseline, as Word uses them
_HEIGHTS = {"calibri": (1.22, 0.25), "carlito": (1.22, 0.25), "cambria": (1.17, 0.22), "georgia": (1.136, 0.22), "verdana": (1.215, 0.21),
            "tahoma": (1.207, 0.207), "segoe ui": (1.33, 0.25), "courier new": (1.133, 0.3), "garamond": (1.125, 0.26),
            "noto sans": (1.362, 0.293), "aptos": (1.22, 0.25), "roboto": (1.172, 0.244)}


class _Fonts:
    def __init__(self):
        import fitz
        self._fitz = fitz
        self._made: dict = {}
        self._spare: dict = {}

    def get(self, family: Optional[str], bold: bool, italic: bool) -> tuple:
        """(font, size factor, line height, descent) for a family and style."""
        key = (" ".join((family or "").lower().split()), bool(bold), bool(italic))
        if key not in self._made:
            self._made[key] = self._load(*key)
        return self._made[key]

    def _load(self, name: str, bold: bool, italic: bool) -> tuple:
        index, style = fonts_on_machine(), bold + 2 * italic
        height, descent = _HEIGHTS.get(name, (1.15, 0.212))
        plain = re.sub(r"[^a-z0-9]", "", name)
        suffix = ("regular", "bold", "italic", "bolditalic")[style]
        tries = [files[style] for files in FONT_FILES.get(name, [])] + [f"{plain}-{suffix}.{ext}" for ext in ("ttf", "otf")] * bool(plain)
        for f in tries:
            path = index.get(f.lower())
            if path:
                try:
                    return self._fitz.Font(fontfile=path), 1.0, height, descent
                except Exception:
                    continue
        serif = any(k in name for k in ("times", "georgia", "garamond", "cambria", "serif", "antiqua", "palatino")) and "sans" not in name
        kind = "mono" if any(k in name for k in ("courier", "mono", "consolas")) else "serif" if serif else "sans"
        kind, factor = _STAND_INS.get(name, (kind, 1.0))
        return self._fitz.Font(_BASE14[kind][style]), factor, height, descent

    def pieces(self, font, text: str, bold: bool) -> list:
        """The text cut where the font has no letter for it ("₹", "☐"): [(font, text)]."""
        out: list = []
        for ch in text:
            f = font if ch == " " or font.has_glyph(ord(ch)) else self._spare_for(ch, bold) or font
            if out and out[-1][0] is f:
                out[-1][1] += ch
            else:
                out.append([f, ch])
        return out

    def _spare_for(self, ch: str, bold: bool):
        from app.modules.hr.offer_letter_overlay import FONT_DIR
        if bold not in self._spare:
            files = [str(FONT_DIR / ("NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"))]
            files += [p for p in (fonts_on_machine().get(n) for n in ("dejavusans.ttf", "seguisym.ttf")) if p]
            fonts = []
            for f in files:
                try:
                    fonts.append(self._fitz.Font(fontfile=f))
                except Exception:
                    continue
            for name in ("symb", "zadb", "cjk"):
                try:
                    fonts.append(self._fitz.Font(name))
                except Exception:
                    continue
            self._spare[bold] = fonts
        return next((f for f in self._spare[bold] if f.has_glyph(ord(ch))), None)


# ── properties ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _val(el, attr: str = "val", default=None):
    return el.get(W + attr, default) if el is not None else default


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _on(el) -> bool:
    return el is not None and _val(el, "val", "1") not in ("0", "false", "off", "none")


def _hex(value) -> Optional[str]:
    return value.upper() if value and re.fullmatch(r"[0-9A-Fa-f]{6}", value) else None


def _rgb(value: Optional[str]) -> tuple:
    value = value or "000000"
    return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))


_HIGHLIGHT = {"yellow": "FFFF00", "green": "00FF00", "cyan": "00FFFF", "magenta": "FF00FF", "lightGray": "C0C0C0", "darkGray": "808080", "red": "FF0000",
              "blue": "0000FF", "black": "000000", "darkYellow": "808000", "darkGreen": "008000", "darkCyan": "008080", "darkBlue": "000080",
              "darkRed": "800000", "darkMagenta": "800080", "white": "FFFFFF"}


def _border(el) -> Optional[tuple]:
    """(width, colour, space, double) of a border, None when it is not drawn."""
    if el is None or _val(el) in (None, "nil", "none"):
        return None
    return max(0.25, _num(_val(el, "sz"), 4) / 8), _hex(_val(el, "color")) or "000000", _num(_val(el, "space")), _val(el) == "double"


class _Doc:
    """The file's styles, numbering and settings, read once."""

    def __init__(self, doc):
        self.doc = doc
        self.fonts = _Fonts()
        self.theme = theme_fonts(doc)
        root = doc.styles.element
        self.styles = {s.get(W + "styleId"): s for s in root.iterchildren(W + "style")}
        self.default = {s.get(W + "type"): s.get(W + "styleId") for s in root.iterchildren(W + "style") if s.get(W + "default") in ("1", "true")}
        self.r_default = root.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr")
        self.p_default = root.find(f"{W}docDefaults/{W}pPrDefault/{W}pPr")
        self.levels, self.num_abstract, self.overrides = {}, {}, {}
        try:
            numbering = doc.part.numbering_part.element
        except Exception:
            numbering = None
        if numbering is not None:
            for a in numbering.iterchildren(W + "abstractNum"):
                for lvl in a.iterchildren(W + "lvl"):
                    self.levels[(a.get(W + "abstractNumId"), int(lvl.get(W + "ilvl", 0)))] = lvl
            for n in numbering.iterchildren(W + "num"):
                nid = n.get(W + "numId")
                self.num_abstract[nid] = _val(n.find(W + "abstractNumId"))
                for o in n.iterchildren(W + "lvlOverride"):
                    start = o.find(W + "startOverride")
                    if start is not None:
                        self.overrides[(nid, int(o.get(W + "ilvl", 0)))] = int(_num(_val(start), 1))
        self.counts: dict = {}
        self.started: set = set()
        settings = doc.settings.element
        self.tab = _num(_val(settings.find(W + "defaultTabStop")), 720) / 20
        mode = next((_num(c.get(W + "val")) for c in settings.iter(W + "compatSetting") if c.get(W + "name") == "compatibilityMode"), 12)
        self.adds_space = _on(settings.find(f"{W}compat/{W}doNotUseHTMLParagraphAutoSpacing"))   # else the larger of "after" and "before"
        self.table_hangs = mode < 15                 # before Word 2013 a table's text, not its edge, lines up with the margin

    def between(self, after: float, before: float) -> float:
        """The space between two paragraphs."""
        return after + before if self.adds_space else max(after, before)

    def chain(self, style_id: Optional[str], tag: str, kind: str = "paragraph") -> list:
        """The property elements (`tag`) of a style and the styles it is based on, nearest first."""
        out, seen = [], set()
        sid = style_id or self.default.get(kind)
        while sid and sid not in seen and sid in self.styles:
            seen.add(sid)
            style = self.styles[sid]
            el = style.find(W + tag)
            if el is not None:
                out.append(el)
            sid = _val(style.find(W + "basedOn"))
        return out

    def level_of(self, ppr_chain: list) -> Optional[tuple]:
        """(numbering id, level, its definition) of a list paragraph."""
        num = level = None
        for p in ppr_chain:
            n = p.find(W + "numPr")
            if n is None:
                continue
            level = _val(n.find(W + "ilvl")) if level is None else level
            num = _val(n.find(W + "numId")) if num is None else num
            if num is not None:
                break
        if num in (None, "0"):
            return None
        lvl = self.levels.get((self.num_abstract.get(num), int(level or 0)))
        return (num, int(level or 0), lvl) if lvl is not None else None

    def marker(self, num: str, level: int, lvl) -> str:
        """The next number (or the mark) of a list."""
        abstract = self.num_abstract.get(num)
        fmt = _val(lvl.find(W + "numFmt"), default="decimal")
        if (num, level) in self.overrides and (num, level) not in self.started:
            self.started.add((num, level))
            self.counts[(abstract, level)] = self.overrides[(num, level)] - 1
        start = int(_num(_val(lvl.find(W + "start")), 1))
        self.counts[(abstract, level)] = self.counts.get((abstract, level), start - 1) + 1
        for deeper in [k for k in self.counts if k[0] == abstract and k[1] > level]:
            del self.counts[deeper]
        text = _val(lvl.find(W + "lvlText"), default="") or ""
        if fmt == "bullet":
            return {"\uf0b7": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf0fc": "✓", "\uf076": "❖", "\uf0a8": "□", "o": "○"}.get(text, "•" if "\uf000" <= text[:1] <= "\uf0ff" else text or "•")

        def number(m) -> str:
            n = int(m.group(1)) - 1
            own = self.levels.get((abstract, n))
            return _counted(self.counts.get((abstract, n), 1), _val(own.find(W + "numFmt"), default="decimal") if own is not None else "decimal")
        return "" if fmt == "none" else re.sub(r"%(\d)", number, text)


def _counted(n: int, fmt: str) -> str:
    if fmt in ("lowerLetter", "upperLetter"):
        s = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return s.upper() if fmt == "upperLetter" else s
    if fmt in ("lowerRoman", "upperRoman"):
        s = ""
        for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
            while n >= v:
                s, n = s + r, n - v
        return s.upper() if fmt == "upperRoman" else s
    return f"{n:02d}" if fmt == "decimalZero" else str(n)


def _first(chain: list, tag: str):
    return next((el for el in (p.find(W + tag) for p in chain) if el is not None), None)


def _attr(chain: list, tag: str, *names: str):
    """The nearest value of an attribute that styles set one by one (w:spacing before / after / line, w:ind left / right)."""
    for p in chain:
        el = p.find(W + tag)
        if el is not None:
            for n in names:
                if el.get(W + n) is not None:
                    return el.get(W + n)
    return None


# ── the page being drawn ────────────────────────────────────────────────────────────────────────────────────────────
class _Sheet:
    """What goes on one page, drawn from the back to the front: placed pictures, shading, lines, text."""

    def __init__(self):
        self.behind, self.fills, self.images, self.lines, self.texts, self.front = [], [], [], [], [], []

    def draw(self, page, fitz) -> None:
        for what, box, value in self.behind:
            self._placed(page, fitz, what, box, value)
        for box, colour in self.fills:
            page.draw_rect(fitz.Rect(box), color=None, fill=_rgb(colour), width=0)
        for box, data in self.images:
            page.insert_image(fitz.Rect(box), stream=data, keep_proportion=False)
        for x0, y0, x1, y1, width, colour in self.lines:
            page.draw_line((x0, y0), (x1, y1), color=_rgb(colour), width=width)
        writers: dict = {}
        for x, y, text, font, size, colour in self.texts:
            writers.setdefault(colour, fitz.TextWriter(page.rect)).append((x, y), text, font=font, fontsize=size)
        for colour, tw in writers.items():
            tw.write_text(page, color=_rgb(colour))
        for what, box, value in self.front:
            self._placed(page, fitz, what, box, value)

    @staticmethod
    def _placed(page, fitz, what, box, value) -> None:
        if what == "image":
            page.insert_image(fitz.Rect(box), stream=value, keep_proportion=False)
        else:
            fill, line = value
            page.draw_rect(fitz.Rect(box), color=_rgb(line[1]) if line else None, fill=_rgb(fill) if fill else None, width=line[0] if line else 0)


class _Atom:
    """A piece that is never cut: a line of text, a table row. `draw(sheet, x, y, page number, pages)`."""
    __slots__ = ("h", "draw", "before", "breaks")

    def __init__(self, h: float, draw, before: float = 0.0, breaks: bool = False):
        self.h, self.draw, self.before, self.breaks = h, draw, before, breaks


class _Block:
    """A paragraph or a table on its way to the page."""
    __slots__ = ("atoms", "before", "after", "keep_next", "keep_lines", "new_page", "style", "contextual", "box", "head", "table", "placed")

    def __init__(self, **kw):
        self.atoms, self.before, self.after, self.keep_next, self.keep_lines, self.new_page = [], 0.0, 0.0, False, False, False
        self.style, self.contextual, self.box, self.head, self.table, self.placed = None, False, None, [], False, []
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def height(self) -> float:
        return sum(a.h + a.before for a in self.atoms)


# ── paragraphs ──────────────────────────────────────────────────────────────────────────────────────────────────────
class _Look:
    __slots__ = ("font", "size", "bold", "colour", "underline", "strike", "ground", "rise", "height", "descent", "real")


class _Layout:
    def __init__(self, doc):
        import fitz
        self.fitz = fitz
        self.d = _Doc(doc)
        self.table_r: list = []                      # the text format of the table style around the cell being laid out

    # what a run looks like
    def look(self, chain: list) -> _Look:
        on = {t: _on(_first(chain, t)) for t in ("b", "i", "strike", "dstrike", "caps", "smallCaps")}
        name = None
        for p in chain:
            fonts = p.find(W + "rFonts")
            if fonts is None:
                continue
            theme = fonts.get(W + "asciiTheme") or fonts.get(W + "hAnsiTheme") or ""
            name = (self.d.theme.get("major") if theme.startswith("major") else self.d.theme.get("minor") if theme.startswith("minor") else None) \
                or fonts.get(W + "ascii") or fonts.get(W + "hAnsi")
            if name:
                break
        k = _Look()
        real = _num(_val(_first(chain, "sz")), 20) / 2
        font, factor, height, descent = self.d.fonts.get(name or "Times New Roman", on["b"], on["i"])
        k.font, k.bold, k.real = font, on["b"], real
        k.height, k.descent, k.rise = height * real, descent * real, 0.0
        k.size = real * factor
        vert = _val(_first(chain, "vertAlign"))
        if vert in ("superscript", "subscript"):
            k.size, k.rise = k.size * 0.62, real * (0.35 if vert == "superscript" else -0.14)
        k.colour = _hex(_val(_first(chain, "color"))) or "000000"
        under = _first(chain, "u")
        k.underline = (_hex(_val(under, "color")) or k.colour) if under is not None and _val(under) not in (None, "none") else None
        k.strike = on["strike"] or on["dstrike"]
        shade = _hex(_val(_first(chain, "shd"), "fill"))
        k.ground = _HIGHLIGHT.get(_val(_first(chain, "highlight")) or "") or shade
        return k

    def pieces(self, p, r_chain: list, part) -> tuple[list, list]:
        """A paragraph's content in order: [(kind, value, look)], and the pictures and shapes placed on the page from it."""
        out, placed, field = [], [], None

        def runs(el):
            for c in el.iterchildren():
                if c.tag == W + "r":
                    yield c
                elif c.tag in (W + "hyperlink", W + "ins", W + "smartTag", W + "fldSimple", W + "sdt", W + "sdtContent"):
                    if c.tag == W + "fldSimple" and re.search(r"\b(NUM)?PAGES?\b", c.get(W + "instr") or ""):
                        first = next(c.iter(W + "r"), None)
                        yield (_PAGES if "NUMPAGES" in c.get(W + "instr") else _PAGE, first)
                        continue
                    yield from runs(c)
        for r in runs(p):
            forced = None
            if isinstance(r, tuple):
                forced, r = r
            own = r.find(W + "rPr") if r is not None else None
            chain = ([own] if own is not None else []) + (self.d.chain(_val(own.find(W + "rStyle")), "rPr", "character") if own is not None and own.find(W + "rStyle") is not None else []) + r_chain
            if _on(_first(chain, "vanish")):
                continue
            k = self.look(chain)
            if forced:
                out.append(("text", forced, k))
                continue
            caps = _on(_first(chain, "caps")) or _on(_first(chain, "smallCaps"))
            for c in r.iterchildren():
                if c.tag == W + "fldChar":
                    kind = c.get(W + "fldCharType")
                    field = "" if kind == "begin" else field if kind == "separate" else None
                    if kind == "separate" and re.search(r"\b(NUM)?PAGES?\b", field or ""):
                        out.append(("text", _PAGES if "NUMPAGES" in field else _PAGE, k))
                        field = "\0"                 # its last known value is not printed as well
                elif c.tag == W + "instrText":
                    field = (field or "") + (c.text or "")
                elif field == "\0":
                    continue
                elif c.tag == W + "t":
                    text = (c.text or "").replace("\u00ad", "").replace("\u200b", "")
                    if _NEEDS_SHAPING.search(text):
                        raise Unsupported("text that needs shaping")
                    out.append(("text", text.upper() if caps else text, k))
                elif c.tag == W + "tab":
                    out.append(("tab", None, k))
                elif c.tag == W + "noBreakHyphen":
                    out.append(("text", "\u2011" if k.font.has_glyph(0x2011) else "-", k))
                elif c.tag in (W + "br", W + "cr"):
                    out.append(("page" if c.get(W + "type") == "page" else "line", None, k))
                elif c.tag == W + "sym":
                    code = int(c.get(W + "char", "2022"), 16)
                    out.append(("text", {0xF0B7: "•", 0xF0FC: "✓", 0xF0A8: "□", 0xF06F: "□", 0xF0FE: "☒"}.get(code, chr(code) if code < 0xF000 else "•"), k))
                elif c.tag in (W + "drawing", W + "pict", MC + "AlternateContent"):
                    if c.tag == MC + "AlternateContent":
                        choice = c.find(MC + "Choice")
                        c = choice.find(".//" + W + "drawing") if choice is not None else None
                        if c is None:
                            continue
                    for shape in c.iterchildren(WP + "inline", WP + "anchor"):
                        got = self.picture(shape, part)
                        if got is None:
                            continue
                        if shape.tag == WP + "inline":
                            if got["image"]:
                                out.append(("image", got, k))
                        else:
                            placed.append(got)
        return out, placed

    def picture(self, shape, part) -> Optional[dict]:
        ext = shape.find(WP + "extent")
        if ext is None:
            return None
        got = {"w": _num(ext.get("cx")) / EMU_PER_PT, "h": _num(ext.get("cy")) / EMU_PER_PT, "image": None, "fill": None, "line": None, "text": None,
               "behind": shape.get("behindDoc") in ("1", "true"), "pos": {}, "part": part}
        blip = shape.find(".//" + A + "blip")
        rid = blip.get(R + "embed") if blip is not None else None
        if rid:
            try:
                data = part.related_parts[rid].blob
                self.fitz.Pixmap(data)               # a format that cannot be drawn (EMF) is left out, not a failure
                got["image"] = data
            except Exception:
                pass
        wsp = shape.find(".//" + WPS + "wsp")
        if wsp is not None:
            props = wsp.find(WPS + "spPr")
            solid = props.find(f"{A}solidFill/{A}srgbClr") if props is not None else None
            line = props.find(f"{A}ln") if props is not None else None
            ink = line.find(f"{A}solidFill/{A}srgbClr") if line is not None else None
            got["fill"] = _hex(solid.get("val")) if solid is not None else None
            got["line"] = (max(0.25, _num(line.get("w"), 9525) / EMU_PER_PT), _hex(ink.get("val"))) if ink is not None else None
            got["text"] = wsp.find(f"{WPS}txbx/{W}txbxContent")
        if not (got["image"] or got["fill"] or got["line"] or got["text"] is not None):
            return None
        for axis in ("H", "V"):
            pos = shape.find(f"{WP}position{axis}")
            if pos is not None:
                off, align = pos.find(WP + "posOffset"), pos.find(WP + "align")
                got["pos"][axis] = (pos.get("relativeFrom", "page"), _num(off.text) / EMU_PER_PT if off is not None else None, align.text if align is not None else None)
        return got

    def paragraph(self, p, part, width: float, extra_r: list = (), in_table: bool = False, extra_p: list = ()) -> _Block:
        d = self.d
        own = p.find(W + "pPr")
        style = _val(own.find(W + "pStyle")) if own is not None else None
        chain = ([own] if own is not None else []) + d.chain(style, "pPr")
        listed = d.level_of(chain)
        if listed is not None:
            level_ppr = listed[2].find(W + "pPr")
            if level_ppr is not None:                # the list's own indents: after the paragraph's, before its style's
                chain.insert(1 if own is not None else 0, level_ppr)
        chain += extra_p                             # what the table's style says: before the document's defaults
        if d.p_default is not None:
            chain.append(d.p_default)
        r_chain = [*extra_r, *d.chain(style, "rPr"), *self.table_r] + ([d.r_default] if d.r_default is not None else [])

        content, placed = self.pieces(p, r_chain, part)
        mark = own.find(W + "rPr") if own is not None else None
        plain = self.look(([mark] if mark is not None else []) + r_chain)

        twips = lambda tag, *names: (lambda v: None if v is None else _num(v) / 20)(_attr(chain, tag, *names))   # noqa: E731
        left, right = twips("ind", "left", "start") or 0.0, twips("ind", "right", "end") or 0.0
        first = 0.0
        for c in chain:
            ind = c.find(W + "ind")
            if ind is not None and (ind.get(W + "hanging") or ind.get(W + "firstLine")):
                first = -_num(ind.get(W + "hanging")) / 20 if ind.get(W + "hanging") else _num(ind.get(W + "firstLine")) / 20
                break
        before, after = twips("spacing", "before") or 0.0, twips("spacing", "after") or 0.0
        line, rule = _attr(chain, "spacing", "line"), None
        if line is not None:
            rule = next((c.find(W + "spacing").get(W + "lineRule", "auto") for c in chain if c.find(W + "spacing") is not None and c.find(W + "spacing").get(W + "line")), "auto")
        amount = _num(line, 240)
        align = _val(_first(chain, "jc"), default="left")

        stops: dict = {}
        for c in reversed(chain):
            tabs = c.find(W + "tabs")
            for t in tabs.iterchildren(W + "tab") if tabs is not None else ():
                at = _num(t.get(W + "pos")) / 20
                if t.get(W + "val") == "clear":
                    stops.pop(round(at, 1), None)
                else:
                    stops[round(at, 1)] = (at, t.get(W + "val", "left"), t.get(W + "leader", "none"))
        if first < 0 and not any(abs(s - left) < 0.5 for s in stops):
            stops[round(left, 1)] = (left, "left", "none")
        stops = sorted(stops.values())

        if listed is not None:
            num, level, lvl = listed
            text = d.marker(num, level, lvl)
            if text:
                rpr = lvl.find(W + "rPr")
                look = self.look(([rpr] if rpr is not None else []) + ([mark] if mark is not None else []) + r_chain)
                if _val(lvl.find(W + "numFmt")) == "bullet":          # the mark's own font is a symbol font: draw it with the text's
                    look.font, look.size, look.height, look.descent = plain.font, plain.size, plain.height, plain.descent
                look.underline = None
                suffix = _val(lvl.find(W + "suff"), default="tab")
                content = [("text", text, look)] + ([("tab", None, look)] if suffix == "tab" else [("text", " ", look)] if suffix == "space" else []) + content

        lines = self.break_lines(content, plain, width - right, left, first, stops)
        block = _Block(before=before, after=after, style=style, contextual=_on(_first(chain, "contextualSpacing")),
                       keep_next=_on(_first(chain, "keepNext")), keep_lines=_on(_first(chain, "keepLines")), new_page=_on(_first(chain, "pageBreakBefore")))
        block.placed = placed
        for n, ln in enumerate(lines):
            natural = max([i["look"].height for i in ln["items"] if i["kind"] in ("text", "tab")] or [plain.height])
            descent = max([i["look"].descent for i in ln["items"] if i["kind"] in ("text", "tab")] or [plain.descent])
            picture = max([i["h"] for i in ln["items"] if i["kind"] == "image"] or [0.0])
            if picture:
                natural = max(natural if any(i["kind"] == "text" and i["text"].strip() for i in ln["items"]) else 0, picture + descent)
            h = amount / 20 if rule == "exact" else max(natural, amount / 20) if rule == "atLeast" else natural * (1 if picture else amount / 240)
            last = n == len(lines) - 1 or ln["broken"]
            block.atoms.append(_Atom(h, self.line_drawer(ln, h, descent, align, width - right, last), breaks=ln["page"]))

        shade, borders = _hex(_val(_first(chain, "shd"), "fill")), {}
        pbdr = _first(chain, "pBdr")
        if pbdr is not None:
            borders = {s: b for s in ("top", "left", "bottom", "right", "between") if (b := _border(pbdr.find(W + s)))}
        if shade or borders:
            block.box = {"shade": shade, "borders": borders, "x0": left + min(first, 0), "x1": width - right}
        return block

    def break_lines(self, content: list, plain: _Look, right: float, left: float, first: float, stops: list) -> list[dict]:
        """The paragraph's lines: [{items: [{kind, x, w, look, text…}], broken, page}]. x is from the text column's left edge."""
        fonts = self.d.fonts
        tokens = []
        for kind, value, k in content:
            if kind == "text":
                for word in re.findall(r" +|[^ ]+", value):
                    tokens.append({"kind": "text", "text": word, "look": k, "space": word[0] == " ", "w": self.width(word, k, fonts)})
            elif kind == "image":
                scale = min(1.0, max(20.0, right - left) / value["w"]) if value["w"] else 1.0
                tokens.append({"kind": "image", "w": value["w"] * scale, "h": value["h"] * scale, "data": value["image"], "look": k, "space": False})
            else:
                tokens.append({"kind": kind, "look": k, "w": 0.0, "space": False})
        lines, items = [], []
        x = start = left + first

        def close(broken=False, page=False):
            nonlocal items, x, start
            while items and items[-1].get("space") and not items[-1]["look"].underline:
                items.pop()
            lines.append({"items": items, "start": start, "broken": broken, "page": page})
            items, start = [], left
            x = left

        def word_end(i: int) -> int:                 # pieces in different formats without a space between are one word
            j = i + 1
            while j < len(tokens) and tokens[j]["kind"] == "text" and not tokens[j]["space"]:
                j += 1
            return j
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t["kind"] in ("line", "page"):
                close(broken=True, page=t["kind"] == "page")
                i += 1
                continue
            if t["kind"] == "tab":
                stop = next((s for s in stops if s[0] > x + 0.1), None)
                if stop is None:
                    at = (int((x + 0.1) // self.d.tab) + 1) * self.d.tab
                    stop = (at, "left", "none")
                at, how, leader = stop
                j = i + 1
                while j < len(tokens) and tokens[j]["kind"] not in ("tab", "line", "page"):
                    j += 1
                group = tokens[i + 1:j]
                while group and group[-1]["space"]:
                    group = group[:-1]
                w = sum(g["w"] for g in group)
                to = at - w if how in ("right", "end", "decimal") else at - w / 2 if how == "center" else at
                if at > right + 1 and how == "left" and items:       # beyond the margin: the next line, as Word does
                    if x > left + 1 and at > right + self.d.tab:
                        close()
                    to = min(at, right)
                to = max(to, x)
                items.append({**t, "x": x, "w": to - x, "leader": leader})
                x = to
                i += 1
                continue
            j = i + 1 if t["space"] or t["kind"] == "image" else word_end(i)
            w = sum(g["w"] for g in tokens[i:j])
            if not t["space"] and x + w > right + 0.4 and any(not g["space"] for g in items if g["kind"] != "tab"):
                close()
                continue
            if not t["space"] and x + w > right + 0.4 and t["kind"] == "text" and w > right - x and len(t["text"]) > 1:
                cut = len(t["text"])                 # a word wider than the line is cut where the line ends
                while cut > 1 and x + self.width(t["text"][:cut], t["look"], fonts) > right:
                    cut -= 1
                rest = t["text"][cut:]
                if rest:
                    tokens[i:i + 1] = [{**t, "text": t["text"][:cut], "w": self.width(t["text"][:cut], t["look"], fonts)},
                                       {"kind": "cut"}, {**t, "text": rest, "w": self.width(rest, t["look"], fonts)}]
                    items.append({**tokens[i], "x": x})
                    close()
                    del tokens[i + 1]
                    i += 1
                    continue
            if t["space"] and not items and lines and not lines[-1]["broken"]:
                i += 1
                continue                             # the space a line was broken at
            for g in tokens[i:j]:
                items.append({**g, "x": x})
                x += g["w"]
            i = j
        if items or not lines or not (lines[-1]["page"] and len(tokens) and tokens[-1]["kind"] == "page"):
            close()
        return lines

    def width(self, text: str, k: _Look, fonts: _Fonts) -> float:
        text = text.replace(_PAGE, "0").replace(_PAGES, "0")
        return sum(f.text_length(t, fontsize=k.size) for f, t in fonts.pieces(k.font, text, k.bold))

    def line_drawer(self, ln: dict, h: float, descent: float, align: str, right: float, last: bool):
        items = ln["items"]
        end = max((i["x"] + i["w"] for i in items), default=ln["start"])
        free = max(0.0, right - end)
        shift = free if align in ("right", "end") else free / 2 if align == "center" else 0.0
        tab_at = max((n for n, i in enumerate(items) if i["kind"] == "tab"), default=-1)
        gaps = [n for n, i in enumerate(items) if i.get("space") and n > tab_at and any(not q.get("space") for q in items[tab_at + 1:n])]
        stretch = free / len(gaps) if align in ("both", "distribute") and not last and gaps and free < right * 0.35 else 0.0
        fonts = self.d.fonts

        def draw(sheet: _Sheet, x0: float, y0: float, page: int, pages: int) -> None:
            base, moved = y0 + h - descent, shift
            pending = None                           # neighbours in the same look are written together
            for n, i in enumerate(items):
                k, x = i["look"], x0 + i["x"] + moved
                w = i["w"] + (stretch if stretch and n in gaps else 0.0)
                if stretch and n in gaps:
                    moved += stretch
                if k.ground and i["kind"] == "text":
                    sheet.fills.append(((x, base - k.height + k.descent, x + w, base + k.descent), k.ground))
                if k.underline and i["kind"] in ("text", "tab"):
                    sheet.lines.append((x, base + k.real * 0.11, x + w, base + k.real * 0.11, max(0.4, k.real * 0.055), k.underline))
                if k.strike and i["kind"] == "text":
                    sheet.lines.append((x, base - k.real * 0.26, x + w, base - k.real * 0.26, max(0.4, k.real * 0.05), k.colour))
                if i["kind"] == "image":
                    sheet.images.append(((x, base - i["h"], x + i["w"], base), i["data"]))
                    pending = None
                elif i["kind"] == "tab":
                    dot = {"dot": ".", "underscore": "_", "hyphen": "-", "middleDot": "·"}.get(i.get("leader"))
                    if dot == "_":
                        sheet.lines.append((x, base + 1, x + w, base + 1, 0.5, k.colour))
                    elif dot and w > 6:
                        one = k.font.text_length(dot + " " * (dot != "."), fontsize=k.size)
                        sheet.texts.append((x + 2, base, (dot + " " * (dot != ".")) * max(0, int((w - 4) / one)), k.font, k.size, k.colour))
                    pending = None
                else:
                    text = i["text"].replace(_PAGE, str(page)).replace(_PAGES, str(pages))
                    if pending is not None and pending[0] is k and not stretch:
                        at = pending[1]
                        old = sheet.texts[at]
                        sheet.texts[at] = (*old[:2], old[2] + text, *old[3:])
                    else:
                        sheet.texts.append((x, base - k.rise, text, k.font, k.size, k.colour))
                        pending = (k, len(sheet.texts) - 1)
                    # letters the font does not have are drawn with one that does, each piece at its own place
                    entry = sheet.texts[pending[1]]
                    parts = fonts.pieces(k.font, entry[2], k.bold)
                    if len(parts) > 1 or parts and parts[0][0] is not k.font:
                        sheet.texts.pop(pending[1])
                        at_x = entry[0]
                        for f, t in parts:
                            sheet.texts.append((at_x, entry[1], t, f, k.size, k.colour))
                            at_x += f.text_length(t, fontsize=k.size)
                        pending = None
        return draw

    # ── tables ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def table(self, tbl, part, width: float) -> _Block:
        pr = tbl.find(W + "tblPr")
        style = _val(pr.find(W + "tblStyle")) if pr is not None else None
        chain = ([pr] if pr is not None else []) + self.d.chain(style, "tblPr", "table")
        margins = {"left": 5.4, "right": 5.4, "top": 0.0, "bottom": 0.0}

        def read_margins(el, into):
            for side, names in (("left", ("left", "start")), ("right", ("right", "end")), ("top", ("top",)), ("bottom", ("bottom",))):
                for n in names:
                    m = el.find(W + n) if el is not None else None
                    if m is not None:
                        into[side] = _num(_val(m, "w")) / 20
        for c in reversed(chain):
            read_margins(c.find(W + "tblCellMar"), margins)
        edges: dict = {}
        for c in reversed(chain):
            b = c.find(W + "tblBorders")
            for side in ("top", "left", "bottom", "right", "insideH", "insideV") if b is not None else ():
                el = b.find(W + side)
                if el is None:
                    el = b.find(W + {"left": "start", "right": "end"}.get(side, side))
                if el is not None:
                    edges[side] = _border(el)
        look = pr.find(W + "tblLook") if pr is not None else None
        bits = int(look.get(W + "val", "0"), 16) if look is not None and look.get(W + "val") else 0
        with_head = look is not None and (look.get(W + "firstRow") == "1" or bool(bits & 0x20))
        special = {}
        sid, seen = style, set()
        while sid and sid not in seen and sid in self.d.styles:
            seen.add(sid)
            for s in self.d.styles[sid].iterchildren(W + "tblStylePr"):
                special.setdefault(s.get(W + "type"), s)
            sid = _val(self.d.styles[sid].find(W + "basedOn"))

        rows = [r for r in self._children(tbl, W + "tr")]
        cells_of = [list(self._children(r, W + "tc")) for r in rows]
        span = lambda c: max(1, int(_num(_val(c.find(f"{W}tcPr/{W}gridSpan")), 1)))   # noqa: E731
        grid_el = tbl.find(W + "tblGrid")
        grid = [_num(g.get(W + "w")) / 20 for g in grid_el.iterchildren(W + "gridCol")] if grid_el is not None else []
        count = max([sum(span(c) for c in cs) for cs in cells_of] + [len(grid), 1])
        widths: list = [None] * count
        for cs in cells_of:                          # the cells' own widths are what Word shows; the grid may be out of date
            at = 0
            for c in cs:
                w, n = c.find(f"{W}tcPr/{W}tcW"), span(c)
                if n == 1 and w is not None and w.get(W + "type", "dxa") == "dxa" and _num(w.get(W + "w")) > 0:
                    widths[at] = max(widths[at] or 0, _num(w.get(W + "w")) / 20)
                elif n == 1 and w is not None and w.get(W + "type") == "pct" and widths[at] is None:
                    widths[at] = width * _num(str(w.get(W + "w")).rstrip("%")) / (100 if "%" in str(w.get(W + "w")) else 5000)
                at += n
        widths = [w or (grid[n] if n < len(grid) and grid[n] else width / count) for n, w in enumerate(widths)]
        total, wanted = sum(widths), _first(chain, "tblW")
        if wanted is not None and wanted.get(W + "type") == "pct":
            raw = str(wanted.get(W + "w"))
            goal = width * _num(raw.rstrip("%")) / (100 if "%" in raw else 5000)
            widths = [w * goal / total for w in widths] if total and goal > 0 else widths
        fixed = _val(_first(chain, "tblLayout"), "type") == "fixed"
        ind = _num(_val(_first(chain, "tblInd"), "w")) / 20
        x = ind - (margins["left"] if self.d.table_hangs else 0.0)
        room = width - ind + (margins["left"] + margins["right"] if self.d.table_hangs else 0)
        if not fixed and sum(widths) > room + 2:
            widths = [w * room / sum(widths) for w in widths]
        jc = _val(_first(chain, "jc"))
        if jc in ("center", "right", "end"):
            x = (width - sum(widths)) / (2 if jc == "center" else 1)
        xs = [x]
        for w in widths:
            xs.append(xs[-1] + w)

        # every cell with its place, its content laid out
        placed, open_cells, heights = [], {}, []
        for r, cs in enumerate(cells_of):
            at, row_h = 0, 0.0
            skip = rows[r].find(f"{W}trPr/{W}gridBefore")
            at += int(_num(_val(skip)))
            top_special = special.get("firstRow") if with_head and r == 0 else None
            for c in cs:
                n, tcpr = span(c), c.find(W + "tcPr")
                merge = tcpr.find(W + "vMerge") if tcpr is not None else None
                if merge is not None and _val(merge, default="continue") != "restart" and at in open_cells:
                    open_cells[at]["rows"].append(r)
                    at += n
                    continue
                pad = dict(margins)
                read_margins(tcpr.find(W + "tcMar") if tcpr is not None else None, pad)
                s_rpr = [e for e in [top_special.find(W + "rPr") if top_special is not None else None] if e is not None]
                shade = _hex(_val(tcpr.find(W + "shd"), "fill")) if tcpr is not None else None
                if shade is None and top_special is not None:
                    shade = _hex(_val(top_special.find(f"{W}tcPr/{W}shd"), "fill"))
                last = min(at + n, len(xs) - 1)
                inner = max(8.0, xs[last] - xs[at] - pad["left"] - pad["right"])
                outer, self.table_r = self.table_r, self.d.chain(style, "rPr", "table") if style else []
                blocks = self.blocks(c, part, inner, s_rpr, in_table=True, extra_p=self.d.chain(style, "pPr", "table") if style else [])
                self.table_r = outer
                cell = {"c0": at, "c1": last, "rows": [r], "pad": pad, "shade": shade, "tcpr": tcpr, "atoms": self.stack(blocks, inner),
                        "valign": _val(tcpr.find(W + "vAlign")) if tcpr is not None else None}
                cell["h"] = sum(a.before + a.h for a in cell["atoms"]) + pad["top"] + pad["bottom"]
                placed.append(cell)
                if merge is not None:
                    open_cells[at] = cell
                else:
                    open_cells.pop(at, None)
                    row_h = max(row_h, cell["h"])
                at += n
            height = rows[r].find(f"{W}trPr/{W}trHeight")
            if height is not None:
                asked = _num(_val(height)) / 20
                row_h = asked if height.get(W + "hRule") == "exact" else max(row_h, asked)
            heights.append(max(row_h, 1.0))
        for cell in placed:                          # a merged cell taller than its rows makes the last one taller
            if len(cell["rows"]) > 1:
                short = cell["h"] - sum(heights[r] for r in cell["rows"])
                if short > 0:
                    heights[cell["rows"][-1]] += short

        def border(cell, side) -> Optional[tuple]:
            own = cell["tcpr"].find(W + "tcBorders") if cell["tcpr"] is not None else None
            el = own.find(W + side) if own is not None else None
            if el is not None:
                return _border(el)
            outer = {"top": cell["rows"][0] == 0, "bottom": cell["rows"][-1] == len(rows) - 1, "left": cell["c0"] == 0, "right": cell["c1"] == len(widths)}[side]
            return edges.get(side if outer else "insideH" if side in ("top", "bottom") else "insideV")

        block = _Block(table=True)
        for r in range(len(rows)):
            mine = [c for c in placed if c["rows"][0] == r]
            through = [c for c in placed if r in c["rows"][1:]]

            def draw(sheet, x0, y0, page, pages, r=r, mine=mine, through=through):
                bottom = y0 + heights[r]
                for c in mine + through:
                    tall = sum(heights[q] for q in c["rows"] if q >= r)
                    cx0, cx1 = x0 + xs[c["c0"]], x0 + xs[c["c1"]]
                    if c["shade"]:
                        sheet.fills.append(((cx0, y0, cx1, bottom), c["shade"]))
                    for side, line in (("top", (cx0, y0, cx1, y0)), ("bottom", (cx0, bottom, cx1, bottom)), ("left", (cx0, y0, cx0, bottom)), ("right", (cx1, y0, cx1, bottom))):
                        if (side == "top" and c in through) or (side == "bottom" and c["rows"][-1] != r):
                            continue
                        b = border(c, side)
                        if b:
                            sheet.lines.append((*line, b[0], b[1]))
                    if c in through:
                        continue
                    y = y0 + c["pad"]["top"]
                    spare = tall - c["h"]
                    if spare > 0 and c["valign"] in ("center", "bottom"):
                        y += spare / 2 if c["valign"] == "center" else spare
                    for a in c["atoms"]:
                        y += a.before
                        a.draw(sheet, cx0 + c["pad"]["left"], y, page, pages)
                        y += a.h
            atom = _Atom(heights[r], draw)
            block.atoms.append(atom)
            if rows[r].find(f"{W}trPr/{W}tblHeader") is not None and len(block.head) == r and r < len(rows) - 1:
                block.head.append(atom)
        block.keep_lines = False
        # a row that fills more than a page: its cells' lines one under the other can run on (a letter set inside a table)
        if len(rows) == 1 and heights[0] > 500 and len(placed) == 1:
            c = placed[0]
            dx = xs[0] + c["pad"]["left"]
            block.atoms = [_Atom(a.h, (lambda s, x0, y0, p, n, a=a: a.draw(s, x0 + dx, y0, p, n)), a.before, a.breaks) for a in c["atoms"]]
        return block

    @staticmethod
    def _children(el, tag: str):
        """Direct children, looking through content controls."""
        for c in el.iterchildren():
            if c.tag == tag:
                yield c
            elif c.tag in (W + "sdt", W + "sdtContent", W + "ins", W + "customXml"):
                yield from _Layout._children(c, tag)

    # ── one under the other ─────────────────────────────────────────────────────────────────────────────────────────
    def blocks(self, container, part, width: float, extra_r: list = (), in_table: bool = False, extra_p: list = ()) -> list[_Block]:
        out = []

        def walk(el):
            for c in el.iterchildren():
                if c.tag == W + "p":
                    out.append(self.paragraph(c, part, width, extra_r, in_table, extra_p))
                    if c.find(f"{W}pPr/{W}sectPr") is not None and _val(c.find(f"{W}pPr/{W}sectPr/{W}type")) != "continuous":
                        out[-1].atoms[-1].breaks = True
                elif c.tag == W + "tbl":
                    out.append(self.table(c, part, width))
                elif c.tag in (W + "sdt", W + "sdtContent", W + "ins", W + "customXml"):
                    walk(c)
        walk(container)
        if in_table and len(out) > 1 and out[-2].table and not out[-1].table and out[-1].height < 20 and not out[-1].placed:
            out.pop()                                # the empty paragraph Word needs after a table inside a cell
        same = lambda a, b: a is not None and b is not None and all(a[k] == b[k] for k in ("shade", "borders")) and abs(a["x0"] - b["x0"]) < 0.6 and abs(a["x1"] - b["x1"]) < 0.6   # noqa: E731
        for n, b in enumerate(out):
            prev, nxt = out[n - 1] if n else None, out[n + 1] if n + 1 < len(out) else None
            if b.contextual and prev is not None and prev.style == b.style and not prev.table:
                b.before = 0.0
            if b.contextual and nxt is not None and nxt.style == b.style and not nxt.table:
                b.after = 0.0
        for n, b in enumerate(out):
            if b.box is None or b.table:
                continue
            first = not (n and same(out[n - 1].box, b.box))
            last = not (n + 1 < len(out) and same(out[n + 1].box, b.box))
            self.boxed(b, first, last, 0.0 if first else self.d.between(out[n - 1].after, b.before))
        return out

    @staticmethod
    def boxed(b: _Block, first: bool, last: bool, gap: float) -> None:
        """Shading and borders around a paragraph; `gap` is the space above it that belongs to the same box."""
        box = b.box
        edge, shade = box["borders"], box["shade"]
        room = {s: edge[s][2] + edge[s][0] for s in edge}
        x0, x1 = box["x0"] - room.get("left", 0), box["x1"] + room.get("right", 0)
        for n, a in enumerate(b.atoms):
            top = room.get("top", 0) if first and n == 0 else 0.0
            low = room.get("bottom", 0) if last and n == len(b.atoms) - 1 else 0.0
            above = gap if n == 0 else 0.0
            inner, h = a.draw, a.h

            def draw(sheet, x, y, page, pages, inner=inner, h=h, top=top, low=low, above=above, n=n):
                y0, y1 = y - above, y + top + h + low
                if shade:
                    sheet.fills.append(((x + x0, y0, x + x1, y1), shade))
                for side, at in (("left", x0), ("right", x1)):
                    if side in edge:
                        half = edge[side][0] / 2 * (1 if side == "left" else -1)
                        sheet.lines.append((x + at + half, y0, x + at + half, y1, edge[side][0], edge[side][1]))
                if "top" in edge and first and n == 0:
                    sheet.lines.append((x + x0, y + edge["top"][0] / 2, x + x1, y + edge["top"][0] / 2, edge["top"][0], edge["top"][1]))
                if "bottom" in edge and last and low:
                    sheet.lines.append((x + x0, y1 - edge["bottom"][0] / 2, x + x1, y1 - edge["bottom"][0] / 2, edge["bottom"][0], edge["bottom"][1]))
                if "between" in edge and not first and n == 0:
                    sheet.lines.append((x + x0, y, x + x1, y, edge["between"][0], edge["between"][1]))
                inner(sheet, x, y + top, page, pages)
            a.draw, a.h = draw, top + h + low

    def stack(self, blocks: list, width: float) -> list[_Atom]:
        """The blocks of a cell, a header or a text box as one column of pieces."""
        out, space = [], 0.0
        for b in blocks:
            space = self.d.between(space, b.before)
            for n, a in enumerate(b.atoms):
                a.before += space if n == 0 else 0.0
                out.append(a)
                space = 0.0
            if b.placed and b.atoms:
                self.hang(b, b.atoms[0], None)
            space = b.after
        if out and space:
            out.append(_Atom(space, lambda *_a: None))
        return out

    # ── things placed on the page ───────────────────────────────────────────────────────────────────────────────────
    def hang(self, block: _Block, atom: _Atom, page_box: Optional[tuple]) -> None:
        """The pictures and shapes anchored in a paragraph, drawn with its first line."""
        inner, page_box = atom.draw, page_box or getattr(self, "page_box", None)

        def draw(sheet, x, y, page, pages):
            for g in block.placed:
                self.place(sheet, g, x, y, page_box, page, pages)
            inner(sheet, x, y, page, pages)
        atom.draw = draw

    def place(self, sheet: _Sheet, g: dict, x: float, y: float, page_box: tuple, page: int, pages: int) -> None:
        pw, ph, ml, mr, mt, mb = page_box

        def axis(key, size, whole, lo, hi, here):
            rel, off, align = g["pos"].get(key, ("page", 0.0, None))
            start, span = (0.0, whole) if rel == "page" else (here, whole - hi - here) if rel in ("paragraph", "line", "character", "column") else (lo, whole - lo - hi)
            if off is not None:
                return start + off
            return start + ((span - size) / 2 if align == "center" else span - size if align in ("right", "bottom", "outside") else 0.0)
        gx = axis("H", g["w"], pw, ml, mr, x)
        gy = axis("V", g["h"], ph, mt, mb, y)
        box = (gx, gy, gx + g["w"], gy + g["h"])
        layer = sheet.behind if g["behind"] else sheet.front
        if g["image"]:
            layer.append(("image", box, g["image"]))
        elif g["fill"] or g["line"]:
            sheet.behind.append(("shape", box, (g["fill"], g["line"])))
        if g["text"] is not None:
            at = gy + 3.6
            for a in self.stack(self.blocks(g["text"], g["part"], max(10.0, g["w"] - 14.4), in_table=True), g["w"]):
                at += a.before
                a.draw(sheet, gx + 7.2, at, page, pages)
                at += a.h


def _flow(blocks: list, top: float, bottom: float, between) -> list[list[tuple]]:
    """The body over its pages: [[(atom, y)]]."""
    pages: list = [[]]
    y, space, room = top, 0.0, bottom - top

    def turn():
        nonlocal y, space
        pages.append([])
        y, space = top, 0.0
    for n, b in enumerate(blocks):
        if b.new_page and pages[-1]:
            turn()
        # what has to stay with the start of this block: itself when kept whole, and the blocks its heading leads into
        need, k = 0.0, n
        while k < len(blocks) and blocks[k].keep_next and k + 1 < len(blocks) and need < room * 0.6:
            need += blocks[k].height + between(blocks[k].after, blocks[k + 1].before)
            k += 1
        c = blocks[k]
        head = c.height if c.keep_lines or (not c.table and len(c.atoms) == 2) else sum(a.h for a in c.atoms[:2 if not c.table or c.head else 1])
        need += head if k > n or c.keep_lines or not c.table else 0
        if pages[-1] and y + between(space, b.before) + need > bottom + 0.5 and need < room:
            turn()
        space = between(space, b.before) if pages[-1] or len(pages) == 1 or b.new_page else 0.0
        for i, a in enumerate(b.atoms):
            tall = a.before + a.h
            orphan = not b.table and i == len(b.atoms) - 2 and len(b.atoms) > 2 and y + space + tall + b.atoms[-1].h > bottom + 0.5
            if pages[-1] and (y + space + tall > bottom + 0.5 or orphan):
                turn()
                for h in b.head if b.table and i >= len(b.head) else ():
                    pages[-1].append((h, y))
                    y += h.h
            y += space + (a.before if pages[-1] or len(pages) == 1 else 0.0)
            pages[-1].append((a, y))
            y, space = y + a.h, 0.0
            if a.breaks:
                turn()
        space = b.after
        if len(pages) > MAX_PAGES:
            break
    while len(pages) > 1 and not pages[-1]:
        pages.pop()
    return pages


def to_pdf(data: bytes) -> bytes:
    import docx
    import fitz
    doc = docx.Document(io.BytesIO(data))
    lay = _Layout(doc)
    sec = doc.sections[0]
    pt = lambda v, default: float(v) / EMU_PER_PT if v is not None else default   # noqa: E731
    pw, ph = pt(sec.page_width, 595.3), pt(sec.page_height, 841.9)
    ml, mr, mt, mb = (abs(pt(v, 72.0)) for v in (sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin))
    ml += pt(sec.gutter, 0.0)
    hd, fd = pt(sec.header_distance, 36.0), pt(sec.footer_distance, 36.0)
    width = pw - ml - mr
    lay.page_box = (pw, ph, ml, mr, mt, mb)

    def edge(part) -> tuple[list, float]:
        """(pieces, height) of a header or footer."""
        if part is None or part.is_linked_to_previous:
            return [], 0.0
        atoms = lay.stack(lay.blocks(part._element, part.part, width), width)
        return atoms, sum(a.before + a.h for a in atoms)
    first_page = bool(sec.different_first_page_header_footer)
    looks = {False: (edge(sec.header), edge(sec.footer))}
    if first_page:
        looks[True] = (edge(sec.first_page_header), edge(sec.first_page_footer))
    inked = lambda e: e[1] if len(e[0]) > 1 or e[1] > 16 else 0.0   # noqa: E731  (an empty header takes no room)
    top = max([mt] + [hd + inked(h) for h, _f in looks.values()])
    bottom = ph - max([mb] + [fd + inked(f) for _h, f in looks.values()])
    if bottom - top < 100:
        top, bottom = mt, ph - mb

    blocks = lay.blocks(doc.element.body, doc.part, width)
    for b in blocks:
        if b.placed and b.atoms:
            lay.hang(b, b.atoms[0], lay.page_box)
    pages = _flow(blocks, top, bottom, lay.d.between)
    out = fitz.open()
    for n, atoms in enumerate(pages, 1):
        page, sheet = out.new_page(width=pw, height=ph), _Sheet()
        (head, _hh), (foot, fh) = looks[first_page and n == 1]
        y = hd
        for a in head:
            y += a.before
            a.draw(sheet, ml, y, n, len(pages))
            y += a.h
        y = ph - fd - fh
        for a in foot:
            y += a.before
            a.draw(sheet, ml, y, n, len(pages))
            y += a.h
        for a, y in atoms:
            a.draw(sheet, ml, y, n, len(pages))
        sheet.draw(page, fitz)
    try:
        out.subset_fonts()
    except Exception:
        pass                                         # larger file, same letter
    result = out.tobytes(garbage=3, deflate=True)
    out.close()
    return result
