"""A PDF template turned into a real, editable Word (.docx) file (Set up with AI › Preview & edit).

The text becomes Word text (paragraphs, headings, lists and tables with their font, size, colour, bold, italic, alignment and
spacing), so it can be edited in the app or in Word. What is not text – letterhead bands, logos, watermarks – is drawn from the
PDF itself as a picture behind the text in the page header, so the page keeps its look while the wording changes. Text that
repeats at the top or bottom of the pages becomes the Word header or footer.

Everything is read with PyMuPDF and written with python-docx; nothing leaves the server. The result is the same for the same
file, so it is made again when needed instead of being stored.
"""
from __future__ import annotations

import functools
import io
import logging
import re
import statistics
from typing import Optional

logger = logging.getLogger(__name__)

MAX_PAGES = 60
PICTURE_DPI = 150
_BULLET = re.compile(r"^\s*[•▪◦●○■□‣⁃∙·\uf0b7\uf0a7\uf0d8\ufffd]\s*|^\s*[-–]\s+")
_BULLET_ONLY = re.compile(r"^\s*[•▪◦●○■□‣⁃∙·\uf0b7\uf0a7\uf0d8\ufffd]\s*$")
_CODE_ONLY = re.compile(r"^\s*(?:\[[A-Z][A-Z0-9_]+\]\s*)+$")
_NUMBERED = re.compile(r"^\s*(?:\(?\d{1,3}(?:\.\d{1,3})*[.)]?|\(?[a-zA-Z][.)]|\(?[ivxIVX]{1,5}[.)])\s+\S")
_PAGE_NO = re.compile(r"(?i)^\W*(?:page\s*)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?\W*$")
_ENDS = (".", ":", ";", "?", "!")
_FONTS = {"helvetica": "Arial", "arialmt": "Arial", "arial": "Arial", "times": "Times New Roman", "timesnewroman": "Times New Roman",
          "timesnewromanps": "Times New Roman", "timesnewromanpsmt": "Times New Roman", "courier": "Courier New",
          "liberationsans": "Arial", "liberationserif": "Times New Roman"}


def _font(name: str) -> str:
    """"ABCDEF+Calibri-Bold" → "Calibri"."""
    base = re.sub(r"^[A-Z]{6}\+", "", name or "")
    base = re.split(r"[-,]", base)[0]
    base = re.sub(r"(?i)(bold|italic|oblique|regular)+$", "", base) or "Arial"
    known = _FONTS.get(re.sub(r"[^a-z]", "", base.lower()))
    return known or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"(MT|PS|PSMT)$", "", base)) or "Arial"


def _nameless_fonts(page) -> dict:
    """{font: (name, bold, italic)} for the page's fonts that carry no name (a browser's "Save as PDF"), told by how wide their
    letters are. A font that matches none of the usual ones is left out."""
    import fitz
    from app.modules.hr.pdf_font_widths import LETTERS, WIDTHS
    if not any(not (f[3] or "").strip() for f in page.get_fonts()):
        return {}
    seen: dict = {}
    for b in page.get_text("rawdict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for ln in b.get("lines") or []:
            for s in ln["spans"]:
                if not s["font"].startswith("Type3"):
                    continue
                wide = [(LETTERS.index(c["c"]), (d["origin"][0] - c["origin"][0]) / s["size"] * 1000)
                        for c, d in zip(s["chars"], s["chars"][1:]) if c["c"] in LETTERS and s["size"]]
                if wide:
                    seen.setdefault(s["font"], []).append(wide)
    out = {}
    for font, texts in seen.items():
        count, best = sum(len(t) for t in texts), None
        for look, widths in WIDTHS.items():
            off = 0.0
            for t in texts:
                diffs = [w - widths[i] for i, w in t]
                extra = statistics.median(diffs) if len(t) > 5 else 0  # letters set apart ("O F F E R") are all wider by the same
                extra = extra if extra > 15 else 0
                off += sum(abs(d - extra) for d in diffs) + extra * 0.1 * len(t)
            off /= count
            if best is None or off < best[0] - 0.01:
                best = (off, look)
        if best and best[0] < 25:
            out[font] = best[1]
            # Tahoma, Verdana and Segoe UI are only named when the letters are theirs: a web font (Roboto, Inter) comes closest
            # to them, and where they are not installed the letter would be set in something quite different
            if best[1][0] in ("Tahoma", "Verdana", "Segoe UI", "Calibri") and best[0] > 6:
                out[font] = ("Arial", best[1][1], best[1][2])
    try:
        heavy = _heavy_fonts(page)
    except Exception:
        logger.info("the weight of a PDF's nameless fonts could not be read", exc_info=True)
        heavy = set()
    for font in heavy:
        family, _bold, italic = out.get(font) or ("Arial", False, False)
        out[font] = (family, True, italic)
    return out


def _heavy_fonts(page) -> set:
    """The fonts without a name whose strokes are clearly thicker than those of the page's running text: its bold ones."""
    import fitz
    from PIL import Image
    zoom = 3.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace="gray", alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    ink: dict = {}
    count: dict = {}
    for b in page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for ln in b.get("lines") or []:
            for s in ln["spans"]:
                letters = len(re.sub(r"[^A-Za-z0-9]", "", s["text"]))
                if not s["font"].startswith("Type3") or letters < 3 or not s["size"]:
                    continue
                count[s["font"]] = count.get(s["font"], 0) + letters
                if len(ink.setdefault(s["font"], [])) >= 30:
                    continue
                box = img.crop(tuple(int(v * zoom) for v in s["bbox"]))
                hist = box.histogram()
                total = sum(hist)
                if total < 60:
                    continue
                c = s.get("color", 0)
                own = 0.299 * (c >> 16 & 255) + 0.587 * (c >> 8 & 255) + 0.114 * (c & 255)
                paper = max(range(256), key=hist.__getitem__)          # the ground the text stands on, light or dark
                if abs(own - paper) < 40:
                    continue
                covered = sum(n * min(1.0, abs(v - paper) / abs(own - paper)) for v, n in enumerate(hist))
                # per letter and size, so that long and short words, capitals and small letters compare
                caps = sum(1 for ch in s["text"] if ch.isupper())
                ink[s["font"]].append(covered / zoom ** 2 / (s["size"] ** 2 * (letters + 0.35 * caps)))
    if not count:
        return set()
    body = max(count, key=count.get)
    usual = statistics.median(ink[body]) if ink.get(body) else 0
    return {f for f, shares in ink.items() if usual and shares and statistics.median(shares) > usual * 1.25}


# ── reading the PDF ─────────────────────────────────────────────────────────────────────────────────────────────────
def _spans(line: dict, known: Optional[dict] = None, clip=None) -> list[dict]:
    out = []
    for s in line.get("spans") or []:
        text = (s.get("text") or "").replace("\u00ad", "").replace("\u200b", "").replace("\t", " ").replace("\u00a0", " ")
        if not text:
            continue
        if clip is not None and not clip.x0 <= (s["bbox"][0] + s["bbox"][2]) / 2 <= clip.x1:
            continue
        flags, name = s.get("flags", 0), s.get("font", "")
        if name.startswith("Type3"):                                   # a font without a name
            family, bold, italic = (known or {}).get(name) or ("Arial", False, False)
            flags, name = 16 * bold + 2 * italic, family
        if name == "ZapfDingbats" and not text.strip(" \u25a0nI"):    # its square, told as a letter by some versions of the library
            text, name = re.sub("[nI]", "\u25a0", text), "Helvetica"
        out.append({"text": text, "size": round(s["size"] * 2) / 2, "font": _font(name), "color": s.get("color", 0),
                    "bold": bool(flags & 16) or bool(re.search(r"(?i)bold|black|semibold|heavy", name)),
                    "italic": bool(flags & 2) or bool(re.search(r"(?i)italic|oblique", name)), "x0": s["bbox"][0], "x1": s["bbox"][2]})
    return out


def _lines(page, skip: list, known: Optional[dict] = None, clip=None) -> list[dict]:
    """The page's lines of text top to bottom; pieces on the same baseline are one line (a tab between pieces far apart).
    `known` are the fonts _nameless_fonts told; `clip` keeps only the text inside one box (a table cell)."""
    import fitz
    pieces = []
    for b in page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES)["blocks"]:
        for ln in b.get("lines") or []:
            if abs(ln.get("dir", (1, 0))[1]) > 0.05:                  # rotated text (a watermark) stays in the picture
                continue
            if clip is not None and not clip.y0 <= (ln["bbox"][1] + ln["bbox"][3]) / 2 <= clip.y1:
                continue
            sp = _spans(ln, known, clip)
            if not "".join(s["text"] for s in sp).strip():
                continue
            box = fitz.Rect(ln["bbox"])
            mid = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
            if any(r.contains(fitz.Point(*mid)) for r in skip):
                continue
            if clip is not None:
                box.x0, box.x1 = min(s["x0"] for s in sp), max(s["x1"] for s in sp)
            pieces.append({"x0": box.x0, "x1": box.x1, "y0": box.y0, "y1": box.y1, "base": ln["spans"][0]["origin"][1], "spans": sp})
    pieces.sort(key=lambda p: (round(p["base"], 1), p["x0"]))
    row_base = None                                                    # columns side by side may be a hair apart: one line, left to right
    for p in pieces:
        if row_base is None or p["base"] - row_base > 1.5:
            row_base = p["base"]
        p["row"] = row_base
    pieces.sort(key=lambda p: (p["row"], p["x0"]))
    rows: list[dict] = []
    for p in pieces:
        # a bullet mark set in another font may sit a little higher or lower than the text of its item
        row = next((r for r in reversed(rows[-6:]) if p["x0"] >= r["x1"] - 2 and abs(r["base"] - p["base"]) <= (
            p["spans"][0]["size"] * 0.4 if _BULLET_ONLY.match("".join(s["text"] for s in r["spans"])) else 2.0)), None)
        if row is None and _BULLET_ONLY.match("".join(s["text"] for s in p["spans"])):
            row = next((r for r in reversed(rows[-6:]) if 0 <= r["x0"] - p["x1"] < 40 and abs(r["base"] - p["base"]) <= p["spans"][0]["size"] * 0.4), None)
            if row is not None:                                        # the mark came after its text
                row["spans"] = p["spans"] + [{**p["spans"][0], "text": " "}] + row["spans"]
                row["x0"] = p["x0"]
                continue
        if row is None:
            rows.append({**p, "spans": list(p["spans"]), "tabs": []})
            continue
        gap, size = p["x0"] - row["x1"], p["spans"][0]["size"]
        if _BULLET_ONLY.match("".join(s["text"] for s in row["spans"])):
            row["spans"].append({**p["spans"][0], "text": " "})
            row["base"] = p["base"]
        elif gap > size * 1.35:
            row["spans"].append({**p["spans"][0], "text": "\t", "bold": False, "italic": False})
            row["tabs"].append(p["x0"])
        elif gap > size * 0.12 and not row["spans"][-1]["text"].endswith(" ") and not p["spans"][0]["text"].startswith(" "):
            row["spans"].append({**p["spans"][0], "text": " "})
        row["spans"] += p["spans"]
        row.update(x1=max(row["x1"], p["x1"]), y0=min(row["y0"], p["y0"]), y1=max(row["y1"], p["y1"]))
    for r in rows:
        _currency_signs(r["spans"])
        r["text"] = "".join(s["text"] for s in r["spans"])
        r["size"] = max(s["size"] for s in r["spans"] if s["text"].strip())
        r["bold"] = all(s["bold"] for s in r["spans"] if s["text"].strip())
    rows.sort(key=lambda r: (r["y0"], r["x0"]))
    return rows


def _currency_signs(spans: list) -> None:
    """"\u25a04,50,000": a PDF made with a font that has no "\u20b9" prints a black block in its place. It is written as the sign."""
    for i, s in enumerate(spans):
        after = s["text"] + "".join(x["text"] for x in spans[i + 1:i + 3])
        if "\u25a0" in s["text"] and re.search("\u25a0\\s?(?:\\d|\\[)", after):
            s["text"] = re.sub("\u25a0(?=\\s?(?:\\d|\\[|$))", "\u20b9", s["text"])
            near = next((x for x in spans[i + 1:] if x["text"].strip()), None)
            if near is not None and s["text"].strip() == "\u20b9":
                s.update({k: near[k] for k in ("font", "bold", "italic", "color", "size")})


def _drawn_bullets(page, lines: list) -> list:
    """Bullets a web page draws as small shapes instead of letters: written as the bullet of the line beside them. Their boxes."""
    taken = []
    for d in page.get_drawings():
        r = d["rect"]
        if not d.get("fill") or not 1.5 <= r.width <= 7 or abs(r.width - r.height) > 1:
            continue
        mid = (r.y0 + r.y1) / 2
        ln = next((x for x in lines if x["y0"] < mid < x["y1"] and 1 < x["x0"] - r.x1 < 24), None)
        if ln is None or _BULLET.match(ln["text"]):
            continue
        first = ln["spans"][0]
        mark = {**first, "text": "\u2022", "bold": False, "italic": False, "x0": r.x0, "x1": r.x1}
        ln["spans"] = [mark, {**mark, "text": " ", "x0": r.x1, "x1": first["x0"]}, *ln["spans"]]
        ln["x0"], ln["text"] = r.x0, "\u2022 " + ln["text"]
        taken.append(r)
    return taken


def _boxes(page, pg: dict) -> list:
    """The shaded or framed boxes text stands in ("Subject: …" on a tinted band): each line inside gets its box, so the Word
    paragraph has that shading and border and they move together. Their rectangles."""
    fills, frames, marks = [], [], []
    for d in page.get_drawings():
        r = d["rect"]
        fill, ink = d.get("fill"), d.get("color")
        shade = "".join(f"{round(c * 255):02X}" for c in fill) if fill and len(fill) == 3 else None
        if shade and shade != "FFFFFF" and r.width > 100 and 12 <= r.height <= pg["h"] * 0.4 and r.width < pg["w"] * 0.95:
            fills.append((r, shade))
        elif shade and r.width <= 8 and r.height >= 12:
            marks.append((r, shade))                                   # a coloured bar at the side of a box
        if ink and len(ink) == 3 and any(it[0] == "re" for it in d["items"]) and r.width > 100 and 12 <= r.height <= pg["h"] * 0.4:
            frames.append((r, "".join(f"{round(c * 255):02X}" for c in ink), d.get("width") or 0.5))
    rules = _segments(page)[0]
    out = []
    near = lambda a, b, by=2.0: all(abs(x - y) < by for x, y in zip(a, b))   # noqa: E731
    for r, shade in fills + [(f[0], None) for f in frames if not any(near(f[0], x[0], 3) for x in fills)]:
        if any(r.intersects(t["box"]) for t in pg["tables"]) or any(near(r, o["rect"], 3) or o["rect"].contains(r) for o in out):
            continue
        inside = [ln for ln in pg["lines"] if r.x0 - 1 <= ln["x0"] and ln["x1"] <= r.x1 + 6 and r.y0 - 1 <= (ln["y0"] + ln["y1"]) / 2 <= r.y1 + 1]
        if not inside:
            continue
        frame = next(((c, w) for f, c, w in frames if near(f, r, 3)), None)
        ends = [x for x in rules if abs(x["x0"] - r.x0) < 3 and abs(x["x1"] - r.x1) < 3 and (abs(x["y0"] - r.y0) < 2 or abs(x["y1"] - r.y1) < 2)]
        if frame is None and len(ends) >= 2:                           # a frame drawn as separate lines
            frame = (ends[0]["color"], ends[0]["y1"] - ends[0]["y0"])
        bar = next(((c, m.width) for m, c in marks if abs(m.x0 - r.x0) < 2 and abs(m.y0 - r.y0) < 3 and abs(m.y1 - r.y1) < 3), None)
        box = {"rect": r, "shade": shade, "frame": frame, "bar": bar, "top": max(0.0, min(ln["y0"] for ln in inside) - r.y0),
               "bottom": max(0.0, r.y1 - max(ln["y1"] for ln in inside)), "x0": min(ln["x0"] for ln in inside)}
        for ln in inside:
            ln["box"] = box
        out.append(box)
    return out


def _segments(page) -> tuple[list, list]:
    """(horizontal lines, filled boxes) drawn on the page: [{x0, x1, y0, y1, color}]."""
    rules, fills = [], []
    for d in page.get_drawings():
        for it in d["items"]:
            fill, stroke = d.get("fill"), d.get("color")
            if it[0] == "re" and fill:
                r, color = it[1], fill
            elif it[0] == "l" and stroke and abs(it[1].y - it[2].y) < 0.5:
                half = (d.get("width") or 0.5) / 2
                y = it[1].y
                r, color = type(d["rect"])(min(it[1].x, it[2].x), y - half, max(it[1].x, it[2].x), y + half), stroke
            else:
                continue
            seg = {"x0": r.x0, "x1": r.x1, "y0": r.y0, "y1": r.y1, "color": "".join(f"{round(c * 255):02X}" for c in color)}
            if len(color) != 3 or r.width < 20:
                continue
            if r.height <= 2.2:
                rules.append(seg)
            elif r.height >= 9 and r.width < page.rect.width * 0.95:
                fills.append(seg)
    return rules, fills


def _bands(segs: list) -> list[dict]:
    """Segments side by side without a gap, as one row: {y0, y1, edges (the column borders), segs}."""
    out: list = []
    for s in sorted(segs, key=lambda s: (round(s["y0"]), s["x0"])):
        cur = next((b for b in reversed(out[-3:]) if abs(b["y0"] - s["y0"]) < 1.2 and abs(b["y1"] - s["y1"]) < 1.2 and abs(b["edges"][-1] - s["x0"]) < 1.2), None)
        if cur:
            cur["edges"].append(s["x1"])
            cur["segs"].append(s)
        else:
            out.append({"y0": s["y0"], "y1": s["y1"], "edges": [s["x0"], s["x1"]], "segs": [s]})
    return out


def _lined_tables(page, known: dict) -> list[dict]:
    """Tables with a line under every row and no upright lines, as web pages draw them: each cell brings its own piece of the
    line, so the pieces give the columns."""
    import fitz
    rules, fills = _segments(page)
    same = lambda a, b: len(a) == len(b) and all(abs(x - y) < 1.5 for x, y in zip(a, b))   # noqa: E731
    lines = [b for b in _bands(rules) if len(b["edges"]) > 2]
    heads = [b for b in _bands(fills) if len(b["edges"]) > 2]
    groups: list = []
    for b in lines:
        cur = groups[-1] if groups else None
        if cur and same(cur[-1]["edges"], b["edges"]):
            starts = [f["y0"] for f in fills if abs(f["y1"] - b["y1"]) < 1.5 and abs(f["x0"] - b["edges"][0]) < 1.5]
            step = b["y1"] - cur[-1]["y1"]
            usual = min((y["y1"] - x["y1"] for x, y in zip(cur, cur[1:])), default=step)
            if (abs(min(starts) - cur[-1]["y1"]) < 2) if starts else (step < 160 and step < usual * 4):
                cur.append(b)
                continue
        groups.append([b])
    out = []
    for g in groups:
        edges, x0, x1 = g[0]["edges"], g[0]["edges"][0], g[0]["edges"][-1]
        bottom = g[0]["y1"]
        own = [f["y0"] for f in fills if abs(f["y1"] - bottom) < 1.5 and abs(f["x0"] - x0) < 1.5]
        head = next((h for h in heads if same(h["edges"], edges) and h["y1"] < bottom - 5 and (
            abs(h["y1"] - min(own)) < 2 if own else bottom - h["y1"] < 160)), None)
        if len(g) + bool(head) < 2:
            continue
        top = min(own) if own else head["y1"] if head else bottom - min(b["y1"] - a["y1"] for a, b in zip(g, g[1:]))
        ys = ([head["y0"]] if head else []) + [top] + [b["y1"] for b in g]
        inks = [None] * bool(head) + [b["segs"][0]["color"] for b in g]
        rows, cells, shades = [], [], []
        for a, b in zip(ys, ys[1:]):
            row = []
            for l, r in zip(edges, edges[1:]):
                box = fitz.Rect(l, a, r, b)
                inside = _lines(page, [], known, box)
                for d in page.get_drawings():                          # an empty tick box
                    q = d["rect"]
                    if d["type"] == "s" and 5 < q.width < 16 and abs(q.width - q.height) < 1.5 and box.contains(q):
                        mark = {"text": "\u2610", "size": 12, "font": "DejaVu Sans", "color": 0x333333, "bold": False, "italic": False, "x0": q.x0, "x1": q.x1}
                        inside.insert(0, {"x0": q.x0, "x1": q.x1, "y0": q.y0, "y1": q.y1, "base": q.y1, "spans": [mark], "tabs": [], "text": "\u2610",
                                          "size": 12, "bold": False})
                row.append(inside)
            cells.append(row)
            rows.append(["\n".join(ln["text"].replace("\t", " ").strip() for ln in c) for c in row])
            shades.append([next((f["color"] for f in reversed(fills) if f["x0"] - 1 <= (l + r) / 2 <= f["x1"] + 1 and f["y0"] - 1 <= (a + b) / 2 <= f["y1"] + 1), None)
                           for l, r in zip(edges, edges[1:])])
        if not any(any(r) for r in rows):
            continue
        out.append({"box": fitz.Rect(x0, ys[0], x1, ys[-1]), "rows": rows, "cells": cells, "shades": shades, "rules": inks, "x0": x0,
                    "widths": [r - l for l, r in zip(edges, edges[1:])], "heights": [b - a for a, b in zip(ys, ys[1:])]})
    return out


def _codes_like_their_text(lines: list, body: dict) -> None:
    """A blank written as a code ("[JOB_TITLE]") is often set in its own font and colour to stand out in the template. What is
    printed there is part of the sentence, so it takes the look of the words around it."""
    is_plain = lambda s: s["text"].strip() and not _CODE_ONLY.match(s["text"])   # noqa: E731
    for n, ln in enumerate(lines):
        spans = ln["spans"]
        plain = [s for s in spans if s["text"].strip() and not _CODE_ONLY.match(s["text"])]
        if len(plain) == len([s for s in spans if s["text"].strip()]):
            continue
        for i, s in enumerate(spans):
            if not _CODE_ONLY.match(s["text"]):
                continue
            before = next((x for x in reversed(spans[:i]) if any(x is p for p in plain)), None)
            if before is None and n and -ln["size"] < ln["y0"] - lines[n - 1]["y1"] < ln["size"] * 0.75 and not lines[n - 1]["tabs"]:
                before = next((x for x in reversed(lines[n - 1]["spans"]) if is_plain(x) and re.search(r"\w", x["text"])), None)   # its sentence began a line earlier
            near = before or next((x for x in spans[i + 1:] if any(x is p for p in plain) and re.search(r"\w", x["text"])), None)
            if near is None:                                           # a line of its own (a name under a signing line): like the lines next to it
                close = [x for x in lines[n + 1:n + 2] if x["y0"] - ln["y1"] < ln["size"] * 1.5] + [
                    x for x in reversed(lines[max(0, n - 3):n]) if ln["y0"] - x["y1"] < 60]
                near = next(({**s2, "bold": False} for x in close for s2 in x["spans"] if is_plain(s2) and re.search(r"\w", s2["text"])), None) or body
            label = before is not None and before["text"].rstrip().endswith(":")
            s.update({k: near[k] for k in ("font", "italic", "color")}, bold=near["bold"] and not label,
                     size=near["size"] if near is not body else s["size"])
        ln["size"] = max(s["size"] for s in spans if s["text"].strip())
        ln["bold"] = all(s["bold"] for s in spans if s["text"].strip())


def _drawn_lines(pg: dict, left: float, right: float) -> None:
    """The lines drawn between the text: one under a line of text and as wide as the page's text becomes that line's border (it
    moves with it); a short one is a place to sign and becomes a line of its own."""
    page, taken = pg["page"], []
    in_box = lambda r: any(b["rect"].y0 - 2 <= r["y0"] <= b["rect"].y1 + 2 and r["x1"] - r["x0"] > b["rect"].width * 0.95 for b in pg.get("boxes") or [])   # noqa: E731
    rules = [r for r in _segments(page)[0] if not in_box(r) and not any(t["box"].y0 - 2 <= r["y0"] <= t["box"].y1 + 2 for t in pg["tables"])]
    rows: list = []
    for r in sorted(rules, key=lambda r: (r["y0"], r["x0"])):         # columns may be a hair apart
        r["row"] = next((q["row"] for q in rules if q.get("row") is not None and abs(q["y0"] - r["y0"]) < 2), r["y0"])
    for r in sorted(rules, key=lambda r: (r["row"], r["x0"])):
        box = _rect(r)
        if r["x1"] - r["x0"] >= (right - left) * 0.8:
            above = [ln for ln in pg["lines"] if ln["y1"] <= r["y1"] + 2 and r["y0"] - ln["y1"] < 16]
            if above:
                max(above, key=lambda ln: ln["y1"])["under"] = r
                taken.append(box)
        elif 60 <= r["x1"] - r["x0"] <= (right - left) * 0.6 and pg["h"] * 0.1 < r["y0"] < pg["h"] * 0.93 and not any(
                ln["x0"] < r["x1"] and ln["x1"] > r["x0"] and -2 < r["y0"] - ln["base"] < 3 for ln in pg["lines"]):    # not an underlined word
            if rows and rows[-1][0]["row"] == r["row"] and r["x0"] > rows[-1][-1]["x1"]:
                rows[-1].append(r)
            else:
                rows.append([r])
            taken.append(box)
    for row in rows:
        base = {"size": 6, "font": "Arial", "bold": False, "italic": False}
        spans, tabs = [], []
        for i, r in enumerate(row):
            if i:
                spans.append({**base, "text": "\t", "color": 0, "x0": row[i - 1]["x1"], "x1": r["x0"]})
                tabs.append(r["x0"])
            spans.append({**base, "text": "\t", "color": int(r["color"], 16), "line": True, "x0": r["x0"], "x1": r["x1"]})
            tabs.append(r["x1"])
        y = row[0]["y0"]
        pg["lines"].append({"x0": row[0]["x0"], "x1": row[-1]["x1"], "y0": y - 7, "y1": y + 1, "base": y, "spans": spans, "tabs": tabs,
                            "text": "\t" * len(spans), "size": 6, "bold": False})
    pg["lines"].sort(key=lambda r: (r["y0"], r["x0"]))
    pg["taken"] = taken


def _rect(r: dict):
    import fitz
    return fitz.Rect(r["x0"], r["y0"], r["x1"], r["y1"])


def _grid_cells(page, t, known: dict) -> Optional[dict]:
    """A ruled table whose cells are all there, each with its own text formats, shading and place; None for one with merged cells."""
    import fitz
    if any(c is None for r in t.rows for c in r.cells) or len({len(r.cells) for r in t.rows}) != 1:
        return None
    _rules, fills = _segments(page)
    fills += [{"x0": d["rect"].x0, "x1": d["rect"].x1, "y0": d["rect"].y0, "y1": d["rect"].y1, "color": "".join(f"{round(c * 255):02X}" for c in d["fill"])}
              for d in page.get_drawings() if d.get("fill") and len(d["fill"]) == 3 and d["rect"].width >= 20 and d["rect"].height >= 9]
    box = fitz.Rect(t.bbox)
    ink = next(("".join(f"{round(c * 255):02X}" for c in d["color"]) for d in page.get_drawings()
                if d.get("color") and len(d["color"]) == 3 and d["rect"].intersects(box + (-1, -1, 1, 1)) and (d["rect"].width > 20 or d["rect"].height > 8)), None)
    if ink is None:
        ink = next((r["color"] for r in _rules if box.y0 - 2 <= r["y0"] <= box.y1 + 2 and r["x0"] < box.x1 and r["x1"] > box.x0), "BFBFBF")
    cells, rows, shades = [], [], []
    for r in t.rows:
        line = []
        for c in r.cells:
            inside = _lines(page, [], known, fitz.Rect(c))
            line.append(inside)
        cells.append(line)
        rows.append(["\n".join(ln["text"].replace("\t", " ").strip() for ln in c) for c in line])
        shades.append([next((f["color"] for f in reversed(fills) if f["color"] != "FFFFFF" and f["x0"] - 1 <= (c[0] + c[2]) / 2 <= f["x1"] + 1
                             and f["y0"] - 1 <= (c[1] + c[3]) / 2 <= f["y1"] + 1), None) for c in r.cells])
    if not any(any(r) for r in rows):
        return None
    first = t.rows[0].cells
    return {"box": box, "rows": rows, "cells": cells, "shades": shades, "rules": [None] * len(rows), "grid": ink, "x0": first[0][0],
            "widths": [c[2] - c[0] for c in first], "heights": [r.bbox[3] - r.bbox[1] for r in t.rows]}


def _tables(page, known: Optional[dict] = None) -> list[dict]:
    """The ruled tables of the page with the text of every cell."""
    import fitz
    known = known or {}
    lined = _lined_tables(page, known)
    out, lines = [], None
    try:
        found = page.find_tables(strategy="lines_strict").tables
    except Exception:
        found = []
    for t in found:
        if t.row_count < 1 or t.col_count < 2:
            continue
        mine = [x for x in lined if x["box"].intersects(fitz.Rect(t.bbox))]
        if mine and all(t.row_count < len(x["rows"]) or any(c is None for r in t.rows for c in r.cells)
                        or t.bbox[2] - t.bbox[0] < x["box"].width * 0.95 for x in mine):
            continue                                                   # only a part of it was seen (its heading row, or a narrower box)
        lined = [x for x in lined if x not in mine]
        rows = [["\n".join(" ".join(x.split()) for x in (c or "").split("\n") if x.strip()) for c in r] for r in t.extract()]
        if not any(any(r) for r in rows):
            continue
        whole = _grid_cells(page, t, known)
        if whole is not None:
            out.append(whole)
            continue
        lines = lines if lines is not None else _lines(page, [], known)
        box = fitz.Rect(t.bbox)
        first = next((s for ln in lines if box.contains(fitz.Point(ln["x0"] + 1, (ln["y0"] + ln["y1"]) / 2))
                      for s in ln["spans"] if s["text"].strip()), None)
        head = next((r for r in t.rows if r), None)
        widths = [(c[2] - c[0]) if c else None for c in (head.cells if head else [])]
        head_bold = False
        if head is not None:
            hb = fitz.Rect(head.bbox)
            in_head = [s for ln in lines if hb.contains(fitz.Point(ln["x0"] + 1, (ln["y0"] + ln["y1"]) / 2)) for s in ln["spans"] if s["text"].strip()]
            head_bold = bool(in_head) and all(s["bold"] for s in in_head)
        def ground(cell) -> Optional[str]:
            """The fill colour of a cell ("DCE8F5"), or None for white."""
            if not cell:
                return None
            x, y = cell[0] + 2.5, cell[1] + 2.5
            r, g, b = page.get_pixmap(clip=fitz.Rect(x, y, x + 2, y + 2), dpi=72, alpha=False).pixel(0, 0)[:3]
            return None if min(r, g, b) > 250 else f"{r:02X}{g:02X}{b:02X}"
        fills = [ground(next((c for c in r.cells if c), None)) for r in t.rows]
        inks = []
        for r in t.rows:
            rb = fitz.Rect(r.bbox)
            inks.append(next((s["color"] for ln in lines if rb.contains(fitz.Point(ln["x0"] + 1, (ln["y0"] + ln["y1"]) / 2))
                              for s in ln["spans"] if s["text"].strip()), 0))
        out.append({"box": box, "rows": rows, "widths": widths, "style": first, "head_bold": head_bold, "fills": fills, "inks": inks,
                    "heights": [r.bbox[3] - r.bbox[1] for r in t.rows], "x0": box.x0})
    return out + lined


def _repeated(pages: list[dict]) -> tuple[set, set]:
    """Texts printed at the top (bottom) of at least two pages, and of most of them: the running header (footer)."""
    def pick(where):
        seen: dict = {}
        for pg in pages:
            zone = [ln for ln in pg["lines"] if (ln["y1"] < pg["h"] * 0.13 if where == "top" else ln["y0"] > pg["h"] * 0.87)]
            for k in {re.sub(r"\d+", "#", " ".join(ln["text"].split())) for ln in zone}:
                seen[k] = seen.get(k, 0) + 1
        need = max(2, int(len(pages) * 0.6))
        return {k for k, n in seen.items() if n >= need}
    return (pick("top"), pick("bottom")) if len(pages) > 1 else (set(), set())


def _split_furniture(pages: list[dict]) -> tuple[list, list]:
    """Take the running header and footer (and page numbers) out of the pages: (header lines, footer lines)."""
    top, bottom = _repeated(pages)
    header, footer = [], []
    for n, pg in enumerate(pages):
        body = []
        last_text = max((ln["y1"] for ln in pg["lines"] if ln["y0"] <= pg["h"] * 0.87), default=0)
        for ln in pg["lines"]:
            key = re.sub(r"\d+", "#", " ".join(ln["text"].split()))
            low = ln["y0"] > pg["h"] * 0.87
            if (low or ln["y1"] < pg["h"] * 0.13) and ln["tabs"] and _PAGE_NO.match(ln["text"].rsplit("\t", 1)[-1]):
                if low:                                                # "Page 1 of 2" in a footer: Word counts the pages itself
                    for s in ln["spans"][max(i for i, s in enumerate(ln["spans"]) if s["text"] == "\t") + 1:]:
                        s["counts"] = True
                    ln["numbered_page"] = True
                    if n == 0 and (key in bottom or len(pages) == 1):
                        footer.append(ln)
                    continue
                cut = max(i for i, s in enumerate(ln["spans"]) if s["text"] == "\t")
                ln.update(spans=ln["spans"][:cut], tabs=ln["tabs"][:-1], text=ln["text"].rsplit("\t", 1)[0], x1=ln["spans"][cut - 1]["x1"])
            if (low or ln["y1"] < pg["h"] * 0.13) and _PAGE_NO.match(ln["text"]):
                if low and n == 0 and re.search(r"(?i)page", ln["text"]):
                    for s in ln["spans"]:
                        s["counts"] = True
                    footer.append(ln)
                continue                                               # a page number is wrong as soon as the text moves
            if ln["y1"] < pg["h"] * 0.13 and key in top:
                if n == 0:
                    header.append(ln)
                continue
            # on a one-page letter the address line at the very bottom, away from the text, is its footer
            if low and (key in bottom or (len(pages) == 1 and ln["y0"] > pg["h"] * 0.9 and ln["y0"] - last_text > 25)):
                if n == 0:
                    footer.append(ln)
                continue
            body.append(ln)
        pg["lines"] = body
    return header, footer


# ── lines → paragraphs ──────────────────────────────────────────────────────────────────────────────────────────────
def _align(ln: dict, left: float, right: float) -> str:
    width = max(right - left, 1)
    lead, trail = ln["x0"] - left, right - ln["x1"]
    if ln.get("tabs") or lead < width * 0.06:
        return "left"
    if abs(lead - trail) < max(6, width * 0.02):
        return "center"
    return "right" if trail < 4 and lead > width * 0.35 else "left"


def _paragraphs(lines: list[dict], left: float, right: float, body_size: float) -> list[dict]:
    out: list[dict] = []
    prev = None
    for ln in lines:
        align = _align(ln, left, right)
        bullet = bool(_BULLET.match(ln["text"]))
        numbered = bool(_NUMBERED.match(ln["text"]))
        cur = out[-1] if out else None
        joins = False
        if cur and prev and not bullet and not numbered and not ln["tabs"] and not prev["tabs"] and not prev.get("under") and ln.get("box") is prev.get("box"):
            gap = ln["y0"] - prev["y1"]
            tight = -ln["size"] < gap < ln["size"] * 0.75
            same = abs(ln["size"] - prev["size"]) < 0.6 and ln["bold"] == prev["bold"] or (
                abs(ln["size"] - prev["size"]) < 0.6 and not (cur["bold"] and len(cur["lines"]) == 1 and prev["x1"] < right - (right - left) * 0.12))
            # the line above ran to the margin: the first word of this one would not have fitted on it
            word = (ln["text"].split() or [""])[0]
            fits = prev["x1"] + (len(word) + 1) * ln["size"] * 0.5 < right
            aligned = (abs(ln["x0"] - cur["text_x"]) < 4 or abs(ln["x0"] - prev["x0"]) < 4) if align == cur["align"] == "left" else align == cur["align"]
            # a sentence that goes on ("supplied by the candidate," / "completion of …") is one paragraph, however short its line
            goes_on = prev["x1"] > left + (right - left) * 0.75 and ln["text"].lstrip()[:1].islower() and not prev["text"].rstrip().endswith(_ENDS)
            joins = tight and same and aligned and (not fits or goes_on)
        if joins:
            cur["lines"].append(ln)
        else:
            m = _BULLET.match(ln["text"])
            text_x = ln["x0"]
            if m or numbered:                                          # the wrapped lines of an item start under its text
                n = len(m.group(0)) if m else len(ln["text"]) - len(re.sub(r"^\s*\S+\s+", "", ln["text"]))
                used = 0
                for s in ln["spans"]:
                    if used >= n and s["text"].strip():
                        text_x = s["x0"]
                        break
                    used += len(s["text"])
                else:
                    text_x = ln["x0"] + n * ln["size"] * 0.5
            out.append({"lines": [ln], "align": align, "bullet": bullet, "numbered": numbered, "bold": ln["bold"], "size": ln["size"],
                        "text_x": text_x, "gap": (ln["y0"] - (prev["under"]["y1"] if prev.get("under") else prev["y1"])) if prev else 0})
        prev = ln
    for a, p in zip([None] + out, out):
        box, before = p["lines"][0].get("box"), a["lines"][-1].get("box") if a else None
        p["opens"] = box is not None and box is not before
        if before is not None and box is not before:
            p["gap"] -= min(31, before["bottom"])
        text = " ".join(x["text"].strip() for x in p["lines"])
        short = len(text) < 100 and len(p["lines"]) <= 2 and not p["bullet"] and "\t" not in text
        big = p["size"] >= body_size * 1.15
        p["level"] = 0
        if short and (big or p["bold"]) and not text.endswith((".", ",", ";", ":")) and re.search(r"[A-Za-z]{2}", text) and "{{" not in text and "__" not in text:
            p["level"] = 1 if p["size"] >= body_size * 1.45 else 2 if big else 3
        n = p["lines"]
        if len(n) >= 3 and p["align"] == "left" and all(abs(x["x1"] - right) < 2 for x in n[:-1]):
            p["align"] = "justify"
    return out


# ── writing the Word file ───────────────────────────────────────────────────────────────────────────────────────────
def _clean(text: str) -> str:
    return "".join(ch for ch in text if ch in "\t\n" or ord(ch) >= 32)


def _add_run(p, s: dict, text: str):
    if s.get("counts") and re.search(r"\d", text):                     # "Page 1 of 2": the first number is the page, the second how many
        from copy import deepcopy
        from docx.oxml import parse_xml
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        fields = iter(("PAGE", "NUMPAGES"))
        for part in re.split(r"(\d+)", text):
            name = next(fields, None) if part.isdigit() else None
            if part and name is None:
                _add_run(p, {**s, "counts": False}, part)
            elif name:
                look = _add_run(p, {**s, "counts": False}, part)._r
                for xml in ('<w:fldChar {} w:fldCharType="begin"/>', f'<w:instrText {{}} xml:space="preserve"> {name} </w:instrText>',
                            '<w:fldChar {} w:fldCharType="separate"/>', None, '<w:fldChar {} w:fldCharType="end"/>'):
                    r = deepcopy(look)                                 # every piece in the look of the number it stands for
                    if xml:
                        for child in [c for c in r if not c.tag.endswith("}rPr")]:
                            r.remove(child)
                        r.append(parse_xml(xml.format(ns)))
                    look.addprevious(r)
                look.getparent().remove(look)
        return None
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    r = p.add_run(_clean(text))
    r.font.name, r.font.size = s["font"], Pt(s["size"])
    fonts = r._r.get_or_add_rPr().get_or_add_rFonts()
    for a in ("w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(a), s["font"])
    r.font.bold, r.font.italic = bool(s["bold"]), bool(s["italic"])
    if s.get("line"):
        r.font.underline = True
    r.font.color.rgb = RGBColor((s["color"] >> 16) & 255, (s["color"] >> 8) & 255, s["color"] & 255)
    return r


def _runs(lines: list[dict], drop: int = 0) -> list[tuple]:
    """(formatting, text) pieces of a paragraph: its lines joined with a space, neighbours in the same format merged; the
    first `drop` characters (a bullet mark) left out."""
    out: list = []
    for i, ln in enumerate(lines):
        spans = ln["spans"]
        if i and out:
            before, first = out[-1][1], ln["text"].lstrip()[:1]
            if re.search(r"[a-z]-$", before) and first.islower():
                out[-1][1] = before[:-1]                               # a word split over two lines
            elif not before.endswith((" ", "\t")):
                out[-1][1] = before + " "
        for s in spans:
            text = s["text"]
            if drop:
                cut = min(drop, len(text))
                text, drop = text[cut:], drop - cut
            if not text:
                continue
            if out and out[-1][1].endswith(" ") and text.startswith(" "):
                text = text.lstrip(" ")
            same = out and all(out[-1][0][k] == s[k] for k in ("font", "size", "bold", "italic", "color")) and out[-1][0].get("counts") == s.get("counts")
            if (same or (out and not text.strip())) and not s.get("line") and not (out and out[-1][0].get("line")):
                out[-1][1] += text
            else:
                out.append([s, text])
    if out:
        out[0][1] = out[0][1].lstrip(" ")
        out[-1][1] = out[-1][1].rstrip(" ")
    return [(s, t) for s, t in out if t]


def _write_paragraph(container, p: dict, left: float, right: float, *, first: bool = False, style: Optional[str] = None):
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A
    from docx.enum.text import WD_LINE_SPACING, WD_TAB_ALIGNMENT
    from docx.shared import Pt
    para = container.add_paragraph()
    if style is None:
        style = f"Heading {p['level']}" if p["level"] else "List Bullet" if p["bullet"] else None
    if style:
        para.style = style
    drop = len(_BULLET.match(p["lines"][0]["text"]).group(0)) if p["bullet"] else 0
    for s, text in _runs(p["lines"], drop):
        _add_run(para, s, text)
    f = para.paragraph_format
    f.alignment = {"center": A.CENTER, "right": A.RIGHT, "justify": A.JUSTIFY}.get(p["align"], A.LEFT)
    f.space_after = Pt(0)
    f.space_before = Pt(0 if first else max(0, min(120, round(p["gap"], 1))))
    f.keep_with_next = bool(p["level"])
    # the line height of the PDF; a one-line paragraph keeps the height its font needs
    ls = p["lines"]
    if len(ls) > 1:
        step = statistics.median(b["base"] - a["base"] for a, b in zip(ls, ls[1:]))
        f.line_spacing_rule, f.line_spacing = WD_LINE_SPACING.EXACTLY, Pt(max(step, p["size"]))
    else:
        # filled details may make it wrap: lines then need the room of running text; the space above gives it
        own = max(ls[0]["y1"] - ls[0]["y0"], p["size"])
        want = own if ls[0]["spans"][0].get("line") else max(own, p["size"] * 1.3)
        room = 0 if first else min(want - own, f.space_before.pt)
        f.line_spacing_rule, f.line_spacing = WD_LINE_SPACING.EXACTLY, Pt(round(own + room, 1))
        f.space_before = Pt(round(f.space_before.pt - room, 1))
    under = ls[-1].get("under")
    if ls[0].get("box"):
        _write_box(para, p, left, right)
    elif under:
        from docx.oxml import parse_xml
        gap = max(0, min(31, round(under["y0"] - ls[-1]["y1"])))
        border = parse_xml('<w:pBdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:bottom w:val="single" '
                           f'w:sz="{max(2, round((under["y1"] - under["y0"]) * 8))}" w:space="{gap}" w:color="{under["color"]}"/></w:pBdr>')
        ppr = para._p.get_or_add_pPr()
        after = next((c for c in ppr if c.tag.rsplit("}", 1)[-1] in ("shd", "tabs", "suppressAutoHyphens", "spacing", "ind", "contextualSpacing", "jc", "outlineLvl", "rPr")), None)
        after.addprevious(border) if after is not None else ppr.append(border)
    if p["bullet"]:                                                    # Word's list style would close the space between items
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        off = OxmlElement("w:contextualSpacing")
        off.set(qn("w:val"), "0")
        ppr = para._p.get_or_add_pPr()
        after = next((c for c in ppr if c.tag in (qn("w:ind"), qn("w:jc"), qn("w:outlineLvl"), qn("w:rPr"))), None)
        after.addprevious(off) if after is not None else ppr.append(off)
    if p["align"] in ("left", "justify"):
        start = max(0.0, ls[0]["x0"] - left)
        if p["bullet"] or p["numbered"]:
            hang = max(9.0, min(p["text_x"] - ls[0]["x0"], 40.0))
            f.left_indent, f.first_line_indent = Pt(start + hang), Pt(-hang)
            f.tab_stops.add_tab_stop(Pt(start + hang))
        elif start > 3 or len(ls) > 1:
            rest = max(0.0, ls[1]["x0"] - left) if len(ls) > 1 else start
            f.left_indent, f.first_line_indent = Pt(rest), Pt(start - rest)
    for x in ls[0].get("tabs") or []:
        at_right = ls[0]["x1"] > right - 3 and x == ls[0]["tabs"][-1]
        f.tab_stops.add_tab_stop(Pt((right if at_right else x) - left), WD_TAB_ALIGNMENT.RIGHT if at_right else WD_TAB_ALIGNMENT.LEFT)
    return para


def _write_box(para, p: dict, left: float, right: float) -> None:
    """The shading, frame and side bar of the box a paragraph stands in. The paragraphs of one box get the same border and
    indents, which Word draws as one box around them all."""
    from docx.oxml import parse_xml
    from docx.shared import Pt
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    b, f = p["lines"][0]["box"], para.paragraph_format
    r = b["rect"]
    inner = max(r.x0 + 4.0, min(b["x0"], r.x0 + 31.0 + (b["bar"][1] if b["bar"] else 0)))
    ink, size = b["frame"] or (b["shade"] or "FFFFFF", 0.25)
    room = {"top": b["top"], "left": inner - r.x0, "bottom": b["bottom"], "right": inner - r.x0 if p["align"] == "center" else 4.0}
    edges = []
    for side in ("top", "left", "bottom", "right"):
        color, wide = b["bar"] if side == "left" and b["bar"] else (ink, size)
        edges.append(f'<w:{side} w:val="single" w:sz="{max(2, min(96, round(wide * 8)))}" w:space="{max(0, min(31, round(room[side] - wide)))}" w:color="{color}"/>')
    ppr = para._p.get_or_add_pPr()
    later = ("shd", "tabs", "suppressAutoHyphens", "spacing", "ind", "contextualSpacing", "jc", "outlineLvl", "rPr")
    after = next((c for c in ppr if c.tag.rsplit("}", 1)[-1] in later), None)
    for xml in [f'<w:pBdr {ns}>{"".join(edges)}</w:pBdr>'] + ([f'<w:shd {ns} w:val="clear" w:color="auto" w:fill="{b["shade"]}"/>'] if b["shade"] else []):
        el = parse_xml(xml)
        after.addprevious(el) if after is not None else ppr.append(el)
    lead = p["lines"][0]["x0"] - inner
    if p["align"] in ("left", "justify") and not p["bullet"] and not p["numbered"]:
        f.left_indent, f.first_line_indent = Pt(inner - left), Pt(lead if lead > 3 else 0)
    elif p["align"] in ("center", "right"):
        f.left_indent = Pt(inner - left)
    f.right_indent = Pt(right - r.x1 + (inner - r.x0 if p["align"] == "center" else 4.0))
    if p["lines"][0].get("tabs"):
        f.right_indent = Pt(min(f.right_indent.pt, right - r.x1 + 4.0))
    if p.get("opens"):                                                 # the box's own room above its first line is not space before it
        f.space_before = Pt(max(0.0, round(f.space_before.pt - min(31, b["top"]), 1)))


def _cell_lines(text: str) -> list:
    """The paragraphs of a cell: a line that ends like a label or a sentence ends one; a wrapped line goes on."""
    out: list = []
    for x in text.split("\n"):
        if out and len(out[-1]) > 14 and not out[-1].endswith((":", ".", "_", ";")) and not x.endswith(":") and "__" not in x:
            out[-1] += " " + x
        else:
            out.append(x)
    return out


def _write_lined_table(doc, t: dict, left: float) -> None:
    """A table with a line under every row: each cell keeps its own text formats, colour and column width."""
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml import parse_xml
    from docx.shared import Pt
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    starts = [c[0]["x0"] - (t["x0"] + sum(t["widths"][:j])) for row in t["cells"] for j, c in enumerate(row) if c and j == len(row) - 1]
    pad = max(2.0, min(12.0, statistics.median(starts))) if starts else 5.4
    table = doc.add_table(rows=0, cols=len(t["widths"]))
    table.autofit = False
    pr = table._tbl.tblPr
    for xml in (f'<w:tblInd {ns} w:w="{round((t["x0"] - left + pad) * 20)}" w:type="dxa"/>',
                f'<w:tblCellMar {ns}><w:left w:w="{round(pad * 20)}" w:type="dxa"/><w:right w:w="{round(pad * 20)}" w:type="dxa"/></w:tblCellMar>'):
        el = parse_xml(xml)
        later = ("tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook") if "tblInd" in xml else ("tblLook",)
        after = next((c for c in pr if c.tag.rsplit("}", 1)[-1] in later), None)
        after.addprevious(el) if after is not None else pr.append(el)
    for i, row in enumerate(t["cells"]):
        line = table.add_row()
        line.height, line.height_rule = Pt(t["heights"][i]), WD_ROW_HEIGHT_RULE.AT_LEAST
        line._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {ns}/>'))
        x = t["x0"]
        for j, lines in enumerate(row):
            cell = line.cells[j]
            cell.width = Pt(t["widths"][j])
            tcpr = cell._tc.get_or_add_tcPr()
            if t.get("grid"):
                tcpr.append(parse_xml(f'<w:tcBorders {ns}>' + "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="{t["grid"]}"/>'
                                                                      for side in ("top", "left", "bottom", "right")) + '</w:tcBorders>'))
            if t["rules"][i]:
                tcpr.append(parse_xml(f'<w:tcBorders {ns}><w:bottom w:val="single" w:sz="6" w:space="0" w:color="{t["rules"][i]}"/></w:tcBorders>'))
            if t["shades"][i][j]:
                tcpr.append(parse_xml(f'<w:shd {ns} w:val="clear" w:color="auto" w:fill="{t["shades"][i][j]}"/>'))
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            wide = t["widths"][j]
            for n, p in enumerate(_paragraphs(lines, x + pad, x + wide - pad, 1000) if lines else []):
                q = cell.paragraphs[0] if n == 0 else cell.add_paragraph()
                for s, text in _runs(p["lines"]):
                    _add_run(q, s, text)
                lead, trail = p["lines"][0]["x0"] - x, x + wide - p["lines"][0]["x1"]
                if abs(lead - trail) < 2.5 and lead > pad + 2:
                    q.alignment = WD_ALIGN_PARAGRAPH.CENTER
                elif lead > pad + 12 and trail < pad + 3:
                    q.alignment = WD_ALIGN_PARAGRAPH.RIGHT             # an amount set at the right of its column
                q.paragraph_format.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
                q.paragraph_format.line_spacing = Pt(p["size"] * 1.3)
            for q in cell.paragraphs:
                q.paragraph_format.space_before = q.paragraph_format.space_after = Pt(2)
            x += wide
    for j, w in enumerate(t["widths"]):
        table.columns[j].width = Pt(w)


def _write_table(doc, t: dict, left: float) -> None:
    if t.get("cells"):
        _write_lined_table(doc, t, left)
        return
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    s = t["style"] or {"font": "Arial", "size": 10, "bold": False, "italic": False, "color": 0}
    cols = max(len(r) for r in t["rows"])
    table = doc.add_table(rows=0, cols=cols)
    table.style = "Table Grid"
    table.autofit = False
    for i, row in enumerate(t["rows"]):
        line = table.add_row()
        cells = line.cells
        if i < len(t["heights"]):
            line.height, line.height_rule = Pt(t["heights"][i]), WD_ROW_HEIGHT_RULE.AT_LEAST
        for j in range(cols):
            p = cells[j].paragraphs[0]
            p.paragraph_format.space_after = p.paragraph_format.space_before = Pt(2)
            if j < len(row) and row[j]:
                for n, part in enumerate(_cell_lines(row[j])):
                    q = p if n == 0 else cells[j].add_paragraph()
                    q.paragraph_format.space_after = q.paragraph_format.space_before = Pt(2 if n == 0 else 0)
                    _add_run(q, {**s, "bold": i == 0 and t["head_bold"], "color": t["inks"][i] if i < len(t["inks"]) else s["color"]}, part)
            if i < len(t["fills"]) and t["fills"][i]:
                shade = OxmlElement("w:shd")
                for k, v in (("w:val", "clear"), ("w:color", "auto"), ("w:fill", t["fills"][i])):
                    shade.set(qn(k), v)
                cells[j]._tc.get_or_add_tcPr().append(shade)
    if abs(t["x0"] - left) > 1:
        ind = OxmlElement("w:tblInd")
        ind.set(qn("w:w"), str(int((t["x0"] - left + 5.4) * 20)))
        ind.set(qn("w:type"), "dxa")
        layout = table._tbl.tblPr.find(qn("w:tblLayout"))
        layout.addprevious(ind) if layout is not None else table._tbl.tblPr.append(ind)
    if all(t["widths"]) and len(t["widths"]) == cols:
        for j, w in enumerate(t["widths"]):
            table.columns[j].width = Pt(w)
            for c in table.columns[j].cells:
                c.width = Pt(w)


def _is_background(r, page_rect) -> bool:
    return not r.is_empty and r.get_area() > page_rect.get_area() * 0.3


def _pictures(page) -> list[dict]:
    """The pictures of a page that are not its background (a logo, a stamp, a photo): {box, png}."""
    import fitz
    out = []
    for im in page.get_image_info():
        r = fitz.Rect(im["bbox"]) & page.rect
        if r.is_empty or _is_background(r, page.rect) or r.width < 6 or r.height < 6:
            continue
        out.append({"box": r, "png": page.get_pixmap(clip=r, dpi=200, alpha=False).tobytes("png")})
    return out[:12]


def _artwork(page, tables: list, taken: tuple = (), used: tuple = ()) -> Optional[bytes]:
    """The page without its text and tables, as a PNG with a transparent-white ground, or None when nothing is left.
    Hairlines and boxes in the middle of the text are left out: they would stay behind when the text moves."""
    import fitz
    w, h = page.rect.width, page.rect.height
    page_area = w * h
    keep = [fitz.Rect(im["bbox"]) & page.rect for im in page.get_image_info() if _is_background(fitz.Rect(im["bbox"]) & page.rect, page.rect)]
    for d in page.get_drawings():
        r = fitz.Rect(d["rect"]) & page.rect
        white = d.get("fill") in ((1.0, 1.0, 1.0), None) and d.get("color") in ((1.0, 1.0, 1.0), None)
        if any(abs(r.x0 - k.x0) < 3.5 and abs(r.y0 - k.y0) < 3.5 and r.x1 < k.x1 + 3.5 and r.y1 < k.y1 + 3.5 for k in used) or any(
                r.y0 > k.y0 - 3 and r.y1 < k.y1 + 3 and r.x0 > k.x0 - 3 and r.x1 < k.x1 + 3 for k in used):
            continue
        if white or any(r.intersects(t["box"]) for t in tables) or any(abs(r.y0 - k.y0) < 1.5 and abs(r.x0 - k.x0) < 1.5 and r.height < 3 for k in taken):
            continue
        edge = r.y1 < h * 0.22 or r.y0 > h * 0.88 or r.x1 < w * 0.08 or r.x0 > w * 0.92
        if edge or r.get_area() > page_area * 0.3:
            keep.append(r + (-1, -1, 1, 1))
    if not keep:
        return None
    one = fitz.open()
    one.insert_pdf(page.parent, from_page=page.number, to_page=page.number, annots=False)
    pg = one[0]
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines") or []:
            if abs(ln.get("dir", (1, 0))[1]) <= 0.05:
                pg.add_redact_annot(fitz.Rect(ln["bbox"]))
    pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    for im in _pictures(page):                                         # those are Word pictures of their own
        for x in pg.get_images(full=True):
            if any(abs(r.x0 - im["box"].x0) < 2 and abs(r.y0 - im["box"].y0) < 2 for r in pg.get_image_rects(x[0])):
                pg.delete_image(x[0])
    pix = pg.get_pixmap(dpi=PICTURE_DPI, alpha=False)
    from PIL import Image
    full = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    k = PICTURE_DPI / 72
    sheet = Image.new("RGB", full.size, "white")
    for r in keep:
        box = tuple(int(v) for v in (max(0, r.x0 * k), max(0, r.y0 * k), min(full.width, r.x1 * k + 1), min(full.height, r.y1 * k + 1)))
        if box[2] > box[0] and box[3] > box[1]:
            sheet.paste(full.crop(box), box[:2])
    if all(lo > 250 for lo, _hi in sheet.getextrema()):
        return None
    buf = io.BytesIO()
    sheet.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _place_picture(paragraph, png: bytes, width_pt: float, height_pt: float, number: int, x: float = 0, y: float = 0,
                   behind: bool = True) -> None:
    """A picture at a fixed place on the page (by default the whole page, behind the text)."""
    from docx.oxml import parse_xml
    from docx.shared import Pt
    run = paragraph.add_run()
    run.add_picture(io.BytesIO(png), width=Pt(width_pt), height=Pt(height_pt))
    inline = run._r.xpath(".//wp:inline")[0]
    graphic = inline.xpath("./a:graphic")[0]
    cx, cy = int(Pt(width_pt)), int(Pt(height_pt))
    name = "Letterhead" if behind else "Picture"      # outside the f-string: Python 3.10 (production) allows no quotes in it
    anchor = parse_xml(
        '<wp:anchor xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0" '
        f'simplePos="0" relativeHeight="0" behindDoc="{int(behind)}" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>{int(Pt(x))}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>{int(Pt(y))}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
        f'<wp:docPr id="{900 + number}" name="{name} {number}" descr="{name}"/><wp:cNvGraphicFramePr/></wp:anchor>')
    anchor.append(graphic)
    inline.getparent().replace(inline, anchor)


def _fill_edge(part, lines: list, left: float, right: float, png: Optional[bytes], w: float, h: float, number: int,
               pictures: tuple = ()) -> None:
    """The header (footer) of the Word file: its lines of text, and the page's artwork behind the text."""
    part.is_linked_to_previous = False
    blank = part.paragraphs[0]
    for i, p in enumerate(_paragraphs(lines, left, right, 1000)):
        _write_paragraph(part, {**p, "level": 0}, left, right, first=i == 0)
    if png:
        _place_picture(part.paragraphs[-1] if lines else blank, png, w, h, number)
    for i, im in enumerate(pictures):
        b = im["box"]
        _place_picture(part.paragraphs[-1] if lines else blank, im["png"], b.width, b.height, number * 20 + i, b.x0, b.y0, behind=False)
    if lines:
        blank._p.getparent().remove(blank._p)


def _keep_signatures_together(doc) -> None:
    """Filled-in details make a page longer. A signature block then moves to the next page whole: the heading over the line,
    the line, and the name and title under it are never on different pages."""
    ps = doc.paragraphs
    for i, p in enumerate(ps):
        text = p.text.strip()
        drawn = (not text and "\t" in p.text and any(r.underline or r.font.underline for r in p.runs)) or re.fullmatch(r"_{6,}(\s+_{6,})*", text)
        if not drawn:
            continue
        for q in ps[max(0, i - 1):i + 2]:                       # each stays with the one after it
            if q._p.getnext() is not None and q._p.getnext().tag.endswith("}p"):
                q.paragraph_format.keep_with_next = True
                q.paragraph_format.keep_together = True


def convert(data: bytes) -> Optional[bytes]:
    """The .docx of a PDF with readable text, or None (a scan, or a file that cannot be read)."""
    import docx
    import fitz
    from docx.enum.section import WD_ORIENT
    from docx.shared import Pt
    pdf = fitz.open(stream=data, filetype="pdf")
    try:
        if pdf.needs_pass or not pdf.page_count:
            return None
        pages = []
        for page in list(pdf)[:MAX_PAGES]:
            if page.rotation:
                page.remove_rotation()
            known = _nameless_fonts(page)
            tables = _tables(page, known)
            pages.append({"page": page, "h": page.rect.height, "w": page.rect.width, "tables": tables,
                          "lines": _lines(page, [t["box"] for t in tables], known)})
        if sum(len(ln["text"].strip()) for pg in pages for ln in pg["lines"]) + sum(len(c) for pg in pages for t in pg["tables"] for r in t["rows"] for c in r) < 20:
            return None
        looks: dict = {}
        for pg in pages:
            for ln in pg["lines"] + [x for t in pg["tables"] for r in t.get("cells") or [] for c in r for x in c]:
                for s in ln["spans"]:
                    if s["text"].strip() and not s["bold"] and not _CODE_ONLY.match(s["text"]):
                        k = (s["font"], s["color"], s["size"])
                        looks[k] = looks.get(k, 0) + len(s["text"])
        most = max(looks, key=looks.get) if looks else ("Arial", 0, 10)
        plain = {"font": most[0], "color": most[1], "size": most[2], "bold": False, "italic": False}
        for pg in pages:
            _codes_like_their_text(pg["lines"], plain)
            for t in pg["tables"]:
                for row in t.get("cells") or []:
                    for c in row:                                      # a value alone in its cell looks like the cell's row, not bold
                        first = next((s for d in row for x in d for s in x["spans"] if s["text"].strip() and s["text"] != "\u2610" and not _CODE_ONLY.match(s["text"])), None)
                        _codes_like_their_text(c, {**plain, **({"font": first["font"], "color": first["color"], "size": first["size"]} if first else {})})
            edges = [ln["x0"] for ln in pg["lines"]] + [t["box"].x0 for t in pg["tables"]]
            ends = [ln["x1"] for ln in pg["lines"]] + [t["box"].x1 for t in pg["tables"]]
            pg["boxes"] = _boxes(pg["page"], pg)
            pg["used"] = _drawn_bullets(pg["page"], pg["lines"]) + [b["rect"] for b in pg["boxes"]]
            _drawn_lines(pg, min(edges, default=56), max(ends, default=pg["w"] - 56))
            for ln in pg["lines"]:                                     # a place to sign inside a box stays inside it
                if ln["spans"][0].get("line") and not ln.get("box"):
                    ln["box"] = next((b for b in pg["boxes"] if b["rect"].x0 < ln["x0"] and ln["x1"] < b["rect"].x1 and b["rect"].y0 < ln["base"] < b["rect"].y1), None)
        art = [_artwork(pg["page"], pg["tables"], pg["taken"], pg["used"]) for pg in pages[:2]]
        logos = []                                                     # pictures of the letterhead; the others go with the text
        for pg in pages:
            pg["pictures"] = _pictures(pg["page"])
            edge = [im for im in pg["pictures"] if im["box"].y1 < pg["h"] * 0.22 or im["box"].y0 > pg["h"] * 0.88]
            pg["pictures"] = [im for im in pg["pictures"] if im not in edge]
            logos.append(edge)
        header, footer = _split_furniture(pages)
        body = [ln for pg in pages for ln in pg["lines"]]
        boxes = [t["box"] for pg in pages for t in pg["tables"]]
        w, h = pages[0]["w"], pages[0]["h"]
        weights: dict = {}
        for ln in body:
            weights[ln["size"]] = weights.get(ln["size"], 0) + len(ln["text"])
        body_size = max(weights, key=weights.get) if weights else 11
        # margins: where most lines start, and the furthest any line reaches
        left = min([ln["x0"] for ln in body] + [b.x0 for b in boxes], default=56)
        starts = sorted(ln["x0"] for ln in body)
        if starts:
            common = statistics.mode(round(x) for x in starts)
            left = min(left, common) if common - left < 60 else left
        right = max([ln["x1"] for ln in body] + [b.x1 for b in boxes], default=w - 56)
        right = max(right, w - max(left, 28)) if right < w - left - 40 else right
        first_top = [pg["lines"][0]["y0"] for pg in pages if pg["lines"]] + [t["box"].y0 for pg in pages for t in pg["tables"]]
        top0 = min([ln["y0"] for ln in pages[0]["lines"][:1]] + [t["box"].y0 for t in pages[0]["tables"]], default=56)
        top_rest = min(([ln["y0"] for pg in pages[1:] for ln in pg["lines"][:1]] or [top0]) + [t["box"].y0 for pg in pages[1:] for t in pg["tables"]])
        top = max(18, min(top0, top_rest)) if first_top else 56
        low = max([ln["y1"] for pg in pages for ln in pg["lines"]] + [t["box"].y1 for pg in pages for t in pg["tables"]], default=h - 56)
        bottom = max(30, min(h - low, 90) - 4)
        if footer:                                                     # filled details need more room than the blanks they replace
            bottom = min(bottom, max(30, h - min(ln["y0"] for ln in footer) + 10))

        doc = docx.Document()
        for el in list(doc.element.body):
            if not el.tag.endswith("sectPr"):
                doc.element.body.remove(el)
        sec = doc.sections[0]
        sec.orientation = WD_ORIENT.LANDSCAPE if w > h else WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Pt(w), Pt(h)
        sec.left_margin, sec.right_margin = Pt(max(left, 0)), Pt(max(w - right - 1, 0))
        sec.top_margin, sec.bottom_margin = Pt(top), Pt(bottom)
        sec.header_distance = Pt(max(4, header[0]["y0"] if header else 4))
        sec.footer_distance = Pt(max(4, h - footer[-1]["y1"] if footer else 4))
        normal = doc.styles["Normal"]
        normal.font.name, normal.font.size = "Arial", Pt(body_size)

        blank = {"page": None}
        rest = art[1] if len(pages) > 1 else None
        spots = [[tuple(round(v) for v in im["box"]) for im in x] for x in logos]
        two_looks = len(pages) > 1 and ((art[0] or blank) != (rest or blank) or spots[0] != spots[1])
        if two_looks:
            sec.different_first_page_header_footer = True
            _fill_edge(sec.first_page_header, header, left, right, art[0], w, h, 1, logos[0])
            _fill_edge(sec.first_page_footer, footer, left, right, None, w, h, 0)
        if header or rest or not two_looks or logos[1]:
            _fill_edge(sec.header, header, left, right, rest if two_looks else art[0], w, h, 2, logos[1] if two_looks else logos[0])
        if footer:
            _fill_edge(sec.footer, footer, left, right, None, w, h, 0)

        for n, pg in enumerate(pages):
            items = [("t", t["box"].y0, t) for t in pg["tables"]] + [("i", im["box"].y0, im) for im in pg["pictures"]]
            chunk, chunks = [], []
            for ln in pg["lines"]:                                     # paragraphs never run across a table
                if chunk and any(chunk[-1]["y0"] < t["box"].y0 <= ln["y0"] for t in pg["tables"]):
                    chunks.append(chunk)
                    chunk = []
                chunk.append(ln)
            if chunk:
                chunks.append(chunk)
            for c in chunks:
                items += [("p", p["lines"][0]["y0"], p) for p in _paragraphs(c, left, right, body_size)]
            items.sort(key=lambda x: x[1])
            edge = top
            for i, (kind, y0, it) in enumerate(items):
                starts_page = i == 0 and n > 0
                if kind == "t":
                    if starts_page and _short(pages[n - 1]):
                        doc.add_paragraph().add_run().add_break(docx.enum.text.WD_BREAK.PAGE)
                    space = max(0.0, y0 - edge)
                    if i and items[i - 1][0] == "p" and not starts_page:
                        doc.paragraphs[-1].paragraph_format.space_after = Pt(min(60, round(space, 1)))
                    elif (i and items[i - 1][0] == "t") or (n and not starts_page):
                        gap = doc.add_paragraph()                      # Word joins two tables without a paragraph between them
                        gap.paragraph_format.space_after = Pt(0)
                        gap.paragraph_format.line_spacing = Pt(max(2, min(60, round(space, 1))))
                    _write_table(doc, it, left)
                    edge = it["box"].y1
                    continue
                if kind == "i":
                    from docx.shared import Pt as _Pt
                    pic = doc.add_paragraph()
                    pic.paragraph_format.left_indent = _Pt(max(0, it["box"].x0 - left))
                    pic.paragraph_format.space_after = _Pt(0)
                    pic.add_run().add_picture(io.BytesIO(it["png"]), width=_Pt(it["box"].width), height=_Pt(it["box"].height))
                    edge = it["box"].y1
                    continue
                it["gap"] = max(0, y0 - edge) if i == 0 or items[i - 1][0] != "p" else it["gap"]
                if starts_page:
                    joined = _continues(doc, it)
                    if joined:
                        for s, text in _runs(it["lines"]):
                            _add_run(doc.paragraphs[-1], s, text)
                        edge = _bottom(it["lines"][-1])
                        continue
                    if _short(pages[n - 1]):
                        doc.paragraphs[-1].add_run().add_break(docx.enum.text.WD_BREAK.PAGE) if doc.element.body[-2].tag.endswith("}p") \
                            else doc.add_paragraph().add_run().add_break(docx.enum.text.WD_BREAK.PAGE)
                        it["gap"] = 0
                    elif it["gap"] < 1:
                        it["gap"] = body_size * 0.6
                _write_paragraph(doc, it, left, right, first=i == 0 and n == 0 and it["gap"] < 1)
                edge = _bottom(it["lines"][-1])
        _keep_signatures_together(doc)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()
    finally:
        pdf.close()


def _bottom(ln: dict) -> float:
    return ln["under"]["y1"] if ln.get("under") else ln["y1"]


def _short(pg: dict) -> bool:
    """The page ended early on purpose (its text stops well above the bottom): the next one starts on a new page."""
    end = max([ln["y1"] for ln in pg["lines"]] + [t["box"].y1 for t in pg["tables"]], default=pg["h"])
    return end < pg["h"] * 0.8


def _continues(doc, p: dict) -> bool:
    """The first paragraph of a page goes on with the sentence the page before it stopped in."""
    if p["bullet"] or p["numbered"] or p["level"] or not doc.paragraphs or not doc.element.body[-2].tag.endswith("}p"):
        return False
    last = doc.paragraphs[-1]
    if last.style.name.startswith("Heading") or not last.text.strip() or last.text.rstrip().endswith(_ENDS):
        return False
    if not p["lines"][0]["text"].strip()[:1].islower():
        return False
    if not last.text.endswith(" "):
        last.runs[-1].text = last.runs[-1].text + " "
    return True


def from_paragraphs(paragraphs: list) -> bytes:
    """A plain Word file from text alone (a scanned page read with OCR, or a text file)."""
    import docx
    doc = docx.Document()
    for t in paragraphs:
        t = _clean(str(t or "")).strip()
        if t:
            doc.add_paragraph(t, style="Heading 2" if len(t) < 70 and t.isupper() else None)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@functools.lru_cache(maxsize=8)
def _cached(data: bytes) -> Optional[bytes]:
    try:
        return convert(data)
    except Exception:
        logger.exception("a PDF template could not be converted to Word")
        return None


def word_of(data: bytes) -> Optional[bytes]:
    """`convert`, remembered for the files being worked on now; None instead of an error."""
    return _cached(bytes(data))
