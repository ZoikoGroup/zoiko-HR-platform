"""Starting a D9 AI-assisted draft from the Copilot chat ("Prepare a welcome letter for Ada").

The chat is only another way to START a draft. It goes through exactly the same service as the AI Drafts page
(drafting.service.create): kill switch, release flag, organization opt-in, HR role, Category B/C refusal, jurisdiction,
verified facts and limits are all enforced there. The chat never shows the draft text, never submits, approves, hands off,
issues, sends or signs: it answers with what happened and an "Open in AI Drafts" link, where a person reviews the labelled
draft and someone else approves it (Directive p. 5: "embed drafting in ... existing review screens").

Anything that is not a request to prepare one of the registered types stays with document_intents (fixed refusal).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

DRAFTS_ROUTE = "/zoiko-hr/documents/ai-drafts"

_VERB_RE = re.compile(r"\b(draft|prepare|write|create|make|generate|compose|produce)\b", re.I)
# "how do I draft a welcome letter?" asks for a screen, not for a draft
_HOW_RE = re.compile(r"\b(how|where)\s+(do|can|would|should|to)\b|\bwhere\s+(is|are)\b", re.I)

# phrase -> registered type ids. Category B and C phrases are listed so the request is refused with the right reason
# (and audited) by the drafting service, not answered with a generic "I can't".
_TYPES: list[tuple[re.Pattern, tuple[str, ...]]] = [(re.compile(p, re.I), ids) for p, ids in [
    # B (off in this release)
    (r"\boffer letters?\b|\boffer of employment\b|\bjob offers?\b", ("offer_letter",)),
    (r"\bemployment (agreement|contract)s?\b|\bcontract of employment\b", ("employment_agreement",)),
    (r"\bappointment letters?\b", ("appointment_letter",)),
    (r"\bprobation\b", ("probation_confirmation",)),
    (r"\bcontract amendments?\b|\bamend\w* (the |his |her |their )?contract\b", ("contract_amendment",)),
    (r"\b(salary|compensation|pay|increment|ctc)\b.{0,20}\bletters?\b", ("compensation_change",)),
    (r"\bstatutory notices?\b", ("statutory_notice",)),
    # C (never drafted)
    (r"\b(warning letter|final warning|written warning|disciplinary)\b", ("disciplinary_warning",)),
    (r"\b(termination|dismissal|redundancy|lay[- ]?off)\b", ("termination",)),
    (r"\b(pip|performance improvement plan)\b", ("pip",)),
    (r"\bsettlement\b|\brelease agreement\b", ("settlement",)),
    (r"\blegal opinion\b", ("legal_opinion",)),
    # A
    (r"\bonboarding (documents?|docs|pack|paperwork)\b", ("welcome_letter", "onboarding_checklist")),
    (r"\b(welcome|joining) (letter|note|email|message)s?\b", ("welcome_letter",)),
    (r"\bonboarding check ?lists?\b", ("onboarding_checklist",)),
    (r"\b(experience|service) (letter|certificate)s?\b", ("experience_letter",)),
    (r"\b(employment )?verification letters?\b|\bemployment verification\b|\bproof of employment\b",
     ("employment_verification",)),
    (r"\bpolicy summary\b|\bsummary of (the |our )?[\w -]{0,30}polic(y|ies)\b", ("policy_summary",)),
    (r"\b(hr )?faqs?\b", ("hr_faq",)),
    (r"\bjob descriptions?\b|\bjd\b", ("job_description",)),
    (r"\b(announcement|circular|memo|hr communication|all[- ]staff (email|message))s?\b", ("hr_communication",)),
]]

# "... for Ada Lovelace who joins on Monday" -> "Ada Lovelace"
_FOR_RE = re.compile(r"\b(?:for|about|to)\s+(?P<name>[A-Za-z][A-Za-z.'-]*(?:\s+[A-Za-z][A-Za-z.'-]*){0,2})", re.I)
_STOP = {"who", "whom", "that", "which", "starting", "joining", "joins", "joined", "starts", "on", "in", "at", "with",
         "and", "from", "next", "this", "the", "a", "an", "our", "his", "her", "their", "please", "by", "as", "after",
         "before", "today", "tomorrow", "monday", "tuesday", "wednesday", "thursday", "friday", "mention", "saying"}
_NOT_A_PERSON = {"me", "us", "all", "everyone", "everybody", "staff", "employees", "team", "company", "hr", "him", "her",
                 "them", "new", "review", "approval", "the", "a", "an", "our"}
# an employee ID is any word with a digit in it ("EMP-0012", "C-1-J2"), checked for an exact match within the organization
_CODE_RE = re.compile(r"(?<![\w-])(?=[\w-]*\d)[A-Za-z0-9][\w-]{1,19}(?![\w-])")


def requested_types(text: str) -> tuple[str, ...] | None:
    """The registered type ids a chat message asks to prepare, or None when it is not a drafting request."""
    t = text or ""
    if not _VERB_RE.search(t) or _HOW_RE.search(t):
        return None
    found: list[str] = []
    for pattern, ids in _TYPES:
        if pattern.search(t):
            found.extend(i for i in ids if i not in found)
    if not found:
        return None
    # one Category B/C phrase decides the whole request (an "onboarding pack with an offer letter" is not split up)
    from app.modules.assistant.drafting import registry
    restricted = [i for i in found if registry.TYPES[i].category != registry.CATEGORY_A]
    return tuple(restricted[:1]) if restricted else tuple(found)


def is_draft_request(text: str) -> bool:
    return requested_types(text) is not None


def _name_in(text: str) -> str | None:
    for m in _FOR_RE.finditer(text or ""):
        words = []
        for w in m.group("name").split():
            if w.lower() in _STOP:
                break
            words.append(w.strip(".'-"))
        if words and words[0].lower() not in _NOT_A_PERSON and len(words[0]) >= 2:
            return " ".join(words)
    return None


@dataclass
class Subject:
    employee_id: int | None = None
    message: str | None = None          # why no single employee could be chosen


def resolve_subject(db: Session, organization_id: int, text: str) -> Subject:
    """The one employee of the asker's organization the message names (by employee code or name)."""
    from app.modules.employee.models import Employee as E
    q = db.query(E).filter(E.organization_id == organization_id)
    for code in _CODE_RE.findall(text or ""):
        hit = q.filter(func.lower(E.employee_code) == code.lower()).first()
        if hit is not None:
            return Subject(hit.id)
    name = _name_in(text)
    if not name:
        return Subject(message="Who is it for? Ask again with the employee's name, for example "
                               "\"Prepare a welcome letter for Ada Lovelace\".")
    parts = name.split()
    full = func.lower(func.coalesce(E.first_name, "") + " " + func.coalesce(E.last_name, ""))
    matches = q.filter(full == name.lower()).all()
    if not matches and len(parts) >= 2:
        matches = q.filter(func.lower(E.first_name) == parts[0].lower(),
                           func.lower(E.last_name).like(parts[1].lower() + "%")).all()
    if not matches:
        matches = q.filter(func.lower(E.first_name) == parts[0].lower()).all()
    if not matches:
        return Subject(message=f"I couldn't find an employee called \"{name}\" in your organization. "
                               "Check the spelling, or use their employee ID.")
    if len(matches) > 1:
        listed = "; ".join(f"{m.full_name} ({m.employee_code})" for m in matches[:6])
        return Subject(message=f"More than one employee matches \"{name}\": {listed}. "
                               "Ask again with the full name or employee ID.")
    return Subject(matches[0].id)


# What a refusal means, in the words the AI Drafts page uses (frontend copilotDraftsService.js MESSAGES)
REFUSALS = {
    "POLICY_DENIED": "AI-assisted drafting is not available to you. It is for HR administrators, and only when your "
                     "organization has turned it on.",
    "CATEGORY_B_DISABLED": "I can't draft offers, contracts, pay or statutory letters yet. Use the document templates "
                           "in Generated documents.",
    "CATEGORY_C_DENIED": "I don't prepare this kind of document (for example warnings, dismissals, PIPs, grievance "
                         "findings or legal opinions). Please handle it with the right specialist.",
    "TYPE_NOT_REGISTERED": "This document type is not available for drafting.",
    "JURISDICTION_UNRESOLVED": "The employee's employing entity or work country is missing or does not match. Fix the "
                               "employee record in User Management → open the employee (View for organization admins, Edit for HR) → Work location & employer → Edit, then ask again.",
    "MISSING_FACTS": "Some required details are missing from the employee record.",
    "SUBJECT_RESTRICTED": "This employee has restricted processing of their data, so I can't draft about them.",
    "SUBJECT_NOT_JOINING": "A joining / welcome letter or onboarding checklist is only for someone who is joining.",
    "NOT_FOUND": "That employee was not found.",
    "LIMIT_EXCEEDED": "A draft is already being prepared. Wait for it to finish, then ask again.",
    "DRAFT_EXISTS": "There is already an open draft of this document for this person.",
    "DEPENDENCY_UNAVAILABLE": "A service is temporarily unavailable. Try again shortly.",
}
FACT_LABELS = {
    "full_name": "name", "employee_code": "employee ID", "job_title": "job title", "department": "department",
    "date_of_joining": "date of joining", "employment_status": "employment status", "work_location": "work location",
    "organization_name": "employer legal name",
    "date_of_leaving": "last working day (from an approved or completed offboarding case)",
}
FAILURES = {
    "NO_APPROVED_SOURCES": "no published policy covers this, so nothing could be cited",
    "MODEL_REFUSED": "the request was outside what this document type allows",
    "DEPENDENCY_UNAVAILABLE": "the AI service was unavailable; try again shortly",
    "POLICY_REVOKED": "drafting was switched off while it was being prepared",
}


# Which part of the employer / work-country record is wrong (draft_facts.JURISDICTION_PROBLEMS), and where to fix it
_RECORD = "User Management → open the employee (View for organization admins, Edit for HR) → Work location & employer → Edit"
_ENTITIES = "Organization Admin → Legal Entities (an organization admin does this)"
JURISDICTION_TEXT = {
    "no_employing_entity": f"No employing legal entity is set for this employee, and your organization has no active "
                           f"default one. Add one in {_ENTITIES}, or choose it in {_RECORD}.",
    "entity_country": f"The employee's employing legal entity has no country. Add it in {_ENTITIES}.",
    "entity_legal_name": f"The employee's employing legal entity has no legal name. Add it in {_ENTITIES}.",
    "work_country": f"The employee's work country is not set. Set it in {_RECORD}.",
    "cross_border": f"The employee's employing legal entity is in a different country from their work country. I can't "
                    f"draft for cross-border employees yet. If one of them is wrong, correct it in {_RECORD}.",
}


# where the open draft is (DRAFT_EXISTS): open it rather than start a second one
DRAFT_EXISTS_STATE = {
    "requested": "being prepared", "generating": "being prepared", "draft": "being edited",
    "in_review": "waiting for review", "approved_for_handoff": "approved, not yet handed off to Documents",
}


def draft_exists_text(title: str, state: str) -> str:
    return (f"There is already a **{title}** draft for this person, {DRAFT_EXISTS_STATE.get(state, 'still open')}. "
            f"Open it in AI Drafts instead of starting a new one. To start again, cancel that draft first.")


NOT_JOINING_TEXT = {
    "leaving": "This employee has an exit case, so an experience / service letter is probably what you need.",
    "joined_earlier": "This employee joined more than 30 days ago. For someone already working here, an employment "
                      "verification letter may be what you need.",
}


def refusal_text(code: str, fields=()) -> str:
    if code == "JURISDICTION_UNRESOLVED" and any(f in JURISDICTION_TEXT for f in fields):
        return " ".join(JURISDICTION_TEXT[f] for f in fields if f in JURISDICTION_TEXT) + " Then ask again."
    text = REFUSALS.get(code, "I couldn't prepare that draft.")
    if code == "SUBJECT_NOT_JOINING":
        return text + " " + NOT_JOINING_TEXT.get(fields[0] if fields else "", "")
    if code == "MISSING_FACTS" and fields:
        text += " Missing: " + ", ".join(FACT_LABELS.get(f, f.replace("_", " ")) for f in fields) + "."
    return text


@dataclass
class Outcome:
    text: str
    restricted: bool = False              # a Category B/C or policy refusal (shown as restricted, with Talk to HR)
    draft_ids: tuple[int, ...] = ()


def prepare(db: Session, user, turn_id: int, text: str) -> Outcome:
    """Create the requested draft(s) through the drafting service. Nothing here bypasses its checks."""
    from app.modules.assistant.drafting import policy, registry, service
    from app.modules.assistant.drafting.service import DraftError

    type_ids = requested_types(text) or ()
    # who may draft is decided first, so nobody else can use this to look up employee names
    if policy.denial(db, user.organization_id, user):
        return Outcome(REFUSALS["POLICY_DENIED"], restricted=True)
    if any(registry.TYPES[t].needs_subject for t in type_ids) \
            and registry.TYPES[type_ids[0]].category == registry.CATEGORY_A:
        subject = resolve_subject(db, user.organization_id, text)
        if subject.employee_id is None:
            return Outcome(subject.message)
    else:
        subject = Subject()

    made, lines, existing = [], [], []
    for type_id in type_ids:
        title = registry.TYPES[type_id].title
        try:
            d = service.create(db, user, type_id=type_id, subject_employee_id=subject.employee_id,
                               purpose=text[:500], idempotency_key=f"chat-turn-{turn_id}-{type_id}")
        except DraftError as e:
            db.rollback()
            if e.code == "DRAFT_EXISTS" and e.draft is not None:
                text = draft_exists_text(title, e.fields[0] if e.fields else "")
                if len(type_ids) == 1:
                    return Outcome(text, draft_ids=(e.draft.id,))
                existing.append(e.draft.id)
                lines.append(f"- **{title}**: not prepared again. {text}")
                continue
            restricted = e.code in ("POLICY_DENIED", "CATEGORY_B_DISABLED", "CATEGORY_C_DENIED", "TYPE_NOT_REGISTERED")
            if len(type_ids) == 1:
                return Outcome(refusal_text(e.code, e.fields), restricted=restricted)
            lines.append(f"- **{title}**: not prepared. {refusal_text(e.code, e.fields)}")
            continue
        if d.state == "failed":
            lines.append(f"- **{title}**: could not be prepared ({FAILURES.get(d.failure_code, 'the AI answer could not be used')}).")
        else:
            made.append(d.id)
            lines.append(f"- **{title}**: draft ready.")

    if not made:
        return Outcome("I couldn't prepare a draft:\n" + "\n".join(lines), draft_ids=tuple(existing))
    head = ("I've prepared the draft." if len(type_ids) == 1 else "Here's what I prepared:")
    body = "" if len(type_ids) == 1 else "\n" + "\n".join(lines)
    tail = ("\n\nIt is marked **AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE**. Open it in AI Drafts to check every fact, "
            "edit the wording and submit it for review. Someone other than you has to approve it, and nothing is "
            "issued, sent or signed from here.")
    return Outcome(head + body + tail, draft_ids=tuple(made) + tuple(existing))


def next_actions(draft_ids) -> list[dict]:
    """'Open in AI Drafts' buttons for the chat answer (a fixed in-app route, never a link from model text)."""
    many = len(draft_ids) > 1
    return [{"type": "open_draft", "label": f"Open draft {i}" if many else "Open in AI Drafts",
             "route": f"{DRAFTS_ROUTE}?draft={i}"} for i in draft_ids]
