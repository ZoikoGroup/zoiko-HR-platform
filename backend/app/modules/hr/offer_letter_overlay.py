"""The organisation's own offer letter, kept exactly as designed: only the person's details change.

For a letter uploaded as a picture (PNG / JPG / WEBP) or a PDF, the page itself is the template: its background, logo,
watermark, fonts and footer are kept as they are. Each confirmed sample detail (the name, the address block, the date, the
role, …) is found on the page by its words' positions, covered, and the new value is written in the same place at the same
size and colour. The rest of a line after a detail ("Reddy," → the comma) is written again right after the new value, so
nothing overlaps or leaves a gap.

* picture: the words and their boxes come from OCR (Tesseract); a covered spot is filled with the colour of the paper
  around it, then the value is drawn with Noto Sans.
* PDF: the words and boxes come from the PDF itself (PyMuPDF); only the text under a detail is removed (images and
  drawings are kept) and the value is written with Helvetica in the detail's own colour.

The result is a PDF (one page per page of the template) and an HTML page that shows the same pages as pictures.
"""
from __future__ import annotations

import base64
import io
import logging
import re
import unicodedata
from pathlib import Path
from statistics import median
from typing import Callable, Optional

from app.modules.hr import offer_letter_spots as S

logger = logging.getLogger("zoiko.recruitment.offer_overlay")

A4_WIDTH = 595.28                       # a picture becomes an A4-wide page
FONT_DIR = Path(__file__).resolve().parents[1] / "doc_templates" / "fonts"
MIN_SHRINK = 0.62
# letters are mostly set in Arial / Helvetica: draw with it (or its metric twin Liberation Sans) when the server has it
SANS_FONTS = ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
              "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf", "/Library/Fonts/Arial.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf")


def sans_font_path() -> str:
    for path in SANS_FONTS:
        if Path(path).exists():
            return path
    return str(FONT_DIR / "NotoSans-Regular.ttf")                       # a long value may shrink to this share of the detail's size, then it wraps


# ── reading the template ─────────────────────────────────────────────────────────────────────────────────────────────
def _norm(word: str) -> str:
    w = unicodedata.normalize("NFKC", str(word or "")).lower()
    return re.sub(r"[^\w@]+", "", w)


def layout_from_image(data: bytes) -> dict:
    """{"kind": "image", "pages": [{"w", "h", "scale", "words": [...]}]}. Word boxes are in image pixels."""
    import pytesseract
    from PIL import Image
    from app.modules.hr import docs_setup
    pt, langs = docs_setup._ocr_setup()
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    d = pt.image_to_data(img, lang=langs, output_type=pytesseract.Output.DICT)
    words = []
    for i, text in enumerate(d["text"]):
        if not str(text).strip() or float(d["conf"][i]) < 0:
            continue
        words.append({"t": text, "x0": d["left"][i], "y0": d["top"][i], "x1": d["left"][i] + d["width"][i],
                      "y1": d["top"][i] + d["height"][i], "line": f'{d["block_num"][i]}-{d["par_num"][i]}-{d["line_num"][i]}'})
    return {"kind": "image", "pages": [{"w": img.width, "h": img.height, "words": words}]}


def layout_from_pdf(data: bytes) -> dict:
    """{"kind": "pdf", "pages": [...]}. Word boxes are in PDF points."""
    import fitz
    doc = fitz.open(stream=data, filetype="pdf")
    pages = []
    for page in doc:
        words = [{"t": w[4], "x0": w[0], "y0": w[1], "x1": w[2], "y1": w[3], "line": f"{w[5]}-{w[6]}"}
                 for w in page.get_text("words")]
        pages.append({"w": page.rect.width, "h": page.rect.height, "words": words})
    return {"kind": "pdf", "pages": pages}


# ── finding the details ──────────────────────────────────────────────────────────────────────────────────────────────
def _find(words: list, needle: str) -> list[list[int]]:
    """Every run of consecutive words that spells `needle` (punctuation and case aside)."""
    target = [t for t in (_norm(w) for w in str(needle or "").split()) if t]
    if not target:
        return []
    idx = [(i, _norm(w["t"])) for i, w in enumerate(words)]
    idx = [(i, t) for i, t in idx if t]
    runs, n = [], len(target)
    bracketed = str(needle).strip()[:1] in "[{«<"
    for start in range(len(idx) - n + 1):
        if all(idx[start + k][1] == target[k] for k in range(n)):
            # "[Job Title]" is the placeholder only, never the words "Job Title" printed as a label
            if bracketed and not re.search(r"[\[{«<]", str(words[idx[start][0]]["t"])):       # "₹[Amount]" is one too
                continue
            runs.append([idx[start + k][0] for k in range(n)])
    return runs


def _edges(word: str, needle_word: str, at_end: bool) -> str:
    """Punctuation glued to a detail's first / last word that is not part of the detail ("Reddy," → ",")."""
    w, n = str(word or ""), str(needle_word or "")
    if at_end:
        if n and w.lower().startswith(n.lower()):
            return w[len(n):]
        m = re.search(r"[^\w@)\]]+$", w)
        return m.group(0) if m else ""
    if n and w.lower().endswith(n.lower()):
        return w[: len(w) - len(n)]
    m = re.match(r"^[^\w@(\[]+", w)
    return m.group(0) if m else ""


def slots(layout: dict, mappings: list[dict], *, line_size: str = "max") -> list[dict]:
    """Where each confirmed detail sits: [{page, field, lines: [{x0,y0,x1,y1, size}], prefix, suffix, sample, right}].
    Longer details are placed first and a word belongs to one detail only, so "Zoiko Industries" never claims the words of
    "Zoiko Industries Pvt. Limited". A "remove" choice is ignored: the template's own design is never changed."""
    out = []
    ordered = sorted([m for m in mappings if m.get("field") and m.get("field") != "__remove__" and str(m.get("text") or "").strip()],
                     key=lambda m: len(str(m["text"])), reverse=True)
    pick = max if line_size == "max" else median
    for p_no, page in enumerate(layout["pages"]):
        words = page["words"]
        by_line: dict = {}
        for i, w in enumerate(words):
            by_line.setdefault(w["line"], []).append(i)
        claimed: set = set()
        right = max((w["x1"] for w in words), default=page["w"])
        for m in ordered:
            needle_words = str(m["text"]).split()
            for run in _find(words, m["text"]):
                if claimed & set(run):
                    continue
                if str(m.get("field") or "").startswith("keep|") and _on_hand_line(words, by_line, run):
                    continue                             # "Date: ____" beside a signature is the signer's own to fill
                claimed |= set(run)
                lines = []
                for key in dict.fromkeys(words[i]["line"] for i in run):
                    in_line = [i for i in run if words[i]["line"] == key]
                    line_words = by_line[key]
                    first, last = words[in_line[0]], words[in_line[-1]]
                    lines.append({"key": key, "x0": first["x0"], "y0": min(words[i]["y0"] for i in line_words),
                                  "x1": max(words[i]["x1"] for i in line_words), "y1": max(words[i]["y1"] for i in line_words),
                                  "end": last["x1"], "size": pick([words[i]["y1"] - words[i]["y0"] for i in line_words])})
                tail = [i for i in by_line[lines[-1]["key"]] if i > run[-1]]
                claimed |= set(tail)                     # the rest of the line is written again after the value
                trailing = _edges(words[run[-1]]["t"], needle_words[-1], True)
                rest = " ".join(words[i]["t"] for i in tail)
                prefix = _edges(words[run[0]]["t"], needle_words[0], False)
                before = " ".join([words[i]["t"] for i in by_line[lines[0]["key"]] if i < run[0]] + ([prefix] if prefix else []))
                field, own = _spot_field(m, before, bool(trailing.strip() or rest))
                widest = max(ln["end"] - ln["x0"] for ln in lines)
                others = [words[i] for i in by_line[lines[0]["key"]] if i not in run and len(_norm(words[i]["t"])) >= 3]
                out.append({"page": p_no, "field": field, "own": own, "before": before, "lines": lines, "sample": m["text"],
                            "others": others, "prefix": prefix,
                            "suffix": (trailing + (" " + rest if rest else "")).strip() if (trailing or rest) else "",
                            "glue": bool(trailing) and not trailing[:1].isspace(),
                            # a value that took several lines keeps about the same shape; one line may run to the margin
                            "right": right if len(lines) == 1 else min(right, lines[0]["x0"] + widest * 1.15)})
    return out


def _spot_field(m: dict, before: str, more_follows: bool) -> tuple[str, Optional[str]]:
    """(the detail of this occurrence, the words inside its brackets or None when it is sample text). The same "[Date]" can
    be the letter's date in one place and the start date in another: the label before it on its line decides."""
    from app.modules.hr.offer_letter_template import PLACEHOLDER
    spot = PLACEHOLDER.fullmatch(str(m.get("text") or "").strip())
    if not spot or str(m.get("field") or "").startswith("keep|"):
        return m["field"], None
    own = next(g for g in spot.groups() if g)
    # "Date of Joining   [DD/MM/YYYY]" in a table drawn on the page: the words before it are its label
    label = before.strip(" :") if before and not more_follows and len(before) <= 45 else ""
    mapped = "" if m.get("auto") else m["field"]
    if not (mapped and S.is_component(own)) and (S.is_component(own) or (label and S.is_component(label))):
        return S.NOT_OFFERED, own
    return S.resolve(own, before, label, mapped), own          # "" = nothing in the letter says which detail it is


def _slot_value(slot: dict, value_of: Callable[[str], str]) -> str:
    """The value of a slot beside the words already printed around it (one currency, one period, a unit for months)."""
    value, eaten = S.written(slot["field"], slot.get("before") or "", slot.get("suffix") or "", value_of,
                             can_eat=bool(slot.get("prefix")))
    if eaten:
        slot["prefix"] = ""
    return value


def _on_hand_line(words: list, by_line: dict, run: list) -> bool:
    """Is this run on a line meant for the person's own hand (a signature or acceptance line)?"""
    from app.modules.hr.offer_letter_template import _HAND
    line = " ".join(words[i]["t"] for i in by_line[words[run[0]]["line"]])
    return bool(_HAND.search(line))


# ── drawing ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _x_of(slot: dict, i: int) -> float:
    """Where output line i starts: on the detail's own line i, else where its last line starts."""
    return slot["lines"][min(i, len(slot["lines"]) - 1)]["x0"]


def _wrap(text: str, slot: dict, measure: Callable[[str], float]) -> list[str]:
    if len(slot["lines"]) > 1 and ", " in text:          # an address: break between its parts, not inside them
        parts = [p + "," for p in text.split(", ")]
        parts[-1] = parts[-1][:-1]
        lines, cur = [], ""
        for part in parts:
            trial = f"{cur} {part}".strip()
            if cur and measure(trial) > slot["right"] - _x_of(slot, len(lines)):
                lines.append(cur)
                cur = part
            else:
                cur = trial
        if cur:
            lines.append(cur)
        if all(measure(ln) <= slot["right"] - _x_of(slot, i) for i, ln in enumerate(lines)):
            return lines
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and measure(trial) > slot["right"] - _x_of(slot, len(lines)):
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def _fit(text: str, slot: dict, measure_at: Callable[[str, float], float], base_size: float) -> tuple[float, list[str]]:
    """The size and lines a value is drawn with: its detail's own size, shrunk (to MIN_SHRINK) to fit its lines."""
    room = len(slot["lines"])
    size = base_size
    while True:
        lines = _wrap(text, slot, lambda s: measure_at(s, size))
        if len(lines) <= room or size <= base_size * MIN_SHRINK:
            return size, lines
        size *= 0.94


def _line_y(slot: dict, i: int, step: float, key: str) -> float:
    if i < len(slot["lines"]):
        return slot["lines"][i][key]
    return slot["lines"][-1][key] + step * (i - len(slot["lines"]) + 1)


def _assemble(slot: dict, value: str) -> str:
    suffix = slot.get("suffix") or ""
    joiner = "" if slot.get("glue") else " "
    return (slot.get("prefix") or "") + (value + (joiner + suffix if suffix else "")).strip()


def _same(value: str, sample: str) -> bool:
    return _norm(value) == _norm(sample)


def render_image(data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str]) -> list:
    """The picture with every detail replaced: a list of one PIL image."""
    from PIL import Image, ImageDraw, ImageFont, ImageStat
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    font_path = sans_font_path()

    def font(px: float):
        try:
            return ImageFont.truetype(font_path, max(6, int(round(px))))
        except Exception:
            return ImageFont.load_default()

    def px_for(sample_words: list) -> Optional[float]:
        """The font size at which Noto Sans prints these words as wide as the template does."""
        ratios = []
        for w in sample_words:
            word = re.sub(r"[^\w]", "", w["t"])
            if len(word) < 3:
                continue
            at100 = draw.textlength(word, font=font(100))
            box = w["x1"] - w["x0"]
            if at100 > 0 and box > 0:
                ratios.append(100 * box / at100)
        return median(ratios) if ratios else None

    page_words = [w for w in layout["pages"][0]["words"] if len(_norm(w["t"])) >= 4]
    page_px = px_for(page_words)
    for slot in slots(layout, mappings):
        value = _slot_value(slot, value_of)
        if _same(value, slot["sample"]):
            continue                                              # the same words: leave the page untouched
        ink = (35, 35, 35)
        for ln in slot["lines"]:
            pad = max(2, int(ln["size"] * 0.18))
            box = (max(0, int(ln["x0"]) - pad), max(0, int(ln["y0"]) - pad),
                   min(img.width, int(ln["x1"]) + pad), min(img.height, int(ln["y1"]) + pad))
            inside = img.crop(box).convert("L")
            dark = sorted(inside.getdata())[: max(1, inside.width * inside.height // 12)]
            if dark:
                level = int(median(dark))
                ink = (level, level, level) if level < 120 else ink
            ring = Image.new("RGB", (1, 1))
            try:                                                  # the paper's colour just around the words
                strip = img.crop((box[0], max(0, box[1] - pad * 2), box[2], box[1]))
                ring = strip if strip.width and strip.height else img.crop((box[0], box[3], box[2], min(img.height, box[3] + pad * 2)))
            except Exception:
                pass
            paper = tuple(int(c) for c in ImageStat.Stat(ring).median) if ring.width and ring.height else (255, 255, 255)
            draw.rectangle(box, fill=paper)
        text = _assemble(slot, value)
        # the size of the words around the detail (its own line, else the page's body text), else from its height
        px = px_for(slot.get("others") or []) or page_px or median(ln["size"] for ln in slot["lines"]) * 1.1
        size, lines = _fit(text, slot, lambda s, z: draw.textlength(s, font=font(z)), px)
        f = font(size)
        step = (slot["lines"][1]["y0"] - slot["lines"][0]["y0"]) if len(slot["lines"]) > 1 else size * 1.45
        others = slot.get("others") or []
        # the template's own words on the line give its baseline (most words have no descender: their bottom is it)
        base0 = median(w["y1"] for w in others) if others else slot["lines"][0]["y1"] - size * 0.2
        for i, line in enumerate(lines):
            y = base0 + (_line_y(slot, i, step, "y1") - slot["lines"][0]["y1"]) if i else base0
            draw.text((_x_of(slot, i), y), line, font=f, fill=ink, anchor="ls")
    return [img]


def render_pdf_template(data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str]) -> bytes:
    import fitz
    doc = fitz.open(stream=data, filetype="pdf")
    todo = slots(layout, mappings, line_size="median")
    by_page: dict = {}
    for s in todo:
        by_page.setdefault(s["page"], []).append(s)
    for p_no, items in by_page.items():
        page = doc[p_no]
        writes = []
        for slot in items:
            value = _slot_value(slot, value_of)
            if _same(value, slot["sample"]):
                continue
            colour, own_size = (0.12, 0.12, 0.12), None
            try:                                                  # the detail's own text colour and font size
                for b in page.get_text("dict", clip=fitz.Rect(*[slot["lines"][0][k] for k in ("x0", "y0", "x1", "y1")]))["blocks"]:
                    for line in b.get("lines", []):
                        for span in line.get("spans", []):
                            c = span.get("color", 0)
                            colour = ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)
                            own_size = span.get("size") or None
                            raise StopIteration
            except StopIteration:
                pass
            for ln in slot["lines"]:
                page.add_redact_annot(fitz.Rect(ln["x0"] - 0.5, ln["y0"], ln["x1"] + 0.5, ln["y1"]), fill=False)
            writes.append((slot, value, colour, own_size))
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        for slot, value, colour, own_size in writes:
            text = _assemble(slot, value)
            base = own_size or median(ln["size"] for ln in slot["lines"]) * 0.86     # the PDF's own size, when it says
            size, lines = _fit(text, slot, lambda s, z: fitz.get_text_length(s, fontname="helv", fontsize=z), base)
            step = (slot["lines"][1]["y0"] - slot["lines"][0]["y0"]) if len(slot["lines"]) > 1 else size * 1.4
            for i, line in enumerate(lines):
                base_y = _line_y(slot, i, step, "y1")
                lift = (slot["lines"][0]["y1"] - slot["lines"][0]["y0"]) * 0.22
                page.insert_text((_x_of(slot, i), base_y - lift), line, fontname="helv", fontsize=size, color=colour)
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


# ── output ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _images_to_pdf(images: list, title: str) -> bytes:
    import fitz
    doc = fitz.open()
    for im in images:
        h = A4_WIDTH * im.height / im.width
        page = doc.new_page(width=A4_WIDTH, height=h)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        page.insert_image(page.rect, stream=buf.getvalue())
    doc.set_metadata({"title": title, "producer": "Zoiko HR", "creator": "Zoiko HR offer letter"})
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


def _pdf_page_images(pdf: bytes, dpi: int = 110) -> list:
    import fitz
    from PIL import Image
    doc = fitz.open(stream=pdf, filetype="pdf")
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    doc.close()
    return out


def html_of(images: list, title: str) -> str:
    import html as _html
    pages = []
    for im in images:
        small = im if im.width <= 1240 else im.resize((1240, int(im.height * 1240 / im.width)))
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=82)
        uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        pages.append(f'<img src="{uri}" alt="Offer letter page" style="display:block;width:100%;height:auto;margin:0 0 16px;'
                     'box-shadow:0 4px 18px rgba(15,23,42,.12);background:#fff;">')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_html.escape(title)}</title></head><body><div style="margin:-8px;padding:16px;background:#EEF1F4;min-height:100vh;">'
            f'<div style="max-width:820px;margin:0 auto;">{"".join(pages)}</div></div></body></html>')


def render(kind: str, data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str],
           title: str = "Offer letter") -> tuple[bytes, str]:
    """(PDF, HTML) of the template with every confirmed detail replaced by `value_of(field)`."""
    if kind == "image":
        images = render_image(data, layout, mappings, value_of)
        return _images_to_pdf(images, title), html_of(images, title)
    pdf = render_pdf_template(data, layout, mappings, value_of)
    return pdf, html_of(_pdf_page_images(pdf), title)


# ── a Word template: the file itself is filled, then converted to PDF (its design is the file's own) ────────────────
WORD_PATHS = (r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
              r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
              r"C:\Program Files\Microsoft Office\Office16\WINWORD.EXE")
CONVERT_TIMEOUT = 120


def _word_exe() -> Optional[str]:
    import os
    if os.name != "nt":
        return None
    return next((p for p in WORD_PATHS if os.path.exists(p)), None)


def docx_converter_available() -> bool:
    """Can a Word file be turned into a PDF that keeps its design? Always (2026-12-03): LibreOffice or Microsoft Word
    where installed, else the built-in drawing (app.modules.hr.docx_pdf), so Word letters work on every server."""
    return True


def _word_to_pdf(data: bytes) -> Optional[bytes]:
    """Microsoft Word's own "save as PDF" (Windows), driven through PowerShell. None when Word is not there or fails."""
    import os
    import subprocess
    import tempfile
    if _word_exe() is None:
        return None
    with tempfile.TemporaryDirectory(prefix="zhr-word-") as tmp:
        src, out, script = (os.path.join(tmp, n) for n in ("letter.docx", "letter.pdf", "convert.ps1"))
        with open(src, "wb") as fh:
            fh.write(data)
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(
                "$ErrorActionPreference = 'Stop'\n"
                "$word = New-Object -ComObject Word.Application\n"
                "$word.Visible = $false\n$word.DisplayAlerts = 0\n"
                "try {\n"
                f"  $doc = $word.Documents.Open('{src}', $false, $true)\n"
                f"  $doc.SaveAs([ref]'{out}', [ref]17)\n"
                "  $doc.Close([ref]0)\n"
                "} finally { $word.Quit() }\n")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script],
                           check=True, timeout=CONVERT_TIMEOUT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            logger.warning("Microsoft Word could not convert the offer letter", exc_info=True)
            return None
        if not os.path.exists(out):
            return None
        with open(out, "rb") as fh:
            return fh.read()


def docx_to_pdf(data: bytes) -> Optional[bytes]:
    """The Word file as a PDF that keeps its design: LibreOffice, else Microsoft Word, else the built-in drawing."""
    from app.modules.hr import docx_pdf, onboarding_docx_master as M
    pdf = M.to_pdf(data) if M.available() else None
    return pdf or _word_to_pdf(data) or docx_pdf.to_pdf(data)


def _replace_in_paragraph(p, needle: str, value) -> bool:
    """Replace `needle` in a Word paragraph, keeping the formatting of the run it starts in. True when something changed.
    `value` is the text, or a function (text before, text after) -> (text, characters before it to replace as well)."""
    changed = False
    for _ in range(20):
        runs = p.runs
        full = "".join(r.text for r in runs)
        at = full.lower().find(needle.lower())
        if at < 0:
            break
        end, pos, first = at + len(needle), 0, True
        new = value
        if callable(value):
            new, eaten = value(full[:at], full[end:])
            at -= eaten
        for r in runs:
            t = r.text
            a, b = pos, pos + len(t)
            pos = b
            if b <= at or a >= end:
                continue
            before = t[: max(0, at - a)] if first else ""
            after = t[end - a:] if end < b else ""
            r.text = (before + new + after) if first else after
            first = False
        changed = True
        if needle.lower() in new.lower():              # never loop on a value that contains what it replaces
            break
    return changed


def _tables(container):
    for t in getattr(container, "tables", []):
        yield t
        for row in t.rows:
            for cell in row.cells:
                yield from _tables(cell)


def _write_cell(cell, label_cell, value: str) -> None:
    """Write a value into an empty table cell, in the size and font of the label beside it."""
    p = cell.paragraphs[0] if cell.paragraphs else cell.add_paragraph()
    run = p.runs[0] if p.runs else p.add_run()
    run.text = value
    for extra in p.runs[1:]:
        extra.text = ""
    model = next((r for lp in label_cell.paragraphs for r in lp.runs if r.text.strip()), None)
    if model is not None:
        run.font.size = run.font.size or model.font.size
        run.font.name = run.font.name or model.font.name


def fill_spots(doc, mappings: list[dict], value_of: Callable[[str], str], found: Optional[list] = None) -> None:
    """Fill every bracketed spot and every empty labelled table cell of a Word letter from its place in it
    (offer_letter_spots). A table row for a part of the pay the offer does not have, or a probation of 0, is left out.
    With `found` (a list) nothing is changed: each spot is listed as {label, own, field, component, dropped}; "dropped" when
    its whole line goes with it, so nothing is left blank."""
    from app.modules.hr import onboarding_docx_master as M
    from app.modules.hr.offer_letter_template import BLANK, PLACEHOLDER
    mapped = {str(m["text"]).strip().lower(): m["field"] for m in mappings
              if m.get("field") and not m.get("auto") and m["field"] != "__remove__" and m.get("text")}

    def writer(field):
        return lambda before, after: S.written(field, before, after, value_of) if field else ("", 0)

    listed = []                                          # the paragraphs of the cells handled as "label | value"
    for table in list(_tables(doc)):
        rows = []
        for row in table.rows:
            cells = []
            for c in row.cells:                          # a merged cell comes back once per column it spans
                if not any(c._tc is x._tc for x in cells):
                    cells.append(c)
            rows.append((row, cells))
        if any(S.SIGNING.search(c.text or "") for _r, cells in rows for c in cells):
            continue                                     # left for the people who sign
        parts = sum(1 for _r, cells in rows if cells and S.COMPONENT.search(cells[0].text or ""))
        for row, cells in rows:
            if len(cells) < 2 or len(cells) % 2:
                continue
            for i in range(0, len(cells), 2):
                label, cell = " ".join((cells[i].text or "").split()), cells[i + 1]
                spots = S.row_spots(label, cell.text or "", mapped, parts)
                if not spots:
                    continue
                if found is not None:
                    found.extend({"label": label, **s} for s in spots)
                    listed += [p._p for p in cell.paragraphs]
                    continue
                none = all(s["component"] or s["field"] == BLANK for s in spots)
                if not none and len(spots) == 1 and spots[0]["field"] == "offer.probation_months":
                    none = str(value_of("offer.probation_months") or "").strip() == "0"
                if none and len(cells) == 2:
                    row._tr.getparent().remove(row._tr)
                    break
                for s in spots:
                    if s["needle"]:
                        for p in cell.paragraphs:
                            _replace_in_paragraph(p, s["needle"], writer(s["field"]))
                    else:
                        _write_cell(cells[i + 1], cells[i], writer(s["field"])("", "")[0])

    for p in M._paragraphs(doc):
        text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
        emptied = False
        for m in list(PLACEHOLDER.finditer(text)):
            own, before = next(g for g in m.groups() if g), text[: m.start()]
            field = S.resolve(own, before, "", mapped.get(m.group(0).lower(), ""))
            if found is not None:
                if not any(p._p is x for x in listed):
                    found.append({"label": S.context_label(before) or own, "needle": m.group(0), "own": own, "field": field,
                                  "component": False, "dropped": bool(_BARE_LABEL.match(text.replace(m.group(0), "")))})
                continue
            emptied = emptied or not (field and value_of(field))
            _replace_in_paragraph(p, m.group(0), writer(field))
        if found is None:
            _drop_if_bare_label(p, emptied)


def docx_spots(data: bytes, mappings: list[dict]) -> list[dict]:
    """The spots of a Word letter, each with the detail that fills it ("" = nothing does)."""
    import docx
    found: list = []
    fill_spots(docx.Document(io.BytesIO(data)), mappings, lambda _k: "", found)
    return found


def render_docx(data: bytes, mappings: list[dict], value_of: Callable[[str], str]) -> bytes:
    """The Word file with every confirmed detail replaced by its value (formatting, header, footer and images kept)."""
    import docx
    from app.modules.hr import onboarding_docx_master as M
    doc = docx.Document(io.BytesIO(data))
    fill_spots(doc, mappings, value_of)                  # bracketed spots and empty labelled cells, each from its place
    paragraphs = list(M._paragraphs(doc))
    ordered = sorted([m for m in mappings if m.get("field") and m.get("field") != "__remove__" and str(m.get("text") or "").strip()],
                     key=lambda m: len(str(m["text"])), reverse=True)
    from app.modules.hr.offer_letter_template import _HAND
    for m in ordered:
        needle, value = " ".join(str(m["text"]).split()), value_of(m["field"]) or ""
        if _same(value, needle):
            continue
        hit = False
        blank_line = str(m["field"]).startswith("keep|")
        for p in paragraphs:
            if blank_line and _HAND.search(p.text or ""):
                continue                                 # "Date: ____" beside a signature is the signer's own to fill
            if _replace_in_paragraph(p, needle, value if blank_line else
                                     (lambda before, after, f=m["field"]: S.written(f, before, after, value_of))):
                hit = True
                _drop_if_bare_label(p, not value)
        if hit or ", " not in needle:
            continue
        # a detail spread over several lines (an address block): the lines that read as it are replaced together
        target = [t for t in (_norm(w) for w in needle.split()) if t]
        for i in range(len(paragraphs)):
            seen, j = [], i
            while j < len(paragraphs) and len(seen) < len(target):
                seen += [t for t in (_norm(w) for w in (paragraphs[j].text or "").split()) if t]
                j += 1
            if seen == target and j - i > 1:
                M._set_text(paragraphs[i], value)
                for extra in paragraphs[i + 1:j]:
                    el = extra._element
                    if el.getparent() is not None:
                        el.getparent().remove(el)
                break
    _complete_leftovers(doc, value_of)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _complete_leftovers(doc, value_of: Callable[[str], str], token_value: Optional[Callable[[str], Optional[str]]] = None) -> None:
    """Whatever fill-in spot is still in the Word document (not confirmed, kept as written, in a header or footer) is
    filled from the detail its label names, or removed: a document never prints "[Job Title]", "{{x}}" or a bare
    "Date: ______". Signing lines ("Signature: ______") are left to write on. `value_of` takes the label's field
    (offer-letter names, see offer_letter_template.field_for_label); `token_value` a {{token}} left in the file."""
    from app.modules.hr import onboarding_docx_master as M
    from app.modules.hr.offer_letter_template import PLACEHOLDER, _blank_lines, field_for_label
    token = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
    for p in list(M._paragraphs(doc)):
        text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
        emptied = False
        if token_value is not None and token.search(text):
            for m in list(token.finditer(text)):
                value = token_value(m.group(1).strip()) or ""
                emptied = emptied or not value
                _replace_in_paragraph(p, m.group(0), value)
            text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
        for m in list(PLACEHOLDER.finditer(text)):
            label = next(g for g in m.groups() if g)
            field = field_for_label(label, text[: m.start()])
            value = (value_of(field) or "") if field else ""
            emptied = emptied or not value
            _replace_in_paragraph(p, m.group(0), value)
        text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
        for whole, label, field in _blank_lines(text):
            value = value_of(field) or ""
            emptied = emptied or not value
            _replace_in_paragraph(p, whole, f"{label} {value}".strip())
        _drop_if_bare_label(p, emptied)


def fill_leftovers(data: bytes, value_of: Callable[[str], str], token_value: Optional[Callable[[str], Optional[str]]] = None) -> bytes:
    """The Word file with every fill-in spot left in it filled or removed (see _complete_leftovers)."""
    import docx
    doc = docx.Document(io.BytesIO(data))
    _complete_leftovers(doc, value_of, token_value)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


_BARE_LABEL = re.compile(r"^\s*[\w][\w /&().-]{0,40}:\s*$")


def _drop_if_bare_label(p, emptied: bool) -> None:
    """"Address:" left with nothing after it (the candidate has no address): the line goes, not a bare label."""
    if emptied and _BARE_LABEL.match("".join(r.text for r in p.runs) if p.runs else (p.text or "")):
        el = p._element
        if el.getparent() is not None:
            el.getparent().remove(el)


def render_word(data: bytes, mappings: list[dict], value_of: Callable[[str], str], title: str = "Offer letter") -> Optional[tuple]:
    """(PDF, HTML) of a Word template filled with the details, or None when no converter is available."""
    pdf = docx_to_pdf(render_docx(data, mappings, value_of))
    if not pdf:
        return None
    return pdf, html_of(_pdf_page_images(pdf), title)
