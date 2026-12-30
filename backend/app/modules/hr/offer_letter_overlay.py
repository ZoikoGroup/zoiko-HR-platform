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


def sans_font_path(bold: bool = False) -> str:
    for path in SANS_FONTS:
        if bold:
            path = path.replace("arial.ttf", "arialbd.ttf").replace("Arial.ttf", "Arial Bold.ttf").replace("-Regular", "-Bold")
        if Path(path).exists():
            return path
    noto = FONT_DIR / ("NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf")
    return str(noto if noto.exists() else FONT_DIR / "NotoSans-Regular.ttf")


def _start_x(slot: dict, i: int, width: float) -> float:
    """Where output line i starts: flush right / centred as the template set that line, else on the detail's own start."""
    ln = slot["lines"][0]
    if slot.get("align") == "right" and i == 0:
        return ln["x1"] - width
    if slot.get("align") == "center" and i == 0:
        return (ln["x0"] + ln["x1"]) / 2 - width / 2
    return _x_of(slot, i)                       # a long value may shrink to this share of the detail's size, then it wraps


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
    words = _ocr_words(d, 0, "")
    # light text on a dark band (a coloured footer with the address): read it again with the colours turned round
    for y0, y1 in _dark_bands(img):
        from PIL import ImageOps
        crop = ImageOps.invert(img.crop((0, y0, img.width, y1)))
        band = _ocr_words(pt.image_to_data(crop, lang=langs, output_type=pytesseract.Output.DICT), y0, f"band{y0}-")
        if band:
            words = [w for w in words if not (y0 <= (w["y0"] + w["y1"]) / 2 <= y1)] + band
    return {"kind": "image", "pages": [{"w": img.width, "h": img.height, "words": words}]}


def _ocr_words(d: dict, dy: int, prefix: str) -> list:
    words = []
    for i, text in enumerate(d["text"]):
        if not str(text).strip() or float(d["conf"][i]) < 0:
            continue
        words.append({"t": text, "x0": d["left"][i], "y0": d["top"][i] + dy, "x1": d["left"][i] + d["width"][i],
                      "y1": d["top"][i] + d["height"][i] + dy,
                      "line": f'{prefix}{d["block_num"][i]}-{d["par_num"][i]}-{d["line_num"][i]}'})
    return words


def _dark_bands(img) -> list[tuple[int, int]]:
    """Row ranges of a picture that are a dark band across the page (where light text is printed)."""
    gray = img.convert("L")

    w, h = gray.size
    small = gray.resize((max(1, w // 4), h))
    px = small.load()
    sw = small.size[0]
    dark = [sum(px[x, y] for x in range(sw)) / sw < 110 for y in range(h)]
    out, start = [], None
    for y, is_dark in enumerate(dark + [False]):
        if is_dark and start is None:
            start = y
        elif not is_dark and start is not None:
            if y - start >= 18:
                out.append((start, y))
            start = None
    return out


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


def slots(layout: dict, mappings: list[dict], *, line_size: str = "max", spot_fields: Optional[dict] = None) -> list[dict]:
    """Where each confirmed detail sits: [{page, field, lines: [{x0,y0,x1,y1, size}], prefix, suffix, sample, right}].
    Longer details are placed first and a word belongs to one detail only, so "Zoiko Industries" never claims the words of
    "Zoiko Industries Pvt. Limited". A "remove" choice is ignored: the template's own design is never changed.
    Each fill-in spot gets its "key" (offer_letter_spots.spot_key); `spot_fields` {key: detail} is what Recruitment Settings
    chose for one spot. A spot nothing fills is typed on each offer ("ask:<key>")."""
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
        left = min((w["x0"] for w in words), default=0)
        # first every detail's own words (longest first, a word belongs to one detail) …
        placed = []
        for m in ordered:
            for run in _find(words, m["text"]):
                if claimed & set(run):
                    continue
                if str(m.get("field") or "").startswith("keep|") and _on_hand_line(words, by_line, run):
                    continue                             # "Date: ____" beside a signature is the signer's own to fill
                claimed |= set(run)
                placed.append((m, run))
        starts = {run[0] for _m, run in placed}
        in_runs = {i for _m, run in placed for i in run}
        # … then the rest of each line up to the next detail on it, written again after the value
        for m, run in sorted(placed, key=lambda mr: mr[1][0]):
            needle_words = str(m["text"]).split()
            lines = []
            for key in dict.fromkeys(words[i]["line"] for i in run):
                in_line = [i for i in run if words[i]["line"] == key]
                line_words = by_line[key]
                first, last = words[in_line[0]], words[in_line[-1]]
                lines.append({"key": key, "x0": first["x0"], "y0": min(words[i]["y0"] for i in line_words),
                              "x1": max(words[i]["x1"] for i in line_words), "y1": max(words[i]["y1"] for i in line_words),
                              "end": last["x1"], "size": pick([words[i]["y1"] - words[i]["y0"] for i in line_words]),
                              "line_x0": min(words[i]["x0"] for i in line_words)})
            tail, stop = [], None
            for i in by_line[lines[-1]["key"]]:
                if i <= run[-1]:
                    continue
                if i in starts or i in in_runs:
                    stop = words[i]
                    break
                tail.append(i)
            if stop is not None:                         # the next detail on the line: this one ends before it
                lines[-1]["x1"] = max([words[i]["x1"] for i in tail] + [last["x1"]]) if tail else words[run[-1]]["x1"]
            trailing = _edges(words[run[-1]]["t"], needle_words[-1], True)
            rest = " ".join(words[i]["t"] for i in tail)
            prefix = _edges(words[run[0]]["t"], needle_words[0], False)
            before_ids = [i for i in by_line[lines[0]["key"]] if i < run[0]]
            before = " ".join([words[i]["t"] for i in before_ids] + ([prefix] if prefix else []))
            top = words[run[0]]["y0"]
            above = [" ".join(words[i]["t"] for i in ids) for ids in sorted(by_line.values(), key=lambda ids: words[ids[0]]["y0"])
                     if words[ids[0]]["y0"] < top - 1 and by_line[words[run[0]]["line"]] is not ids]
            field, own = _spot_field(m, before, bool(trailing.strip() or rest), above)
            spot = {}
            if own is not None:
                after_text = (trailing + " " + rest).strip()
                key = S.spot_key(own, before, after_text)
                field = (spot_fields or {}).get(key) or field
                if not field:
                    field = S.ASK + key                  # nothing in the letter says which detail: HR types it on the offer
                spot = {"key": key, "snippet": S.snippet(own, before, after_text), "line": (before, f"[{own}]", after_text)}
            widest = max(ln["end"] - ln["x0"] for ln in lines)
            others = [words[i] for i in by_line[lines[0]["key"]] if i not in run and len(_norm(words[i]["t"])) >= 3]
            ln0 = lines[0]
            align = "left"
            if len(lines) == 1 and not before_ids and stop is None:
                if ln0["x0"] > page["w"] * 0.4 and right - ln0["x1"] < max(6.0, page["w"] * 0.012):
                    align = "right"                      # a line set flush right (a letterhead's name and contacts)
                elif ln0["x0"] > page["w"] * 0.15 and abs((ln0["x0"] + ln0["x1"]) / 2 - page["w"] / 2) < page["w"] * 0.015:
                    align = "center"
            limit = (stop["x0"] - max(4.0, ln0["size"] * 0.4)) if stop is not None else right
            out.append({**spot, "page": p_no, "field": field, "own": own, "before": before, "lines": lines, "sample": m["text"],
                        "others": others, "prefix": prefix, "align": align, "run": [words[i] for i in run],
                        "_start": run[0], "_stop": words.index(stop) if stop is not None else None,
                        "label_only": bool(before_ids) and len(before) <= 30 and not (trailing.strip() or rest) and stop is None,
                        "suffix": (trailing + (" " + rest if rest else "")).strip() if (trailing or rest) else "",
                        "glue": bool(trailing) and not trailing[:1].isspace(),
                        # a value that took several lines keeps about the same shape; one line may run to the margin
                        "right": limit if len(lines) == 1 else min(limit, lines[0]["x0"] + widest * 1.15),
                        "left": left})
        _chain(out, p_no)
    return out


def _chain(out: list, p_no: int) -> None:
    """Details that share a line ("+91 80 … | careers@…", "starts on 2 March and pays INR …") are written as one run of
    text from the first one's start: each value takes the room it needs and the words between them move along."""
    by_start = {s["_start"]: s for s in out if s["page"] == p_no}
    for s in [s for s in out if s["page"] == p_no]:
        nxt = by_start.get(s.get("_stop")) if s.get("_stop") is not None else None
        if nxt is None or len(s["lines"]) != 1 or len(nxt["lines"]) != 1 or nxt.get("merged"):
            continue
        nxt["merged"] = True                             # drawn as part of the line that starts before it
        s["next"] = nxt
    for s in [s for s in out if s["page"] == p_no and s.get("next") and not s.get("merged")]:
        last = s
        while last.get("next"):
            last = last["next"]
        s["lines"][0]["x1"] = max(s["lines"][0]["x1"], last["lines"][0]["x1"])
        s["right"] = max(s["right"], last["right"])
        s["label_only"] = False


def chain_text(slot: dict, value_of_slot: Callable[[dict], str]) -> tuple[str, bool]:
    """(the whole run of text from this detail to the end of its line, whether any detail in it changed)."""
    parts, changed, cur = [], False, slot
    while cur is not None:
        value = value_of_slot(cur)
        changed = changed or not _same(value, cur["sample"])
        parts.append(_assemble(cur, value))
        cur = cur.get("next")
    return " ".join(p for p in parts if p), changed


def _spot_field(m: dict, before: str, more_follows: bool, above=()) -> tuple[str, Optional[str]]:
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
    if not mapped and S.is_code(own) and S.is_component(own, 1):
        return "", own                                    # "[BASIC_SALARY]": typed on each offer
    if not (mapped and S.is_component(own)) and (S.is_component(own) or (label and S.is_component(label))):
        return S.NOT_OFFERED, own
    return S.resolve(own, before, label, mapped, above), own          # "" = nothing in the letter says which detail it is


def _slot_value(slot: dict, value_of: Callable[[str], str]) -> str:
    """The value of a slot beside the words already printed around it (one currency, one period, a unit for months)."""
    value, eaten = S.written(slot["field"], slot.get("before") or "", slot.get("suffix") or "", value_of,
                             can_eat=bool(slot.get("prefix")))
    if eaten:
        slot["prefix"] = ""
    if "\n" in value and slot["field"] == "offer.benefits_summary":
        # a page whose lines have fixed places has no room for a line per item: they run on in the paragraph
        value = "; ".join(i.rstrip(".;,") for i in S.list_items(value))
    return value


def _on_hand_line(words: list, by_line: dict, run: list) -> bool:
    """Is this run on a line meant for the person's own hand (a signature or acceptance line)?"""
    from app.modules.hr.offer_letter_template import _HAND
    from app.modules.hr.offer_letter_template import under_acceptance
    first = words[run[0]]
    line = " ".join(words[i]["t"] for i in by_line[first["line"]])
    if _HAND.search(line):
        return True
    # "Candidate Acceptance:" / name / "Date: ____": the lines right above it, in the same column
    size = max(first["y1"] - first["y0"], 1)
    above = sorted(((max(words[i]["y0"] for i in ids), [words[i]["t"] for i in ids if words[i]["x1"] > first["x0"] - size]) for ids in by_line.values()
                    if 0 < first["y0"] - max(words[i]["y0"] for i in ids) < size * 9), key=lambda a: a[0])
    return under_acceptance([" ".join(t) for _y, t in above if t])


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
    if str(sample or "").strip()[:1] in "[{«<":
        return False                                     # "[4 years]" kept as "4 years" still loses its brackets
    return _norm(value) == _norm(sample)


_CASED_FIELDS = ("employer.", "candidate.full_name", "candidate.first_name", "employment.position_title")


def _cased(value: str, sample: str, field: str) -> str:
    """A detail written in capitals in the template ("ACME INDUSTRIES", "PRIYA SHARMA") is written in capitals again."""
    if str(sample or "").strip().startswith("["):         # "[COMPANY_NAME]" is a code, not a name in capitals
        return value
    letters = [c for c in str(sample or "") if c.isalpha()]
    if value and len(letters) >= 3 and str(sample).isupper() and str(field or "").startswith(_CASED_FIELDS):
        return value.upper()
    return value


def render_image(data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str],
                 logo: Optional[bytes] = None, org_name: str = "", spot_fields: Optional[dict] = None,
                 marks: Optional[list] = None) -> list:
    """The picture with every detail replaced and the sample's logo replaced by the organisation's: a list of one image.
    `marks` (filled in by value_of): the "[…]" texts of what is still missing, highlighted where they are drawn."""
    from PIL import Image, ImageDraw, ImageFont, ImageStat
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    font_path = sans_font_path()
    bold_path = sans_font_path(bold=True)

    def font(px: float, bold: bool = False):
        try:
            return ImageFont.truetype(bold_path if bold else font_path, max(6, int(round(px))))
        except Exception:
            return ImageFont.load_default()

    gray = img.convert("L")

    def ink_width(w: dict, word: str) -> float:
        """The word's letters' real width on the page (recognised boxes stop short of their soft edges), without
        punctuation glued to it ("Reddy," → "Reddy")."""
        x0, y0, x1, y1 = int(w["x0"]), int(w["y0"]), int(w["x1"]), int(w["y1"])
        if word != re.sub(r"[^\w]", "", w["t"]) or x1 - x0 < 6:
            return w["x1"] - w["x0"]
        crop = gray.crop((max(0, x0 - 4), y0, min(gray.width, x1 + 4), y1 + 1))
        cw, ch = crop.size
        px = crop.load()
        bg = max(px[0, ch // 2], px[cw - 1, ch // 2])
        cols = [x for x in range(cw) if any(abs(px[x, y] - bg) > 40 for y in range(ch))]
        return (cols[-1] - cols[0] + 1) if cols else w["x1"] - w["x0"]

    def weight(sample_words: list) -> Optional[float]:
        """How much of the words' boxes is ink: bold type fills more of its box than regular."""
        shares = []
        for w in sample_words:
            if len(_norm(w["t"])) < 3:
                continue
            box = gray.crop((int(w["x0"]), int(w["y0"]), int(w["x1"]) + 1, int(w["y1"]) + 1))
            px = list(box.getdata())
            if len(px) < 20:
                continue
            bg = median(px)
            shares.append(sum(1 for v in px if abs(v - bg) > 90) / len(px))
        return median(shares) if shares else None

    def px_for(sample_words: list, bold: bool = False) -> Optional[float]:
        """The font size at which the drawing font prints these words as wide as the template does (ink to ink: the
        recognised word boxes are tight around the letters, so the font's side bearings are left out too)."""
        ratios = []
        for w in sample_words:
            word = re.sub(r"[^\w]", "", w["t"])
            if len(word) < 3:
                continue
            l, _t, r, _b = draw.textbbox((0, 0), word, font=font(100, bold))
            at100 = r - l
            box = ink_width(w, word)
            if at100 > 0 and box > 0:
                ratios.append(100 * box / at100)
        return median(ratios) if ratios else None

    page_words = [w for w in layout["pages"][0]["words"] if len(_norm(w["t"])) >= 4]
    page_px = px_for(page_words)
    page_weight = weight(page_words[:80])
    if layout["pages"][0].get("logos"):
        from app.modules.hr import offer_letter_company as C
        C.draw_image_logos(img, layout["pages"][0]["logos"], logo, org_name, font_path)
    def value_of_slot(sl):
        return _cased(_slot_value(sl, value_of), sl["sample"], sl["field"])
    for slot in slots(layout, mappings, spot_fields=spot_fields):
        if slot.get("merged"):
            continue                                              # written with the detail before it on its line
        value = value_of_slot(slot)
        if not value.strip() and str(slot["field"]).startswith(S.ASK) and not slot.get("next"):
            continue                                              # still to be typed on the offer: shown as it is
        if value.strip() == str(slot["sample"]).strip() and not slot.get("next") and value.strip() in (marks or []):
            for ln in slot["lines"]:                              # the page already shows the spot: only highlighted
                run = [w for w in slot.get("run") or [] if w["line"] == ln["key"]]
                if run:
                    _tint(img, (min(w["x0"] for w in run) - 2, ln["y0"] - 2, max(w["x1"] for w in run) + 2, ln["y1"] + 2))
            continue
        whole, changed = chain_text(slot, value_of_slot) if slot.get("next") else (None, not _same(value, slot["sample"]))
        if not changed:
            continue                                              # the same words: leave the page untouched
        bare = not value.strip() and slot.get("label_only")       # "CIN" with nothing to print: the label goes too
        own_weight = weight(slot.get("run") or [])
        bold = bool(own_weight and page_weight and own_weight > page_weight * 1.3)
        ink = (35, 35, 35)
        for ln in slot["lines"]:
            pad = max(2, int(ln["size"] * 0.18))
            box = (max(0, int(ln["line_x0"] if bare else ln["x0"]) - pad), max(0, int(ln["y0"]) - pad),
                   min(img.width, int(ln["x1"]) + pad), min(img.height, int(ln["y1"]) + pad))
            ring = Image.new("RGB", (1, 1))
            try:                                                  # the paper's colour just around the words
                strip = img.crop((box[0], max(0, box[1] - pad * 2), box[2], box[1]))
                ring = strip if strip.width and strip.height else img.crop((box[0], box[3], box[2], min(img.height, box[3] + pad * 2)))
            except Exception:
                pass
            paper = tuple(int(c) for c in ImageStat.Stat(ring).median) if ring.width and ring.height else (255, 255, 255)
            # the words' own colour: the pixels least like the paper (dark text on white, white text on a dark band)
            inside = list(img.crop(box).getdata())
            if inside:
                far = sorted(inside, key=lambda c: -sum(abs(c[k] - paper[k]) for k in range(3)))[: max(1, len(inside) // 12)]
                level = tuple(int(median(c[k] for c in far)) for k in range(3))
                if sum(abs(level[k] - paper[k]) for k in range(3)) > 120:
                    ink = level
                elif sum(paper) < 300:
                    ink = (245, 245, 245)
            draw.rectangle(box, fill=paper)
        if bare:
            continue
        text = whole if whole is not None else _assemble(slot, value)
        # the size of the words around the detail (its own line, else the page's body text), else from its height
        # the sample's own words at this spot tell its size best; then the words around them; then the page's text
        px = (px_for(slot.get("run") or [], bold) or (px_for(slot["others"]) if len(slot.get("others") or []) >= 2 else None)
              or page_px or median(ln["size"] for ln in slot["lines"]) * 1.1)
        size, lines = _fit(text, slot, lambda s, z: draw.textlength(s, font=font(z, bold)), px)
        f = font(size, bold)
        step = (slot["lines"][1]["y0"] - slot["lines"][0]["y0"]) if len(slot["lines"]) > 1 else size * 1.45
        others = slot.get("others") or []
        # the template's own words on the line give its baseline (most words have no descender: their bottom is it)
        base0 = median(w["y1"] for w in others) if others else slot["lines"][0]["y1"] - size * 0.2
        for i, line in enumerate(lines):
            y = base0 + (_line_y(slot, i, step, "y1") - slot["lines"][0]["y1"]) if i else base0
            x = _start_x(slot, i, draw.textlength(line, font=f))
            draw.text((x, y), line, font=f, fill=ink, anchor="ls")
            for a, b in _marked_parts(lines, i, marks):
                _tint(img, (x + draw.textlength(line[:a], font=f) - 1, y - size, x + draw.textlength(line[:b], font=f) + 1, y + size * 0.3))
    return [img]


HIGHLIGHT = (255, 224, 102)              # what is still missing on a letter that cannot be sent yet
MARKED = "zoiko-hr:details-missing"      # in the PDF's keywords while it shows any (never issued: see has_missing_marks)


def _tint(img, box) -> None:
    """Highlight a part of the picture like a marker pen: the paper turns yellow, the words stay as they are."""
    from PIL import Image, ImageChops
    x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
    x1, y1 = min(img.width, int(box[2]) + 1), min(img.height, int(box[3]) + 1)
    if x1 > x0 and y1 > y0:
        part = img.crop((x0, y0, x1, y1))
        img.paste(ImageChops.multiply(part, Image.new("RGB", part.size, HIGHLIGHT)), (x0, y0))


def _marked_parts(lines: list[str], i: int, marks: Optional[list]) -> list[tuple[int, int]]:
    """The parts (from, to) of line `i` that belong to one of `marks`; a mark may run over a line end."""
    if not marks:
        return []
    whole, start = " ".join(lines), sum(len(ln) + 1 for ln in lines[:i])
    out = []
    for mark in set(marks):
        at = whole.find(mark)
        while at >= 0:
            a, b = max(at - start, 0), min(at + len(mark) - start, len(lines[i]))
            if b > a:
                out.append((a, b))
            at = whole.find(mark, at + 1)
    return out


def _near(page, mark: str) -> list:
    """Where `mark` is on the page when its exact letters are not found: some fonts store "fi" or "ti" as one odd letter."""
    import fitz
    from difflib import SequenceMatcher
    words, wanted, out = page.get_text("words"), mark.split(), []
    for i in range(len(words) - len(wanted) + 1):
        run = words[i: i + len(wanted)]
        first = run[0][4][max(run[0][4].find("["), 0):]
        text = " ".join([first] + [w[4] for w in run[1:]])
        if first.startswith("[") and "]" in run[-1][4] and SequenceMatcher(None, text, mark).ratio() > 0.8:
            out += [fitz.Rect(w[:4]) for w in run]
    return out


def highlight_missing(pdf: bytes, marks: Optional[list]) -> bytes:
    """The letter with every "[…]" of `marks` highlighted, and noted in the file as not complete. Unchanged without marks."""
    if not marks:
        return pdf
    import fitz
    doc = fitz.open(stream=pdf, filetype="pdf")
    colour = tuple(c / 255 for c in HIGHLIGHT)
    for page in doc:
        for mark in set(marks):
            for rect in page.search_for(mark) or _near(page, mark):
                page.draw_rect(rect, color=None, fill=colour, fill_opacity=0.45, overlay=True)
    doc.set_metadata({**(doc.metadata or {}), "keywords": MARKED})
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


def has_missing_marks(pdf: bytes) -> bool:
    """Does this offer letter still show a highlighted detail that is missing? Such a letter is never sent."""
    import fitz
    try:
        doc = fitz.open(stream=pdf, filetype="pdf")
        found = MARKED in ((doc.metadata or {}).get("keywords") or "")
        doc.close()
        return found
    except Exception:
        logger.warning("offer letter: the stored PDF could not be read", exc_info=True)
        return False


def render_pdf_template(data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str],
                        logo: Optional[bytes] = None, org_name: str = "", spot_fields: Optional[dict] = None) -> bytes:
    """The PDF with every detail replaced. Each paragraph a detail sits in is set again from that detail onwards, in the
    letter's own size, weight and colour and within its own margins, so a longer or shorter value moves the words after it
    along (and onto the next line) instead of being squeezed or overlapping them. Lines that come out the same are left
    untouched."""
    import fitz
    doc = fitz.open(stream=data, filetype="pdf")
    from app.modules.hr import offer_letter_company as C
    for p_no, page_layout in enumerate(layout.get("pages") or []):
        if page_layout.get("logos") and p_no < len(doc):            # the sample's logo first: then its text
            C.draw_pdf_logos(doc[p_no], page_layout["logos"], logo, org_name)
    todo = slots(layout, mappings, line_size="median", spot_fields=spot_fields)
    by_page: dict = {}
    for s in todo:
        by_page.setdefault(s["page"], []).append(s)
    pen = _Pen()
    for p_no, items in by_page.items():
        if p_no >= len(doc):
            continue
        _reflow_page(doc[p_no], layout["pages"][p_no], items, value_of, pen)
    try:
        doc.subset_fonts()                                           # only the letters drawn are kept in the file
    except Exception:
        logger.info("offer letter: fonts could not be subset", exc_info=True)
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


_LIKE_HELVETICA = re.compile(r"helvetica|arial|nimbus ?sans|liberation ?sans(?! ?narrow)", re.I)
_LIKE_TIMES = re.compile(r"times|nimbus ?rom|liberation ?serif|tinos", re.I)
_STANDARD = {("helv", False, False): "helv", ("helv", True, False): "hebo", ("helv", False, True): "heit", ("helv", True, True): "hebi",
             ("times", False, False): "tiro", ("times", True, False): "tibo", ("times", False, True): "tiit", ("times", True, True): "tibi"}


class _Pen:
    """The fonts the details are drawn with, measured exactly. A letter set in Helvetica / Arial or Times is filled in with the
    same letters (they come with the PDF library, so on every server); any other with Noto Sans, shipped with the app, which
    also draws the characters those do not have ("₹"). Every character copies out of the PDF as itself."""

    def __init__(self):
        import fitz
        regular, bold = FONT_DIR / "NotoSans-Regular.ttf", FONT_DIR / "NotoSans-Bold.ttf"
        self.paths = {False: str(regular) if regular.exists() else sans_font_path(),
                      True: str(bold) if bold.exists() else sans_font_path(bold=True)}
        self.fonts = {b: fitz.Font(fontfile=p) for b, p in self.paths.items()}
        self.names = {False: "zhrsans", True: "zhrsansb"}
        self.standard: dict = {}

    def _font(self, text: str, st: dict):
        """(font, the name it goes by on a page) for a word in this style of the template."""
        import fitz
        name = st.get("font") or ""
        family = "helv" if _LIKE_HELVETICA.search(name) else "times" if _LIKE_TIMES.search(name) else None
        if family:
            code = _STANDARD[(family, bool(st["bold"]), bool(st.get("italic")))]
            font = self.standard.get(code) or self.standard.setdefault(code, fitz.Font(code))
            if all(ch.isspace() or font.has_glyph(ord(ch)) for ch in text):
                return font, "zhr" + code
        return self.fonts[bool(st["bold"])], self.names[bool(st["bold"])]

    def width(self, text: str, size: float, st: dict) -> float:
        return self._font(text, st)[0].text_length(text, fontsize=size)

    def write(self, page, x: float, y: float, text: str, size: float, st: dict, have: set) -> None:
        """Draw a word; `have`: the fonts this page has already."""
        font, name = self._font(text, st)
        if name not in have:
            have.add(name)
            page.insert_font(fontname=name, fontbuffer=font.buffer)
        page.insert_text((x, y), text, fontname=name, fontsize=size, color=st["colour"])


def _word_styles(page, words: list) -> list[dict]:
    """Each word's look in the template: {size, colour, font (the template's own font name), bold, base (baseline y)}."""
    spans = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for sp in line.get("spans", []):
                if sp.get("text", "").strip():
                    spans.append(sp)
    out = []
    for w in words:
        best, area = None, 0.0
        for sp in spans:
            x0, y0, x1, y1 = sp["bbox"]
            a = max(0.0, min(x1, w["x1"]) - max(x0, w["x0"])) * max(0.0, min(y1, w["y1"]) - max(y0, w["y0"]))
            if a > area:
                best, area = sp, a
        if best is None:
            out.append({"size": (w["y1"] - w["y0"]) * 0.8, "colour": (0.12, 0.12, 0.12), "font": "", "bold": False,
                        "base": w["y1"] - (w["y1"] - w["y0"]) * 0.22})
            continue
        c = best.get("color", 0)
        name = str(best.get("font", ""))
        out.append({"size": float(best.get("size") or 10), "colour": ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
                    "font": name, "base": float(best.get("origin", (0, w["y1"]))[1]),
                    "italic": bool(best.get("flags", 0) & 2) or bool(re.search(r"italic|oblique", name, re.I)),
                    "bold": bool(best.get("flags", 0) & 16) or bool(re.search(r"bold|black|heavy|semibold|demi", name, re.I))})
    return out


def _bold_by_ink(page, words: list, styles: list) -> None:
    """Fonts that do not say their weight (Type 3 fonts from a browser's "Save as PDF"): the ones whose letters put clearly
    more ink on the page than the body text's are bold."""
    import fitz
    from PIL import Image
    if all(st["bold"] or not st["font"].lower().startswith("type3") for st in styles):
        return
    zoom = 2.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace="gray", alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    ink: dict = {}
    count: dict = {}
    for w, st in zip(words, styles):
        if len(_norm(w["t"])) < 3 or not st["font"]:
            continue
        count[st["font"]] = count.get(st["font"], 0) + len(w["t"])
        shares = ink.setdefault(st["font"], [])
        if len(shares) >= 40:
            continue
        box = img.crop((int(w["x0"] * zoom), int(w["y0"] * zoom), int(w["x1"] * zoom) + 1, int(w["y1"] * zoom) + 1))
        px = list(box.getdata())
        if len(px) < 30:
            continue
        shares.append(sum(255 - v for v in px) / (255 * len(px)))   # bold strokes cover more of a word's box
    if not count:
        return
    body = max(count, key=count.get)
    body_ink = median(ink[body]) if ink.get(body) else None
    if not body_ink:
        return
    heavy = {f for f, shares in ink.items() if shares and median(shares) > body_ink * 1.28}
    for st in styles:
        if st["font"] in heavy:
            st["bold"] = True


def _scales(words: list, styles: list, pen: "_Pen") -> dict:
    """How much larger or smaller than the template's own size the drawing font has to be set so its words come out as wide
    as the template's (per template font)."""
    ratios: dict = {}
    for w, st in zip(words, styles):
        t = w["t"]
        if len(t) < 4:
            continue
        drawn = pen.width(t, st["size"], st)
        if drawn > 0:
            ratios.setdefault(st["font"], []).append((w["x1"] - w["x0"]) / drawn)
    out = {f: min(1.12, max(0.85, median(r))) for f, r in ratios.items() if len(r) >= 2}
    every = [x for r in ratios.values() for x in r]
    out["*"] = min(1.12, max(0.85, median(every))) if every else 1.0
    return out


def _segments(words: list, styles: list) -> list[dict]:
    """The template's lines as the PDF holds them (a table cell's line is its own), with their place and type size."""
    by: dict = {}
    for i, w in enumerate(words):
        by.setdefault(w["line"], []).append(i)
    segs = []
    for key, ids in by.items():
        ids.sort(key=lambda i: words[i]["x0"])
        segs.append({"key": key, "ids": ids, "x0": words[ids[0]]["x0"], "x1": max(words[i]["x1"] for i in ids),
                     "y0": min(words[i]["y0"] for i in ids), "y1": max(words[i]["y1"] for i in ids),
                     "base": median(styles[i]["base"] for i in ids), "size": median(styles[i]["size"] for i in ids)})
    segs.sort(key=lambda s: (round(s["base"], 1), s["x0"]))
    return segs


def _paragraphs(segs: list, words: list, styles: list, pen: "_Pen") -> list[list[dict]]:
    """Lines that run on into the next one (same left edge, the next line's first word would not have fitted at the end of
    this one) are one paragraph."""
    col_right: dict = {}
    for s in segs:
        k = round(s["x0"] / 3)
        col_right[k] = max(col_right.get(k, 0), s["x1"])

    def right_of(s):
        return max(v for k, v in col_right.items() if abs(k * 3 - s["x0"]) <= 4)
    page_right = max(x["x1"] for x in segs)

    def row_right(s):
        """Where a line could have run to: the next thing beside it on its row, else the page's right margin."""
        beside = [t["x0"] for t in segs if t is not s and t["x0"] > s["x1"] and t["y1"] > s["y0"] + 1 and t["y0"] < s["y1"] - 1]
        return min(beside) - 6 if beside else page_right
    # the letter's ordinary line spacing (as a share of the type size): a wider gap starts a new paragraph or list item
    ratios = []
    for i, s in enumerate(segs):
        for t in segs[i + 1:]:
            gap = t["base"] - s["base"]
            if gap > 0.5 and abs(t["x0"] - s["x0"]) <= 2.5 and abs(t["size"] - s["size"]) <= 0.8:
                if gap < 2.2 * s["size"]:
                    ratios.append(gap / s["size"])
                break
    ratios.sort()
    usual = median(ratios[: max(1, len(ratios) // 2)]) if ratios else 1.5
    nxt: dict = {}
    taken: set = set()
    for i, s in enumerate(segs):
        for j in range(i + 1, len(segs)):
            t = segs[j]
            gap = t["base"] - s["base"]
            if gap <= 0.5:
                continue
            if gap > 1.9 * s["size"] or gap > usual * s["size"] * 1.12:
                break
            if j in taken or abs(t["x0"] - s["x0"]) > 2.5 or abs(t["size"] - s["size"]) > 0.8:
                continue
            first = words[t["ids"][0]]
            room = right_of(s) - s["x1"]
            if (first["x1"] - first["x0"]) + pen.width(" ", s["size"], styles[s["ids"][0]]) * 0.8 < room - 1.0:
                break                                    # its first word would have fitted here: a new paragraph
            if s["x1"] - s["x0"] < 0.6 * (row_right(s) - s["x0"]):
                break                                    # a short line ("Date: 22 May"), in a column of its own
            nxt[i] = j
            taken.add(j)
            break
    paras = []
    for i in range(len(segs)):
        if i in taken:
            continue
        chain, k = [segs[i]], i
        while k in nxt:
            k = nxt[k]
            chain.append(segs[k])
        paras.append(chain)
    return paras


def _reflow_page(page, page_layout: dict, items: list, value_of: Callable[[str], str], pen: "_Pen") -> None:
    import fitz
    words = page_layout["words"]
    if not words:
        return
    styles = _word_styles(page, words)
    try:
        _bold_by_ink(page, words, styles)
    except Exception:
        logger.info("offer letter: the weight of the template's fonts could not be read", exc_info=True)
    scale = _scales(words, styles, pen)
    page_right = max(w["x1"] for w in words)
    segs = _segments(words, styles)
    seg_of = {i: n for n, s in enumerate(segs) for i in s["ids"]}
    paras = _paragraphs(segs, words, styles, pen)
    para_of = {id(s): n for n, chain in enumerate(paras) for s in chain}

    # what each detail becomes: the words it covers are replaced by its value (with the punctuation glued to it)
    repl: dict = {}                                  # first word of a detail -> (text, style index)
    gone: set = set()                                # words that are replaced or removed
    for slot in items:
        printed = slot["sample"] if str(slot["sample"]).strip().startswith("[") else " ".join(w["t"] for w in slot.get("run") or []) or slot["sample"]
        value = _cased(_slot_value(slot, value_of), printed, slot["field"])
        if _same(value, slot["sample"]) or value.strip() == str(slot["sample"]).strip() \
                or (not value.strip() and str(slot["field"]).startswith(S.ASK)):
            continue                                 # unchanged, or still to be typed on the offer: its spot stays as it is
        run = [words.index(w) for w in slot.get("run") or [] if w in words]
        if not run:
            continue
        run = list(range(run[0], run[-1] + 1))           # "[Currency & Amount]": the "&" between is part of it
        trailing = _edges(words[run[-1]]["t"], str(slot["sample"]).split()[-1], True)
        text = ((slot.get("prefix") or "") + value + ("" if not value and not trailing.strip() else trailing)).strip()
        if not value.strip() and slot.get("label_only"):
            first_seg = segs[seg_of[run[0]]]
            gone |= set(first_seg["ids"])            # "CIN: [Number]" with nothing to print: the label goes too
            repl[run[0]] = ("", run[0], True)
        else:
            repl[run[0]] = (text if value.strip() else trailing.strip(), run[0], not value.strip())
        gone |= set(run)
    if not repl:
        return

    groups: dict = {}                                # paragraphs a detail runs across are set as one
    for first in repl:
        p = para_of[id(segs[seg_of[first]])]
        groups.setdefault(p, set()).add(p)
    for slot in items:
        run = [words.index(w) for w in slot.get("run") or [] if w in words]
        ps = sorted({para_of[id(segs[seg_of[i]])] for i in run})
        if len(ps) > 1 and run and run[0] in repl:
            merged = set().union(*[groups.get(p, {p}) for p in ps])
            for p in merged:
                groups[p] = merged
    seen: set = set()
    line_ratio = []
    for chain in paras:
        for a, b in zip(chain, chain[1:]):
            line_ratio.append((b["base"] - a["base"]) / max(1.0, a["size"]))
    default_pitch = median(line_ratio) if line_ratio else 1.4
    obstacles = [(s["x0"], s["y0"], s["x1"]) for s in segs]
    try:
        for d in page.get_drawings():
            r = d.get("rect")
            if r is not None and (r.height < 6 or r.width < 6):
                obstacles.append((r.x0, r.y0, r.x1))          # rules and borders: a line of text may not run into them
    except Exception:
        pass
    redact, writes = [], []
    for p in sorted(groups):
        members = sorted(groups[p])
        if tuple(members) in seen:
            continue
        seen.add(tuple(members))
        chain = [s for m in members for s in paras[m]]
        address = len(members) > 1
        _set_paragraph(chain, words, styles, repl, gone, scale, pen, page_right, segs, obstacles, default_pitch,
                       address, redact, writes, page.rect.width)
    if not writes and not redact:
        return
    for rect in redact:
        page.add_redact_annot(rect, fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    have: set = set()
    for x, y, text, size, st in writes:
        pen.write(page, x, y, text, size, st, have)


_SEPARATOR = re.compile(r"[|·•/–—-]")
_JOINERS = {"or", "and", "&"}


def _set_paragraph(chain, words, styles, repl, gone, scale, pen, page_right, segs, obstacles, default_pitch, address,
                   redact, writes, page_w) -> None:
    import fitz
    ids = [i for s in chain for i in s["ids"]]
    start = next((i for i in ids if i in repl or i in gone), None)
    if start is None:
        return
    first_seg = next(n for n, s in enumerate(chain) if start in s["ids"])
    seg0 = chain[first_seg]
    left = chain[-1]["x0"] if len(chain) > 1 else seg0["x0"]
    single = len(chain) == 1
    align = "left"
    if single and seg0["x0"] > page_w * 0.4 and page_right - seg0["x1"] < max(6.0, page_w * 0.012):
        align = "right"                                  # a line set flush right (a letterhead's address and contacts)
    elif single and seg0["x0"] > page_w * 0.15 and abs((seg0["x0"] + seg0["x1"]) / 2 - page_w / 2) < page_w * 0.015:
        align = "center"
    if align != "left":
        start = seg0["ids"][0]                           # the whole line is set again on its own alignment
    # where the paragraph may run to: its own right edge, else the page's, never into something beside it
    right = max(s["x1"] for s in chain) if len(chain) > 1 else page_right
    if len(chain) > 1:
        right = max(right, max(s["x1"] for s in segs if abs(s["x0"] - left) <= 2.5))
    for s in segs:
        if s in chain:
            continue
        if any(s["y1"] > c["y0"] + 1 and s["y0"] < c["y1"] - 1 for c in chain) and s["x0"] > seg0["x1"] - 1:
            right = min(right, s["x0"] - 6)
    if address:
        right = min(right, left + max(s["x1"] - s["x0"] for s in chain) * 1.2)
    justified = len(chain) > 2 and all(abs(s["x1"] - chain[0]["x1"]) < 1.5 for s in chain[:-1])

    # the words from the first change to the paragraph's end, the changed ones replaced by their values
    tokens = []                                          # (text, style, glued to the one before)
    k0 = ids.index(start)
    glued = set()                                        # punctuation that was glued to a value left empty
    for i in ids[k0:]:
        if i in repl:
            text, st, empty = repl[i]
            if empty:
                tokens.append((None, styles[st]))        # where the value would have been
                if text:
                    glued.add(len(tokens))
                    tokens.append((text, styles[st]))
                continue
            tokens += [(part, styles[st]) for part in text.split()]
            continue
        if i in gone:
            continue
        tokens.append((words[i]["t"], styles[i]))
    # a value left empty takes the joining word or separator beside it along ("[Website] | [E-mail]" → "hr@…", never
    # "| hr@…"; "at [E-mail] or [Phone]." → "at hr@….")
    for n, (text, _st) in enumerate(tokens):
        if text is not None:
            continue
        before = next((m for m in range(n - 1, -1, -1) if tokens[m][0] is not None), None)
        after = next((m for m in range(n + 1, len(tokens)) if tokens[m][0] is not None and m not in glued), None)
        if before is not None and (_SEPARATOR.fullmatch(tokens[before][0]) or tokens[before][0].lower() in _JOINERS):
            tokens[before] = (None, tokens[before][1])
        elif after is not None and (_SEPARATOR.fullmatch(tokens[after][0]) or tokens[after][0].lower() in _JOINERS):
            tokens[after] = (None, tokens[after][1])
    out = []
    for n, tok in enumerate(tokens):
        if tok[0] is None:
            continue
        if n in glued:                                   # its punctuation joins the word before it, or goes
            if out and tok[0] not in (",", ";", ":") or (out and out[-1][0][-1:].isalnum()):
                if out:
                    out[-1] = (out[-1][0] + tok[0], out[-1][1])
            continue
        out.append(tok)
    tokens = out
    sizes = [st["size"] for _t, st in tokens] or [seg0["size"]]
    pitch = (chain[1]["base"] - chain[0]["base"]) if len(chain) > 1 else median(sizes) * default_pitch
    x_first = words[start]["x0"] if align == "left" else seg0["x0"]
    if align != "left":
        # a line set flush right (or centred) grows to the left (to both sides): up to what is beside it on its row
        page_left = min(x["x0"] for x in segs)
        beside = [t["x1"] for t in segs if t is not seg0 and t["x1"] < seg0["x0"] and t["y1"] > seg0["y0"] - 3 and t["y0"] < seg0["y1"] + 3]
        free_left = (max(beside) + 12) if beside else page_left
        if align == "right":
            x_first = left = free_left
        else:
            half = min((seg0["x0"] + seg0["x1"]) / 2 - free_left, right - (seg0["x0"] + seg0["x1"]) / 2)
            x_first = left = (seg0["x0"] + seg0["x1"]) / 2 - half
            right = (seg0["x0"] + seg0["x1"]) / 2 + half

    # an address breaks between its parts ("12 Main Road, / Hyderabad 500001") rather than inside one
    units, cur_unit = [], []
    for tok in tokens:
        cur_unit.append(tok)
        if not address or tok[0].endswith(","):
            units.append(cur_unit)
            cur_unit = []
    if cur_unit:
        units.append(cur_unit)
    limit = right if align != "right" else seg0["x1"]

    def lay(shrink: float):
        lines, cur, x = [], [], x_first
        for unit in units:
            measured = []
            for text, st in unit:
                size = st["size"] * scale.get(st["font"], scale["*"]) * shrink
                measured.append((text, st, size, pen.width(text, size, st), pen.width(" ", size, st)))
            whole = sum(m[3] + m[4] for m in measured) - measured[-1][4]
            if cur and len(unit) > 1 and x + measured[0][4] + whole > limit + 0.5:
                lines.append(cur)                        # the whole part goes onto the next line
                cur, x = [], left
            for item in measured:
                space = item[4] if cur else 0.0
                if cur and x + space + item[3] > limit:
                    lines.append(cur)
                    cur, x, space = [], left, 0.0
                cur.append(item)
                x += space + item[3]
        if cur:
            lines.append(cur)
        return lines

    # room below: the paragraph's own lines from the first change, and any free space before what comes next
    own_lines = len(chain) - first_seg
    last = chain[-1]
    x_lo, x_hi = min(left, x_first), right
    below = [y0 for (ox0, y0, ox1) in obstacles if y0 > last["y1"] - 0.5 and ox1 > x_lo + 1 and ox0 < x_hi - 1]
    floor_y = min(below) if below else last["y1"] + pitch * 3
    extra = 0
    while last["base"] + pitch * (extra + 1) + seg0["size"] * 0.25 <= floor_y - 1:
        extra += 1
    shrink, lines = 1.0, lay(1.0)
    while len(lines) > own_lines + extra and shrink > 0.84:
        shrink *= 0.96
        lines = lay(shrink)

    # lines that come out exactly as the template has them are left alone (from the second line on)
    orig = [[words[i]["t"] for i in s["ids"]] for s in chain[first_seg:]]
    keep_from = None
    for n in range(1, min(len(lines), len(orig))):
        if len(lines) - n == len(orig) - n and all([t[0] for t in lines[m]] == orig[m] for m in range(n, len(lines))):
            keep_from = n
            break
    draw_lines = lines if keep_from is None else lines[:keep_from]
    touched = chain[first_seg:] if keep_from is None else chain[first_seg:first_seg + keep_from]
    for s in touched:
        for i in s["ids"]:
            if s is seg0 and ids.index(i) < k0 and i not in gone:
                continue
            w = words[i]
            h = w["y1"] - w["y0"]
            redact.append(fitz.Rect(w["x0"] + 0.4, w["y0"] + h * 0.3, w["x1"] - 0.4, w["y1"] - h * 0.3))
    for s in chain:                                      # words of a removed label beyond the paragraph's own lines
        if s in touched:
            continue
        for i in s["ids"]:
            if i in gone:
                w = words[i]
                h = w["y1"] - w["y0"]
                redact.append(fitz.Rect(w["x0"] + 0.4, w["y0"] + h * 0.3, w["x1"] - 0.4, w["y1"] - h * 0.3))
    for n, line in enumerate(draw_lines):
        y = (chain[first_seg + n]["base"] if first_seg + n < len(chain) else last["base"] + pitch * (first_seg + n - len(chain) + 1))
        width = sum(it[3] for it in line) + sum(it[4] for it in line[1:])
        x = x_first if n == 0 else left
        if align == "right":
            x = seg0["x1"] - width
        elif align == "center":
            x = (seg0["x0"] + seg0["x1"]) / 2 - width / 2
        # a justified paragraph stays justified (its last line is not stretched)
        stretch = max(0.0, (right - x - width) / (len(line) - 1)) if justified and n < len(lines) - 1 and len(line) > 1 else 0.0
        if stretch > seg0["size"] * 0.5:                 # a long word went to the next line: no wide gaps between the words
            stretch = 0.0
        for m, (text, st, size, w, _space) in enumerate(line):
            writes.append((x, y, text, size, st))
            if m + 1 < len(line):
                x += w + line[m + 1][4] + stretch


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


def html_of(images: list, title: str, alt: str = "Offer letter page") -> str:
    import html as _html
    pages = []
    for im in images:
        small = im if im.width <= 1240 else im.resize((1240, int(im.height * 1240 / im.width)))
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=82)
        uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        pages.append(f'<img src="{uri}" alt="{_html.escape(alt)}" style="display:block;width:100%;height:auto;margin:0 0 16px;'
                     'box-shadow:0 4px 18px rgba(15,23,42,.12);background:#fff;">')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_html.escape(title)}</title></head><body><div style="margin:-8px;padding:16px;background:#EEF1F4;min-height:100vh;">'
            f'<div style="max-width:820px;margin:0 auto;">{"".join(pages)}</div></div></body></html>')


def render(kind: str, data: bytes, layout: dict, mappings: list[dict], value_of: Callable[[str], str],
           title: str = "Offer letter", logo: Optional[bytes] = None, org_name: str = "",
           spot_fields: Optional[dict] = None, marks: Optional[list] = None) -> tuple[bytes, str]:
    """(PDF, HTML) of the template with every confirmed detail replaced by `value_of(field)` and its logo by `logo`.
    `marks`: the list value_of notes what is still missing in; those are highlighted."""
    if kind == "image":
        images = render_image(data, layout, mappings, value_of, logo, org_name, spot_fields, marks)
        return highlight_missing(_images_to_pdf(images, title), marks), html_of(images, title)
    pdf = highlight_missing(render_pdf_template(data, layout, mappings, value_of, logo, org_name, spot_fields), marks)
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


def _whole(text: str, needle: str) -> int:
    """Where `needle` stands in `text` as words of its own (never "to" inside "photographs" or "Anu" in "annual"), or -1."""
    low, want, at = text.lower(), needle.lower(), -1
    if not want:
        return -1
    while True:
        at = low.find(want, at + 1)
        if at < 0:
            return -1
        end = at + len(want)
        if not (at and want[0].isalnum() and low[at - 1].isalnum()) and not (
                end < len(low) and want[-1].isalnum() and low[end].isalnum()):
            return at


def _replace_in_paragraph(p, needle: str, value) -> bool:
    """Replace `needle` in a Word paragraph, keeping the formatting of the run it starts in. True when something changed.
    `value` is the text, or a function (text before, text after, the text itself) -> (text, characters before it to replace as well)."""
    changed = False
    for _ in range(20):
        runs = p.runs
        full = "".join(r.text for r in runs)
        at = _whole(full, needle)
        if at < 0:
            break
        end, pos, first = at + len(needle), 0, True
        new = value
        if callable(value):
            new, eaten = value(full[:at], full[end:], full[at:end])
            at -= eaten
        if new.endswith(".") and full[end:end + 1] == ".":
            new = new[:-1]                             # "… at Acme Pvt. Ltd." ends the sentence: one full stop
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
        if _whole(new, needle) >= 0:                   # never loop on a value that contains what it replaces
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


def fill_spots(doc, mappings: list[dict], value_of: Callable[[str], str], found: Optional[list] = None,
               spot_fields: Optional[dict] = None) -> None:
    """Fill every bracketed spot and every empty labelled table cell of a Word letter from its place in it
    (offer_letter_spots). A table row for a part of the pay the offer does not have, or a probation of 0, is left out.
    With `found` (a list) nothing is changed: each spot is listed as {label, own, field, component, dropped}; "dropped" when
    its whole line goes with it, so nothing is left blank."""
    from app.modules.hr import onboarding_docx_master as M
    from app.modules.hr.offer_letter_template import BLANK, PLACEHOLDER
    mapped = {str(m["text"]).strip().lower(): m["field"] for m in mappings
              if m.get("field") and not m.get("auto") and m["field"] != "__remove__" and m.get("text")}

    def writer(field):
        return lambda before, after, _own="": S.written(field, before, after, value_of) if field else ("", 0)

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
                for s in spots:
                    if s["needle"] and not s["component"]:
                        s["key"] = S.spot_key(s["own"], label, "")
                        s["snippet"] = f"{label}: [{s['own']}]"
                        at = (cell.text or "").find(s["needle"])
                        s["line"] = (f"{label}: {cell.text[:at]}", s["needle"], cell.text[at + len(s["needle"]):])
                        s["field"] = (spot_fields or {}).get(s["key"]) or s["field"] or S.ASK + s["key"]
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
        if found is None and len(rows) > 1 and len(table.rows) == 1:
            table._tbl.getparent().remove(table._tbl)    # every row was left out: no heading over nothing

    everything = list(M._paragraphs(doc))
    texts = ["".join(r.text for r in p.runs) if p.runs else (p.text or "") for p in everything]     # as the template has them
    for n, p in enumerate(everything):
        text = texts[n]
        emptied = False
        for m in list(PLACEHOLDER.finditer(text)):
            own, before = next(g for g in m.groups() if g), text[: m.start()]
            field = S.resolve(own, before, "", mapped.get(m.group(0).lower(), ""), texts[max(0, n - 8): n])
            key = S.spot_key(own, before, text[m.end():])
            field = (spot_fields or {}).get(key) or field or S.ASK + key
            if found is not None:
                if not any(p._p is x for x in listed):
                    found.append({"key": key, "snippet": S.snippet(own, before, text[m.end():]),
                                  "line": (before, m.group(0), text[m.end():]),
                                  "label": S.context_label(before) or own, "needle": m.group(0), "own": own, "field": field,
                                  "component": False, "dropped": bool(_BARE_LABEL.match(text.replace(m.group(0), "")))})
                continue
            emptied = emptied or not (field and value_of(field))
            if field == "offer.benefits_summary" and text.strip() == m.group(0) and _is_bullet(p):
                _bullet_each(p, S.list_items(value_of(field)))        # "• [Benefits]": one of the letter's own bullets each
                break
            _replace_in_paragraph(p, m.group(0), writer(field))
        if found is None:
            _drop_if_bare_label(p, emptied)


def _is_bullet(p) -> bool:
    ppr = p._p.pPr
    return bool((ppr is not None and ppr.numPr is not None) or str(getattr(p.style, "name", "") or "").lower().startswith("list"))


def _bullet_each(p, items: list[str]) -> None:
    """The bullet `p` written once per item, each in its formatting."""
    from copy import deepcopy

    from docx.text.paragraph import Paragraph
    from app.modules.hr import onboarding_docx_master as M
    last = p
    for item in items[1:]:
        el = deepcopy(p._p)
        last._p.addnext(el)
        last = Paragraph(el, p._parent)
        M._set_text(last, item)
    M._set_text(p, items[0] if items else "")


def docx_spots(data: bytes, mappings: list[dict], spot_fields: Optional[dict] = None) -> list[dict]:
    """The spots of a Word letter, each with the detail that fills it ("ask:<key>" = typed on each offer)."""
    import docx
    found: list = []
    fill_spots(docx.Document(io.BytesIO(data)), mappings, lambda _k: "", found, spot_fields)
    return found


def render_docx(data: bytes, mappings: list[dict], value_of: Callable[[str], str], logo: Optional[bytes] = None,
                org_name: str = "", replace_logos: bool = True, spot_fields: Optional[dict] = None) -> bytes:
    """The Word file with every confirmed detail replaced by its value (formatting, header, footer and images kept) and its
    logo replaced by the organisation's."""
    import docx
    from app.modules.hr import onboarding_docx_master as M
    doc = docx.Document(io.BytesIO(data))
    if replace_logos:
        from app.modules.hr import offer_letter_company as C
        try:
            C.replace_docx_logos(doc, logo, org_name)
        except Exception:
            logger.warning("offer letter: the Word sample's logo could not be replaced", exc_info=True)
    kept_elements = list(M._paragraphs(doc))             # held, so that an id stays one paragraph's
    as_uploaded = {id(p._p): "".join(r.text for r in p.runs) for p in kept_elements}
    fill_spots(doc, mappings, value_of, spot_fields=spot_fields)   # bracketed spots and empty labelled cells, from their place
    paragraphs = list(M._paragraphs(doc))
    # every detail is first marked, then written: a value is never replaced again by a shorter detail inside it
    # ("Zoiko Industries Pvt. Ltd." → the organisation's name, which may itself contain the sample's short name "Zoiko")
    marks: dict = {}

    def mark(text: str) -> str:
        key = f"\ue000{len(marks)}\ue001"
        marks[key] = text
        return key
    ordered = sorted([m for m in mappings if m.get("field") and m.get("field") != "__remove__" and str(m.get("text") or "").strip()],
                     key=lambda m: len(str(m["text"])), reverse=True)
    from app.modules.hr.offer_letter_template import _HAND, under_acceptance
    for m in ordered:
        needle, value = " ".join(str(m["text"]).split()), value_of(m["field"]) or ""
        if _same(value, needle):                         # unchanged, but kept from a shorter detail inside it
            for p in paragraphs:
                _replace_in_paragraph(p, needle, mark(value or needle))
            continue
        hit = False
        blank_line = str(m["field"]).startswith("keep|")

        def written(before, after, own, f=m["field"], n=needle):
            text, eaten = S.written(f, before, after, value_of)
            return mark(_cased(text, own if not n.startswith("[") else n, f)), eaten      # in capitals where the letter has it so
        for n, p in enumerate(paragraphs):
            if blank_line and (_HAND.search(p.text or "") or under_acceptance([q.text for q in paragraphs[max(0, n - 6): n]])):
                continue                                 # "Date: ____" beside a signature is the signer's own to fill
            if _replace_in_paragraph(p, needle, mark(value) if blank_line else written):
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
                M._set_text(paragraphs[i], mark(value))
                for extra in paragraphs[i + 1:j]:
                    el = extra._element
                    if el.getparent() is not None:
                        el.getparent().remove(el)
                break
    for p in list(M._paragraphs(doc)):                   # the marks become the values
        text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
        for key in [k for k in marks if k in text]:
            _replace_in_paragraph(p, key, marks[key])
    _complete_leftovers(doc, value_of)
    legal = str(value_of("employer.legal_name") or "").strip()
    for p in list(M._paragraphs(doc)):
        _tidy(p, "".join(r.text for r in p.runs) if p.runs else "", as_uploaded.get(id(p._p), ""), legal)
    for p in list(M._paragraphs(doc)):                   # what is still missing gets its brackets back
        for r in p.runs:
            if _OPEN in r.text or _CLOSE in r.text:
                r.text = r.text.replace(_OPEN, "[").replace(_CLOSE, "]")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


_DANGLING = (                                             # what a detail left empty would leave behind, and what is written instead
    (re.compile(r",(\s*,)+"), ","), (re.compile(r"\(\s*\)"), ""), (re.compile(r"(?:^|(?<=\t)) *[|•·] *| *[|•·] *(?=\t|$)"), ""),
    (re.compile(r"\s+(?:or|and)\s*(?=[.,;](?:\s|$))"), ""),
    (re.compile(r"([|•·])(\s*[|•·])+"), r"\1"), (re.compile(r"(?<=\S) {2,}(?=\S)"), " "), (re.compile(r"(?<=\w) +(?=[,.;](?:\s|$))"), ""))


def _tidy(p, text: str, before: str, legal: str) -> None:
    """A filled line without what an empty detail leaves behind ("Address |", "Anita Rao, , starting"), and without the
    company's name twice ("Google [Legal Entity Name]"). Lines nothing was filled in are left as they are."""
    if not text.strip() or text == before:
        return
    if legal:
        for m in reversed(list(re.finditer(re.escape(legal) + r"\s+(?=" + re.escape(legal) + r")", text, re.I))):
            _cut(p, m.start(), m.end(), "")
    for pattern, new in _DANGLING:
        if pattern.search(before) or not before:             # the letter's own way of writing
            continue
        text = "".join(r.text for r in p.runs)
        for m in reversed(list(pattern.finditer(text))):
            _cut(p, m.start(), m.end(), m.expand(new))


def _cut(p, start: int, end: int, new: str) -> None:
    """Replace the characters start..end of a paragraph, whatever runs they are in."""
    pos, first = 0, True
    for r in p.runs:
        t = r.text
        a, b = pos, pos + len(t)
        pos = b
        if b <= start or a >= end:
            continue
        r.text = t[: max(0, start - a)] + (new if first else "") + (t[end - a:] if end < b else "")
        first = False


_OPEN, _CLOSE = "\ue002", "\ue003"        # the brackets of a missing detail while the letter's other spots are filled


def _complete_leftovers(doc, value_of: Callable[[str], str], token_value: Optional[Callable[[str], Optional[str]]] = None) -> None:
    """Whatever fill-in spot is still in the Word document (not confirmed, kept as written, in a header or footer) is
    filled from the detail its label names, or removed: a document never prints "[Job Title]", "{{x}}" or a bare
    "Date: ______". Signing lines ("Signature: ______") are left to write on. `value_of` takes the label's field
    (offer-letter names, see offer_letter_template.field_for_label); `token_value` a {{token}} left in the file."""
    from app.modules.hr import onboarding_docx_master as M
    from app.modules.hr.offer_letter_template import PLACEHOLDER, _blank_lines, field_for_label, under_acceptance
    token = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
    everything = list(M._paragraphs(doc))
    for n, p in enumerate(everything):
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
        by_hand = under_acceptance([q.text for q in everything[max(0, n - 6): n]])
        for whole, label, field in [] if by_hand else _blank_lines(text):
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


def _alone(p) -> bool:
    """Is this now empty line one that can go (no picture in it, and not the only line of a table cell)?"""
    el = p._element
    if any(x.tag.rsplit("}", 1)[-1] in ("drawing", "pict", "sectPr", "br") for x in el.iter()):
        return False
    parent = el.getparent()
    return parent is not None and (parent.tag.rsplit("}", 1)[-1] == "body" or sum(1 for c in parent if c.tag == el.tag) > 1)


def _drop_if_bare_label(p, emptied: bool) -> None:
    """"Address:" left with nothing after it (the candidate has no address): the line goes, not a bare label."""
    text = "".join(r.text for r in p.runs) if p.runs else (p.text or "")
    if emptied and (_BARE_LABEL.match(text) or (not text.strip() and _alone(p))):
        el = p._element
        if el.getparent() is not None:
            el.getparent().remove(el)


def render_word(data: bytes, mappings: list[dict], value_of: Callable[[str], str], title: str = "Offer letter",
                logo: Optional[bytes] = None, org_name: str = "", spot_fields: Optional[dict] = None,
                marks: Optional[list] = None) -> Optional[tuple]:
    """(PDF, HTML) of a Word template filled with the details, or None when no converter is available. `marks`: the list
    value_of notes what is still missing in ("[Working Days and Timings]"); those are kept and highlighted."""
    def guarded(key):                                    # its brackets are set aside: the leftovers check removes any "[…]"
        value = value_of(key)
        for mark in set(marks or []):
            if value and value.endswith(mark):
                return value[: -len(mark)] + _OPEN + mark[1:-1] + _CLOSE
        return value
    pdf = docx_to_pdf(render_docx(data, mappings, guarded if marks is not None else value_of, logo, org_name, spot_fields=spot_fields))
    if not pdf:
        return None
    pdf = highlight_missing(pdf, marks)
    return pdf, html_of(_pdf_page_images(pdf), title)
