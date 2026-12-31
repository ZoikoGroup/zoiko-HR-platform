"""Where the signatures go on an organisation's own offer letter (its uploaded design).

An offer letter drawn on the organisation's design (offer_letter_template._render_kept) is prepared for signing here:

* the candidate's signature spot: the letter's own acceptance line ("Signature: ______", "Accepted by", "Candidate's
  signature"). A sentence that only mentions signing ("Please sign and return a copy of this letter") is never a spot.
  A letter without such a line gets a short "Accepted and agreed" block under its last line of text (on a new page only
  when the page is full), so the candidate's signature is always on the letter itself, in one place;
* the employer's signature spot: the signer's block (the space between "Sincerely," and the signatory's name) or an
  "Authorised signatory" / "Authorized representative" line, its caption beside it or under it. When the letter has one, the authorised signatory's signature (Onboarding Settings ›
  Offer package) is printed there before the letter is sent: an offer letter with a signing block for the company is
  never sent unsigned by the company.

The spots are the named destinations renderer.stamp_signatures looks for, so the candidate's signature is stamped on its
line when they sign (and the separate signature page is left out: see signing._finalize).
"""
from __future__ import annotations

import io
import logging
import re
from typing import Optional

logger = logging.getLogger("zoiko.offer_letter.signing")

_SIGN = re.compile(r"\b(signature|signed|signatory|sign here|sign)\b", re.I)
_EMPLOYER = re.compile(r"\b(employer|authori[sz]ed|on behalf|for and on|company|director|hr manager|head of|for\s+[A-Z])",
                       re.I)
_PERSON = re.compile(r"\b(employee|candidate|accept\w*|agreed|acknowledg\w*|new hire|intern|i,|my)\b", re.I)
_CLOSING = re.compile(r"^\s*(yours\s+(sincerely|faithfully|truly)|sincerely|best\s+regards|kind\s+regards|warm\s+regards|"
                      r"regards|with\s+best\s+wishes|best\s+wishes|thank\s+you|thanks|respectfully|cordially)\b[\s,.!]*$", re.I)
_DATE = re.compile(r"\bdate\b", re.I)
_LABEL_MAX_WORDS = 7
FOOTER_SHARE = 0.88             # text below this share of the page height is the design's footer
SIGN_BOX_W = 150.0              # points: the widest a signature is drawn
SIGN_BOX_H = 42.0               # … and the tallest
MIN_GAP = 24.0                  # points free between the closing and the signer's name to sign there


# "Name: ________" (or "Full name:", "Candidate's name") with nothing after it
_BLANK_NAME = re.compile(r"^\s*(?:(?:full|candidate|employee|print(?:ed)?)(?:['’]s)?\s+)*name(?:\s+of\s+(?:the\s+)?(?:candidate|employee))?"
                         r"\s*[:\-–]?[\s_.…]*$", re.I)
DATE_W = 105.0                  # points: "28 September 2026" as it is stamped
CLEAR_H = 26.0                  # points: a signature lower than this is hard to read


_COMPANY = r"(?:authori[sz]ed|company|employer|organi[sz]ation|management|hr|human\s+resources)(?:['’]s)?"
# a caption that names who signs for the company: "Authorized representative", "Employer signature", "Authorised by", "For the Company"
_COMPANY_CAPTION = re.compile(
    rf"^(?:(?:for\s+)?(?:the\s+)?{_COMPANY}(?:\s+{_COMPANY})?\s+(?:representative|signatory|signature|officer|official|person)"
    rf"|(?:signature|signed)\s+(?:of|by|for)\s+(?:the\s+)?{_COMPANY}(?:\s+(?:representative|signatory|officer|person))?"
    rf"|authori[sz]ed\s+by|for\s+(?:and\s+on\s+behalf\s+of\s+)?the\s+(?:company|employer|organi[sz]ation))"
    rf"(?:\s*(?:and|&|/|,|with)\s*(?:signature|stamp|seal|name|title|designation|date))*$", re.I)
_CANDIDATE_CAPTION = re.compile(
    r"^(?:(?:the\s+)?(?:candidate|employee|new\s+hire|intern|applicant)(?:['’]s)?\s+(?:signature|sign)"
    r"|(?:signature|signed)\s+(?:of|by)\s+(?:the\s+)?(?:candidate|employee|new\s+hire|intern|applicant))$", re.I)


def _caption(text: str) -> str:
    """A caption without its line and the "Date" printed next to it: "Authorized representative   Date" → "Authorized representative"."""
    t = " ".join(re.sub(r"[_.…]{3,}", " ", str(text or "")).split()).rstrip(" :*")
    return re.sub(r"\s+date\s*:?$", "", t, flags=re.I).rstrip(" :*")


def is_company_caption(text: str) -> bool:
    return bool(_COMPANY_CAPTION.match(_caption(text)))


def _lines(page) -> list:
    """[(fitz.Rect, text)] of a page's visual lines, top to bottom."""
    import fitz
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            text = "".join(sp["text"] for sp in ln["spans"])
            if text.strip():
                out.append((fitz.Rect(ln["bbox"]), text))
    out.sort(key=lambda t: (round(t[0].y0), t[0].x0))
    merged: list = []
    for rect, text in out:                         # spans of one line that PyMuPDF returns as separate lines
        if merged and abs(merged[-1][0].y0 - rect.y0) < 2 and abs(merged[-1][0].y1 - rect.y1) < 2:
            r0, t0 = merged[-1]
            merged[-1] = (r0 | rect, f"{t0} {text}" if rect.x0 > r0.x0 else f"{text} {t0}")
        else:
            merged.append((rect, text))
    return merged


def is_signing_line(text: str) -> bool:
    """A line that is a place to sign ("Signature: ____", "Candidate's signature", "Signed by:"), not a sentence that only
    mentions signing ("Please sign and return a copy of this letter by 28 February")."""
    t = " ".join(text.split())
    if not _SIGN.search(t):
        return False
    if "___" in t or "...." in t:
        return True
    words = re.findall(r"[A-Za-z']+", t)
    return len(words) <= _LABEL_MAX_WORDS and not t.rstrip().endswith(".")


def _party(lines: list, i: int) -> str:
    near = " ".join(t for _r, t in lines[max(0, i - 1): i + 1])
    context = " ".join(t for _r, t in lines[max(0, i - 3): i + 1])
    if _PERSON.search(near):
        return "candidate"
    return "employer" if _EMPLOYER.search(context) else "candidate"


def _same(a: str, b: str) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


def _room_beside(page, lines: list, rect, blank_right: float, free: float) -> Optional[tuple]:
    """(x, bottom, height) right of a signature line squeezed between two others ("Name:" above, "Date:" below), where a
    signature can be drawn large enough to read (HR Admin BUG-12). None when the line itself has room, or nothing is free."""
    if free >= CLEAR_H:
        return None
    x = blank_right + 8
    if page.rect.x1 - 36 - x < 90:
        return None
    others = [r for r, _t in lines if r is not rect and r.x1 > x and r.x0 < x + SIGN_BOX_W]
    if rect.x1 > x + 1:                                    # more on this line (a "Date:" next to the signature)
        return None
    top = max([r.y1 for r in others if r.y1 <= rect.y0 + 2] + [rect.y1 - 34])
    bottom = min([r.y0 for r in others if r.y0 >= rect.y1 - 2] + [rect.y1 + 8])
    height = bottom - top
    return (x, bottom, height) if height >= CLEAR_H else None


def _blank_name(page, lines: list, i: int) -> Optional[tuple]:
    """(x, baseline, size) of the empty "Name:" line next to the candidate's signature line lines[i]."""
    import fitz
    for j in sorted((k for k in range(max(0, i - 3), min(len(lines), i + 4)) if k != i), key=lambda k: abs(k - i)):
        rect, text = lines[j]
        if not _BLANK_NAME.match(" ".join(text.split())) or not re.search(r"[:_]", text):
            continue
        between = lines[min(i, j) + 1: max(i, j)]
        if any(_CLOSING.match(t) or _EMPLOYER.search(t) for _r, t in between):
            continue
        clip = fitz.Rect(page.rect.x0, rect.y0 - 1, page.rect.x1, rect.y1 + 1)
        label = page.search_for("name", clip=clip)
        if not label:
            continue
        blanks = [r.x0 for r in page.search_for("___", clip=clip) if r.x0 >= label[0].x1 - 1]
        size = min(max((rect.y1 - rect.y0) * 0.72, 7.5), 12)
        return (min(blanks) if blanks else label[0].x1 + 6) + 2, rect.y1 - (rect.y1 - rect.y0) * 0.24, size
    return None


def _write_name(page, spot: tuple, name: str) -> float:
    """The candidate's name on their "Name:" line, printed before the letter is sent (they confirm it by signing), or the date beside
    the company's signature. Returns where it ends."""
    import fitz
    x, y, size = spot
    room = page.rect.x1 - 30 - x
    font, kw = fitz.Font("helv"), {"fontname": "helv"}
    if any(ord(c) > 255 for c in name):
        from app.modules.doc_templates.renderer import FONT_DIR
        deva = any("\u0900" <= c <= "\u097f" for c in name)
        path = str(FONT_DIR / ("NotoSansDevanagari-Regular.ttf" if deva else "NotoSans-Regular.ttf"))
        font, kw = fitz.Font(fontfile=path), {"fontname": "zname", "fontfile": path}
    while size > 6 and font.text_length(name, fontsize=size) > room:
        size -= 0.5
    page.insert_text((x, y), name, fontsize=size, color=(0.06, 0.16, 0.26), **kw)
    return x + font.text_length(name, fontsize=size)


def find_spots(pdf: bytes, signer_name: str = "") -> dict:
    """{"candidate": (page, x, y_line_bottom, free_above, date_spot|None) | None, "employer": (page, rect_of_space) | None}.

    The employer's space is a fitz.Rect where its signature is drawn; the candidate's is the start of their line."""
    import fitz
    doc = fitz.open("pdf", pdf)
    spots: dict = {"candidate": None, "employer": None, "name": None, "beside": False, "employer_date": None}
    try:
        for page_no, page in enumerate(doc):
            _over_captions(page, page_no, spots, signer_name)
        for page_no, page in enumerate(doc):
            lines = _lines(page)
            for i, (rect, text) in enumerate(lines):
                company = is_company_caption(text)
                if not company and not is_signing_line(text):
                    continue
                party = "employer" if company else _party(lines, i)
                if spots[party] is not None:
                    continue
                label = _SIGN.search(text) or re.search(r"\w+$", _caption(text))
                clip = fitz.Rect(page.rect.x0, rect.y0 - 1, page.rect.x1, rect.y1 + 1)
                hits = page.search_for(label.group(0), clip=clip)
                label_end = max((r.x1 for r in hits), default=rect.x0)
                blanks = [r.x0 for r in page.search_for("___", clip=clip) if r.x0 >= label_end - 1]
                x = min(blanks) if blanks else label_end + 6
                above = [r.y1 for r, _t in lines if r.y1 <= rect.y0 + 0.5 and r.x1 > x and r.x0 < x + SIGN_BOX_W]
                free = rect.y0 - (max(above) if above else rect.y0 - 60) + (rect.y1 - rect.y0) * 0.75
                date_spot = None
                for rect2, text2 in lines[i: i + 3]:
                    if rect2 is not rect and _SIGN.search(text2):
                        break
                    if _DATE.search(text2):
                        clip2 = fitz.Rect(page.rect.x0, rect2.y0 - 1, page.rect.x1, rect2.y1 + 1)
                        ds = [r for r in page.search_for("Date", clip=clip2) if rect2 is not rect or r.x0 > x]
                        if ds:
                            dblank = [r.x0 for r in page.search_for("___", clip=clip2) if r.x0 >= ds[0].x1 - 1]
                            date_spot = (page_no, min(dblank) if dblank else ds[0].x1 + 6, rect2.y1)
                            if party == "employer" and re.search(r"\d", text2[_DATE.search(text2).end():]):
                                date_spot = None           # it already has one
                            break
                if party == "employer":
                    top = rect.y1 - min(max(free, 14.0), SIGN_BOX_H)
                    spots["employer"] = (page_no, fitz.Rect(x, top, x + SIGN_BOX_W, rect.y1 - 1))
                    spots["employer_date"] = date_spot and (*date_spot[:2], date_spot[2] - (rect.y1 - rect.y0) * 0.24)
                    continue
                blank_right = max([r.x1 for r in page.search_for("_", clip=clip) if r.x0 >= label_end - 1] + [x + 60])
                beside = _room_beside(page, lines, rect, blank_right, free)
                spots["beside"] = bool(beside)
                if beside:
                    spots["candidate"] = (page_no, beside[0], beside[1], beside[2], date_spot)
                else:
                    spots["candidate"] = (page_no, x, rect.y1, max(free, 12.0), date_spot)
                name_spot = _blank_name(page, lines, i)
                spots["name"] = (page_no, *name_spot) if name_spot else None
            if spots["employer"] is None and signer_name:
                # the signer's block: "Sincerely," … (space) … the signatory's name
                for i, (rect, text) in enumerate(lines):
                    if not _same(text, signer_name) or i == 0:
                        continue
                    closing = next(((r, t) for r, t in reversed(lines[max(0, i - 3): i]) if _CLOSING.match(t) or _for_company(t)), None)
                    if closing is None:
                        continue
                    gap_top = closing[0].y1 + 1
                    if rect.y0 - gap_top >= MIN_GAP:     # room between "Sincerely," and the name: the signature goes there
                        top = max(gap_top, rect.y0 - SIGN_BOX_H)
                        spots["employer"] = (page_no, fitz.Rect(rect.x0, top, rect.x0 + SIGN_BOX_W, rect.y0 - 0.5))
                    else:                                # no room: beside the signing block, never over its text
                        block = [r for r, _t in lines[max(0, i - 3): i + 2] if r.y0 >= closing[0].y0 - 0.5]
                        right = max(r.x1 for r in block) + 18
                        width = min(SIGN_BOX_W, page.rect.width - 40 - right)
                        bottom = max(r.y1 for r in block)
                        spots["employer"] = (page_no, fitz.Rect(right, max(closing[0].y0, bottom - SIGN_BOX_H),
                                                                right + max(width, 60), bottom))
                    break
            if spots["employer"] is None or spots["candidate"] is None:
                _under_headings(page, page_no, spots)
    finally:
        doc.close()
    return spots


_FOR = re.compile(r"^\s*for\s+(?:and on behalf of\s+)?\S.{1,90}?:?\s*$", re.I)
_ACCEPTANCE = re.compile(r"^\s*(?:(?:candidate|employee)(?:['’]s)?\s+)?(?:acceptance|accepted(?:\s+(?:by|and agreed))?)\s*:?\s*$", re.I)


def _for_company(text: str) -> bool:
    """"For Kestrel Cloud Systems Pvt. Ltd.," above the signer's name (never the middle of a sentence)."""
    t = " ".join(str(text or "").split())
    return t.startswith("For ") and bool(_FOR.match(t)) and len(t.split()) <= 12


def _heads(text: str) -> Optional[str]:
    """Whose signing block a short line starts: "For Kestrel Cloud Systems Pvt. Ltd.:" or "Candidate Acceptance:"."""
    t = " ".join(str(text or "").split())
    if _ACCEPTANCE.match(t):
        return "candidate"
    return "employer" if t.endswith(":") and _FOR.match(t) and len(t.split()) <= 12 else None


def _rules(page) -> list:
    """The lines to write on of a page, as fitz.Rects: drawn ones (not the borders of a table) and rows of underscores."""
    import fitz
    drawn, upright = [], []
    for d in page.get_drawings():
        for it in d["items"]:
            r = it[1] if it[0] == "re" else fitz.Rect(it[1], it[2]).normalize() if it[0] == "l" else None
            if r is None:
                continue
            if r.y1 - r.y0 <= 2 and 60 <= r.x1 - r.x0 <= page.rect.width * 0.55:
                drawn.append(fitz.Rect(r))
            elif r.x1 - r.x0 <= 2 and r.y1 - r.y0 > 6:
                upright.append(r)
            elif it[0] == "re":                            # a box: its sides are borders
                upright += [fitz.Rect(r.x0, r.y0, r.x0, r.y1), fitz.Rect(r.x1, r.y0, r.x1, r.y1)]
    drawn = [r for r in drawn if not any(u.y0 - 2 <= r.y0 <= u.y1 + 2 and min(abs(u.x0 - r.x0), abs(u.x0 - r.x1)) < 3 for u in upright)]
    typed = [fitz.Rect(w[0], w[3] - 1, w[2], w[3]) for w in page.get_text("words") if re.fullmatch(r"_{8,}", w[4])]
    return sorted(drawn + typed, key=lambda r: (round(r.y0), r.x0))


def _over_captions(page, page_no: int, spots: dict, signer_name: str = "") -> None:
    """Signing lines with their caption under them, often a date line beside them:

        ____________________      ____________________
        Authorized representative Date
    """
    import fitz
    words = [(fitz.Rect(w[:4]), w[4]) for w in page.get_text("words") if not re.fullmatch(r"[_.…]+", w[4])]
    found = []
    for rule in _rules(page):
        if any(r.y0 < rule.y0 < r.y1 + 2 and rule.x0 - 30 < r.x1 <= rule.x0 + 3 for r, _t in words):
            continue                                       # "Name: ______": the line belongs to the words before it
        under = [(r, t) for r, t in words if -3 <= r.y0 - rule.y1 <= 20 and rule.x0 - 6 <= (r.x0 + r.x1) / 2 <= rule.x1 + 6]
        if not under:
            continue
        top = min(r.y0 for r, _t in under)
        text = " ".join(t for r, t in sorted(under, key=lambda x: x[0].x0) if r.y0 - top < 4)
        above = [r.y1 for r, _t in words if r.y1 <= rule.y0 + 1 and r.x1 > rule.x0 and r.x0 < rule.x0 + SIGN_BOX_W]
        found.append((rule, text, rule.y0 - (max(above) if above else max(rule.y0 - 60, 0))))
    for rule, text, free in found:
        party = "employer" if is_company_caption(text) or (signer_name and _same(text, signer_name)) else \
            "candidate" if _CANDIDATE_CAPTION.match(_caption(text)) else None
        if party is None or spots[party] is not None or free < 10:
            continue
        day = next((r for r, t, _f in found if abs(r.y0 - rule.y0) < 6 and r.x0 > rule.x0 and re.fullmatch(r"(?i)date(?: signed)?:?", t.strip())
                    and not any(r.x0 - 2 < w.x0 < r.x1 and -14 < w.y1 - r.y0 < 4 for w, _t in words)), None)        # not dated yet
        if party == "employer":                            # a little over the line, as people sign: larger where lines stand close
            spots[party] = (page_no, fitz.Rect(rule.x0 + 2, rule.y0 - min(free - 1, SIGN_BOX_H), rule.x0 + 2 + SIGN_BOX_W, rule.y0 + 3))
            spots["employer_date"] = (page_no, day.x0 + 2, day.y0 - 2) if day is not None else None
            continue
        spots[party] = (page_no, rule.x0 + 2, rule.y0, free, (page_no, day.x0 + 2, day.y0) if day is not None else None)
        lines = _lines(page)
        at = next((i for i, (r, t) in enumerate(lines) if r.y0 >= rule.y0 - 3 and _SIGN.search(t)), None)
        name = _blank_name(page, lines, at) if at is not None else None
        spots["name"] = (page_no, *name) if name else None


def _under_headings(page, page_no: int, spots: dict) -> None:
    """Signing blocks no word calls a signature, often side by side: a heading, a line (or room) to sign, the name below."""
    import fitz
    lines = [(fitz.Rect(ln["bbox"]), "".join(s["text"] for s in ln["spans"])) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])]
    lines = [(r, t) for r, t in lines if t.strip()]
    rules = []
    for d in page.get_drawings():
        for it in d["items"]:
            r = it[1] if it[0] == "re" else fitz.Rect(it[1], it[2]).normalize() if it[0] == "l" else None
            if r is not None and r.y1 - r.y0 <= 2 and 60 <= r.x1 - r.x0 <= page.rect.width * 0.55:
                rules.append(r)
    for head, text in sorted(lines, key=lambda t: (t[0].y0, t[0].x0)):
        party = _heads(text)
        if party is None or spots[party] is not None:
            continue
        below = [(r, t) for r, t in lines if r.y0 >= head.y1 - 1 and r.x0 < head.x0 + SIGN_BOX_W and r.x1 > head.x0 - 4]
        name = min(below, key=lambda x: x[0].y0, default=None)
        rule = min((r for r in rules if 8 <= r.y0 - head.y1 < 80 and abs(r.x0 - head.x0) < 40), key=lambda r: r.y0, default=None)
        bottom = rule.y0 if rule is not None else name[0].y0 if name is not None and MIN_GAP <= name[0].y0 - head.y1 < 90 else None
        if bottom is None:
            continue
        free = bottom - head.y1
        if party == "employer":
            spots[party] = (page_no, fitz.Rect(head.x0, max(head.y1 + 1, bottom - SIGN_BOX_H), head.x0 + SIGN_BOX_W, bottom - 1))
            continue
        day = None
        for r, t in below:
            if r.y0 - bottom < 60 and _DATE.search(t):
                blanks = [b.x0 for b in page.search_for("___", clip=fitz.Rect(r.x0, r.y0 - 1, page.rect.x1, r.y1 + 1))]
                label = page.search_for("Date", clip=fitz.Rect(r.x0, r.y0 - 1, r.x1, r.y1 + 1))
                if label and not re.search(r"\d", t):
                    day = (page_no, min(blanks) if blanks else label[0].x1 + 6, r.y1)
                break
        spots[party] = (page_no, head.x0 + 2, bottom, max(free, 12.0), day)


def has_employer_spot(lines: list[str], mappings: list[dict], for_company: bool = False) -> bool:
    """From an uploaded letter's text: does it have a block where the company signs (an authorised signatory line, or a
    closing followed by the signatory's name; with `for_company` "For Acme Ltd," above the name counts as well)?"""
    clean = [" ".join(str(t or "").split()) for t in lines]
    if any(is_company_caption(part) for t in lines for part in re.split(r"<br\s*/?>|[\n\t|]|\s{3,}", str(t or ""))):
        return True
    for i, t in enumerate(clean):
        if is_signing_line(t) and _EMPLOYER.search(" ".join(clean[max(0, i - 3): i + 1])) \
                and not _PERSON.search(" ".join(clean[max(0, i - 1): i + 1])):
            return True
    if any(_heads(t) == "employer" for t in clean):
        return True
    signer = {(m.get("text") or "").strip().casefold() for m in mappings or [] if m.get("field") == "employer.signatory_name"}
    for i, t in enumerate(clean):
        if t.casefold() in signer and any(_CLOSING.match(x) or (for_company and _for_company(x)) for x in clean[max(0, i - 3): i]):
            return True
    return False


def _fit(img_bytes: bytes, box) -> Optional[object]:
    """The rect inside `box` (fitz.Rect) the picture fills keeping its shape, at the box's bottom-left."""
    import fitz
    from PIL import Image
    try:
        w, h = Image.open(io.BytesIO(img_bytes)).size
    except Exception:
        return None
    scale = min(box.width / max(w, 1), box.height / max(h, 1))
    dw, dh = w * scale, h * scale
    return fitz.Rect(box.x0, box.y1 - dh, box.x0 + dw, box.y1)


def _add_acceptance(doc, candidate_name: str) -> tuple:
    """Draw "Accepted and agreed" with a signature and date line under the letter's last text (a new page if there is no
    room). (page_no, x, y_line_bottom, free_above, date_spot)."""
    import fitz
    page_no = len(doc) - 1
    page = doc[page_no]
    h = page.rect.height
    body = [r for r, _t in _lines(page) if r.y1 < h * FOOTER_SHARE]
    left = min((r.x0 for r in body), default=56.0)
    y = (max((r.y1 for r in body), default=72.0)) + 26
    need = 92.0
    if y + need > h * FOOTER_SHARE:
        page = doc.new_page(width=page.rect.width, height=h)
        page_no = len(doc) - 1
        y = 72.0
    heading = "Accepted and agreed" + (f" by {candidate_name}" if candidate_name else "")
    page.insert_text((left, y), heading, fontname="hebo", fontsize=10.5, color=(0.1, 0.1, 0.1))
    sig_y = y + 52
    page.insert_text((left, sig_y), "Signature:", fontname="helv", fontsize=10, color=(0.1, 0.1, 0.1))
    line_x = left + fitz.get_text_length("Signature:", fontname="helv", fontsize=10) + 8
    page.draw_line((line_x, sig_y + 2), (line_x + 170, sig_y + 2), color=(0.35, 0.35, 0.35), width=0.6)
    date_label_x = line_x + 190
    page.insert_text((date_label_x, sig_y), "Date:", fontname="helv", fontsize=10, color=(0.1, 0.1, 0.1))
    date_x = date_label_x + fitz.get_text_length("Date:", fontname="helv", fontsize=10) + 8
    page.draw_line((date_x, sig_y + 2), (date_x + 90, sig_y + 2), color=(0.35, 0.35, 0.35), width=0.6)
    return page_no, line_x, sig_y + 2, 40.0, (page_no, date_x, sig_y + 2)


def prepare(pdf: bytes, *, signer_name: str = "", employer_signature: Optional[bytes] = None,
            candidate_name: str = "", employer_date: str = "") -> tuple[bytes, dict]:
    """(PDF ready for signing, {"employer_spot", "employer_signed", "candidate_spot": "letter" | "added"}).

    The employer's signature is drawn on its spot when given, with `employer_date` (the letter's date) on the date line beside it; the candidate's spot (the letter's own line, else an added
    acceptance block) gets the signing marks renderer.stamp_signatures uses."""
    import fitz
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import Destination, Fit
    from app.modules.doc_templates.renderer import DATE_ANCHOR, SIGNATURE_ANCHOR
    info = {"employer_spot": False, "employer_signed": False, "candidate_spot": None}
    spots = find_spots(pdf, signer_name)
    doc = fitz.open("pdf", pdf)
    try:
        if spots["employer"] is not None:
            info["employer_spot"] = True
            page_no, box = spots["employer"]
            if employer_signature:
                rect = _fit(employer_signature, box)
                if rect is not None:
                    doc[page_no].insert_image(rect, stream=employer_signature, keep_proportion=True, overlay=True)
                    info["employer_signed"] = True
                    if spots["employer_date"] is not None and (employer_date or "").strip():
                        d_page, x, y = spots["employer_date"]
                        _write_name(doc[d_page], (x, y, 9.5), employer_date.strip())
        cand = spots["candidate"]
        if cand is None:
            cand = _add_acceptance(doc, candidate_name)
            info["candidate_spot"] = "added"
        else:
            info["candidate_spot"] = "letter"
            name_end = 0.0
            if spots["name"] is not None and (candidate_name or "").strip():
                try:
                    name_end = _write_name(doc[spots["name"][0]], spots["name"][1:], " ".join(candidate_name.split()))
                except Exception:
                    logger.warning("offer letter: the candidate's name could not be printed on its line", exc_info=True)
            over_name = (name_end > cand[1] and cand[0] == spots["name"][0]
                         and cand[2] - min(cand[3], SIGN_BOX_H) < spots["name"][2] < cand[2])
            if spots["beside"] or over_name:                            # drawn next to three tight lines: clear of the name and the date
                page_no, x, bottom, free, date_spot = cand
                clear = max(x, name_end + 10, (date_spot[1] + DATE_W + 10) if date_spot and date_spot[0] == page_no else 0)
                cand = (page_no, max(x, min(clear, doc[page_no].rect.x1 - 36 - 90)), bottom, free, date_spot)
        heights = [p.rect.height for p in doc]
        drawn = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(drawn)))
    page_no, x, line_bottom, free, date_spot = cand
    marks = [(SIGNATURE_ANCHOR, page_no, x, heights[page_no] - line_bottom + 2, free)]
    if date_spot is not None:
        marks.append((DATE_ANCHOR, date_spot[0], date_spot[1], heights[date_spot[0]] - date_spot[2] + 2, 0))
    for pattern, p_no, mx, my, zoom in marks:
        for who in ("candidate", "employee"):
            writer.add_named_destination_object(Destination(pattern.format(party=who), writer.pages[p_no].indirect_reference,
                                                            Fit.xyz(left=mx, top=my, zoom=zoom or None)))
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), info


def anchored_parties(pdf: bytes) -> set[str]:
    """The parties whose signature line is marked in this PDF (their signature is stamped on the document itself)."""
    from pypdf import PdfReader
    try:
        names = {str(k).lstrip("/") for k in PdfReader(io.BytesIO(pdf)).named_destinations}
    except Exception:
        return set()
    return {n[len("zsig-"):] for n in names if n.startswith("zsig-") and not n.endswith("-r")}
