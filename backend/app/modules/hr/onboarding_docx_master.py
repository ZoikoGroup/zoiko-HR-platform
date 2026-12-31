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

Filling keeps each paragraph's style, numbering and alignment and the format of every word around a placeholder; the value
takes the format of the placeholder it replaces.
"""
from __future__ import annotations

import atexit
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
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
    from app.modules.hr.docx_edit import paragraph_text, write_text
    for p, prefix in _paragraphs(doc, with_context=True):
        original = paragraph_text(p._p)
        if not original:
            continue
        text = _apply_replacements(original, replacements or [], prefix)

        def sub(m):
            tok = m.group(1).strip()
            v = value_of(tok)
            if v is None:
                left.append(tok)
                return m.group(0)
            v = str(v).replace("**", "")
            return v[:-1] if v.endswith(".") and m.string[m.end():m.end() + 1] == "." else v     # "Pvt. Ltd." ends the sentence
        text = _TOKEN.sub(sub, text)
        if text != original:
            write_text(p._p, text)                     # every other word keeps its own format
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), list(dict.fromkeys(left))


# ── edits written into the file (BUG-33) ────────────────────────────────────────────────────────────────────────────
def _norm(text: str) -> str:
    text = _TOKEN.sub(" ", str(text or ""))
    text = re.sub(r"\[[^\]]*\]|_{2,}|\.{4,}", " ", text)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.lower()).split())


def apply_block_edits(data: bytes, before: list, after: list, replacements: Optional[list] = None) -> Optional[bytes]:
    """The Word file with the admin's edits written into it, so its design (fonts, alignment, tables, letterhead) is kept and
    only what was edited changes (BUG-33; see docx_edit). `before` is the document as it was shown for editing, `after` the
    edited one. None when an edit cannot be placed in the file: the standard layout is used then."""
    from app.modules.hr import docx_edit
    return docx_edit.apply(data, before, after, clean=lambda t: _apply_replacements(t, replacements or []))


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


# LibreOffice sets up a user profile on its first start, which takes longer than the conversion itself. Each worker keeps its
# profiles and uses them again; one profile serves one conversion at a time, so there are as many as run side by side.
MAX_CONVERSIONS = 2
_slots = threading.BoundedSemaphore(MAX_CONVERSIONS)
_profiles: list = []                 # profiles not in use now
_profiles_lock = threading.Lock()


def _take_profile() -> tuple[str, bool]:
    """(profile directory, has it been used before)."""
    with _profiles_lock:
        while _profiles:
            path = _profiles.pop()
            if os.path.isdir(path):
                return path, True
    path = tempfile.mkdtemp(prefix="zhr-lo-profile-")
    atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path, False


def _convert(exe: str, src: str, out_dir: str, profile: str) -> Optional[str]:
    """None when the PDF was made, else why not ("timeout" / "failed")."""
    url = "file:///" + profile.replace("\\", "/").lstrip("/")
    try:
        subprocess.run([exe, f"-env:UserInstallation={url}", "--headless", "--norestore", "--convert-to", "pdf",
                        "--outdir", out_dir, src], check=True, timeout=TIMEOUT, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "timeout"
    except (subprocess.SubprocessError, OSError):
        return "failed"
    return None if os.path.exists(os.path.join(out_dir, "document.pdf")) else "failed"


def to_pdf(data: bytes) -> Optional[bytes]:
    """The .docx converted to PDF by LibreOffice, or None (not installed, timed out, failed)."""
    exe = soffice_path()
    if exe is None:
        return None
    with _slots, tempfile.TemporaryDirectory(prefix="zhr-docx-") as tmp:
        src = os.path.join(tmp, "document.docx")
        with open(src, "wb") as fh:
            fh.write(data)
        for _attempt in range(2):
            profile, used = _take_profile()
            problem = _convert(exe, src, tmp, profile)
            if problem is None:
                with _profiles_lock:
                    _profiles.append(profile)
                with open(os.path.join(tmp, "document.pdf"), "rb") as fh:
                    return fh.read()
            shutil.rmtree(profile, ignore_errors=True)     # never used again: it may be damaged or still locked
            if problem == "timeout" or not used:
                break                                      # a new profile did not help either
        logger.error("LibreOffice conversion failed (%s)", problem)
        return None


def warm_up() -> None:
    """Get LibreOffice ready in the background when somebody opens a document they will preview: the first preview is quick too."""
    if soffice_path() is None or _profiles or not _warming.acquire(blocking=False):
        return

    def run():
        try:
            import docx
            buf = io.BytesIO()
            docx.Document().save(buf)
            to_pdf(buf.getvalue())
        except Exception:
            logger.warning("LibreOffice could not be prepared", exc_info=True)
        finally:
            _warming.release()
    threading.Thread(target=run, name="libreoffice-warm-up", daemon=True).start()


_warming = threading.Lock()


# ── issuing ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _value_of(ctx) -> Callable[[str], Optional[str]]:
    def value_of(tok: str) -> Optional[str]:
        if tok.startswith("clause:"):
            v = ctx.clause_value(tok.split(":", 1)[1])
            return (v[1] if v else None) or ""        # no wording: left out, never a reason to drop the design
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


def _written_for_hire(db, ctx, kind: str, data: bytes, master: dict) -> Optional[bytes]:
    """The uploaded file (as Word) with this hire's own wording and filled boxes written into it; None when it cannot be placed."""
    from app.modules.doc_templates import package_blocks as PB
    from app.modules.doc_templates.models import TemplateVariant
    from app.modules.hr import onboarding_clause_text as CT
    src = ctx.source or {}
    v = db.get(TemplateVariant, src.get("design_variant_id") or src.get("variant_id"))
    stored = v.content or []
    if src.get("kind") == "hire_edit":                     # its clauses were shown, and edited, as ordinary text
        stored = CT.as_text(stored, ctx.clauses or {})[0]
    before = PB.to_template(PB.to_package(stored))
    if len(before) == len(stored):
        before = [{**b, "id": s["id"]} if s.get("id") else b for b, s in zip(before, stored)]
    if kind == "pdf":
        from app.modules.hr import pdf_to_docx
        data = pdf_to_docx.word_of(data)
    return apply_block_edits(data, before, PB.to_template(ctx.content or []), master.get("replacements")) if data else None


def render_design(db, ctx, title: str = "Document") -> Optional[dict]:
    """{"pdf", "docx"?} of a document drawn on the organisation's own uploaded design (Word or PDF), or None (no such
    design, or it cannot be drawn: the block renderer is used). One hire's edits and the boxes filled in for them are written
    into the file first, so their copy keeps the design too."""
    try:
        src = ctx.source or {}
        edited = src.get("kind") == "hire_edit" and src.get("design_variant_id")
        found = design_of(db, {"kind": "variant", "variant_id": src["design_variant_id"]} if edited else src)
        if found is None:
            return None
        kind, m = found
        data = storage.get_store().get(m["key"])
        if edited or src.get("autofill"):
            written = _written_for_hire(db, ctx, kind, data, m)
            if written is None:
                logger.warning("the wording for this hire could not be written into the design of variant %s", src.get("design_variant_id")
                               or src.get("variant_id"))
                return None                                # the standard layout shows every detail
            kind, data = "docx", written
        token_value, field_value = _design_values(ctx)
        name = str(token_value("company.short_name") or token_value("company.legal_name") or "")
        return _draw(kind, data, m, token_value, field_value, title,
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

        def missing(tok: str) -> str:
            """A detail nobody filled in yet shows its name in the preview (‹Company phone›), never a hole in a sentence."""
            from app.modules.hr import onboarding_package_content as C
            label = C.FIELDS[tok][0] if tok in C.FIELDS else tok.split(".", 1)[-1].replace("_", " ").capitalize()
            return f"\u2039{re.split(r'[,(]', label)[0].strip()}\u203a"

        def token_value(tok: str) -> Optional[str]:
            if tok.startswith("clause:"):
                return ""                              # clause wording is set per organisation; the preview leaves it out
            return known.get(tok) or example_value(tok, organization_name) or missing(tok)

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
_TO_SIGN = re.compile(r"\bsign (and|the|this|a|it|both|each|your)\b")      # "please sign and return": a request, not a line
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

        def drawn(page):
            """The lines drawn on the page to sign or write on, left to right and top to bottom."""
            out = []
            for d in page.get_drawings():
                for it in d["items"]:
                    r = it[1] if it[0] == "re" else fitz.Rect(it[1], it[2]).normalize() if it[0] == "l" else None
                    if r is not None and r.y1 - r.y0 <= 2 and 60 <= r.x1 - r.x0 <= page.rect.width * 0.55:
                        out.append(r)
            return sorted(out, key=lambda r: (round(r.y0), r.x0))

        def over(rules, rect):
            """The drawn line right above this label ("______" over "Employee Signature"), or None."""
            return next((r for r in rules if -2 <= rect.y0 - r.y1 < 14 and r.x0 - 4 <= rect.x0 <= r.x1), None)

        for page_no, page in enumerate(doc):
            lines, rules = [], drawn(page)
            for b in page.get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    text = "".join(sp["text"] for sp in ln["spans"])
                    if text.strip():
                        lines.append((fitz.Rect(ln["bbox"]), text))
            lines.sort(key=lambda t: (round(t[0].y0), t[0].x0))
            h = page.rect.height
            for i, (rect, text) in enumerate(lines):
                if not _SIGN_WORDS.search(text) or _TO_SIGN.search(text) and "___" not in text:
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
                rule = over(rules, rect) if x is None else None
                if rule is not None:                     # signed on the line, not beside its label
                    above = [r.y1 for r, _t in lines if r.y1 <= rule.y0 + 1 and r.x1 > rule.x0 and r.x0 < rule.x1]
                    found[f"sig-{party}"] = (page_no, rule.x0 + 4, h - rule.y0 + 2, min(60, max(rule.y0 - max(above, default=rule.y0 - 60), 12.0)))
                    day = next(((r, over(rules, r)) for r, t in lines if _DATE_WORD.search(t) and abs(r.y0 - rect.y0) < 6 and over(rules, r)), None)
                    if day and not re.search(r"\d", page.get_textbox(day[0] + (0, 0, 120, 0))):
                        found[f"date-{party}"] = (page_no, day[1].x0 + 4, h - day[1].y0 + 2, 0)
                    continue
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
            # "For <Company>:" over a drawn line, with the name under it: no word says "signature"
            for r in rules:
                heads = [(t0, t) for t0, t in lines if t0.y1 <= r.y0 + 1 and r.y0 - t0.y1 < 70 and t0.x0 < r.x1 and t0.x1 > r.x0]
                if not heads:
                    continue
                head, text = max(heads, key=lambda x: x[0].y1)
                party = "candidate" if _PERSON_WORDS.search(text) or re.search(r"(?i)acceptance", text) else \
                    "employer" if _FOR_COMPANY.search(text) or _EMPLOYER_WORDS.search(text) else None
                if party is None or f"sig-{party}" in found:
                    continue
                found[f"sig-{party}"] = (page_no, r.x0 + 4, h - r.y0 + 2, min(60, max(r.y0 - head.y1, 12.0)))
                for t0, t in lines:                      # "Date: ______" under the name
                    if 0 <= t0.y0 - r.y1 < 50 and r.x0 - 4 <= t0.x0 <= r.x1 and _DATE_WORD.search(t):
                        dx = blank_after(page, fitz.Rect(t0.x0, t0.y0 - 1, page.rect.x1, t0.y1 + 1), t0.x0)
                        if dx is not None:
                            found[f"date-{party}"] = (page_no, dx, h - t0.y1 + 2, 0)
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
