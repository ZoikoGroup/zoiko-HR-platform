"""
adapters/zoiko_hr/documents_action.py — "Prepare the onboarding documents for Jane HR" (AI-005, AI-006; brief s.3C).

The documents are the organisation's own approved onboarding package: Job Description, Daily Key Performance Indicators,
Non-Disclosure Agreement, Affidavit of Employment Exclusivity (and the rest of the package). The wording is the approved
template's, never the model's: nothing here writes or changes a word of a document.

    draft      the new hire named in the message (own organization only) and which documents were asked for
               ("the onboarding documents" = everything in this hire's package that has not been sent)
    validate   the package's own readiness check, per document: a value with no source, clause wording nobody approved,
               nobody to countersign, an unresolved placeholder. Each gap is named with who provides it and where to set it
    plan       "I will prepare these for HR to review: …  I can't prepare these yet: … missing …"
    confirm    the asker approves that exact plan
    execute    the ready documents go into the hire's prepared queue (onboarding_doc_automation.prepare_for_review); the not-
               ready ones are held with what is missing

It never sends, issues, signs or countersigns anything, whatever the organization's automation mode: HR sends from the new
hire's documents panel. HR admins and organization admins only (the update right on onboarding_new_hires), own organization.
"""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr import onboarding_action as ONB

# what was asked for -> package categories. "job description" alone is NOT here: "a job description for Software Engineer" is a
# neutral role description (the drafting route); it is prepared here only as part of the onboarding package or beside these.
_DOC_WORDS = [
    ("nda", re.compile(r"\bndas?\b|non[- ]?disclosure", re.I)),
    ("exclusivity_affidavit", re.compile(r"\baffidavits?\b|employment exclusivity|\bexclusivity\b", re.I)),
    ("daily_kpi", re.compile(r"\bdaily\s+kpis?\b|\bkpis?\b|key performance indicators?", re.I)),
    ("job_description", re.compile(r"\bjob descriptions?\b|\bjds?\b", re.I)),
]
_PACKAGE = re.compile(r"\bonboarding\s+(?:documents?|docs|pack(?:age|et)?|paperwork|forms)\b|\b(?:document|offer)\s+pack(?:age|et)?\b|"
                      r"\b(?:all|the|his|her|their)\s+(?:new[- ]hire\s+|joining\s+)?(?:documents|paperwork)\b", re.I)
_VERB = re.compile(r"\b(prepare|generate|create|make|set\s*up|get\s+ready|produce|draft|put\s+together|assemble|ready)\b", re.I)
_HOW = re.compile(r"\b(how|where|why|when|what|which|can\s+you\s+explain|explain)\b", re.I)
# the rest of the sentence after a document name must still name a person ("... for Jane HR")
_FOR = re.compile(r"\b(?:for|of)\s+[A-Za-z]", re.I)


def requested_categories(text: str) -> list[str]:
    return [cat for cat, rx in _DOC_WORDS if rx.search(text or "")]


def is_prepare_documents_request(text: str) -> bool:
    text = text or ""
    if not _VERB.search(text) or _HOW.match(text.strip()) or not _FOR.search(text):
        return False
    cats = requested_categories(text)
    named_package = bool(_PACKAGE.search(text))
    # a lone "job description" is the neutral-role draft; it counts only beside another package document or the package itself
    if cats == ["job_description"] and not named_package:
        return False
    if not cats and not named_package:
        return False
    return ONB.person_name_in(text, last=True) is not None


# ── what is asked and what the package says ──────────────────────────────────────────────────────────────────────────
def draft(db: Session, user, text: str) -> tuple[dict, list[str]]:
    fields, missing = ONB.draft(db, user, text, last=True)
    fields["categories"] = requested_categories(text)               # empty = everything in the package that is unsent
    return fields, missing


def _gap_text(d: dict) -> str:
    bits = []
    for f in d.get("missing_fields") or []:
        where = f" ({f['source']})" if f.get("source") else ""
        bits.append(f"{f.get('meaning') or f.get('key')}{where}")
    for c in d.get("missing_clauses") or []:
        bits.append(f"approved wording for \"{c['title']}\" (Settings › Company Profile › Clause details)")
    return "; ".join(bits)


def inspect(db: Session, hire, requested: list[str]) -> dict:
    """What the package says about each document asked for: ready, held (with the gaps), already queued, already sent, or not
    part of this hire's package. Read-only."""
    from app.modules.hr import onboarding_package as P
    view = P.package_view(db, hire)
    docs = {d["category"]: d for d in view["documents"]}
    queued_before = set(((hire.profile_details or {}).get("_package") or {}).get("queued") or {})
    want = requested or [c for c, d in docs.items() if d["in_package"] and d["state"] in ("not_sent", "declined")]
    out = {"ready": [], "held": [], "queued": [], "sent": [], "not_in_package": [], "all": want}
    for cat in want:
        d = docs.get(cat)
        if d is None or not d["in_package"]:
            out["not_in_package"].append(cat if d is None else d["title"])
        elif d["state"] not in ("not_sent", "declined"):
            out["sent"].append(d)
        elif d["ready"] and cat in queued_before:
            out["queued"].append(d)
        elif d["ready"]:
            out["ready"].append(d)
        else:
            out["held"].append(d)
    return out


def _titles(ds) -> str:
    return ", ".join(d["title"] for d in ds)


def _hire(db, workflow, fields):
    return ONB._hire(db, workflow.organization_id, fields.get("new_hire_id"))


def validate(db: Session, workflow, fields: dict) -> list[tuple[str, bool, str]]:
    hire = _hire(db, workflow, fields)
    if hire is None:
        return [("new_hire_found", False, "Choose which new hire to prepare documents for (ask again with their full name).")]
    got = inspect(db, hire, list(fields.get("categories") or []))
    checks = [("new_hire_found", True, "")]
    if got["ready"]:
        checks.append(("something_to_prepare", True, ""))
        return checks
    if got["held"]:
        why = " ".join(f"{d['title']}: missing {_gap_text(d)}." for d in got["held"])
        checks.append(("something_to_prepare", False, f"Nothing can be prepared yet. {why} Fill these in, then ask me again."))
    elif got["queued"] or got["sent"]:
        done = got["queued"] + got["sent"]
        checks.append(("something_to_prepare", False, f"Already done: {_titles(done)} "
                                                      f"({'prepared and waiting for HR to send' if got['queued'] else 'already sent'})."))
    else:
        checks.append(("something_to_prepare", False, "There are no unsent documents in this hire's package"
                       + (f" (not part of it: {', '.join(got['not_in_package'])})." if got["not_in_package"] else ".")))
    return checks


def describe(db: Session, workflow, fields: dict) -> dict:
    hire = _hire(db, workflow, fields)
    if hire is None:
        return {"summary": "", "plan": [], "notes": []}
    got = inspect(db, hire, list(fields.get("categories") or []))
    plan, notes = [], []
    if got["ready"]:
        plan.append(f"Prepare for HR to review and send: {_titles(got['ready'])} (approved wording, filled from the records)")
    for d in got["held"]:
        notes.append(f"Can't prepare {d['title']} yet. Missing: {_gap_text(d)}.")
    if got["queued"]:
        notes.append(f"Already prepared and waiting for HR to send: {_titles(got['queued'])}.")
    if got["sent"]:
        notes.append(f"Already sent: {_titles(got['sent'])}.")
    if got["not_in_package"]:
        notes.append(f"Not part of this hire's package: {', '.join(got['not_in_package'])}.")
    return {"summary": f"{hire.candidate_name} — {hire.position}", "plan": plan, "notes": notes}


def execute(db: Session, workflow, fields: dict, employee_id: int):
    from app.modules.hr import onboarding_doc_automation as AUTO
    hire = _hire(db, workflow, fields)
    if hire is None:
        raise ValueError("new hire not found in this organization")
    got = inspect(db, hire, list(fields.get("categories") or []))
    res = AUTO.prepare_for_review(db, hire, [d["category"] for d in got["ready"] + got["held"]], source="assistant")
    titles = {d["category"]: d["title"] for d in got["ready"] + got["held"]}
    lines = []
    if res["queued"]:
        lines.append("Prepared for HR to review and send: " + ", ".join(titles[c] for c in res["queued"]))
    for cat in res["held"]:
        d = next(x for x in got["held"] if x["category"] == cat)
        lines.append(f"Held, missing details: {d['title']} — {_gap_text(d)}")
    lines.append("Nothing was sent, issued or signed. Send from the new hire's Documents panel when you are happy.")
    return hire.id, lines
