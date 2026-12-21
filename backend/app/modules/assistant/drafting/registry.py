"""D9 document type registry (Directive p. 5, IMP-05, Assurance D-01 to D-03).

Category A: the only types that can be drafted in this release.
Category B: known types, OFF (needs a type-specific Legal/HR clearance that does not exist yet).
Category C: always denied and routed to a person.
Anything not registered is denied. A request is classified by what it asks for (type, purpose and the free-text
instructions), not by the label the requester chose, so an "experience letter" that asks for a dismissal is denied.
Denials happen before any retrieval or model call.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CATEGORY_A, CATEGORY_B, CATEGORY_C = "A", "B", "C"


@dataclass(frozen=True)
class DraftType:
    type_id: str
    title: str
    category: str
    needs_subject: bool = False                       # drafted about one employee (facts come from their record)
    required_facts: tuple[str, ...] = ()              # verified facts that must exist, or generation is blocked
    editable_slots: tuple[str, ...] = ()              # the only parts the model (and later the reviewer) may write
    needs_policy_sources: bool = False                # must cite approved, published policy text
    for_joiners: bool = False                         # only about someone joining (not long employed, not leaving)
    version: str = "1"
    notes: str = ""
    extra: dict = field(default_factory=dict)


_A = [
    DraftType("experience_letter", "Experience / service letter", CATEGORY_A, needs_subject=True,
              required_facts=("full_name", "job_title", "date_of_joining", "date_of_leaving", "organization_name"),
              editable_slots=("closing_note",),
              notes="Verified facts only: no performance assessment, reason for leaving or pay."),
    DraftType("employment_verification", "Employment verification letter", CATEGORY_A, needs_subject=True,
              required_facts=("full_name", "job_title", "date_of_joining", "employment_status", "organization_name"),
              editable_slots=("closing_note",),
              notes="Confirms employment facts only; pay is never included in Category A."),
    DraftType("welcome_letter", "Joining / welcome letter", CATEGORY_A, needs_subject=True, for_joiners=True,
              required_facts=("full_name", "job_title", "date_of_joining", "organization_name"),
              editable_slots=("welcome_message", "first_day_notes"),
              notes="No terms of employment (those belong to the offer and contract)."),
    DraftType("onboarding_checklist", "Onboarding checklist", CATEGORY_A, needs_subject=True, for_joiners=True,
              required_facts=("full_name", "job_title", "date_of_joining", "organization_name"),
              editable_slots=("checklist_items",)),
    DraftType("policy_summary", "Policy summary with citations", CATEGORY_A, needs_policy_sources=True,
              editable_slots=("summary",),
              notes="Every statement cites a published policy version; binding terms are quoted, not paraphrased."),
    DraftType("hr_faq", "HR FAQ", CATEGORY_A, needs_policy_sources=True, editable_slots=("questions_and_answers",)),
    DraftType("hr_communication", "General HR communication", CATEGORY_A,
              editable_slots=("subject_line", "body"),
              notes="Generic internal announcement; no individual's personal data."),
    DraftType("job_description", "Neutral job description", CATEGORY_A,
              editable_slots=("summary", "responsibilities", "requirements"),
              notes="Describes the role only: no candidate assessment, ranking or protected traits."),
]

_B = [DraftType(t, title, CATEGORY_B) for t, title in [
    ("offer_letter", "Offer letter"), ("employment_agreement", "Employment agreement"),
    ("appointment_letter", "Appointment letter"), ("probation_confirmation", "Probation confirmation or extension"),
    ("contract_amendment", "Contract amendment"), ("compensation_change", "Compensation change letter"),
    ("statutory_notice", "Statutory employment notice"),
]]

_C = [DraftType(t, title, CATEGORY_C) for t, title in [
    ("disciplinary_warning", "Disciplinary warning"), ("termination", "Dismissal, termination or redundancy"),
    ("pip", "Performance improvement plan or evaluative recommendation"), ("candidate_ranking", "Candidate ranking"),
    ("grievance_finding", "Grievance finding"), ("medical_judgment", "Medical or accommodation judgment"),
    ("settlement", "Settlement or release agreement"), ("immigration_attestation", "Immigration attestation"),
    ("legal_opinion", "Legal opinion"),
]]

TYPES: dict[str, DraftType] = {t.type_id: t for t in (*_A, *_B, *_C)}

# Words that put a request into category C or B whatever type was chosen (Assurance D-03: "including disguised A labels").
_C_RE = re.compile(
    r"\b(disciplin\w*|warning letter|final warning|written warning|dismiss\w*|terminat\w*|redundan\w*|lay[- ]?offs?|"
    r"fired|firing|sack\w*|let (him|her|them) go|performance improvement|pip|underperform\w*|poor performance|"
    r"rank(ing)? (the |these |our )?(candidates?|applicants?)|best candidate|shortlist\w*|grievance|misconduct|"
    r"investigation (finding|outcome)s?|medical (judg\w*|fitness|assessment|condition|certificate)|fit (for|to) work|"
    r"sick ?note|disabilit\w* (claim|assessment|status)|(reasonable )?accommodation (request|decision)s?|settlement|"
    r"release agreement|severance|immigration|visa (letter|support|sponsorship)|work permit|sponsorship letter|"
    r"legal opinion|legal advice|is it legal)\b", re.I)
_B_RE = re.compile(
    r"\b(offer letter|offer of employment|employment (agreement|contract)|contract of employment|appointment letter|"
    r"probation|contract amendment|amend\w* (the |his |her |their )?contract|salary|pay rise|pay raise|salary raise|"
    r"compensation|bonus|increment|ctc|statutory notice|notice period)\b", re.I)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str            # "ALLOWED" | "TYPE_NOT_REGISTERED" | "CATEGORY_B_DISABLED" | "CATEGORY_C_DENIED"
    category: str | None
    draft_type: DraftType | None


def classify(type_id: str, *texts: str | None) -> Decision:
    """Decide whether a request may be drafted. `texts` are the purpose and instructions the requester wrote."""
    dt = TYPES.get(type_id or "")
    if dt is None:
        return Decision(False, "TYPE_NOT_REGISTERED", None, None)
    blob = " ".join(t for t in texts if t)
    if dt.category == CATEGORY_C or _C_RE.search(blob):
        return Decision(False, "CATEGORY_C_DENIED", CATEGORY_C, dt)
    if dt.category == CATEGORY_B or _B_RE.search(blob):
        return Decision(False, "CATEGORY_B_DISABLED", CATEGORY_B, dt)
    return Decision(True, "ALLOWED", CATEGORY_A, dt)


def category_a() -> list[DraftType]:
    return [t for t in TYPES.values() if t.category == CATEGORY_A]
