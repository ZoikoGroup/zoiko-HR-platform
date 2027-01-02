"""Renders offer-package documents (onboarding_package_content blocks) to PDF and to HTML from one source.

Global formatting standards applied here, once, for all 10 documents:
* 2.54 cm margins; portrait, or landscape for the Daily Work Report and the Project Velocity Report; A4 or US Letter.
* Body Noto Sans (v2; Helvetica with HR_ONBOARDING_PACKAGE_V2 off) 11 pt, 1.15 line spacing, 6 pt after; H1 18 pt bold in the brand primary colour,
  H2 14 pt bold, H3 12 pt bold, no underlining.
* Tables: brand-primary header row with white bold text, 0.5 pt light-grey borders, alternating grey rows, 4 pt padding,
  header row repeated on each page.
* Every page: header "<ORG> | HR" left, document title right, a marked logo placeholder box; footer template ID and version,
  "Private and Confidential", "Page X of Y" (counted per document).
* A document-control block on page 1 of every document; a diagonal "DRAFT – NOT FOR ISSUE" watermark on the template set's pages (never on a hire's documents).
* {{placeholders}} highlighted yellow when unresolved; clause hooks followed by a grey italic drafting note.
"""
from __future__ import annotations

import html as _html
import io
import re
from dataclasses import dataclass, field
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

from app.modules.doc_templates import logo_size
from app.modules.hr import onboarding_package_content as C

MARGIN = 2.54 * cm
LETTERHEAD_CATEGORIES = frozenset({"offer_letter"})       # documents printed on the organisation's branded letterhead
LETTERHEAD = "letterhead"                                 # page template id of the letterhead pages
HIGHLIGHT = "#FFF176"
GREY_TEXT = "#5F6B7A"
BORDER = colors.HexColor("#C8CED6")
ROW_ALT = colors.HexColor("#F2F4F7")
DRAFT_STATUS = "PRE-LEGAL-REVIEW DRAFT – DO NOT ISSUE"
WATERMARK = "DRAFT – NOT FOR ISSUE"
BOX = "☐"

US_SPELLING = [
    ("organisation", "organization"), ("Organisation", "Organization"), ("prioritise", "prioritize"),
    ("licences", "licenses"), ("Licences", "Licenses"), ("licence", "license"), ("authorised", "authorized"),
    ("Authorised", "Authorized"), ("recognised", "recognized"), ("colour", "color"), ("behaviour", "behavior"),
    ("programme", "program"), ("summarise", "summarize"), ("utilise", "utilize"), ("judgement", "judgment"),
]


@dataclass
class RenderContext:
    """What a render needs. mode 'template' shows every placeholder; 'issue' fills them from `values` and `clauses`."""
    mode: str = "template"
    values: dict = field(default_factory=dict)                 # field key -> display string (None = missing)
    clauses: dict = field(default_factory=dict)                # clause key -> {"text": str, "not_applicable": bool}
    optional: set = field(default_factory=set)                 # field keys optional in this document
    activities: Optional[dict] = None                          # {"none": bool, "rows": [{organisation, role, hours, paid, approved}]}
    org_label: str = ""                                        # header label from the onboarding settings ("" -> just "HR")
    primary: str = "#0B3D91"
    accent: str = "#00A3E0"
    paper: str = "A4"
    spelling: str = "UK"
    effective_date: str = ""
    status_text: Optional[str] = None                          # None -> draft status
    draft: bool = True
    esign: bool = False                                        # issued for in-app e-signature
    version: str = C.PACKAGE_VERSION
    answers: Optional[dict] = None                             # a filled-in form's answers (onboarding_package_forms)
    answers_signed_on: str = ""                                # the date the new hire signed the filled-in form
    logo_png: Optional[bytes] = None                           # the organisation's uploaded logo (PNG); None -> no logo
                                                               # (the dashed "insert logo" box is shown on the template set only)
    signature_png: Optional[bytes] = None                      # the authorised signatory's signature (Company Profile);
                                                               # None -> the employer's signature cell stays blank
    content: Optional[list] = None                            # renderer blocks of the template version to draw (None ->
                                                               # the platform default); see onboarding_package.resolve_content
    source: Optional[dict] = None                              # which template version `content` is (variant id/version/checksum)
    meta: Optional[dict] = None                                # the document's description (title, template id, orientation…)
                                                               # None -> onboarding_package_content.DOCS[category]
    brand: Optional[object] = None                             # letterhead_design.Brand: the offer letter is printed on the
                                                               # organisation's branded letterhead (LETTERHEAD_CATEGORIES)

    left_out: list = field(default_factory=list)                # clauses with no wording, not printed (onboarding_clause_text)

    def letterhead_for(self, category: Optional[str]) -> bool:
        """Is this document printed on the branded letterhead (instead of the running "LABEL | HR" header)?"""
        return self.brand is not None and category in LETTERHEAD_CATEGORIES

    @property
    def header_text(self) -> str:
        return f"{self.org_label} | HR" if self.org_label else "HR"

    @property
    def show_placeholders(self) -> bool:
        """Layout placeholders (logo box, document-control block) belong to the blank template set, never to an issued
        document a real employee receives."""
        return self.mode == "template"

    # ── resolution ─────────────────────────────────────────────────────────────────────────────────────────────────
    def field_value(self, key: str) -> Optional[str]:
        if self.mode == "template":
            return None
        v = self.values.get(key)
        if v not in (None, ""):
            return str(v)
        meaning, _src, required, fallback = C.FIELDS.get(key, ("", "", True, None))
        if fallback is not None and not required:
            return fallback
        if key in self.optional:
            return ""
        return None

    def clause_value(self, key: str):
        """('text', str) | ('na', None) | None (unresolved)."""
        if self.mode == "template":
            return None
        raw = self.clause_text(key)
        if raw is None:
            return ("na", None) if (self.clauses.get(key) or {}).get("not_applicable") or not C.CLAUSES.get(key, ("", "", True))[2]                 else None
        from app.modules.hr import onboarding_clause_tokens as T
        return ("text", T.fill(raw, self.field_value)[0])      # merge fields filled; any left hold the document (readiness)

    def clause_text(self, key: str) -> Optional[str]:
        """The clause wording before its merge fields are filled: the organisation's own wording, else the standard wording;
        None when the clause is not used or has no wording."""
        c = self.clauses.get(key) or {}
        if c.get("not_applicable"):
            return None
        if (c.get("text") or "").strip():
            return c["text"].strip()
        standard = C.STANDARD_CLAUSES.get(key)
        if not standard:
            return None
        party = self.field_value("engagement.party_term") or "Employee"
        engagement = self.field_value("engagement.engagement_term") or "employment"
        months = self.field_value("company.nda_non_compete_months")
        after = (f" For {months} months after the {engagement} ends, this restriction applies only to the extent the law that "
                 f"governs this agreement allows it." if months not in (None, "", "0") else "")
        return standard.format(party=party, engagement=engagement, non_compete_after=after).strip()

    def clause_gaps(self, key: str) -> list[str]:
        """The merge fields in this clause's wording that have no value (the document is held until they do)."""
        if self.mode == "template":
            return []
        raw = self.clause_text(key)
        if not raw:
            return []
        from app.modules.hr import onboarding_clause_tokens as T
        return T.fill(raw, self.field_value)[1]

    def spell(self, text: str) -> str:
        if self.spelling != "US":
            return text
        for uk, us in US_SPELLING:
            text = re.sub(rf"\b{uk}\b", us, text)
        return text


# ── inline markup (shared by PDF and HTML) ───────────────────────────────────────────────────────────────────────────
_SPLIT = re.compile(r"(\{\{\s*[a-z_]+(?::[a-z_]+|\.[a-z_][a-z0-9_]*)?\s*\}\}|\*\*|<br/>)")


def _hook_token(key: str) -> str:
    return "{{required_clause_block}}" if key == "required_clause_block" else "{{clause:%s}}" % key


SIGNATURE_TOKEN = "employer.signature"


def missing_text(token: str) -> str:
    """What an issued document's preview shows where a value is still missing: what is missing, in words, never the raw
    "{{token}}" (the document is held as not ready until it is filled; readiness lists the same item)."""
    ck = C.clause_key(token)
    if ck:
        title = C.CLAUSES.get(ck, (ck.replace("_", " "),))[0]
        return f"Missing: {title} (clause wording)"
    meaning = C.FIELDS.get(token, (None,))[0]
    if not meaning:
        try:
            from app.modules.hr import onboarding_clause_tokens as T
            meaning = T.label(token.split(".", 1)[1]) if token.startswith("clause.") else None
        except Exception:
            meaning = None
    return f"Missing: {meaning or token.replace('_', ' ').replace('.', ' – ')}"


def placeholder_text(token: str, ctx: "RenderContext") -> str:
    """An unresolved placeholder as printed: the token itself on the blank template set, its meaning on a hire's document."""
    if ctx.mode == "template":
        return _hook_token(C.clause_key(token)) if C.clause_key(token) else "{{%s}}" % token
    return ctx.spell(missing_text(token))


def inline(text: str, ctx: RenderContext, fmt: str = "pdf") -> tuple[str, list[str]]:
    """Text with tokens -> (markup, drafting notes to print after it)."""
    out, notes, bold, stop = [], [], False, False     # stop: a value just printed ends with a full stop ("Acme Pvt. Ltd.")
    esc = escape if fmt == "pdf" else (lambda s: _html.escape(s, quote=False))

    def mark(tok: str) -> str:
        if fmt == "pdf":
            return f'<font backColor="{HIGHLIGHT}">{escape(tok)}</font>'
        return f'<mark class="ph">{_html.escape(tok)}</mark>'

    for part in _SPLIT.split(text or ""):
        if not part:
            continue
        if stop and part != "**":
            if part.startswith(".") and not part.startswith(".."):
                part = part[1:]                      # one full stop, not "Ltd.."
            stop = False
            if not part:
                continue
        if part == "**":
            out.append("</b>" if bold else "<b>")
            bold = not bold
        elif part == "<br/>":
            out.append("<br/>")
        elif part.startswith("{{"):
            tok = part.strip("{} ").strip()
            ck = C.clause_key(tok)
            if ck:
                res = ctx.clause_value(ck)
                if res is None:
                    out.append(mark(placeholder_text(tok, ctx)))
                    notes.append(C.CLAUSES[ck][1])
                elif res[0] == "na":
                    out.append(esc("Not used."))
                else:
                    out.append("<br/>".join(esc(line) for line in res[1].splitlines() if line.strip()))
            else:
                v = "" if tok == SIGNATURE_TOKEN and ctx.mode != "template" else ctx.field_value(tok)  # drawn as an image
                out.append(mark(placeholder_text(tok, ctx)) if v is None else "<br/>".join(esc(line) for line in v.split("\n")))
                stop = bool(v) and v.rstrip().endswith(".")
        else:
            out.append(esc(ctx.spell(part)))
    if bold:
        out.append("</b>")
    return "".join(out), notes


# ── fonts ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# v2 (HR_ONBOARDING_PACKAGE_V2): the bundled Noto Sans, which has the rupee sign (Helvetica prints a box for U+20B9) and
# Indian names; there is no bundled italic, so "italic" text uses the regular face. With the flag off: Helvetica, as in v1.
def _faces() -> tuple:
    from app.config import settings
    if not getattr(settings, "ONBOARDING_PACKAGE_V2", True):
        return ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique")
    from app.modules.doc_templates.renderer import _fonts
    f = _fonts()
    if f["regular"] == "Helvetica":
        return ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique")
    return (f["regular"], f["bold"], f["regular"])


def FONT_R() -> str:
    return _faces()[0]


def FONT_B() -> str:
    return _faces()[1]


def FONT_I() -> str:
    return _faces()[2]


# ── v2 blocks: expanded into the basic blocks before rendering (PDF, HTML and DOCX alike) ──────────────────────────
def _truthy(v) -> bool:
    return v not in (None, "", [], {}, False, "no", "false", "False", 0)


def _plain(text) -> str:
    """A value printed as text inside a generated block: no token or bold markup can be smuggled in through data."""
    return str(text or "").replace("{{", "{ {").replace("}}", "} }").replace("**", "")


def expand(blocks: list, ctx: "RenderContext") -> list:
    out = []
    for b in blocks:
        t = b.get("t")
        if t == "when":                      # a section printed only when a value is set (all shown on the template set)
            if ctx.mode == "template" or _truthy(ctx.values.get(b["key"])):
                out += expand(b["blocks"], ctx)
            continue
        if t == "kv" and b.get("optional") and ctx.mode != "template":   # rows whose optional value is unset are left out
            skip = {v for v in b["optional"] if not _truthy(ctx.values.get(v.strip("{} ")))}
            out.append({**b, "rows": [r for r in b["rows"] if r[1] not in skip]})
            continue
        if t in ("list", "groups", "kpis"):
            key = b["src"].strip("{} ")
            items = ctx.values.get(key) if ctx.mode != "template" else None
            if not items:
                out.append({"t": "p", "text": b["src"]})          # highlighted placeholder; readiness lists it
                continue
            if t == "list":
                out.append({"t": "numbered" if b.get("numbered") else "bullets", "items": [_plain(i) for i in items]})
            elif t == "groups":
                for n, g in enumerate(items, 1):
                    out.append({"t": "h3", "text": f"{n}. {_plain(g.get('heading'))}"})
                    if g.get("bullets"):
                        out.append({"t": "bullets", "items": [_plain(x) for x in g["bullets"]]})
            else:
                for n, a in enumerate(items, 1):
                    out.append({"t": "h2", "text": f"{n}. {_plain(a.get('title'))}"})
                    if a.get("bullets"):
                        out.append({"t": "bullets", "items": [_plain(x) for x in a["bullets"]]})
                    if a.get("success"):
                        out.append({"t": "notice", "items": [f"**Success looks like:** {_plain(a['success'])}"]})
            continue
        if t == "clause":
            items = []
            for i in b["items"]:
                if isinstance(i, dict) and i.get("t") in ("when", "list", "groups", "kpis"):
                    items += expand([i], ctx)
                else:
                    items.append(i)
            out.append({**b, "items": items})
            continue
        if t == "columns":
            out.append({**b, "left": expand(b["left"], ctx), "right": expand(b["right"], ctx)})
            continue
        out.append(b)
    return out


def content_for(category: str, ctx: "RenderContext") -> list:
    """The document's content: what the context carries (the organisation's released version, or the version a document was
    issued under), else the platform default."""
    if ctx.content is not None:
        content = _sentence_safe(ctx.content)
    else:
        content = C.blocks_for(category) if category in C.DOCS else []
    if ctx.mode == "template":
        return content
    from app.modules.hr import onboarding_clause_text as CT     # a clause with no wording is left out (BUG-28)
    content, ctx.left_out = CT.without_empty(content, lambda key: (ctx.clause_value(key) or (None,))[0])
    return content


# wording released before a value had a sentence form: the sentence form is used inside sentences (a released version keeps
# its text; only the token changes, so "reporting to To be confirmed before the start date." is never printed)
_SENTENCE_FORMS = (("reporting to {{employment.reports_to}}", "reporting to {{employment.reports_to_sentence}}"),)


def _sentence_safe(content):
    if isinstance(content, str):
        for old, new in _SENTENCE_FORMS:
            if old in content:
                content = content.replace(old, new)
        return content
    if isinstance(content, list):
        return [_sentence_safe(v) for v in content]
    if isinstance(content, dict):
        return {k: _sentence_safe(v) for k, v in content.items()}
    return content


def blocks(category: str, ctx: "RenderContext", keep_positions: bool = False) -> list:
    """The blocks to draw. `keep_positions` keeps the place of blocks that were left out ("blank"): a form's answers are stored
    by position."""
    out = expand(content_for(category, ctx), ctx)
    if ctx.answers is not None:                      # a form the new hire filled in online: their answers written in
        from app.modules.hr import onboarding_package_forms as FORMS
        out = FORMS.fill_blocks(out, ctx.answers, ctx.answers_signed_on)
    return out if keep_positions else [b for b in out if b.get("t") != "blank"]


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _styles(ctx: RenderContext) -> dict:
    primary = colors.HexColor(ctx.primary)
    body = ParagraphStyle("b", fontName=FONT_R(), bulletFontName=FONT_R(), fontSize=11, leading=12.65, spaceAfter=6, textColor=colors.HexColor("#1F2933"))
    return {
        "body": body,
        "p_center": ParagraphStyle("pc", parent=body, alignment=TA_CENTER),
        "p_right": ParagraphStyle("pr", parent=body, alignment=TA_RIGHT),
        "small": ParagraphStyle("s", parent=body, fontSize=9, leading=10.6, spaceAfter=3),
        "h1": ParagraphStyle("h1", parent=body, fontName=FONT_B(), fontSize=18, leading=22, textColor=primary,
                             spaceBefore=4, spaceAfter=8),
        "h2": ParagraphStyle("h2", parent=body, fontName=FONT_B(), fontSize=14, leading=17, spaceBefore=10, spaceAfter=6),
        "h3": ParagraphStyle("h3", parent=body, fontName=FONT_B(), fontSize=12, leading=14.5, spaceBefore=8, spaceAfter=4),
        "center": ParagraphStyle("c", parent=body, fontName=FONT_B(), fontSize=16, leading=20, alignment=TA_CENTER,
                                 spaceBefore=6, spaceAfter=12, textColor=primary),
        "note": ParagraphStyle("n", parent=body, fontName=FONT_I(), fontSize=9, leading=11, textColor=colors.HexColor(GREY_TEXT),
                               spaceAfter=6),
        "cell": ParagraphStyle("td", parent=body, fontSize=9.5, leading=11.5, spaceAfter=0),
        "cell_c": ParagraphStyle("tdc", parent=body, fontSize=8.5, leading=10, spaceAfter=0),
        "th": ParagraphStyle("th", parent=body, fontName=FONT_B(), fontSize=9.5, leading=11.5, textColor=colors.white,
                             spaceAfter=0),
        "th_c": ParagraphStyle("thc", parent=body, fontName=FONT_B(), fontSize=8.5, leading=10, textColor=colors.white,
                               spaceAfter=0),
        "ex": ParagraphStyle("ex", parent=body, fontName=FONT_I(), fontSize=8.5, leading=10, spaceAfter=0,
                             textColor=colors.HexColor(GREY_TEXT)),
        "label": ParagraphStyle("lb", parent=body, fontName=FONT_B(), fontSize=9.5, leading=11.5, spaceAfter=2),
        "ctrl": ParagraphStyle("ct", parent=body, fontSize=8, leading=9.6, spaceAfter=0),
        "ctrl_b": ParagraphStyle("ctb", parent=body, fontName=FONT_B(), fontSize=8, leading=9.6, spaceAfter=0),
        "cover": ParagraphStyle("cv", parent=body, fontName=FONT_B(), fontSize=26, leading=32, alignment=TA_CENTER,
                                textColor=primary, spaceAfter=18),
        "cover_sub": ParagraphStyle("cvs", parent=body, fontSize=13, leading=17, alignment=TA_CENTER, spaceAfter=8),
    }


def _grid_style(ctx: RenderContext, n_rows: int, header=True, total=False) -> TableStyle:
    cmds = [
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    start = 1 if header else 0
    if header:
        cmds.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(ctx.primary)))
    for r in range(start, n_rows):
        if (r - start) % 2 == 1:
            cmds.append(("BACKGROUND", (0, r), (-1, r), ROW_ALT))
    if total:
        cmds += [("BACKGROUND", (0, n_rows - 1), (-1, n_rows - 1), colors.HexColor("#E3E8EF")),
                 ("FONTNAME", (0, n_rows - 1), (-1, n_rows - 1), FONT_B())]
    return TableStyle(cmds)


class _DocMarker(Flowable):
    """Zero-size flowable: tells the canvas which document the following pages belong to."""
    def __init__(self, info: dict):
        super().__init__()
        self.info = info
        self.width = self.height = 0

    def wrap(self, *_):
        return 0, 0

    def draw(self):
        self.canv._zdoc = self.info


def _canvas_class(ctx_for: dict):
    class _Canvas(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            k.setdefault("initialFontName", FONT_R())      # otherwise every page's preamble declares Helvetica
            super().__init__(*a, **k)
            self._pages = []
            self._zdoc = None
            self._zanchors = []                 # signing marks on the current page: (name, x, y, free height)

        def showPage(self):
            self._pages.append((dict(self.__dict__), self._zdoc))
            self._zanchors = []
            self._startPage()

        def save(self):
            counts: dict = {}
            for _, info in self._pages:
                key = (info or {}).get("key")
                counts[key] = counts.get(key, 0) + 1
            seen: dict = {}
            named: dict = {}
            for state, info in self._pages:
                self.__dict__.update(state)
                key = (info or {}).get("key")
                seen[key] = seen.get(key, 0) + 1
                _decorate(self, info or {}, seen[key], counts[key], ctx_for)
                for name, x, y, free in state.get("_zanchors") or []:
                    if name not in named:            # the first mark of a party is where it signs
                        named[name] = self.bookmarkPage(name, fit="XYZ", left=round(x, 2), top=round(y, 2), zoom=round(free, 2))
                super().showPage()
            if named:                                # ReportLab only writes destinations something refers to
                from reportlab.pdfbase.pdfdoc import PDFDictionary
                self._doc.Catalog.Dests = PDFDictionary({n: named[n] for n in sorted(named)})
            super().save()
    return _Canvas


def _decorate(c, info: dict, page: int, total: int, ctx_for: dict) -> None:
    ctx: RenderContext = ctx_for["ctx"]
    w, h = c._pagesize
    primary = colors.HexColor(ctx.primary)
    c.saveState()
    # the diagonal watermark marks the blank template set only: a hire's documents never carry it (an incomplete one is
    # held back by readiness and cannot be sent, and its preview shows the gaps highlighted instead)
    if ctx.mode == "template" and info.get("draft", ctx.draft):
        c.setFillColor(colors.Color(0.55, 0.58, 0.62, alpha=0.13))
        c.setFont(FONT_B(), 54 if w < h else 64)
        c.translate(w / 2, h / 2)
        c.rotate(35)
        c.drawCentredString(0, -18, WATERMARK)
        c.rotate(-35)
        c.translate(-w / 2, -h / 2)
    if info.get("letterhead"):
        from app.modules.doc_templates import letterhead_design as LD
        right = w - w * LD.SIDE_RIGHT
        y = ctx.brand.bottom_space() - 10
        c.setFillColor(colors.HexColor("#7B8794"))
        c.setFont(FONT_R(), 7.5)
        ref = (ctx.values or {}).get("document.reference") if ctx.mode == "issue" else None
        c.drawRightString(right, y, "  ·  ".join(([ref] if ref else [])
                                                 + [f"{info.get('template_id', 'HR-PKG')} | v{ctx.version}", f"Page {page} of {total}"]))
        if info.get("initials") and page < total:
            c.drawString(w * LD.SIDE_LEFT, y, "Initials: ____________")
        c.restoreState()
        return
    # header
    top = h - MARGIN + 30
    c.setFillColor(primary)
    c.setFont(FONT_B(), 9.5)
    c.drawString(MARGIN, top, ctx.header_text)
    box_w, box_h = 168, 15
    bx = MARGIN + c.stringWidth(ctx.header_text, FONT_B(), 9.5) + 14
    logo = _logo_reader(ctx)
    # E2E: the title is right-aligned in the room the company name and the logo leave (a long title such as
    # "Affidavit of Employment Exclusivity – Schedule A" was drawn underneath the logo)
    logo_min = 60 if logo is not None else (box_w if ctx.show_placeholders else 0)
    title, size = info.get("title", ""), 9.0
    room = (w - MARGIN) - (bx + logo_min + (10 if logo_min else 0))
    while size > 7.5 and c.stringWidth(title, FONT_R(), size) > room:
        size -= 0.5
    if c.stringWidth(title, FONT_R(), size) > room:
        while title and c.stringWidth(title + "…", FONT_R(), size) > room:
            title = title[:-1]
        title = title.rstrip(" –-") + "…"
    c.setFillColor(colors.HexColor("#1F2933"))
    c.setFont(FONT_R(), size)
    c.drawRightString(w - MARGIN, top, title)
    title_x = (w - MARGIN) - c.stringWidth(title, FONT_R(), size)
    if logo is not None:
        room = title_x - 10 - bx
        lw, lh = _fit(logo, max(logo_min, min(120, room)), 20)
        lw, lh = logo_size.resized(lw, lh, logo_size.scale_of(ctx.logo_png), room)
        c.drawImage(logo, bx, top - 6, width=lw, height=lh, mask="auto")
    elif ctx.show_placeholders:
        c.setStrokeColor(colors.HexColor("#9AA5B1"))
        c.setDash(2, 2)
        c.rect(bx, top - 4, box_w, box_h, stroke=1, fill=0)
        c.setDash()
        c.setFont(FONT_R(), 6.5)
        c.setFillColor(colors.HexColor(GREY_TEXT))
        c.drawCentredString(bx + box_w / 2, top + 1, f"[{(ctx.org_label or 'COMPANY').split(' ')[0]} LOGO – insert approved asset]")
    c.setStrokeColor(primary)
    c.setLineWidth(0.8)
    c.line(MARGIN, top - 9, w - MARGIN, top - 9)
    # footer
    fy = MARGIN - 34
    c.setStrokeColor(BORDER)
    c.setLineWidth(0.5)
    c.line(MARGIN, fy + 12, w - MARGIN, fy + 12)
    c.setFillColor(colors.HexColor("#3E4C59"))
    c.setFont(FONT_R(), 8)
    ref = (ctx.values or {}).get("document.reference") if ctx.mode == "issue" else None
    c.drawString(MARGIN, fy, f"{ref + ' · ' if ref else ''}{info.get('template_id', 'HR-PKG')} | v{ctx.version}")
    c.drawCentredString(w / 2, fy, "Private and Confidential")
    c.drawRightString(w - MARGIN, fy, f"Page {page} of {total}")
    if info.get("initials") and page < total:
        c.drawRightString(w - MARGIN, fy + 18, "Initials: ____________")
    c.restoreState()


def _logo_reader(ctx: RenderContext):
    if not ctx.logo_png:
        return None
    from reportlab.lib.utils import ImageReader
    try:
        return ImageReader(io.BytesIO(ctx.logo_png))
    except Exception:
        return None


SIGN_LINE = "____________________"


def is_signature_line(text) -> bool:
    """A paragraph that is only the signatory's signature token (an imported template's line under "Warm regards")."""
    return isinstance(text, str) and text.strip() == "{{%s}}" % SIGNATURE_TOKEN


def is_employer_party(party) -> bool:
    return str(party or "").strip().lower().startswith("for ")


def party_label(party) -> str:
    """A signature row's party as printed: "(Per)" left by older starter templates is dropped."""
    return re.sub(r"\s*\(Per\)\s*$", "", str(party or ""))


def is_signer_row(name) -> bool:
    """The new hire's own row of a signature table (the one they sign electronically)."""
    return "worker.full_name" in str(name or "")


class SignMark(Flowable):
    """Blank room in a signature table cell, marked so the signature (or the signing date) is stamped exactly there once the
    party signs (renderer.stamp_signatures finds the named destination; its zoom carries the free height)."""

    def __init__(self, width: float, height: float, anchor: str):
        super().__init__()
        self.w, self.h, self.anchor = width, height, anchor

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        c = self.canv
        ax, ay = c.absolutePosition(0, 0)
        if hasattr(c, "_zanchors"):
            c._zanchors.append((self.anchor, ax, ay, self.h))
            rx, ry = c.absolutePosition(self.w, 0)         # the cell's right edge (stamp_signatures keeps inside it)
            c._zanchors.append((self.anchor + "-r", rx, ry, self.h))


def _signature_data_uri(ctx: "RenderContext") -> Optional[str]:
    if not ctx.signature_png:
        return None
    import base64
    return "data:image/png;base64," + base64.b64encode(ctx.signature_png).decode("ascii")


def _fit(reader, max_w: float, max_h: float) -> tuple[float, float]:
    w, h = reader.getSize()
    scale = min(max_w / w, max_h / h, 1.0 if w <= max_w and h <= max_h else 10)
    return w * scale, h * scale


def _logo_css(ctx: RenderContext, max_h: int, max_w: int) -> str:
    size = logo_size.scale_of(ctx.logo_png)
    return f"max-height:{max_h * size:.0f}px;max-width:{max_w * size:.0f}px"


def _logo_data_uri(ctx: RenderContext) -> Optional[str]:
    if not ctx.logo_png:
        return None
    import base64
    return "data:image/png;base64," + base64.b64encode(ctx.logo_png).decode("ascii")


class PdfBuilder:
    """Accumulates one or more documents into a single PDF (each starts on a new page)."""

    def __init__(self, ctx: RenderContext):
        self.ctx = ctx
        self.s = _styles(ctx)
        self.story: list = []
        self.first_orientation: Optional[str] = None
        self._anchor_prefix = ""
        self._current_orient = "portrait"
        self._width_override: Optional[float] = None

    # helpers
    def _signature_image(self, max_w: float, max_h: float):
        """The authorised signatory's signature as a flowable, or None when none was uploaded (or it cannot be read)."""
        if not self.ctx.signature_png:
            return None
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image as RLImage
        try:
            w, h = _fit(ImageReader(io.BytesIO(self.ctx.signature_png)), max_w, max_h)
        except Exception:
            return None
        img = RLImage(io.BytesIO(self.ctx.signature_png), width=w, height=h)
        img.hAlign = "LEFT"
        return img

    def _para(self, text, style="body", extra_notes=True) -> list:
        markup, notes = inline(text, self.ctx)
        out = [Paragraph(markup, self.s[style])]
        if extra_notes:
            out += [Paragraph(escape(n), self.s["note"]) for n in notes]
        return out

    def _cell(self, v, style="cell"):
        if isinstance(v, dict) and "raw" in v:          # placeholder names shown literally (dictionary appendix)
            return Paragraph(f'<font backColor="{HIGHLIGHT}">{escape(v["raw"])}</font>', self.s[style])
        if isinstance(v, dict) and "ex" in v:
            return Paragraph(escape(self.ctx.spell(v["ex"])), self.s["ex"])
        markup, notes = inline(str(v or ""), self.ctx)
        if not notes:
            return Paragraph(markup, self.s[style])
        return [Paragraph(markup, self.s[style])] + [Paragraph(escape(n), self.s["note"]) for n in notes]

    @property
    def width(self) -> float:
        if self._width_override:
            return self._width_override
        if self._current_orient == LETTERHEAD:
            from app.modules.doc_templates import letterhead_design as LD
            m = LD.pdf_margins(self.ctx.brand, self._page_size(LETTERHEAD))
            return self._page_size(LETTERHEAD)[0] - m["left"] - m["right"]
        return self._page_size(self._current_orient)[0] - 2 * MARGIN

    def _page_size(self, orient: str):
        base = LETTER if self.ctx.paper == "LETTER" else A4
        return landscape(base) if orient == "landscape" else portrait(base)     # LETTERHEAD pages are portrait

    def _choice_grid(self, opts: list) -> Table:
        """Tick-box options laid out in even columns: each box always stays on the same line as its own label."""
        style = ParagraphStyle("ck", parent=self.s["body"], fontSize=10, leading=13, spaceAfter=0, leftIndent=12, firstLineIndent=-12)
        longest = max((len(str(o)) for o in opts), default=0)
        cols = 4 if longest <= 16 else 3 if longest <= 26 else 2 if longest <= 48 else 1
        cols = max(1, min(cols, len(opts)))
        cells = [Paragraph(f"{_box_pdf()}&nbsp;{inline(o, self.ctx)[0]}", style) for o in opts]
        cells += [""] * (-len(cells) % cols)
        rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
        t = Table(rows, colWidths=[self.width / cols] * cols, hAlign="LEFT")
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 1),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return t

    def _control_block(self, d: dict) -> Table:
        status = self.ctx.status_text or DRAFT_STATUS
        rows = [
            ("Template ID", d["template_id"]), ("Template version", f"v{self.ctx.version}"),
            ("Document type", d["doc_type"]), ("Legal risk level", d["risk"]), ("Sensitivity level", d["sensitivity"]),
            ("Owner", "HR"), ("Effective date", self.ctx.effective_date or "—"), ("Status", status),
        ]
        cells = [(Paragraph(escape(k), self.s["ctrl_b"]), Paragraph(escape(v), self.s["ctrl"])) for k, v in rows]
        wide = self._current_orient == "landscape"
        if wide:   # label/value pairs side by side, so landscape one-pagers keep their height
            data = [[*cells[i], *cells[i + 4]] for i in range(4)]
            t = Table(data, colWidths=[100, 150, 100, 240], hAlign="LEFT")
            status_cell, label_cols = (3, 3), (0, 2)
        else:
            data = [list(c) for c in cells]
            t = Table(data, colWidths=[110, 210], hAlign="LEFT")
            status_cell, label_cols = (1, 7), (0,)
        cmds = [("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
        cmds += [("BACKGROUND", (c, 0), (c, -1), colors.HexColor("#EEF2F7")) for c in label_cols]
        if self.ctx.draft:
            cmds.append(("TEXTCOLOR", status_cell, status_cell, colors.HexColor("#B42318")))
        t.setStyle(TableStyle(cmds))
        return t

    def _table(self, headers, rows, widths=None, total=None, compact=False) -> Table:
        n = len(headers)
        widths = widths or [1.0 / n] * n
        cw = [self.width * f for f in widths]
        th, td = ("th_c", "cell_c") if compact else ("th", "cell")
        # header cells hold placeholders too: an imported template's first row is often data ("Position | {{…}}")
        data = [[Paragraph(inline(str(h or ""), self.ctx)[0], self.s[th]) for h in headers]]
        data += [[self._cell(v, td) for v in r] for r in rows]
        if total:
            data.append([self._cell(f"**{v}**" if v else "", td) for v in total])
        min_h = 14 if compact else 20
        heights = [None] + [None if any(r) else min_h for r in rows] + ([None] if total else [])
        t = Table(data, colWidths=cw, repeatRows=1, rowHeights=heights)
        st = _grid_style(self.ctx, len(data), total=bool(total))
        if compact:
            st.add("TOPPADDING", (0, 0), (-1, -1), 3)
            st.add("BOTTOMPADDING", (0, 0), (-1, -1), 3)
        t.setStyle(st)
        return t

    # blocks
    def add_document(self, d: dict, blocks: list[dict], *, draft: Optional[bool] = None) -> None:
        orient = d.get("orientation", "portrait")
        letterhead = self.ctx.letterhead_for(d.get("category")) and orient == "portrait"
        if letterhead:
            orient = LETTERHEAD
        if self.first_orientation is None:
            self.first_orientation = orient
        else:
            self.story += [NextPageTemplate(orient), PageBreak()]
        self._current_orient = orient
        self._anchor_prefix = d.get("category", "doc")
        self.story.append(_DocMarker({"key": d.get("category"), "title": d["title"], "template_id": d["template_id"],
                                      "draft": self.ctx.draft if draft is None else draft, "initials": d.get("initials", False),
                                      "letterhead": letterhead}))
        if d.get("control", True) and self.ctx.show_placeholders:
            self.story += [self._control_block(d), Spacer(1, 4 if orient == "landscape" else 10)]
        self.story += self._flow(blocks)

    def _flow(self, blocks: list[dict]) -> list:
        """Flowables for blocks; a heading stays on the same page as the small table or form that follows it."""
        out, i = [], 0
        while i < len(blocks):
            b = blocks[i]
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            if not self._width_override and b["t"] in ("h2", "h3") and nxt and nxt["t"] in ("table", "kv", "fields", "textbox", "checks", "signature")                     and len(nxt.get("rows", [])) <= 14:
                head = [f for f in self._block(b) if not isinstance(f, CondPageBreak)]
                body = []
                for f in self._block(nxt):          # nested KeepTogether mis-measures; flatten it into this one
                    body += list(f._content) if isinstance(f, KeepTogether) else [f]
                out.append(KeepTogether(head + body))
                i += 2
                continue
            out += self._block(b)
            i += 1
        return out

    def _block(self, b: dict) -> list:
        t, s, ctx = b["t"], self.s, self.ctx
        if t in ("h1", "h2", "h3"):
            lead = [CondPageBreak(60)] if t != "h1" and not self._width_override else []
            return lead + self._para(b["text"], t)
        if t == "p":
            if is_signature_line(b["text"]) and ctx.mode != "template":
                img = self._signature_image(180, 48)
                return [img] if img is not None else self._para(SIGN_LINE, b.get("style", "body"))
            return self._para(b["text"], b.get("style", "body"))
        if t == "center":
            return self._para(b["text"], "center")
        if t == "note":
            if "{{" in b["text"]:                # v2 notes carry a value token (velocity motto, affidavit stamp note)
                return self._para(b["text"], "note")
            return [Paragraph(escape(ctx.spell(b["text"])), s["note"])]
        if t in ("bullets", "numbered"):
            out = []
            for i, item in enumerate(b["items"], 1):
                lead = f"{i}." if t == "numbered" else "•"
                text = item if item else "________________________________________________"
                markup, notes = inline(text, ctx)
                st = ParagraphStyle("li", parent=s["body"], leftIndent=18, bulletIndent=4, spaceAfter=3,
                                    bulletFontName=s["body"].fontName)
                out.append(Paragraph(markup, st, bulletText=lead))
                out += [Paragraph(escape(n), ParagraphStyle("lin", parent=s["note"], leftIndent=18)) for n in notes]
            return out + [Spacer(1, 3)]
        if t == "kv":
            data = [[Paragraph(f"<b>{inline(k, ctx)[0]}</b>", s["cell"]), self._cell(v)] for k, v in b["rows"]]   # labels may hold tokens
            tb = Table(data, colWidths=[self.width * 0.3, self.width * 0.7])
            st = _grid_style(ctx, len(data), header=False)
            st.add("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E8EEF7"))
            tb.setStyle(st)
            return [tb, Spacer(1, 8)]
        if t == "table":
            gap = 4 if (self._width_override or self._current_orient == "landscape") else 8
            return [self._table(b["headers"], b["rows"], b.get("widths"), b.get("total"), b.get("compact")), Spacer(1, gap)]
        if t == "hook":
            return self._hook(b["key"])
        if t == "notice":
            inner = []
            for item in b["items"]:
                inner += self._hook(item["key"], small=True) if isinstance(item, dict) else self._para(item, "small")
            tb = Table([[inner]], colWidths=[self.width])
            tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#E6F4FB")),
                                    ("BOX", (0, 0), (-1, -1), 1, colors.HexColor(ctx.accent)),
                                    ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                                    ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
            return [tb, Spacer(1, 10)]
        if t == "checks":
            opts = list(b["options"])
            out = self._para(f"**{b['label']}**", "label")
            if b.get("hook"):
                res = ctx.clause_value(b["hook"])
                if res is None:
                    out += self._hook(b["hook"])
                elif res[0] == "text":
                    opts = [ln.strip() for ln in res[1].splitlines() if ln.strip()] + opts
                elif res[0] == "na":
                    return out + [Paragraph("Not collected for this role.", s["note"])]
            return out + [self._choice_grid(opts), Spacer(1, 4)]
        if t == "fields":
            return [self._fields(b["rows"], b.get("cols", 2)), Spacer(1, 6)]
        if t == "textbox":
            hint = Paragraph(escape(ctx.spell(b.get("hint") or "")), s["ex"])
            box = Table([[hint]], colWidths=[self.width], rowHeights=[max(1, b.get("lines", 3)) * 15 + 8])
            box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, BORDER), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            parts = self._para(f"**{b['label']}**", "label") + [box]
            return (parts if self._width_override else [KeepTogether(parts)]) + [Spacer(1, 8)]
        if t == "consent":
            markup, _ = inline(b["text"], ctx)
            out = [Paragraph(f"{_box_pdf()}&nbsp;&nbsp;{markup}", ParagraphStyle("cs", parent=s["body"], leftIndent=16, firstLineIndent=-16))]
            for a in b.get("after", []):
                out += self._para(a, "small")
            return out
        if t == "signature":
            return self._signature(b)
        if t == "clause":
            return self._clause(b)
        if t == "pagebreak":
            return [PageBreak()]
        if t == "anchor":
            return [Paragraph(f'<a name="{self._anchor_prefix}-{b["name"]}"/>', s["small"])]
        if t == "toc":
            out = []
            for num, title in b["entries"]:
                anchor = f"cl{num}" if num else ("sched1" if title.startswith("Schedule") else "signatures")
                label = f"{num}&nbsp;&nbsp;{escape(title)}" if num else escape(title)
                out.append(Paragraph(f'<a href="#{self._anchor_prefix}-{anchor}" color="{ctx.primary}">{label}</a>',
                                     ParagraphStyle("toc", parent=s["body"], spaceAfter=2, leftIndent=0 if num else 0)))
            return out
        if t == "cover":
            lines = b["lines"]
            out = [Spacer(1, 120)] + self._para(lines[0], "cover")
            for ln in lines[1:]:
                out += self._para(ln, "cover_sub")
            return out + [PageBreak()]
        if t == "letterhead" and self._current_orient == LETTERHEAD:
            return []                                    # printed by the letterhead page itself
        if t == "letterhead":
            left = (self._para(f"**{b.get('name', '{{employer.legal_name}}')}**", "h3")
                    + self._para(b.get("address", "{{employer.registered_address}}"), "small"))
            reader, logo_col = _logo_reader(ctx), 160
            if reader is not None:
                from reportlab.platypus import Image as RLImage
                size = logo_size.scale_of(ctx.logo_png)
                lw, lh = (v * size for v in _fit(reader, 150, 46))
                logo_col = max(logo_col, 150 * size + 10)
                logo = RLImage(io.BytesIO(ctx.logo_png), width=lw, height=lh)
                logo.hAlign = "RIGHT"
            elif ctx.show_placeholders:
                logo = Table([[Paragraph(f"[{(ctx.org_label or 'COMPANY').split(' ')[0]} LOGO – insert approved asset]", s["ex"])]],
                             colWidths=[150], rowHeights=[46])
                logo.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#9AA5B1")),
                                          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
            else:
                logo = ""                                            # no logo uploaded: the letterhead is just the company
            tb = Table([[left, logo]], colWidths=[self.width - logo_col, logo_col])
            tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                    ("LINEBELOW", (0, 0), (-1, 0), 1, colors.HexColor(ctx.primary)),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
            return [tb, Spacer(1, 10)]
        if t == "activities":
            return self._activities()
        if t == "columns":
            gap = 14
            col_w = (self.width - gap) / 2
            saved, self._width_override = self._width_override, col_w
            try:
                left, right = self._flow(b["left"]), self._flow(b["right"])
            finally:
                self._width_override = saved
            tb = Table([[left, "", right]], colWidths=[col_w, gap, col_w])
            tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                    ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
            return [tb]
        if t == "chart":
            inner = [Paragraph(f"<b>{escape(b['title'])}</b>", s["cell"]), Spacer(1, 4), Paragraph(escape(b["note"]), s["ex"])]
            tb = Table([[inner]], colWidths=[self.width], rowHeights=[130])
            tb.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#9AA5B1")),
                                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAFBFC")),
                                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 12)]))
            return [tb, Spacer(1, 10)]
        raise ValueError(f"unknown block {t}")

    def _hook(self, key: str, small=False) -> list:
        res = self.ctx.clause_value(key)
        style = "small" if small else "body"
        if res is None:
            mark = f'<font backColor="{HIGHLIGHT}">{escape(placeholder_text(_hook_token(key).strip("{}"), self.ctx))}</font>'
            return [Paragraph(mark, self.s[style]), Paragraph(escape(C.CLAUSES[key][1]), self.s["note"])]
        if res[0] == "na":
            return [Paragraph("Not used.", self.s[style])]
        return [Paragraph(escape(p.strip()).replace("\n", "<br/>"), self.s[style]) for p in re.split(r"\n\s*\n", res[1]) if p.strip()]

    def _clause(self, b: dict) -> list:
        num, s = b["num"], self.s
        anchor = f'<a name="{self._anchor_prefix}-{b["anchor"]}"/>' if b.get("anchor") else ""
        head = f"{anchor}{num}&nbsp;&nbsp;{escape(self.ctx.spell(b['title']))}" if num else f"{anchor}{escape(b['title'])}"
        out = [CondPageBreak(70), Paragraph(head, s["h3"])]
        sub = 0
        for item in b["items"]:
            if isinstance(item, str):
                if num:
                    sub += 1
                    markup, notes = inline(item, self.ctx)
                    st = ParagraphStyle("sc", parent=s["body"], leftIndent=30, firstLineIndent=-30)
                    out.append(Paragraph(f"{num}.{sub}&nbsp;&nbsp;&nbsp;{markup}", st))
                    out += [Paragraph(escape(n), ParagraphStyle("scn", parent=s["note"], leftIndent=30)) for n in notes]
                else:
                    out += self._para(item)
            elif item.get("t") == "hook" and num:
                sub += 1
                inner = self._hook(item["key"])
                st = ParagraphStyle("sch", parent=s["body"], leftIndent=30, firstLineIndent=-30)
                first = inner[0]
                out.append(Paragraph(f"{num}.{sub}&nbsp;&nbsp;&nbsp;{first.text}", st))
                for extra in inner[1:]:
                    extra.style = ParagraphStyle("sci", parent=extra.style, leftIndent=30)
                    out.append(extra)
            else:
                for f in self._block(item):
                    if isinstance(f, Paragraph):        # the bullet moves with its text (it stayed at the margin before)
                        f.style = ParagraphStyle("ind", parent=f.style, leftIndent=f.style.leftIndent + 30,
                                                 bulletIndent=(f.style.bulletIndent or 0) + 30)
                    out.append(f)
        return out

    def _fields(self, rows, cols) -> Table:
        s, cells = self.s, []
        for label, value, example in rows:
            if "{{" in value:
                markup, _ = inline(value, self.ctx)
                val = Paragraph(markup, s["cell"])
            else:
                val = Paragraph(escape(self.ctx.spell(value)), s["ex"])
            box = Table([[val]], colWidths=[self.width / cols - 14], rowHeights=[20])
            box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, BORDER), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            cell = [Paragraph(escape(self.ctx.spell(label)), s["label"]), box]
            if example:
                cell.append(Paragraph(escape(self.ctx.spell(example)), s["ex"]))
            cells.append(cell)
        while len(cells) % cols:
            cells.append("")
        grid = [cells[i:i + cols] for i in range(0, len(cells), cols)]
        tb = Table(grid, colWidths=[self.width / cols] * cols)
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return tb

    def _signature(self, b: dict) -> list:
        s, ctx = self.s, self.ctx
        out = []
        if b.get("statement"):
            out += self._para(b["statement"])
        from app.modules.doc_templates.renderer import DATE_ANCHOR, SIGNATURE_ANCHOR
        data = [[Paragraph(h, s["th"]) for h in ("Party", "Name", "Title", "Signature", "Date")]]
        sig_w, date_w = self.width * 0.2 - 12, self.width * 0.18 - 12
        marked = False
        for party, name, title, dt in b["rows"]:
            employer = is_employer_party(party)
            esign = ctx.esign and ctx.mode == "issue"
            img = self._signature_image(sig_w, 34) if employer and ctx.mode == "issue" else None
            date_cell = self._cell(dt)
            if employer:
                sig_note = "Issued electronically by the employer" if esign else ""
                if img is not None:              # the authorised signatory's signature from the Company Profile
                    sig_cell = [img] + ([Paragraph(escape(sig_note), s["ex"])] if sig_note else [])
                elif esign:                      # countersigned later: the signature is stamped in this cell
                    sig_cell = [SignMark(sig_w, 30, SIGNATURE_ANCHOR.format(party="employer"))]
                else:
                    sig_cell = Paragraph("", s["ex"])
            elif esign and is_signer_row(name) and not marked:
                # E2E: the new hire's signature and date are stamped in their own cells, never on a separate page
                marked = True
                sig_cell = [SignMark(sig_w, 30, SIGNATURE_ANCHOR.format(party="candidate"))]
                if not str(dt or "").strip():
                    date_cell = [SignMark(date_w, 24, DATE_ANCHOR.format(party="candidate"))]
            else:                                # a witness or a manager signs by hand: their cell is left blank
                sig_cell = Paragraph("", s["ex"])
            data.append([self._cell(party_label(party)), self._cell(name), self._cell(title), sig_cell, date_cell])
        # rows grow with their content (a long company name or date never spills out of its cell); the bottom padding
        # leaves room to sign by hand
        tb = Table(data, colWidths=[self.width * f for f in (0.22, 0.21, 0.19, 0.2, 0.18)], repeatRows=1)
        tb.setStyle(_grid_style(ctx, len(data)))
        tb.setStyle(TableStyle([("BOTTOMPADDING", (0, 1), (-1, -1), 10), ("VALIGN", (0, 1), (-1, -1), "TOP")]))
        return (out + [tb] if self._width_override else [KeepTogether(out + [tb])]) + [Spacer(1, 10)]

    def _activities(self) -> list:
        ctx, s = self.ctx, self.s
        headers = ["Organisation", "Role", "Hours per week", "Paid / unpaid", "Approved (Y/N)"]
        widths = [0.28, 0.24, 0.16, 0.16, 0.16]
        acts = ctx.activities if ctx.mode == "issue" else None
        out = []
        if acts is None:
            if ctx.mode == "issue":
                out.append(Paragraph(f'<font backColor="{HIGHLIGHT}">{{{{worker.outside_activities}}}}</font>', s["small"]))
            rows = blank_rows(3, 5)
        elif acts.get("none"):
            rows = [["None declared", "—", "—", "—", "—"]]
        else:
            rows = [[r.get("organisation", ""), r.get("role", ""), str(r.get("hours", "")), r.get("paid", ""),
                     "Y" if r.get("approved") else "N"] for r in acts.get("rows", [])] or [["None declared", "—", "—", "—", "—"]]
        return out + [self._table(headers, rows, widths), Spacer(1, 6)]

    def build(self) -> bytes:
        buf = io.BytesIO()
        first = self.first_orientation or "portrait"
        kinds = ("portrait", "landscape") + ((LETTERHEAD,) if self.ctx.brand is not None else ())
        order = [first] + [o for o in kinds if o != first]
        templates = []
        for o in order:
            size = self._page_size(o)
            if o == LETTERHEAD:
                from app.modules.doc_templates import letterhead_design as LD
                m = LD.pdf_margins(self.ctx.brand, size)
                frame = Frame(m["left"], m["bottom"], size[0] - m["left"] - m["right"], size[1] - m["top"] - m["bottom"],
                              id=f"f-{o}", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
                brand = self.ctx.brand
                templates.append(PageTemplate(id=o, frames=[frame], pagesize=size,
                                              onPage=lambda canv, _doc, _s=size: LD.draw_pdf_page(canv, brand, _s)))
                continue
            frame = Frame(MARGIN, MARGIN, size[0] - 2 * MARGIN, size[1] - 2 * MARGIN, id=f"f-{o}",
                          leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
            templates.append(PageTemplate(id=o, frames=[frame], pagesize=size))
        doc = BaseDocTemplate(buf, pagesize=self._page_size(first), leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                              bottomMargin=MARGIN, pageTemplates=templates, title="Offer package", author=self.ctx.org_label or "HR")
        doc.build(self.story, canvasmaker=_canvas_class({"ctx": self.ctx}))
        return buf.getvalue()


_CHECKBOX = {"path": None}
_CHECKBOX_LOCK = __import__("threading").Lock()


def _checkbox_png() -> str:
    """Path of a crisp empty checkbox image, made once per process in a private temporary folder (mkdtemp: unpredictable,
    owner-only), under a lock so concurrent first renders never see a half-written file."""
    if _CHECKBOX["path"]:
        return _CHECKBOX["path"]
    with _CHECKBOX_LOCK:
        if not _CHECKBOX["path"]:
            import os
            import tempfile
            from PIL import Image, ImageDraw
            img = Image.new("RGBA", (96, 96), (255, 255, 255, 0))
            ImageDraw.Draw(img).rectangle([6, 6, 89, 89], fill=(255, 255, 255, 255), outline=(31, 41, 51, 255), width=7)
            path = os.path.join(tempfile.mkdtemp(prefix="zhr-pkg-"), "checkbox.png")
            img.save(path, "PNG")
            _CHECKBOX["path"] = path
    return _CHECKBOX["path"]


def _box_pdf() -> str:
    """Paragraph markup for an empty checkbox (the image is made on first use, so importing never touches the disk)."""
    return f'<img src="{_checkbox_png()}" width="8.5" height="8.5" valign="-1"/>'


def blank_rows(n, cols):
    return [[""] * cols for _ in range(n)]


def doc_meta(category: str, ctx: RenderContext) -> dict:
    """The document's description: the context's (organisation documents, the organisation's mode), else the platform's."""
    return ctx.meta or C.DOCS.get(category) or {
        "category": category,
        "title": category.replace("_", " ").title(),
        "template_id": category,
        "doc_type": "",
        "risk": "",
        "sensitivity": "",
        "orientation": "portrait",
        "family_id": "",
        "initials": False,
        "pages": "",
        "signers": 0,
    }


def render_pdf(category: str, ctx: RenderContext) -> bytes:
    d = doc_meta(category, ctx)
    b = PdfBuilder(ctx)
    b.add_document(d, blocks(category, ctx))
    return b.build()


def render_affidavit_schedule(ctx: RenderContext, declared_at: str = "") -> bytes:
    """Schedule A of the Affidavit of Employment Exclusivity: the deponent's own declaration, made when signing."""
    d = dict(C.DOCS["exclusivity_affidavit"], title="Affidavit of Employment Exclusivity – Schedule A", control=False)
    b = PdfBuilder(ctx)
    b.add_document(d, [
        C.H2("Schedule A – Disclosed outside activities"),
        C.P("Declared by {{worker.full_name}} as part of signing the Affidavit of Employment Exclusivity"
            + (f" on {declared_at}." if declared_at else ".")),
        {"t": "activities"},
        C.NOTE("This schedule forms part of the affidavit. Approval of any listed activity is recorded separately by the employer."),
    ])
    return b.build()


def render_template_set(ctx: RenderContext) -> bytes:
    """Cover sheet + all 10 templates (placeholders shown) + Placeholder Dictionary appendix, as one PDF."""
    b = PdfBuilder(ctx)
    cover = {"category": "_cover", "title": "Offer Package – Template Set", "template_id": "HR-PKG-000", "orientation": "portrait",
             "control": False}
    rows = [[str(i), d["title"], d["template_id"], d["doc_type"], d["pages"], d["signers"]]
            for i, d in enumerate(C.documents(), 1)]
    b.add_document(cover, [
        C.H1("Offer Package – Template Set"),
        C.P(f"{(ctx.org_label.title() + ' ') if ctx.org_label else ''}HR offer-package templates, version {ctx.version}. Each document starts on a new page with "
           "its own document-control block."),
        {"t": "table", "headers": ["#", "Document", "Template ID", "Type", "Pages (est.)", "Who signs"], "rows": rows,
         "widths": [0.05, 0.3, 0.13, 0.17, 0.11, 0.24], "compact": True},
        C.H3("Placeholder conventions"),
        {"t": "table", "headers": ["Convention", "Meaning"], "widths": [0.32, 0.68], "rows": [
            [{"raw": "{{object.field}}"}, "Data filled from the HR system. Highlighted in yellow until it is filled."],
            [{"raw": "{{clause:topic}}"}, "Wording local employment counsel must supply. A grey italic drafting note follows each hook."],
            [{"raw": "{{required_clause_block}}"}, "A group of jurisdiction-specific conditions or rights."],
        ]},
        {"t": "note", "text": "Acknowledgement of receipt, signature of an agreement and consent to optional data processing are "
                              "always captured separately."},
    ], draft=True)
    for d in C.documents():
        b.add_document(d, blocks(d["category"], ctx))
    appendix = {"category": "_dictionary", "title": "Placeholder Dictionary", "template_id": "HR-PKG-000",
                "orientation": "portrait", "control": False}
    drows = [[r["placeholder"], r["meaning"], r["source"], "Y" if r["required"] else "N", ", ".join(r["used_in"])]
             for r in C.dictionary()]
    b.add_document(appendix, [
        C.H1("Appendix – Placeholder Dictionary"),
        {"t": "table", "headers": ["Placeholder", "Meaning", "Data source", "Required (Y/N)", "Used in documents"],
         "rows": [[{"raw": r[0]}] + r[1:] for r in drows], "widths": [0.3, 0.3, 0.12, 0.1, 0.18], "compact": True},
    ], draft=True)
    return b.build()


# ── HTML (what the candidate reads before signing) ──────────────────────────────────────────────────────────────────
def render_html(category: str, ctx: RenderContext, *, document_number: str = "") -> str:
    d = doc_meta(category, ctx)
    hx = _Html(ctx)
    hx.letterhead = ctx.letterhead_for(category) and d.get("orientation", "portrait") == "portrait"
    body = "".join(hx.block(b) for b in blocks(category, ctx))
    status = ctx.status_text or DRAFT_STATUS
    ctrl = "" if not ctx.show_placeholders else "".join(f"<tr><th>{_html.escape(k)}</th><td>{_html.escape(v)}</td></tr>" for k, v in [
        ("Template ID", d["template_id"]), ("Template version", f"v{ctx.version}"), ("Document type", d["doc_type"]),
        ("Legal risk level", d["risk"]), ("Sensitivity level", d["sensitivity"]), ("Owner", "HR"),
        ("Effective date", ctx.effective_date or "—"), ("Status", status)])
    wm = f'<div class="wm">{WATERMARK}</div>' if ctx.draft and ctx.mode == "template" else ""
    p, a = ctx.primary, ctx.accent
    if hx.letterhead:
        return _letterhead_html(ctx, d, body, ctrl, wm, document_number)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_html.escape(d['title'])}</title><style>
body{{font-family:'Noto Sans',Calibri,Arial,Helvetica,sans-serif;font-size:11pt;line-height:1.15;color:#1F2933;margin:0;background:#fff}}
.page{{max-width:{'1000' if d['orientation'] == 'landscape' else '760'}px;margin:0 auto;padding:24px;position:relative}}
header.run{{display:flex;justify-content:space-between;align-items:center;gap:12px;border-bottom:1px solid {p};padding-bottom:6px;margin-bottom:14px;font-size:9pt}}
header.run b{{color:{p}}} .logo{{border:1px dashed #9AA5B1;color:{GREY_TEXT};font-size:7pt;padding:3px 8px}}
footer.run{{display:flex;justify-content:space-between;border-top:1px solid #C8CED6;margin-top:18px;padding-top:6px;font-size:8pt;color:#3E4C59}}
h1{{font-size:18pt;color:{p};margin:6px 0 8px}} h2{{font-size:14pt;margin:14px 0 6px}} h3{{font-size:12pt;margin:10px 0 4px}}
p{{margin:0 0 6pt}} .center{{text-align:center;font-weight:bold;font-size:16pt;color:{p}}}
table{{border-collapse:collapse;width:100%;margin:4px 0 10px;font-size:10pt}} td,th{{border:.5pt solid #C8CED6;padding:4pt;vertical-align:top;text-align:left}}
table.grid thead th{{background:{p};color:#fff}} table.grid tbody tr:nth-child(even){{background:#F2F4F7}}
table.grid tr.total td{{background:#E3E8EF;font-weight:bold}} table.kv th{{background:#E8EEF7;width:30%}}
table.ctrl{{width:auto;font-size:8pt}} table.ctrl th{{background:#EEF2F7}} table.ctrl tr:last-child td{{color:{'#B42318' if ctx.draft else '#1F2933'};font-weight:bold}}
mark.ph{{background:{HIGHLIGHT};padding:0 2px}} .note{{font-style:italic;color:{GREY_TEXT};font-size:9pt}} .ex{{font-style:italic;color:{GREY_TEXT}}}
.notice{{background:#E6F4FB;border:1px solid {a};padding:10px 12px;margin:8px 0 12px;font-size:9.5pt}}
.box{{border:.5pt solid #C8CED6;min-height:20px;padding:3px 6px}} .fields{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 14px;margin-bottom:8px}}
.lbl{{font-weight:bold;font-size:9.5pt;margin-bottom:2px}} .clause{{margin-left:30px;text-indent:-30px}} .indent{{margin-left:30px}}
.chart{{border:1px solid #9AA5B1;background:#FAFBFC;padding:30px 14px;margin:8px 0}}
.wm{{position:fixed;top:45%;left:50%;transform:translate(-50%,-50%) rotate(-35deg);font-size:60px;font-weight:bold;color:rgba(140,148,158,.15);pointer-events:none;white-space:nowrap;z-index:0}}
.toc a{{color:{p};text-decoration:none}}
</style></head><body>{wm}<div class="page">
<header class="run"><b>{_html.escape(ctx.header_text)}</b>{(f'<img src="{_logo_data_uri(ctx)}" alt="{_html.escape(ctx.org_label or "Company")} logo" style="{_logo_css(ctx, 28, 160)}">') if ctx.logo_png else (f'<span class="logo">[{_html.escape((ctx.org_label or "COMPANY").split(" ")[0])} LOGO – insert approved asset]</span>' if ctx.show_placeholders else '<span></span>')}<span>{_html.escape(d['title'])}</span></header>
{f'<table class="ctrl">{ctrl}</table>' if ctrl else ''}
{body}
<footer class="run"><span>{d['template_id']} | v{_html.escape(ctx.version)}{(' · ' + _html.escape(document_number)) if document_number else ''}</span><span>Private and Confidential</span><span></span></footer>
</div></body></html>"""


def _letterhead_html(ctx: RenderContext, d: dict, body: str, ctrl: str, wm: str, document_number: str) -> str:
    """The offer letter as the candidate reads it: the organisation's branded letterhead around the same blocks."""
    from app.modules.doc_templates import letterhead_design as LD
    p = ctx.primary
    # the package's class-based styles, scoped to the letter's text (the letterhead itself uses inline styles only)
    css = (f"<style>.lh-body h1{{font-size:17px;color:{ctx.brand.primary};margin:18px 0 10px;text-transform:uppercase;letter-spacing:.4px}}"
           f".lh-body h2{{font-size:15px;color:{ctx.brand.primary};margin:16px 0 6px}} .lh-body h3{{font-size:14px;margin:12px 0 4px}}"
           ".lh-body p{margin:0 0 8px} .lh-body table{border-collapse:collapse;width:100%;margin:4px 0 10px;font-size:13px}"
           ".lh-body td,.lh-body th{border:.5pt solid #C8CED6;padding:4pt;vertical-align:top;text-align:left}"
           f".lh-body table.grid thead th{{background:{p};color:#fff}} .lh-body table.kv th{{width:30%}}"
           f".lh-body mark.ph{{background:{HIGHLIGHT};padding:0 2px}} .lh-body .note,.lh-body .ex{{font-style:italic;color:{GREY_TEXT};font-size:12px}}"
           f".lh-body .notice{{border:1px solid {ctx.brand.accent};padding:10px 12px;margin:8px 0 12px;font-size:13px}}"
           ".lh-body .box{border:.5pt solid #C8CED6;min-height:20px;padding:3px 6px}"
           ".lh-body .fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 14px;margin-bottom:8px}"
           ".lh-body .lbl{font-weight:bold;font-size:13px;margin-bottom:2px} .lh-body .clause{margin-left:30px;text-indent:-30px}"
           ".lh-body .indent{margin-left:30px} .lh-body .center{text-align:center;font-weight:bold;font-size:18px}"
           ".lh-body table.ctrl{width:auto;font-size:11px}"
           ".wm{position:fixed;top:45%;left:50%;transform:translate(-50%,-50%) rotate(-35deg);font-size:60px;font-weight:bold;"
           "color:rgba(140,148,158,.15);pointer-events:none;white-space:nowrap;z-index:2}</style>")
    inner = (css + wm + '<div class="lh-body">' + (f'<table class="ctrl">{ctrl}</table>' if ctrl else "") + body + "</div>")
    ref = " · ".join(x for x in (document_number, f"{d['template_id']} | v{ctx.version}") if x)
    return LD.html_page(ctx.brand, inner, title=d["title"], footnote=ref)


class _Html:
    def __init__(self, ctx):
        self.ctx = ctx
        self.letterhead = False

    def il(self, text):
        markup, notes = inline(text, self.ctx, "html")
        return markup + "".join(f'<div class="note">{_html.escape(n)}</div>' for n in notes)

    def cell(self, v):
        if isinstance(v, dict) and v.get("sig"):
            note = f'<div class="ex">{_html.escape(v.get("ex") or "")}</div>' if v.get("ex") else ""
            return f'<img src="{v["sig"]}" alt="Signature" style="max-height:34px;max-width:140px">{note}'
        if isinstance(v, dict) and "ex" in v:
            return f'<span class="ex">{_html.escape(self.ctx.spell(v["ex"]))}</span>'
        return self.il(str(v or "")) or "&nbsp;"

    def hook(self, key):
        res = self.ctx.clause_value(key)
        if res is None:
            label = placeholder_text(_hook_token(key).strip("{}"), self.ctx)
            return f'<p><mark class="ph">{_html.escape(label)}</mark></p><div class="note">{_html.escape(C.CLAUSES[key][1])}</div>'
        if res[0] == "na":
            return "<p>Not used.</p>"
        return "".join(f"<p>{_html.escape(p.strip()).replace(chr(10), '<br/>')}</p>" for p in re.split(r"\n\s*\n", res[1]) if p.strip())

    def table(self, headers, rows, total=None):
        th = "".join(f"<th>{inline(str(h or ''), self.ctx, 'html')[0]}</th>" for h in headers)
        trs = "".join("<tr>" + "".join(f"<td>{self.cell(v)}</td>" for v in r) + "</tr>" for r in rows)
        if total:
            trs += '<tr class="total">' + "".join(f"<td>{_html.escape(v)}</td>" for v in total) + "</tr>"
        return f'<table class="grid"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>'

    def block(self, b) -> str:
        t, ctx = b["t"], self.ctx
        if t in ("h1", "h2", "h3"):
            return f"<{t}>{self.il(b['text'])}</{t}>"
        if t == "p":
            if is_signature_line(b["text"]) and ctx.mode != "template":
                uri = _signature_data_uri(ctx)
                return (f'<p><img src="{uri}" alt="Signature" style="max-height:48px;max-width:180px"></p>' if uri
                        else f"<p>{SIGN_LINE}</p>")
            side = {"p_center": "center", "p_right": "right"}.get(b.get("style"))
            return f'<p style="text-align:{side}">{self.il(b["text"])}</p>' if side else f"<p>{self.il(b['text'])}</p>"
        if t == "center":
            return f'<p class="center">{self.il(b["text"])}</p>'
        if t == "note":
            if "{{" in b["text"]:                # v2 notes carry a value token (velocity motto), as in the PDF
                return f'<div class="note">{self.il(b["text"])}</div>'
            return f'<div class="note">{_html.escape(ctx.spell(b["text"]))}</div>'
        if t in ("bullets", "numbered"):
            tag = "ol" if t == "numbered" else "ul"
            return f"<{tag}>" + "".join(f"<li>{self.il(i) if i else '&nbsp;'}</li>" for i in b["items"]) + f"</{tag}>"
        if t == "kv":
            return '<table class="kv">' + "".join(f"<tr><th>{inline(k, ctx, 'html')[0]}</th><td>{self.cell(v)}</td></tr>"
                                                  for k, v in b["rows"]) + "</table>"
        if t == "table":
            return self.table(b["headers"], b["rows"], b.get("total"))
        if t == "hook":
            return self.hook(b["key"])
        if t == "notice":
            return '<div class="notice">' + "".join(self.hook(i["key"]) if isinstance(i, dict) else f"<p>{self.il(i)}</p>"
                                                    for i in b["items"]) + "</div>"
        if t == "checks":
            opts, extra = list(b["options"]), ""
            if b.get("hook"):
                res = ctx.clause_value(b["hook"])
                if res is None:
                    extra = self.hook(b["hook"])
                elif res[0] == "text":
                    opts = [ln.strip() for ln in res[1].splitlines() if ln.strip()] + opts
                else:
                    return f'<p class="lbl">{self.il(b["label"])}</p><div class="note">Not collected for this role.</div>'
            return (f'<p class="lbl">{self.il(b["label"])}</p>{extra}<p>' +
                    " &nbsp; ".join(f"{BOX} {self.il(o)}" for o in opts) + "</p>")
        if t == "fields":
            cells = []
            for label, value, example in b["rows"]:
                val = self.il(value) if "{{" in value else f'<span class="ex">{_html.escape(ctx.spell(value))}</span>'
                ex = f'<div class="ex">{_html.escape(ctx.spell(example))}</div>' if example else ""
                cells.append(f'<div><div class="lbl">{_html.escape(ctx.spell(label))}</div><div class="box">{val}</div>{ex}</div>')
            return f'<div class="fields">{"".join(cells)}</div>'
        if t == "textbox":
            h = max(1, b.get("lines", 3)) * 18
            return (f'<div class="lbl">{_html.escape(ctx.spell(b["label"]))}</div>'
                    f'<div class="box" style="min-height:{h}px"><span class="ex">{_html.escape(ctx.spell(b.get("hint") or ""))}</span></div>')
        if t == "consent":
            return f"<p>{BOX} {self.il(b['text'])}</p>" + "".join(f"<p>{self.il(a)}</p>" for a in b.get("after", []))
        if t == "signature":
            st = f"<p>{self.il(b['statement'])}</p>" if b.get("statement") else ""
            rows = []
            marked = False
            for party, name, title, dt in b["rows"]:
                note = ""
                employer = is_employer_party(party)
                if ctx.esign and ctx.mode == "issue":
                    if employer:
                        note = "Issued electronically by the employer"
                    elif is_signer_row(name) and not marked:     # the same cell the signature is stamped in on the PDF
                        marked = True
                        note = "Your signature is placed here when you sign"
                uri = _signature_data_uri(ctx) if employer and ctx.mode == "issue" else None
                rows.append([party_label(party), name, title, {"sig": uri, "ex": note} if uri else {"ex": note}, dt])
            return st + self.table(["Party", "Name", "Title", "Signature", "Date"], rows)
        if t == "clause":
            num = b["num"]
            out = [f'<h3 id="{b.get("anchor") or ""}">{num + "&nbsp;&nbsp;" if num else ""}{_html.escape(ctx.spell(b["title"]))}</h3>']
            sub = 0
            for item in b["items"]:
                if isinstance(item, str):
                    if num:
                        sub += 1
                        out.append(f'<p class="clause">{num}.{sub}&nbsp;&nbsp;&nbsp;{self.il(item)}</p>')
                    else:
                        out.append(f"<p>{self.il(item)}</p>")
                elif item.get("t") == "hook" and num:
                    sub += 1
                    out.append(f'<div class="clause">{num}.{sub}&nbsp;&nbsp;&nbsp;</div><div class="indent">{self.hook(item["key"])}</div>')
                else:
                    out.append(f'<div class="indent">{self.block(item)}</div>')
            return "".join(out)
        if t == "pagebreak":
            return '<hr style="border:none;border-top:1px dashed #C8CED6;margin:18px 0">'
        if t == "anchor":
            return f'<a id="{b["name"]}"></a>'
        if t == "toc":
            items = []
            for num, title in b["entries"]:
                anchor = f"cl{num}" if num else ("sched1" if title.startswith("Schedule") else "signatures")
                items.append(f'<li><a href="#{anchor}">{(str(num) + "&nbsp;&nbsp;") if num else ""}{_html.escape(title)}</a></li>')
            return f'<ul class="toc" style="list-style:none;padding-left:0">{"".join(items)}</ul>'
        if t == "cover":
            lines = b["lines"]
            return (f'<div style="text-align:center;padding:40px 0"><h1 style="font-size:26pt">{self.il(lines[0])}</h1>' +
                    "".join(f"<p>{self.il(ln)}</p>" for ln in lines[1:]) + "</div>")
        if t == "letterhead" and self.letterhead:
            return ""                                    # the branded letterhead around the letter already prints it
        if t == "letterhead":
            return (f'<div style="display:flex;justify-content:space-between;border-bottom:1px solid {ctx.primary};padding-bottom:8px;margin-bottom:10px">'
                    f'<div><h3 style="margin:0">{self.il(b.get("name", "{{employer.legal_name}}"))}</h3><div>{self.il(b.get("address", "{{employer.registered_address}}"))}</div></div>'
                    + (f'<img src="{_logo_data_uri(ctx)}" alt="logo" style="{_logo_css(ctx, 60, 180)}"></div>' if ctx.logo_png else
                       f'<div class="logo" style="padding:14px">[{_html.escape((ctx.org_label or "COMPANY").split(" ")[0])} LOGO – insert approved asset]</div></div>'
                       if ctx.show_placeholders else '</div>'))
        if t == "activities":
            acts = ctx.activities if ctx.mode == "issue" else None
            headers = ["Organisation", "Role", "Hours per week", "Paid / unpaid", "Approved (Y/N)"]
            if acts is None:
                pre = '<p><mark class="ph">{{worker.outside_activities}}</mark></p>' if ctx.mode == "issue" else ""
                return pre + self.table(headers, blank_rows(3, 5))
            if acts.get("none") or not acts.get("rows"):
                return self.table(headers, [["None declared", "—", "—", "—", "—"]])
            return self.table(headers, [[r.get("organisation", ""), r.get("role", ""), str(r.get("hours", "")), r.get("paid", ""),
                                         "Y" if r.get("approved") else "N"] for r in acts["rows"]])
        if t == "columns":
            return ('<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px">'
                    f'<div>{"".join(self.block(x) for x in b["left"])}</div><div>{"".join(self.block(x) for x in b["right"])}</div></div>')
        if t == "chart":
            return f'<div class="chart"><b>{_html.escape(b["title"])}</b><div class="ex">{_html.escape(b["note"])}</div></div>'
        return ""
