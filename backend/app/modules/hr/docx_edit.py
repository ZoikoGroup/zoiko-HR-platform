"""Edits made in the app written into the Word file they were made on (Set up with AI › Preview & edit).

The document is shown as blocks (headings, paragraphs, lists, tables, page breaks) read by ``docx_import.convert``; the admin
changes them and `apply` puts the result back into the file: changed words take the format of the words they replace, bold can
be switched on or off, paragraphs, list items, tables, rows, columns and page breaks can be added, removed and moved, and a
part can become a heading, a list or normal text. Everything not edited stays exactly as it was.
"""
from __future__ import annotations

import bisect
import copy
import difflib
import io
import re
from typing import Optional

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_TOKENS = re.compile(r"\{\{[^{}]*\}\}|\[[^\[\]\n]{1,60}\]|\w+|\s|.", re.S)
_TEXT_TAGS = {f"{W}t", f"{W}tab", f"{W}br", f"{W}cr", f"{W}noBreakHyphen"}
_LITERAL_NO = re.compile(r"^\s*(\d+)([.)])(\s*)")
_LITERAL_MARK = re.compile(r"^\s*(?:\d+[.)]|[•▪◦-])\s*")


class CannotPlace(Exception):
    """An edit the file cannot take (a column of a table with merged cells): the standard layout is used."""


# ── the text of a paragraph ─────────────────────────────────────────────────────────────────────────────────────────
def text_runs(p_el) -> list:
    """The runs of a paragraph in order, with those inside links, content controls and accepted insertions."""
    out = []
    for child in p_el.iterchildren():
        if child.tag == f"{W}r":
            out.append(child)
        elif child.tag in (f"{W}hyperlink", f"{W}ins", f"{W}smartTag", f"{W}fldSimple"):
            out += text_runs(child)
        elif child.tag == f"{W}sdt":
            content = child.find(f"{W}sdtContent")
            if content is not None:
                out += text_runs(content)
    return out


def _is_page_break(el) -> bool:
    return el.tag == f"{W}br" and el.get(f"{W}type") in ("page", "column")


def _run_chars(r) -> str:
    out = []
    for c in r:
        if c.tag == f"{W}t":
            out.append(c.text or "")
        elif c.tag == f"{W}tab":
            out.append("\t")
        elif c.tag == f"{W}noBreakHyphen":
            out.append("-")
        elif c.tag in (f"{W}br", f"{W}cr") and not _is_page_break(c):
            out.append("\n")
    return "".join(out)


def paragraph_text(p_el) -> str:
    return "".join(_run_chars(r) for r in text_runs(p_el))


def _write_run(r, text: str) -> None:
    """The run's text replaced; pictures, page breaks and the format it carries are kept."""
    from docx.oxml import OxmlElement
    first = next((i for i, c in enumerate(r) if c.tag in _TEXT_TAGS and not _is_page_break(c)), None)
    for c in [c for c in r if c.tag in _TEXT_TAGS and not _is_page_break(c)]:
        r.remove(c)
    if first is None:
        first = 1 if len(r) and r[0].tag == f"{W}rPr" else 0
    for piece in re.split(r"([\t\n])", text):
        if not piece:
            continue
        el = OxmlElement("w:tab" if piece == "\t" else "w:br" if piece == "\n" else "w:t")
        if piece not in "\t\n":
            el.text = "".join(ch for ch in piece if ord(ch) >= 32)
            el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.insert(first, el)
        first += 1


def _bold_of(r) -> bool:
    b = r.find(f"{W}rPr/{W}b")
    return b is not None and b.get(f"{W}val") not in ("0", "false", "off")


def _set_bold(r, on: bool) -> None:
    from docx.text.run import Run
    Run(r, None).bold = on


def _parse(markup: str) -> tuple[str, list]:
    """("text with \\n", [bold?] per character) of wording with **bold** and <br/>."""
    text, flags, bold = [], [], False
    for part in re.split(r"(\*\*)", re.sub(r"(?i)<br\s*/?>", "\n", markup or "").replace("\r", "")):
        if part == "**":
            bold = not bold
            continue
        text.append(part)
        flags += [bold] * len(part)
    return "".join(text), flags


def write_text(p_el, text: str, bold: Optional[list] = None) -> None:
    """Write `text` into the paragraph. Words that stay keep their format, new ones take that of the words they replace or
    follow. `bold` (one flag per character) switches bold on and off; None leaves it alone."""
    runs = text_runs(p_el)
    old = "".join(_run_chars(r) for r in runs)
    if not runs or not old:
        from docx.text.paragraph import Paragraph
        r = runs[-1] if runs else Paragraph(p_el, None).add_run()._r
        _write_run(r, text)
        if bold and any(bold) and _run_chars(r):
            write_text(p_el, text, bold)
        return
    owner = [i for i, r in enumerate(runs) for _ in _run_chars(r)]
    a, b = _TOKENS.findall(old), _TOKENS.findall(text)
    at_a = [0]
    for t in a:
        at_a.append(at_a[-1] + len(t))
    new: list = []                                                     # (character, run) in order
    tabs = "\t" in text                                                # columns set with tabs stay apart ("[Name]⇥[Name]")
    same = lambda t: ("\t" if tabs and "\t" in t else " ") if t.isspace() else "*" if t == "∗" else t   # noqa: E731 – a tab is shown as a space
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [same(t) for t in a], [same(t) for t in b], autojunk=False).get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                keep = a[i] if not (a[i].isspace() and "\n" in (a[i], b[j])) else b[j]
                new += [(ch, owner[at_a[i] + k]) for k, ch in enumerate(keep)]
        else:
            # like `insert`, a replacement at a format border belongs to the text it replaces
            src = owner[at_a[i1]] if tag == "replace" else owner[max(0, at_a[i1] - 1)]
            new += [(ch, src) for t in b[j1:j2] for ch in t]
    if bold is not None and len(bold) != len(new):
        bold = None
    for i, r in enumerate(runs):
        mine = [(ch, bold[k] if bold is not None else None) for k, (ch, o) in enumerate(new) if o == i]
        pieces: list = []
        for ch, f in mine:
            if pieces and pieces[-1][1] == f:
                pieces[-1][0] += ch
            else:
                pieces.append([ch, f])
        was_text, was_bold = _run_chars(r), _bold_of(r)
        if "".join(p[0] for p in pieces) == was_text and all(f is None or f == was_bold or not t.strip() for t, f in pieces):
            continue
        last = r
        for n, (t, f) in enumerate(pieces or [["", None]]):
            run = r
            if n:
                run = copy.deepcopy(r)
                for c in [c for c in run if c.tag != f"{W}rPr"]:
                    run.remove(c)
                last.addnext(run)
                last = run
            _write_run(run, t)
            if f is not None and f != _bold_of(run) and t.strip():
                _set_bold(run, f)
    if text != old:                                                    # a field whose result was retyped is plain text now
        for r in runs:
            for c in r.findall(f"{W}fldChar") + r.findall(f"{W}instrText"):
                r.remove(c)


# ── parts of the document ───────────────────────────────────────────────────────────────────────────────────────────
class _Part:
    """One paragraph, list item, table or page break as shown: `el` is where it is in the file."""

    def __init__(self, kind, text="", look=None, align=None, block=None, el=None):
        self.kind, self.text, self.look, self.align, self.block, self.el = kind, text, look, align, block, el
        self.old: Optional[_Part] = None


def _parts(blocks: list, sources: Optional[dict] = None, items: Optional[list] = None) -> list:
    out = []
    for n, b in enumerate(blocks or []):
        t = b.get("type")
        src = [items[i] for i in (sources or {}).get(b.get("id"), [])]
        if t in ("heading", "paragraph"):
            look = f"h{b.get('level') or 1}" if t == "heading" else "p"
            align = b.get("style") if b.get("style") in ("center", "right") else None
            out.append(_Part("text", str(b.get("text") or ""), look, align, n, src[0] if src else None))
        elif t == "list":
            for k, x in enumerate(b.get("items") or []):
                out.append(_Part("text", str(x or ""), b.get("style") or "bullet", None, n, src[k] if k < len(src) else None))
        elif t == "table":
            grid = [[str(c or "") for c in r] for r in [b.get("columns") or []] + list(b.get("rows") or [])]
            out.append(_Part("table", grid, "table", None, n, src[0] if src else None))
        elif t == "page_break":
            out.append(_Part("break", "", "break", None, n, src[0] if src else None))
    return out


def _pair(old: list, new: list, before: list, after: list) -> None:
    """Which shown part each edited part was (`new.old`). Blocks keep their id while they are edited; without ids the two
    versions are compared."""
    ids_b, ids_a = [b.get("id") for b in before], [b.get("id") for b in after]
    known = {i: n for n, i in enumerate(ids_b) if i}
    if any(i in known for i in ids_a if i):
        used: set = set()
        for n, i in enumerate(ids_a):
            if i not in known or i in used:
                continue
            used.add(i)
            olds, news = [p for p in old if p.block == known[i]], [p for p in new if p.block == n]
            if len(olds) == len(news) == 1:
                if (olds[0].kind == news[0].kind):
                    news[0].old = olds[0]
                continue
            _by_text(olds, news)
        return
    _by_text(old, new)


def _by_text(old: list, new: list) -> None:
    key = lambda p: (p.kind, str(p.text))                              # noqa: E731
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [key(p) for p in old], [key(p) for p in new], autojunk=False).get_opcodes():
        if tag not in ("equal", "replace"):
            continue
        olds = old[i1:i2]
        for p in new[j1:j2]:
            hit = next((o for o in olds if o.kind == p.kind), None)
            if hit is not None:
                p.old = hit
                olds = olds[olds.index(hit) + 1:]


def _in_place(indexes: list) -> set:
    """Positions (in `indexes`) of the longest run that is already in order: those elements stay where they are."""
    tails, at, prev = [], [], [None] * len(indexes)
    for n, x in enumerate(indexes):
        k = bisect.bisect_left(tails, x)
        if k == len(tails):
            tails.append(x)
            at.append(n)
        else:
            tails[k], at[k] = x, n
        prev[n] = at[k - 1] if k else None
    out, n = set(), at[-1] if at else None
    while n is not None:
        out.add(n)
        n = prev[n]
    return out


# ── the look of a new or changed part ───────────────────────────────────────────────────────────────────────────────
def _bare_copy(p_el):
    """A copy of a paragraph with its format and one empty run: no pictures, links, bookmarks or section end."""
    el = copy.deepcopy(p_el)
    runs = [r for r in text_runs(el) if _run_chars(r).strip()] or text_runs(el)
    run = copy.deepcopy(runs[0]) if runs else None
    for c in [c for c in el if c.tag != f"{W}pPr"]:
        el.remove(c)
    ppr = el.find(f"{W}pPr")
    if ppr is not None:
        for tag in ("sectPr", "pageBreakBefore"):
            for x in ppr.findall(f"{W}{tag}"):
                ppr.remove(x)
    if run is not None:
        for c in [c for c in run if c.tag != f"{W}rPr"]:
            run.remove(c)
        el.append(run)
    return el


def _style(doc, name: str):
    from docx.enum.style import WD_STYLE_TYPE
    from docx.shared import Pt
    try:
        return doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        if name.startswith("Heading"):
            st.font.bold, st.font.size = True, Pt({"1": 16, "2": 13}.get(name[-1], 11.5))
            st.paragraph_format.space_before = Pt(8)
        return st


def _restyle(doc, el, look: str, like, was: Optional[str]) -> None:
    """Give a paragraph the look of a heading, list item or normal text: that of `like` (a paragraph of the same kind in the
    document) when there is one, else the standard Word style."""
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph
    p = Paragraph(el, doc._body)
    if like is not None:
        align = p.alignment
        mine = el.find(f"{W}pPr")
        if mine is not None:
            el.remove(mine)
        theirs = _bare_copy(like)
        if theirs.find(f"{W}pPr") is not None:
            el.insert(0, theirs.find(f"{W}pPr"))
        source = next(iter(text_runs(theirs)), None)
        rpr = source.find(f"{W}rPr") if source is not None else None
        for r in text_runs(el):
            own_bold = _bold_of(r)
            if r.find(f"{W}rPr") is not None:
                r.remove(r.find(f"{W}rPr"))
            if rpr is not None:
                r.insert(0, copy.deepcopy(rpr))
            if not look.startswith("h") and not (was or "").startswith("h"):
                _set_bold(r, own_bold)
        if align is not None:
            p.alignment = align
        return
    ppr = el.find(f"{W}pPr")
    if ppr is not None:
        for tag in ("numPr", "ind", "outlineLvl"):
            for x in ppr.findall(f"{W}{tag}"):
                ppr.remove(x)
    p.style = _style(doc, {"p": "Normal", "bullet": "List Bullet", "number": "List Number"}.get(look) or f"Heading {look[1:]}")
    for run in p.runs:
        if look.startswith("h"):
            run.bold, run.font.size = True, Pt({"1": 16, "2": 13}.get(look[1:], 11.5))
        elif (was or "").startswith("h"):
            run.bold = None
            run.font.size = None
            run.font.color.rgb = None
    if look in ("bullet", "number") and p.style.element.find(f"{W}pPr/{W}numPr") is None:
        p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Pt(18), Pt(-18)      # a mark is typed below


def _needs_typed_mark(doc, el) -> bool:
    from docx.text.paragraph import Paragraph
    p = Paragraph(el, doc._body)
    return el.find(f"{W}pPr/{W}numPr") is None and (p.style is None or p.style.element.find(f"{W}pPr/{W}numPr") is None)


# ── tables ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cell_paragraphs(tc) -> list:
    from app.modules.hr.docx_import import body_items
    out = []
    for x in body_items(tc):
        if x.tag == f"{W}p":
            out.append(x)
    return out


def _write_cell(tc, markup: str) -> None:
    lines = re.split(r"(?i)<br\s*/?>|\n", markup or "")
    paras = _cell_paragraphs(tc)
    filled = [p for p in paras if paragraph_text(p).strip()] or paras[:1]
    if not filled:
        return
    # each paragraph of the cell is one line of it (a paragraph may itself hold line breaks)
    spans, k = [], 0
    for p in filled:
        n = paragraph_text(p).strip().count("\n") + 1
        spans.append(lines[k:k + n])
        k += n
    more = lines[k:]
    # new lines go into the empty lines the cell keeps under its text (the room left for an answer), in their own format
    room = [p for p in paras[paras.index(filled[-1]) + 1:]] if paragraph_text(filled[-1]).strip() else []
    if more and room:
        for p, line in zip(room, more):
            write_text(p, line.replace("**", ""))
        more = more[len(room):]
        if more:
            write_text(room[-1], "\n".join([lines[k + len(room) - 1], *more]).replace("**", ""))
    elif more and paragraph_text(filled[-1]).strip():
        last = filled[-1]
        for line in more:                                              # an answer is not bold like the label above it
            fresh = _bare_copy(last)
            last.addnext(fresh)
            write_text(fresh, line.replace("**", ""))
            for r in text_runs(fresh):
                _set_bold(r, False)
            last = fresh
    else:
        spans[-1] += more
    for p, part in zip(filled, spans):
        text = "\n".join(part).replace("**", "")
        if not part and p is not filled[0]:
            p.getparent().remove(p)
        elif paragraph_text(p).strip() != text:
            write_text(p, text)


def _lines_up(a: list, b: list) -> list:
    """[(kind, index in a, index in b)] turning the rows (or columns) `a` into `b`."""
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        n = min(i2 - i1, j2 - j1)
        out += [("keep", i1 + k, j1 + k) for k in range(n)]
        out += [("drop", i, None) for i in range(i1 + n, i2)]
        out += [("add", None, j) for j in range(j1 + n, j2)]
    return out


def _empty_cell(tc) -> None:
    paras = _cell_paragraphs(tc)
    for p in paras[1:]:
        p.getparent().remove(p)
    for t in tc.findall(f"{W}tbl"):
        tc.remove(t)
    if paras:
        fresh = _bare_copy(paras[0])
        paras[0].getparent().replace(paras[0], fresh)


def _edit_table(doc, el, before: list, after: list) -> None:
    from docx.table import Table
    if before == after:
        return
    table = Table(el, doc._body)
    before, after = [list(r) for r in before], [list(r) for r in after]
    file_rows = el.findall(f"{W}tr")
    # the shown table may have a made-up empty last row (a table of one row) or made-up column names
    while len(before) > len(file_rows):
        before.pop()
        if len(after) > len(file_rows) and not any(after[-1]):
            after.pop()
    if len(before) != len(file_rows):
        raise CannotPlace("rows")
    made_up = [f"Column {i + 1}" for i in range(len(before[0]))]
    if before[0] == made_up and not any(c.text.strip() for c in table.rows[0].cells):
        before[0] = [""] * len(before[0])
        after[0] = ["" if c == f"Column {i + 1}" else c for i, c in enumerate(after[0])]
    if before == after:
        return
    width_b, width_a = len(before[0]), len(after[0])
    if width_a != width_b:
        if any(len(tr.findall(f"{W}tc")) != width_b for tr in file_rows) or el.findall(f".//{W}vMerge"):
            raise CannotPlace("merged cells")
        cols_b = [tuple(r[c] for r in before) for c in range(width_b)]
        same_rows = min(len(before), len(after))
        cols_b = [c[:same_rows] for c in cols_b]
        cols_a = [tuple(after[r][c] for r in range(same_rows)) for c in range(width_a)]
        plan = _lines_up(cols_b, cols_a)
        grid = el.find(f"{W}tblGrid")
        for line in file_rows + ([grid] if grid is not None else []):
            cells = line.findall(f"{W}tc") if line.tag == f"{W}tr" else line.findall(f"{W}gridCol")
            if len(cells) != width_b:
                continue
            last = None
            for kind, i, _j in plan:
                if kind == "keep":
                    last = cells[i]
                elif kind == "drop":
                    line.remove(cells[i])
                else:
                    fresh = copy.deepcopy(last if last is not None else cells[0])
                    if fresh.tag == f"{W}tc":
                        _empty_cell(fresh)
                    if last is None:
                        next(c for c in line if c.tag == fresh.tag).addprevious(fresh)
                    else:
                        last.addnext(fresh)
                    last = fresh
        # the columns share the table's width again
        scale = width_b / width_a
        for w in el.findall(f".//{W}tcPr/{W}tcW") + (grid.findall(f"{W}gridCol") if grid is not None else []):
            v = w.get(f"{W}w")
            if v and v.isdigit() and w.get(f"{W}type", "dxa") == "dxa":
                w.set(f"{W}w", str(int(int(v) * scale)))
        before = [[(r[i] if kind == "keep" else "") for kind, i, _j in plan if kind != "drop"] for r in before]
    if len(before) != len(after) or before != after:
        plan = _lines_up([tuple(r) for r in before], [tuple(r) for r in after])
        last, rows = None, []
        for kind, i, j in plan:
            if kind == "keep":
                last = file_rows[i]
                rows.append((last, before[i], after[j]))
            elif kind == "drop":
                el.remove(file_rows[i])
            else:
                # like the row above it, but not like the head row while there is another one
                like = last if last is not None and (last is not file_rows[0] or len(file_rows) == 1) else file_rows[min(1, len(file_rows) - 1)]
                fresh = copy.deepcopy(like)
                for tag in ("vMerge",):
                    for x in fresh.findall(f".//{W}{tag}"):
                        x.getparent().remove(x)
                for x in fresh.findall(f"{W}trPr/{W}tblHeader"):
                    x.getparent().remove(x)
                for tc in fresh.findall(f"{W}tc"):
                    _empty_cell(tc)
                if last is not None:
                    last.addnext(fresh)
                else:
                    file_rows[0].addprevious(fresh)
                last = fresh
                rows.append((fresh, [""] * width_a, after[j]))
        by_tr = {id(r._tr): r for r in Table(el, doc._body).rows}
        for tr, was, now in rows:
            row, seen = by_tr.get(id(tr)), set()
            if row is None:
                continue
            for c, cell in enumerate(row.cells):
                if c >= len(now) or id(cell._tc) in seen:
                    continue
                here = [k for k, other in enumerate(row.cells) if other._tc is cell._tc and k < len(now)]
                seen.add(id(cell._tc))
                changed = next((k for k in here if now[k] != (was[k] if k < len(was) else "")), None)
                if changed is not None:
                    _write_cell(cell._tc, now[changed])


def _new_table(doc, grid: list, like_text):
    from docx.oxml import OxmlElement
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph
    width = max(len(r) for r in grid)
    table = doc.add_table(rows=len(grid), cols=width)
    el = table._tbl
    el.getparent().remove(el)
    pr = el.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", "808080")):
            b.set(f"{W}{k}", v)
        borders.append(b)
    layout = pr.find(f"{W}tblLayout")
    layout.addprevious(borders) if layout is not None else pr.append(borders)
    source = next(iter(text_runs(like_text)), None) if like_text is not None else None
    rpr = source.find(f"{W}rPr") if source is not None else None
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            p: Paragraph = cell.paragraphs[0]
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(2)
            run = p.add_run()
            if rpr is not None:
                run._r.insert(0, copy.deepcopy(rpr))
            _write_run(run._r, (grid[r][c] if c < len(grid[r]) else "").replace("**", "").replace("<br/>", "\n"))
            run.bold = r == 0
    return el


# ── writing everything back ─────────────────────────────────────────────────────────────────────────────────────────
def _page_break_paragraph(doc):
    from docx.enum.text import WD_BREAK
    p = doc.add_paragraph()
    p.add_run().add_break(WD_BREAK.PAGE)
    el = p._p
    el.getparent().remove(el)
    return el


def _drop_break(el) -> None:
    for br in [x for x in el.iter(f"{W}br") if _is_page_break(x)]:
        br.getparent().remove(br)


def _has_break(el) -> bool:
    return any(_is_page_break(x) for x in el.iter(f"{W}br"))


def _remove(el) -> None:
    """Take a paragraph or table out of the file. One that also carries a picture or ends a section loses only its text."""
    if el.getparent() is None:
        return
    if el.tag == f"{W}p" and (el.find(f"{W}pPr/{W}sectPr") is not None or el.find(f".//{W}drawing") is not None or el.find(f".//{W}pict") is not None):
        for r in text_runs(el):
            if _run_chars(r):
                _write_run(r, "")
        return
    if el.tag == f"{W}tbl" and el.getparent().tag == f"{W}tc" and len(el.getparent().findall(f"{W}p")) == 0:
        raise CannotPlace("cell")
    el.getparent().remove(el)


def _file_text(p_el) -> str:
    return " ".join(paragraph_text(p_el).split())


def _locate(before_parts: list, items: list, clean) -> None:
    """Where each shown part is in the file when the blocks do not say it: by its text, in order."""
    from app.modules.hr.onboarding_docx_master import _norm
    j = 0
    for part in before_parts:
        if part.kind == "table":
            k = next((k for k in range(j, len(items)) if items[k].tag == f"{W}tbl"), None)
        elif part.kind == "break":
            k = None
        else:
            want, best, k = _norm(part.text), 0.6, None
            for n in range(j, min(len(items), j + 60)):
                if items[n].tag != f"{W}p" or not want:
                    continue
                have = _norm(clean(_file_text(items[n])))
                r = 1.0 if have == want else difflib.SequenceMatcher(None, have, want).ratio()
                if have and r > best or r == 1.0:
                    best, k = r, n
                if r == 1.0:
                    break
        if k is not None:
            part.el, j = items[k], k + 1


def apply(data: bytes, before: list, after: list, clean=lambda t: t) -> Optional[bytes]:
    """The Word file with the edits (`before` → `after`, blocks) written in, or None when one cannot be placed in it.
    `clean(text)` turns the file's text into the shown one (its sample details as fields)."""
    import docx
    from docx.text.paragraph import Paragraph
    from app.modules.hr import docx_import
    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception:
        return None
    strip = lambda bs: [{k: v for k, v in b.items() if k not in ("id", "locked")} for b in bs or []]   # noqa: E731
    if strip(before) == strip(after):
        return data
    items = list(docx_import.body_items(doc.element.body))
    sources = docx_import.convert(data)["sources"]
    with_ids = bool(before) and all(b.get("id") in sources for b in before)
    old = _parts(before, sources if with_ids else None, items)
    if not with_ids:
        _locate(old, items, clean)
    new = _parts(after)
    _pair(old, new, before, after)
    if any(p.el is None and p.kind != "break" and (p.kind == "table" or p.text.strip()) for p in old):
        return None
    order = {id(el): n for n, el in enumerate(items)}
    try:
        for p in new:                                                  # a page break kept at the end of the same paragraph
            if p.kind == "break" and (p.old is None or p.old.el is None):
                p.old = None
        own = {id(o.el) for o in old if o.kind != "break" and o.el is not None}
        for n, p in enumerate(new):
            if p.kind == "break" and p.old is not None and id(p.old.el) in own:
                host = new[n - 1].old if n else None
                if host is None or host.el is not p.old.el:
                    p.old = None
        kept_breaks = {id(p.old.el) for p in new if p.kind == "break" and p.old is not None}
        for o in old:
            if o.kind == "break" and o.el is not None and id(o.el) not in kept_breaks:
                _drop_break(o.el)
                if id(o.el) not in own and o.el.getparent() is not None and not paragraph_text(o.el).strip():
                    _remove(o.el)

        def like_for(look, at, skip=None):
            """The nearest paragraph of the file with this look."""
            found = [(abs(old.index(o) - at), k) for k, o in enumerate(old) if o.kind == "text" and o.look == look
                     and o.el is not None and o.text.strip() and o is not skip and "\t" not in paragraph_text(o.el)]
            return looks[id(old[min(found)[1]])] if found else None
        looks = {id(o): copy.deepcopy(o.el) for o in old if o.kind == "text" and o.el is not None}

        movable = [p for p in new if p.old is not None and p.old.el is not None and not (p.kind == "break" and id(p.old.el) in own)]
        stay = {id(movable[n]) for n in _in_place([order.get(id(p.old.el), 0) for p in movable])}
        used = {id(p.old.el) for p in new if p.old is not None and p.old.el is not None}
        first = next((p.old.el for p in movable if id(p) in stay), None)
        first = first if first is not None else next((o.el for o in old if o.el is not None), None)
        last = None

        def place(el):
            nonlocal last
            if last is not None:
                last.addnext(el)
            elif first is not None and first.getparent() is not None:
                first.addprevious(el)
            else:
                doc.element.body.insert(0, el)

        at, number = 0, {}
        for p in new:
            if p.old is not None:
                at = old.index(p.old)
            if p.kind == "break":
                if p.old is not None and id(p.old.el) in own:
                    continue                                           # still inside the paragraph before it
                el = p.old.el if p.old is not None else _page_break_paragraph(doc)
                if p.old is None or id(p) not in stay:
                    place(el)
                last = el
                continue
            if p.kind == "table":
                if p.old is not None and p.old.el is not None:
                    el = p.old.el
                    _edit_table(doc, el, p.old.text, p.text)
                    if id(p) not in stay:
                        place(el)
                else:
                    el = _new_table(doc, p.text, like_for("p", at))
                    place(el)
                    follow = el.getnext()
                    if follow is None or follow.tag != f"{W}p":        # Word needs a paragraph after a table
                        el.addnext(_bare_copy(like_for("p", at)) if like_for("p", at) is not None else doc.add_paragraph()._p)
                last = el
                continue
            was = p.old
            if was is not None and was.el is not None:
                el = was.el
            else:
                like = like_for(p.look, at)
                if like is None:
                    like = next((looks[id(o)] for o in old[at::-1] + old[at:] if id(o) in looks and o.text.strip()), None)
                    el = _bare_copy(like) if like is not None else doc.add_paragraph()._p
                    was_look = next((o.look for o in old[at::-1] + old[at:] if id(o) in looks and o.text.strip()), None)
                    if was_look != p.look:
                        _restyle(doc, el, p.look, None, was_look)
                else:
                    el = _bare_copy(like)
                if p.align is None and not p.look.startswith("h") and Paragraph(el, doc._body).alignment in (1, 2):
                    Paragraph(el, doc._body).alignment = None
                was = None
            fresh = was is None
            if not fresh and was.look != p.look:
                old_text = paragraph_text(el)
                if was.look in ("bullet", "number") and _LITERAL_MARK.match(old_text):
                    write_text(el, _LITERAL_MARK.sub("", old_text))
                _restyle(doc, el, p.look, like_for(p.look, at, was), was.look)
            text, flags = _parse(p.text)
            if p.look in ("bullet", "number"):
                # a list whose numbers or marks are typed text keeps them, counted again
                own_text = paragraph_text(el if not fresh else (like_for(p.look, at) if like_for(p.look, at) is not None else el))
                typed = _LITERAL_NO.match(own_text) if p.look == "number" else re.match(r"^\s*[•▪◦-]\s*", own_text)
                mark = None
                if p.look == "number" and (typed or _needs_typed_mark(doc, el)):
                    number[p.block] = number.get(p.block, (int(typed.group(1)) if typed and not fresh else 1) - 1) + 1
                    mark = f"{number[p.block]}{typed.group(2) if typed else '.'}{(typed.group(3) or ' ') if typed else ' '}"
                elif p.look == "bullet" and (typed or (_needs_typed_mark(doc, el) and (fresh or was.look != p.look))):
                    mark = typed.group(0) if typed else "• "
                if mark:
                    text, flags = mark + text, [flags[0] if flags else False] * len(mark) + flags
            same_text = not fresh and was.text == p.text and was.look == p.look and not (p.look == "number" and p.block in number)
            if not same_text:
                write_text(el, text, None if p.look.startswith("h") else flags)
            if (p.align != (was.align if was else None)):
                Paragraph(el, doc._body).alignment = {"center": 1, "right": 2}.get(p.align)
                if p.align is None:
                    Paragraph(el, doc._body).alignment = 0
            if fresh or id(p) not in stay:
                place(el)
            last = el
        for o in old:
            if o.el is not None and id(o.el) not in used and o.kind != "break":
                if o.kind == "text" and _has_break(o.el) and any(id(p.old.el) == id(o.el) for p in new if p.kind == "break" and p.old is not None):
                    continue
                _remove(o.el)
    except CannotPlace:
        return None
    if not list(doc.element.body.iterchildren(f"{W}p")):
        doc.add_paragraph()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
