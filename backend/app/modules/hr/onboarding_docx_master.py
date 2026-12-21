"""Word-layout templates: an organisation's own .docx kept as the master of its document, so issued documents keep its exact
letterhead, fonts, numbering, tables, headers and footers.

When an organisation uploads a Word file that becomes one of its own templates (Word import, or "Set up docs for your
organisation"), the original file is stored next to the template version (``options["docx_master"]``) with the checksum of
the content it was converted to. When a document is issued from that version:

1. the master is filled in place: every ``{{field}}``, ``{{custom.<key>}}`` and ``{{clause:<key>}}`` in body paragraphs,
   table cells, headers and footers is replaced with the hire's value (the mapping step's sample values and blanks are
   replaced by their fields first);
2. any fill-in spot still in the file ("[Name]", "Date: ____", "{{x}}") is filled from the detail it names or removed;
3. the filled Word file becomes a PDF: LibreOffice, else Microsoft Word, else the built-in drawing (app.modules.hr.docx_pdf),
   so it works on every server;
4. that PDF becomes the issued document, and the filled Word file is kept for "Download Word".

An organisation's own PDF template is kept the same way (``options["pdf_master"]``, 2026-12-03): its page stays exactly as
designed and each detail is redrawn in place (app.modules.hr.offer_letter_overlay), as for offer letters.

Documents drawn on the organisation's design get signing marks on their signature and date lines (add_sign_anchors), so
signatures are stamped where the person signs. The block renderer is used only when the template's wording was edited after
upload (the file no longer matches it) or the file cannot be read. The readiness rules are the same either way: a document is
only issued when every value it prints is present.

Paragraph-level filling keeps each paragraph's style, numbering and alignment; a paragraph that contained a placeholder
takes the formatting of its first run.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Callable, Optional

from app.modules.doc_templates import storage

logger = logging.getLogger("zoiko.onboarding.docx_master")

OPTION = "docx_master"
PDF_OPTION = "pdf_master"
TIMEOUT = 90
_TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_BLANK = re.compile(r"\[[^\[\]\n]{1,40}\]|_{5,}")


# ── storing the master ───────────────────────────────────────────────────────────────────────────────────────────────
def content_checksum(content) -> str:
    return hashlib.sha256(json.dumps(content or [], sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def attach(db, variant, data: bytes, *, replacements: Optional[list] = None, filename: str = "") -> None:
    """Keep `data` (a .docx) as the master of `variant` (a draft the organisation owns). `replacements` are the mapping
    step's confirmed {text, key, before} placeholders, applied when the master is filled."""
    from app.modules.doc_templates import content as CT
    key = storage.get_store().put(variant.owner_organization_id, f"docx-master-{variant.canonical_id}-v{variant.version}.docx",
                                  data)
    options = dict(variant.options or {})
    options[OPTION] = {"key": key, "sha256": hashlib.sha256(data).hexdigest(), "content_checksum": content_checksum(variant.content),
                       "replacements": [r for r in (replacements or []) if isinstance(r, dict) and r.get("text") and r.get("key")],
                       "filename": (filename or "")[:200]}
    variant.options = options
    variant.checksum = CT.variant_checksum(variant)
    db.flush()


def attach_pdf(db, variant, data: bytes, *, replacements: Optional[list] = None, filename: str = "") -> bool:
    """Keep `data` (a PDF with real text) as the design of `variant`: issued documents keep its pages and only the details
    change. False when the PDF has no readable text (a scan): its wording is used on the standard design then."""
    from app.modules.doc_templates import content as CT
    from app.modules.hr import offer_letter_overlay as O
    layout = O.layout_from_pdf(data)
    if not any(page.get("words") for page in layout.get("pages") or []):
        return False
    key = storage.get_store().put(variant.owner_organization_id, f"pdf-master-{variant.canonical_id}-v{variant.version}.pdf", data)
    options = dict(variant.options or {})
    options[PDF_OPTION] = {"key": key, "sha256": hashlib.sha256(data).hexdigest(), "content_checksum": content_checksum(variant.content),
                           "layout": layout, "filename": (filename or "")[:200],
                           "replacements": [r for r in (replacements or []) if isinstance(r, dict) and r.get("text") and r.get("key")]}
    variant.options = options
    variant.checksum = CT.variant_checksum(variant)
    db.flush()
    return True


def design_of(db, source: Optional[dict]) -> Optional[tuple]:
    """("docx" | "pdf", master) of the version a document resolves to, if that version keeps an uploaded file's design and
    its wording still matches the file."""
    if not source or source.get("kind") != "variant" or not source.get("variant_id"):
        return None
    from app.modules.doc_templates.models import TemplateVariant
    v = db.get(TemplateVariant, source["variant_id"])
    if v is None:
        return None
    for kind, option in (("docx", OPTION), ("pdf", PDF_OPTION)):
        m = (v.options or {}).get(option)
        if m and m.get("key") and m.get("content_checksum") == content_checksum(v.content):
            return kind, m
    return None


def master_of(db, source: Optional[dict]) -> Optional[dict]:
    """The Word master of the version a document resolves to, if it still matches that version's content."""
    if not source or source.get("kind") != "variant" or not source.get("variant_id"):
        return None
    from app.modules.doc_templates.models import TemplateVariant
    v = db.get(TemplateVariant, source["variant_id"])
    m = (v.options or {}).get(OPTION) if v is not None else None
    if not m or not m.get("key"):
        return None
    if m.get("content_checksum") != content_checksum(v.content):
        return None                                   # wording edited after upload: the Word file no longer matches
    return m


# ── filling ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _paragraphs(doc, with_context: bool = False):
    """Every paragraph of the document: body, tables (nested), headers and footers (with their tables). With
    `with_context`, (paragraph, prefix) where prefix is the row's earlier cells ("Position | ") – the label a blank in a
    table cell follows, as the mapping step read it."""
    def walk(container, prefix=""):
        for p in container.paragraphs:
            yield (p, prefix) if with_context else p
        for t in getattr(container, "tables", []):
            for row in t.rows:
                seen = []
                for cell in row.cells:
                    pre = (" | ".join(seen) + " | ") if seen else ""
                    yield from walk(cell, pre)
                    text = " ".join((cell.text or "").split())
                    if text and text not in seen:
                        seen.append(text)
    yield from walk(doc)
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer,
                     section.even_page_header, section.even_page_footer):
            try:
                if part is not None and not part.is_linked_to_previous:
                    yield from walk(part)
            except Exception:
                continue


def _set_text(p, text: str) -> None:
    runs = p.runs
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def _apply_replacements(text: str, replacements: list, prefix: str = "") -> str:
    if not replacements:
        return text
    from app.modules.hr import docs_setup as DS
    out = DS._apply_placeholders([{"type": "paragraph", "text": prefix + text}], replacements)[0]["text"]
    if not prefix:
        return out
    if out.startswith(prefix):
        return out[len(prefix):]
    return DS._apply_placeholders([{"type": "paragraph", "text": text}], replacements)[0]["text"]


def fill(data: bytes, value_of: Callable[[str], Optional[str]], replacements: Optional[list] = None) -> tuple[bytes, list]:
    """(filled .docx bytes, placeholders left unfilled). `value_of(token)` returns the printed value or None."""
    import docx
    doc = docx.Document(io.BytesIO(data))
    left: list = []
    for p, prefix in _paragraphs(doc, with_context=True):
        original = "".join(r.text for r in p.runs) if p.runs else p.text
        if not original:
            continue
        text = _apply_replacements(original, replacements or [], prefix)

        def sub(m):
            tok = m.group(1).strip()
            v = value_of(tok)
            if v is None:
                left.append(tok)
                return m.group(0)
            return str(v).replace("**", "")
        text = _TOKEN.sub(sub, text)
        if text != original:
            _set_text(p, text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), list(dict.fromkeys(left))


# ── edits written into the file (BUG-33) ────────────────────────────────────────────────────────────────────────────
def _units(blocks: list) -> list:
    """The text units of editable blocks, in order: ("text", t) for a heading, paragraph or list item, ("cell", t) per table
    cell (header cells first)."""
    out = []
    for b in blocks or []:
        t = (b or {}).get("type")
        if t in ("heading", "paragraph"):
            out.append(("text", str(b.get("text") or "")))
        elif t == "list":
            out.extend(("text", str(x or "")) for x in b.get("items") or [])
        elif t == "table":
            out.extend(("cell", str(c or "")) for c in b.get("columns") or [])
            for row in b.get("rows") or []:
                out.extend(("cell", str(c or "")) for c in row or [])
    return out


def _norm(text: str) -> str:
    text = _TOKEN.sub(" ", str(text or ""))
    text = re.sub(r"\[[^\]]*\]|_{2,}|\.{4,}", " ", text)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.lower()).split())


def _body_paragraphs(doc):
    """(paragraph, kind, row prefix) in reading order: body paragraphs and every table cell's paragraphs ("cell")."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    def walk(parent, element, kind="text"):
        for child in element.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                yield Paragraph(child, parent), kind
            elif tag == "tbl":
                table = Table(child, parent)
                for row in table.rows:
                    seen = set()
                    for cell in row.cells:
                        if id(cell._tc) in seen:
                            continue                   # a merged cell repeats in python-docx
                        seen.add(id(cell._tc))
                        yield from walk(cell, cell._tc, "cell")
            elif tag == "sdt":
                content = child.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sdtContent")
                if content is not None:
                    yield from walk(parent, content, kind)
    yield from walk(doc, doc.element.body)


def apply_block_edits(data: bytes, before: list, after: list, replacements: Optional[list] = None) -> Optional[bytes]:
    """The uploaded Word file with the admin's wording edits written into it, so its design (fonts, alignment, tables,
    letterhead) is kept and only the edited text changes (BUG-33). `before` is the document's wording as it was shown for
    editing, `after` the edited wording. Changed paragraphs and cells get their new text in their own formatting, removed
    paragraphs are removed, added ones copy the paragraph before them. None when an edit cannot be placed in the file (a
    table row or column added or removed, or text that cannot be found): the standard layout is used then."""
    import copy
    import difflib
    import docx
    from docx.text.paragraph import Paragraph
    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception:
        return None
    old, new = _units(before), _units(after)
    if [u[1] for u in old] == [u[1] for u in new]:
        return data
    paras = [(p, kind, _norm(_apply_replacements("".join(r.text for r in p.runs) or p.text, replacements or [])))
             for p, kind in _body_paragraphs(doc)]
    paras = [x for x in paras if x[2]]
    # each shown unit -> its paragraph in the file, in order
    where, j = [], 0
    for kind, text in old:
        key = _norm(text)
        found = None
        if key:
            best, best_k = 0.0, None
            for k in range(j, min(len(paras), j + 60)):
                if paras[k][1] != kind:
                    continue
                r = 1.0 if paras[k][2] == key else difflib.SequenceMatcher(None, paras[k][2], key).ratio()
                if r > best:
                    best, best_k = r, k
                if r == 1.0:
                    break
            if best_k is not None and best >= 0.6:
                found, j = paras[best_k][0], best_k + 1
        where.append(found)
    ops = difflib.SequenceMatcher(None, [u for u in old], [u for u in new], autojunk=False).get_opcodes()

    def para_at(i):
        return where[i] if 0 <= i < len(where) else None

    def insert_after(anchor, text):
        el = copy.deepcopy(anchor._p)
        anchor._p.addnext(el)
        p = Paragraph(el, anchor._parent)
        _set_text(p, text)
        return p

    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        olds, news = list(range(i1, i2)), [new[k] for k in range(j1, j2)]
        if any(old[i][0] == "cell" for i in olds) or any(u[0] == "cell" for u in news):
            if tag != "replace" or len(olds) != len(news):
                return None                            # table structure changed: cannot keep the file's table
        last = para_at(i1 - 1)
        for n, i in enumerate(olds):
            p = para_at(i)
            if p is None:
                if not _norm(old[i][1]):
                    continue                           # an empty line in the wording: nothing to change in the file
                return None
            if n < len(news):
                _set_text(p, news[n][1])
                last = p
            else:
                p._p.getparent().remove(p._p)
        for u in news[len(olds):]:
            if last is None:                           # added at the very start: before the next paragraph, in its style
                nxt = para_at(i2) or next((x for x in where if x is not None), None)
                if nxt is None:
                    return None
                el = copy.deepcopy(nxt._p)
                nxt._p.addprevious(el)
                last = Paragraph(el, nxt._parent)
                _set_text(last, u[1])
                continue
            last = insert_after(last, u[1])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def leftover_blanks(data: bytes) -> list[str]:
    """Bracketed or underlined blanks still in a filled file ("[Name]", "______")."""
    import docx
    doc = docx.Document(io.BytesIO(data))
    found = []
    for p in _paragraphs(doc):
        found += _BLANK.findall(p.text or "")
    return found


# ── converting ───────────────────────────────────────────────────────────────────────────────────────────────────────
def soffice_path() -> Optional[str]:
    from app.config import settings
    configured = getattr(settings, "LIBREOFFICE_PATH", "") or os.environ.get("HR_LIBREOFFICE_PATH", "")
    if configured and os.path.exists(configured):
        return configured
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for guess in (r"C:\Program Files\LibreOffice\program\soffice.exe", "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
                  "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if os.path.exists(guess):
            return guess
    return None


def available() -> bool:
    return soffice_path() is not None


def to_pdf(data: bytes) -> Optional[bytes]:
    """The .docx converted to PDF by LibreOffice, or None (not installed, timed out, failed)."""
    exe = soffice_path()
    if exe is None:
        return None
    with tempfile.TemporaryDirectory(prefix="zhr-docx-") as tmp:
        src = os.path.join(tmp, "document.docx")
        with open(src, "wb") as fh:
            fh.write(data)
        profile = "file:///" + os.path.join(tmp, "profile").replace("\\", "/").lstrip("/")
        try:
            subprocess.run([exe, f"-env:UserInstallation={profile}", "--headless", "--norestore", "--convert-to", "pdf",
                            "--outdir", tmp, src], check=True, timeout=TIMEOUT, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            logger.exception("LibreOffice conversion failed")
            return None
        out = os.path.join(tmp, "document.pdf")
        if not os.path.exists(out):
            return None
        with open(out, "rb") as fh:
            return fh.read()


# ── issuing ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _value_of(ctx) -> Callable[[str], Optional[str]]:
    def value_of(tok: str) -> Optional[str]:
        if tok.startswith("clause:"):
            v = ctx.clause_value(tok.split(":", 1)[1])
            if v is None:
                return None
            return v[1] or ""
        return ctx.field_value(tok)
    return value_of


# offer-letter field names (what a fill-in spot's label names, offer_letter_template.field_for_label) → onboarding fields
OFFER_TO_ONBOARDING = {
    "candidate.full_name": "worker.full_name", "candidate.first_name": "worker.full_name",
    "candidate.postal_address": "worker.postal_address", "candidate.email": "worker.email",
    "document.date": "generated_at", "employment.manager_name": "employment.reports_to",
    "employment.pay_summary": "employment.pay_terms", "offer.pay_amount": "employment.base_pay",
    "offer.pay_monthly": "employment.pay_terms", "offer.pay_annual": "employment.pay_terms",
    "employment.employment_type_label": "employment.employment_type", "offer.probation_months": "employment.probation_period",
    "offer.hours_per_week": "employment.working_hours", "offer.benefits_summary": "employment.benefits_reference",
    "employer.hr_contact_name": "employer.hr_contact", "employer.hr_contact_email": "employer.hr_contact",
    "offer.reference": "contract.id", "offer.work_arrangement_label": "employment.work_arrangement",
}


def _design_values(ctx) -> tuple:
    """(value of a {{token}}, value of a field a label names or a "keep|label|field" spot) for drawing on the design."""
    from app.modules.hr.offer_letter_template import BLANK, keep_field
    token_value = _value_of(ctx)

    def field_value(key: str) -> str:
        if not key or key == BLANK:
            return ""
        label, field = keep_field(key)
        value = token_value(OFFER_TO_ONBOARDING.get(field, field))
        if field == "candidate.first_name" and value:
            value = str(value).split()[0]
        value = "" if value is None else str(value).replace("**", "")
        return f"{label} {value}".strip() if label else value
    return token_value, field_value


def swap_docx_logos(data: bytes, logo: Optional[bytes], org_name: str = "") -> bytes:
    """The Word file with the logo pictures in its header / footer (letterhead) replaced by the organisation's logo. Kept
    as it is when the organisation has not uploaded a logo: an organisation's own file already carries its own logo."""
    if not logo:
        return data
    try:
        import docx
        from app.modules.hr import offer_letter_company as CO
        doc = docx.Document(io.BytesIO(data))
        if not CO.replace_docx_logos(doc, logo, org_name):
            return data
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()
    except Exception:
        logger.warning("the Word design's logo could not be replaced", exc_info=True)
        return data


def _pdf_logos(data: bytes, layout: dict, logo: Optional[bytes]) -> dict:
    """The layout with where the PDF's own logo sits on each page (drawn over with the organisation's logo)."""
    if not logo:
        return layout
    try:
        from app.modules.hr import offer_letter_company as CO
        layout = {**layout, "pages": [dict(p) for p in layout.get("pages") or []]}
        for page, logos in zip(layout["pages"], CO.pdf_logos(data)):
            page["logos"] = logos
    except Exception:
        logger.warning("the PDF design's logo could not be located", exc_info=True)
    return layout


def _draw(kind: str, data: bytes, master: dict, token_value, field_value, title: str,
          logo: Optional[bytes] = None, org_name: str = "") -> Optional[dict]:
    """{"pdf", "docx"?}: the uploaded file (Word or PDF) with every detail filled on its own design, nothing left blank,
    and its letterhead logo replaced by the organisation's own (when one is uploaded)."""
    from app.modules.hr import offer_letter_overlay as O
    if kind == "docx":
        filled, _left = fill(swap_docx_logos(data, logo, org_name), token_value, master.get("replacements"))
        filled = O.fill_leftovers(filled, field_value, token_value)
        pdf = O.docx_to_pdf(filled)
        if not pdf:
            return None
        out = {"pdf": pdf, "docx": filled}
    else:
        from app.modules.hr import offer_letter_template as T
        layout = _pdf_logos(data, master.get("layout") or O.layout_from_pdf(data), logo)
        if not any(page.get("words") for page in layout.get("pages") or []):
            return None                                # a scan: no text to fill in
        lines = [b["text"] for b in T._visual_lines(layout)]
        mappings = T.completed_mappings([{"text": r["text"], "field": r["key"]} for r in master.get("replacements") or []], lines)
        for line in lines:                             # a {{token}} written in the PDF itself fills from its own field
            for tok in _TOKEN.finditer(line):
                mappings.append({"text": tok.group(0), "field": tok.group(1).strip()})

        def value(key: str) -> str:
            if key.startswith("keep|") or key in OFFER_TO_ONBOARDING or key == T.BLANK:
                return field_value(key)
            v = token_value(key)
            return "" if v is None else str(v).replace("**", "")
        made = O.render("pdf", data, layout, mappings, value, title=title, logo=logo, org_name=org_name)
        if not made:
            return None
        out = {"pdf": made[0]}
    out["pdf"] = add_sign_anchors(out["pdf"])
    return out


def render_design(db, ctx, title: str = "Document") -> Optional[dict]:
    """{"pdf", "docx"?} of a document drawn on the organisation's own uploaded design (Word or PDF), or None (no such
    design, or it cannot be drawn: the block renderer is used)."""
    try:
        found = design_of(db, ctx.source)
        if found is None:
            return None
        kind, m = found
        token_value, field_value = _design_values(ctx)
        name = str(token_value("company.short_name") or token_value("company.legal_name") or "")
        return _draw(kind, storage.get_store().get(m["key"]), m, token_value, field_value, title,
                     logo=getattr(ctx, "logo_png", None), org_name=name)
    except Exception:
        logger.exception("the organisation's design could not be used for %s", (ctx.source or {}).get("canonical_id"))
        return None


def example_value(key: str, organization_name: str = "") -> str:
    """An example new hire's value for an onboarding field (the set-up preview; never a real person)."""
    from app.modules.hr import offer_letter_template as T
    reverse = {v: k for k, v in OFFER_TO_ONBOARDING.items() if k != "candidate.first_name"}   # the full name, not the first
    examples = {"worker.phone": "+91 98765 43210", "worker.employee_id": "EMP-0042", "employment.employment_type": "Full-time",
                "employment.working_hours": "40 hours per week", "employment.probation_period": "6 months",
                "employment.leave_entitlement": "24 days per year", "employment.base_pay": "INR 12,00,000 per year",
                "employment.pay_frequency": "Monthly", "employment.country": "India", "employer.hr_contact": "Rahul Verma (hr@example.com)",
                "contract.id": "CON-2026-0042", "offer.secure_link": "https://portal.example.com/onboarding"}
    if key in examples:
        return examples[key]
    return T.example_value(reverse.get(key, key), organization_name) or T.example_value(key, organization_name)


def preview_file(data: bytes, media_type: str, replacements: list, title: str, organization_name: str = "",
                 known: Optional[dict] = None, logo: Optional[bytes] = None) -> Optional[bytes]:
    """The PDF of an uploaded template (Word or PDF) drawn on its own design, or None (a scanned PDF, or a file that cannot
    be read). `known` are real values (the organisation's own details, BUG-33); everything else is an example new hire's."""
    known = known or {}
    try:
        kind = "docx" if media_type.endswith("wordprocessingml.document") else "pdf" if (media_type == "application/pdf"
                                                                                            or data[:4] == b"%PDF") else None
        if kind is None:
            return None
        from app.modules.hr.offer_letter_template import BLANK, keep_field

        def token_value(tok: str) -> Optional[str]:
            if tok.startswith("clause:"):
                return ""                              # clause wording is set per organisation; the preview leaves it out
            return known.get(tok) or example_value(tok, organization_name)

        def field_value(key: str) -> str:
            if not key or key == BLANK:
                return ""
            label, field = keep_field(key)
            onb = OFFER_TO_ONBOARDING.get(field, field)
            v = known.get(onb) or example_value(onb, organization_name)
            return f"{label} {v}".strip() if label else v
        made = _draw(kind, data, {"replacements": replacements}, token_value, field_value, title,
                     logo=logo, org_name=organization_name)
        return made["pdf"] if made else None
    except Exception:
        logger.exception("the set-up preview of %s could not be drawn", title)
        return None


def render_for_issue(db, ctx) -> Optional[dict]:
    """{"pdf", "docx"?} for a document issued from an organisation's own uploaded template (Word or PDF), or None."""
    return render_design(db, ctx, title=(getattr(ctx, "meta", None) or {}).get("title") or "Document")


# ── signing marks on a design ────────────────────────────────────────────────────────────────────────────────────────
_SIGN_WORDS = re.compile(r"\b(signature|signed|signatory|sign here|sign)\b", re.I)
_EMPLOYER_WORDS = re.compile(r"\b(employer|authori[sz]ed|on behalf|for and on|director|hr manager|head of)\b", re.I)
_FOR_COMPANY = re.compile(r"(?:^|\s)For\s+[A-Z]")                     # "For Acme Industries Pvt. Ltd."
_PERSON_WORDS = re.compile(r"\b(employee|candidate|accepted|acknowledg\w*|new hire|intern|i,)", re.I)
_DATE_WORD = re.compile(r"\bdate\b", re.I)


def add_sign_anchors(pdf: bytes) -> bytes:
    """Signing marks (the named destinations renderer.stamp_signatures looks for) on the design's signature and date lines:
    the employer's on the line under "For <Company>" / "Authorised signatory", the person's elsewhere. Each mark sits at the
    start of the line's blank ("Signature: ______") and carries, as its zoom value, the height free above that line, so a
    signature never covers the design's own text. A document without any signature line is returned unchanged."""
    try:
        import fitz
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import Destination, Fit
        from app.modules.doc_templates.renderer import DATE_ANCHOR, SIGNATURE_ANCHOR
        doc = fitz.open("pdf", pdf)
        found: dict = {}

        def blank_after(page, clip, x_from):
            """x where the blank line ("____") starts on this line after x_from, or None."""
            starts = [r.x0 for r in page.search_for("___", clip=clip) if r.x0 >= x_from - 1]
            return min(starts) if starts else None

        for page_no, page in enumerate(doc):
            lines = []
            for b in page.get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    text = "".join(sp["text"] for sp in ln["spans"])
                    if text.strip():
                        lines.append((fitz.Rect(ln["bbox"]), text))
            lines.sort(key=lambda t: (round(t[0].y0), t[0].x0))
            h = page.rect.height
            for i, (rect, text) in enumerate(lines):
                if not _SIGN_WORDS.search(text):
                    continue
                context = " ".join(t for _r, t in lines[max(0, i - 3): i + 1])
                near = " ".join(t for _r, t in lines[max(0, i - 1): i + 1])
                party = ("candidate" if _PERSON_WORDS.search(near) else
                         "employer" if (_EMPLOYER_WORDS.search(context) or _FOR_COMPANY.search(context)) else "candidate")
                if f"sig-{party}" in found:
                    continue
                clip = fitz.Rect(page.rect.x0, rect.y0 - 1, page.rect.x1, rect.y1 + 1)
                label = page.search_for(_SIGN_WORDS.search(text).group(0), clip=clip)
                label_end = max((r.x1 for r in label), default=rect.x0)
                x = blank_after(page, clip, label_end)
                if x is None:
                    x = label_end + 6
                above = [r.y1 for r, _t in lines if r.y1 <= rect.y0 + 0.5 and r.x1 > x and r.x0 < x + 175]
                free = rect.y0 - (max(above) if above else rect.y0 - 60) + (rect.y1 - rect.y0) * 0.75
                found[f"sig-{party}"] = (page_no, x, h - rect.y1 + 2, max(free, 12.0))
                # the date line that goes with this signature: the same line, or one of the next two
                for rect2, text2 in lines[i: i + 3]:
                    if rect2 is not rect and _SIGN_WORDS.search(text2):
                        break                            # the next signature block's date is its own
                    if not _DATE_WORD.search(text2) or f"date-{party}" in found:
                        continue
                    clip2 = fitz.Rect(page.rect.x0, rect2.y0 - 1, page.rect.x1, rect2.y1 + 1)
                    dates = [r for r in page.search_for("Date", clip=clip2) if rect2 is not rect or r.x0 > x]
                    if not dates:
                        continue
                    d = dates[0]
                    dx = blank_after(page, clip2, d.x1) or d.x1 + 6
                    found[f"date-{party}"] = (page_no, dx, h - rect2.y1 + 2, 0)
                    break
        doc.close()
        if not found:
            return pdf
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
        for key, (page_no, x, y, free) in found.items():
            kind, party = key.split("-", 1)
            for who in [party] + (["employee"] if party == "candidate" else []):
                name = (SIGNATURE_ANCHOR if kind == "sig" else DATE_ANCHOR).format(party=who)
                writer.add_named_destination_object(Destination(name, writer.pages[page_no].indirect_reference,
                                                                Fit.xyz(left=x, top=y, zoom=free or None)))
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
    except Exception:
        logger.warning("signing marks could not be added to the design", exc_info=True)
        return pdf


def status(db, organization_id: int) -> dict:
    """For Settings: whether this server can issue Word-layout documents, and which templates have a Word master."""
    from app.modules.doc_templates.models import TemplateVariant
    rows = (db.query(TemplateVariant).filter(TemplateVariant.owner_organization_id == organization_id).all())
    with_master = sorted({v.canonical_id for v in rows if (v.options or {}).get(OPTION)})
    with_master = sorted(set(with_master) | {v.canonical_id for v in rows if (v.options or {}).get(PDF_OPTION)})
    return {"converter_available": True, "templates_with_word_layout": with_master}   # the built-in drawing always works
