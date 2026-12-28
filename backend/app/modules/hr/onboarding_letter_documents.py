"""The documents an organisation's own offer letter asks for, requested in the pre-onboarding portal (HR Admin BUG-11).

An uploaded offer letter often ends with a list: "Documents required: Government-issued ID and address proof, Educational
certificates, Recent salary slips, if applicable ...". The portal asked for the categories in Settings instead (ID proof and
bank details), so the letter, the welcome e-mail and the portal disagreed. The list is read from the letter in use and each
document gets its own upload; "if applicable" ones are optional and never hold up onboarding.
"""
from __future__ import annotations

import logging
import re

from app.modules.hr.models import OnboardingDocument, OnboardingNewHire

logger = logging.getLogger("zoiko.onboarding.letter_documents")

MARK = "_letter_documents"                 # on the hire: the list was requested once (a request HR removed stays removed)
MAX_ITEMS = 20
_BULLET = re.compile(r"^\s*(?:[•●▪◦‣·○■□➢✓*\-–—]|\(?\d{1,2}[.)]|\(?[a-z][.)])\s+", re.I)
_ASKED = re.compile(r"\b(required|require|needed|submit\w*|submission|bring|provide|produce|furnish|carry|upload|checklist|following|"
                    r"joining|mandatory)\b", re.I)
_OPTIONAL = re.compile(r"[\s,;:(\[–-]*\b(?:if|where|when|as)\s+(?:applicable|available|any|relevant)\b[\s)\].]*|[\s,(\[]*\boptional\b[\s)\].]*", re.I)
# what a line must talk about to be taken as an item when the letter's bullets were lost (a PDF read as plain lines)
_DOCUMENT_WORDS = re.compile(r"\b(proof|id|identity|aadhaa?r|pan|passport|photo\w*|certificates?|degree|mark\s?sheets?|transcripts?|"
                             r"letters?|slips?|pay\s?slips?|statement|cheque|licen[cs]e|visa|permit|form\s?16|resume|cv|bank|copy|copies|card)\b", re.I)
_ID = re.compile(r"\b(id|identity|identification|aadhaa?r|passport|voter|driving licen[cs]e|pan)\b", re.I)
_CATEGORIES = (
    ("education_certificates", re.compile(r"\b(education\w*|academic|degree|qualification\w*|mark\s?sheets?|transcripts?)\b", re.I)),
    ("experience_letters", re.compile(r"\b(experience|relieving|previous employ\w*|past employ\w*|employment letters?|service certificate)\b", re.I)),
    ("bank_details", re.compile(r"\b(bank (?:account )?details|cancelled cheque|bank passbook)\b", re.I)),
)


def _plain(text) -> str:
    text = re.sub(r"<br\s*/?>", "\n", str(text or ""), flags=re.I)
    return re.sub(r"<[^>]+>|\*\*", "", text)


def _is_heading(text: str) -> bool:
    """"Documents required", "Documents to be submitted on joining:", "Please submit the following documents:"."""
    t = " ".join(text.split())
    words = t.split()
    if not re.search(r"\bdocuments?\b", t, re.I) or not _ASKED.search(t) or len(words) > 22:
        return False
    return t.endswith(":") or (len(words) <= 9 and not t.endswith("."))


def _item(text: str) -> bool:
    t = " ".join(text.split())
    return bool(t) and len(t.split()) <= 18 and len(t) <= 160 and "{{" not in t


def _lines(blocks: list) -> list[tuple]:
    """[(kind, text)] of the letter in order; kind: heading | item | text."""
    out = []
    for b in blocks or []:
        kind = b.get("type")
        if kind == "list":
            out += [("item", _plain(i)) for i in b.get("items") or [] if isinstance(i, str)]
        elif kind in ("heading", "paragraph"):
            for line in _plain(b.get("text")).split("\n"):
                if not line.strip():
                    continue
                if kind == "paragraph" and _BULLET.match(line):
                    out.append(("item", _BULLET.sub("", line)))
                else:
                    out.append(("heading" if kind == "heading" else "text", line))
        else:
            out.append(("other", ""))
    return out


def _named(text: str) -> tuple[str, bool]:
    optional = bool(_OPTIONAL.search(text))
    title = " ".join(_OPTIONAL.sub(" ", text).split()).strip(" ,;:.-–")
    return (title[:1].upper() + title[1:])[:200], optional


def _split_id_and_address(title: str) -> list[str]:
    """"Government-issued ID and address proof" is two documents: each gets its own upload."""
    m = re.match(r"^(.*?)\s*(?:\band\b|&|/|,)\s*((?:residential |current |permanent )?address)\b(.*)$", title, re.I)
    if not m or not _ID.search(m[1]):
        return [title]
    first = m[1].strip()
    if re.match(r"(?i)proofs? of\b", first):
        return [first, "Proof of address"]
    if re.fullmatch(r"(?i)(id|identity)", first):
        first += " proof"
    return [first[:1].upper() + first[1:], "Address proof"]


def category_for(title: str) -> str:
    if re.search(r"\bphoto\w*\b", title, re.I) and not re.search(r"\bphoto\s?id\b", title, re.I):
        return "other"
    for key, pattern in _CATEGORIES:
        if pattern.search(title):
            return key
    if re.search(r"\baddress\b", title, re.I):
        return "other"
    return "id_proof" if _ID.search(title) else "other"


def from_blocks(blocks: list) -> list[dict]:
    """[{title, category, optional}] the letter asks for; [] when it has no such list."""
    lines = _lines(blocks)
    for i, (kind, text) in enumerate(lines):
        if kind == "item" or not _is_heading(text):
            continue
        found: list[dict] = []
        for kind2, text2 in lines[i + 1:]:
            if kind2 == "text" and not (_DOCUMENT_WORDS.search(text2) and len(text2.split()) <= 10
                                        and not text2.strip().endswith((".", ":"))):
                if found or kind2 != "text" or not text2.strip().endswith(":"):
                    break
                continue                                    # "Please bring originals and copies of:" under the heading
            if kind2 not in ("item", "text") or not _item(text2):
                break
            title, optional = _named(text2)
            for t in _split_id_and_address(title):
                if t and t.casefold() not in {f["title"].casefold() for f in found}:
                    found.append({"title": t, "category": category_for(t), "optional": optional})
        if found:
            return found[:MAX_ITEMS]
    return []


def for_hire(db, hire: OnboardingNewHire) -> list[dict]:
    """The list in the organisation's offer letter, for someone hired on an offer. [] otherwise."""
    try:
        from app.modules.hr import offer_letter_template
        from app.modules.hr import onboarding_package
        active = offer_letter_template.active_template(db, hire.organization_id)
        if not active or onboarding_package._load_offer_for(db, hire)[1] is None:
            return []
        return from_blocks(active["blocks"])
    except Exception:
        logger.warning("the documents listed in the offer letter could not be read for new hire %s", hire.id, exc_info=True)
        return []


def request(db, hire: OnboardingNewHire) -> list[OnboardingDocument]:
    """Request every document the offer letter lists, once per hire. A request already there for the same thing is kept (an
    unanswered one takes the letter's wording); nothing uploaded is touched."""
    if (hire.profile_details or {}).get(MARK):
        return []
    wanted = for_hire(db, hire)
    if not wanted:
        return []
    db.flush()
    hire = (db.query(OnboardingNewHire).filter(OnboardingNewHire.id == hire.id).populate_existing().with_for_update().one())
    if (hire.profile_details or {}).get(MARK):               # another request got here first
        db.commit()
        return []
    rows = (db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id,
                                                OnboardingDocument.is_deleted == False)  # noqa: E712
            .order_by(OnboardingDocument.id).all())
    taken: set = set()
    created = []
    for item in wanted:
        same = next((d for d in rows if d.id not in taken and (
            (d.title or "").casefold() == item["title"].casefold()
            or (item["category"] != "other" and d.category == item["category"]))), None)
        if same is not None:
            taken.add(same.id)
            if same.status == "requested" and not same.file_path and not same.form_submission_id and same.kind != "form" \
                    and item["category"] != "bank_details":
                same.title, same.optional = item["title"], item["optional"]
            continue
        row = OnboardingDocument(title=item["title"], category=item["category"], file_path=None, status="requested", kind="upload",
                                 optional=item["optional"], onboarding_new_hire_id=hire.id, organization_id=hire.organization_id)
        db.add(row)
        created.append(row)
    hire.profile_details = {**(hire.profile_details or {}), MARK: True}
    db.commit()
    from app.modules.hr import onboarding_package
    onboarding_package.sync_onboarding_document_checklist(db, hire)
    return created
