"""The sample offer letter's own company, swapped for the organisation's.

A sample letter is usually another company's letter (or the organisation's own, sent to someone). Only its design and
structure are kept: everything that belongs to the company that sent it - its name (legal and short), its address, phone,
e-mail, website, the person who signs and its logo - is found here and replaced, in every letter, by the organisation's
own details from its Company Profile and the logo uploaded in Onboarding settings.

* ``detect(lines, ...)``: the company details in the sample's lines, each with the employer field that replaces it.
* ``pdf_logos`` / ``image_logos``: where the sample's logo pictures sit on its pages (header / footer logo, background
  watermark). A Word file's pictures are replaced in the file itself (``replace_docx_logos``).
* ``draw_pdf_logos`` / ``draw_image_logos``: the organisation's logo drawn where the sample's was, fitted to its box.
"""
from __future__ import annotations

import io
import logging
import re
from typing import Optional

from app.modules.doc_templates import logo_size

logger = logging.getLogger("zoiko.recruitment.offer_company")

# ── finding the company's details ────────────────────────────────────────────────────────────────────────────────────
_SUFFIX = (r"(?:Private\s+Limited|Pvt\.?\s*Ltd\.?|Pte\.?\s*Ltd\.?|Pty\.?\s*Ltd\.?|Sdn\.?\s*Bhd\.?|Incorporated|Inc\.?|L\.L\.C\.?|LLC|LLP|"
           r"PLC|plc|Limited|Ltd\.?|Corporation|Corp\.?|GmbH|S\.A\.|SAS|B\.V\.|N\.V\.|AG|Company|Co\.)")
_NAME_WORD = r"[A-Z][A-Za-z0-9&'’\-]*\.?"
_COMPANY = re.compile(rf"(?<![A-Za-z])((?:{_NAME_WORD},?\s+(?:&\s+|and\s+|of\s+)?){{1,5}}{_SUFFIX})(?![A-Za-z])")
# words a sentence may start with before a company's name: "Join Acme Ltd", "Welcome to …"
_LEAD = {"join", "joining", "welcome", "dear", "we", "our", "this", "that", "at", "for", "from", "with", "by", "to", "on",
         "behalf", "congratulations", "thank", "thanks", "sincerely", "regards", "yours", "team", "re", "subject", "sub",
         "offer", "letter", "employment", "internship", "appointment", "confidential", "private", "and", "of", "in",
         "is", "are", "as", "an", "a", "please", "kindly", "hereby", "your", "you", "i", "my", "on"}
_GENERIC = {"the", "company", "group", "private", "limited", "services", "solutions", "technologies", "global",
            "international", "india", "systems", "consulting", "industries", "labs", "hr", "human", "resources"}

_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_WEB = re.compile(r"(?<![@\w.])(?:https?://)?(?:www\.)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                  r"\.(?:com|in|org|net|io|co|ai|uk|us|biz|info|tech|app|dev|eu|de|sg|ae|au|ca)(?:\.[a-z]{2})?\b(?:/[\w./-]*)?", re.I)
_PHONE = re.compile(r"(?<![\w/])(?:\+\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-]?){1,5}\d{2,5}(?![\w/])")
_PHONE_LABEL = re.compile(r"\b(?:ph(?:one)?|tel(?:ephone)?|mob(?:ile)?|cell|call|contact|fax)\b\.?\s*(?:no\.?)?\s*[:\-]?\s*$", re.I)
_ADDRESS_WORDS = re.compile(
    r"\b(?:road|rd|street|st|avenue|ave|lane|ln|floor|fl|suite|ste|building|bldg|tower|block|plot|sector|phase|nagar|"
    r"colony|layout|park|estate|area|highway|hwy|parkway|pkwy|boulevard|blvd|drive|dr|way|place|square|sq|court|ct|"
    r"marg|chowk|cross|main|hills|city|district|state|province|county|po box|p\.o\.|unit|level|campus|centre|center|"
    r"house|complex|plaza|mall|towers|office|street)\b", re.I)
_POSTAL = re.compile(r"\b(?:\d{3}\s?\d{3}|\d{5}(?:-\d{4})?|[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b")
# a company registration number: "CIN U74999KA2015PTC080000", "Company No. 01234567", "GSTIN: 29ABCDE1234F1Z5"
_REGISTRATION = re.compile(r"^\s*(?:CIN|LLPIN|GSTIN|GST(?:\s*No\.?)?|PAN|TAN|EIN|ABN|ACN|UEN|VAT(?:\s*(?:No|Reg)\.?)?|"
                           r"Company\s*(?:No|Number|Reg(?:istration)?\.?\s*No)\.?|Reg(?:istration)?\.?\s*No\.?|CRN)\s*[:#.\-]?\s*"
                           r"([A-Z0-9][A-Z0-9\-/ ]{4,30}[A-Z0-9])\s*$", re.I)
_ADDRESS_LABEL = re.compile(r"^\s*(?:regd\.?|registered|corporate|head|branch)?\s*(?:office|address|add\.?)\s*[:\-]\s*", re.I)
_CLOSING = re.compile(r"^\s*(?:(?:yours\s+)?(?:sincerely|faithfully|truly)|(?:with\s+)?(?:best|warm|kind|warmest)?\s*regards|"
                      r"thanking you|thank you|with best wishes|best wishes|cheers|respectfully|cordially)\b[\s,.!]*", re.I)
_TITLE_WORDS = re.compile(
    r"\b(?:manager|director|head|lead|officer|executive|president|vp|vice|chief|ceo|cfo|coo|cto|chro|founder|partner|"
    r"recruiter|recruitment|talent|hr|human resources|people|specialist|coordinator|administrator|generalist|business|"
    r"partner|associate|consultant|secretary|chairman|md|gm|owner|principal|dean|registrar|controller|supervisor)\b", re.I)
_NOT_SIGNER = re.compile(r"\b(?:signature|signed|authori[sz]ed|signatory|for and on behalf|on behalf|date|place|accept|"
                         r"acceptance|candidate|employee|witness|enclosure|encl|cc|copy)\b", re.I)
_PERSON = re.compile(r"^(?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s+)?[A-Z][A-Za-z'’\-]+\.?(?:\s+[A-Z][A-Za-z'’\-]*\.?){1,3}$")
_ICON = re.compile(r"^\W{0,3}(?:\S{1,2}\s*[|•·]\s*)?")
_SEPARATORS = re.compile(r"\s*(?:\||•|·|◦|▪|■|–|—|/{2,})\s*")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _strip_lead(name: str) -> str:
    words = name.split()
    while len(words) > 1 and words[0].lower().strip(",.") in _LEAD:
        words = words[1:]
    return " ".join(words).strip(" ,")


def _digits(text: str) -> int:
    return sum(ch.isdigit() for ch in text)


def company_names(text: str) -> list[str]:
    """Names of companies in a line: "Google LLC", "Zoiko Industries Pvt. Ltd." (a sentence's first words dropped)."""
    out = []
    for m in _COMPANY.finditer(text or ""):
        name = _strip_lead(_clean(m.group(1)))
        body = re.sub(_SUFFIX + r"\s*$", "", name).strip(" ,")
        if not body or body.lower() in _LEAD or body.lower() in _GENERIC:
            continue
        if _COMPANY_THINGS.match((text or "")[m.end():]):    # "Confidentiality and Company Policies" is a heading, no company
            continue
        out.append(name)
    return out


_COMPANY_THINGS = re.compile(r"\s+(?:polic(?:y|ies)|propert(?:y|ies)|rules?|regulations?|benefits?|handbook|information|equipment|"
                             r"assets?|confidential|data|secrets?|records?|standards?|procedures?|guidelines?|holidays?|profile)\b", re.I)
# words a letterhead's company name often has, and words that say a heading is something else
_BUSINESS = re.compile(r"\b(technolog(?:y|ies)|services|solutions|systems|consult(?:ing|ancy|ants)|industries|labs?|group|global|"
                       r"international|enterprises?|holdings?|partners|software|studios?|ventures|bank|associates|org)\b", re.I)
_NO_COMPANY = re.compile(r"\b(human resources?|department|team|employment|agreement|contract|sample|template|testing|date|dear|page|"
                         r"compensation|position|details|acceptance)\b", re.I)


def _headline_names(lines: list[str], header: set, stop: Optional[int]) -> list[str]:
    """The company's name as its letterhead shows it without "Ltd" or "Inc." ("NORTHSTAR TECHNOLOGIES", "accenture >"): a
    short line at the very top that the letter names again further down, or one that reads as a company's."""
    out = []
    for i in sorted(header)[:4]:
        name = re.sub(r"^[^\w]+|[^\w.)]+$", "", lines[i] if i < len(lines) else "").strip()
        if not 1 <= len(name.split()) <= 5 or len(name) < 3 or _digits(name) or _is_title(name) or _NO_COMPANY.search(name) \
                or _EMAIL.search(name) or _WEB.search(name) or "," in name or name.endswith(":") or company_names(name):
            continue
        again = re.compile(r"(?<![\w@.])" + re.escape(name) + r"(?![\w@])", re.I)
        named = [t for j, t in enumerate(lines) if j != i and again.search(t) and any(m.group(0)[:1].isupper() for m in again.finditer(t))]
        if named or (_BUSINESS.search(name) and len(name.split()) >= 2):
            out.append(name)
    return out[:1]


def _stems(names: list[str], domains: list[str]) -> list[str]:
    """The short forms the sample calls its company by: "Google" for "Google LLC", "acme" from acme.com."""
    stems: list[str] = []
    for name in names:
        body = re.sub(_SUFFIX + r"\s*$", "", name).strip(" ,")
        if body and body.lower() not in _GENERIC:
            stems.append(body)
        first = body.split()[0].strip(",.") if body else ""
        initials = "".join(w[0] for w in body.split() if w[:1].isalpha()).upper()
        if len(initials) >= 3:                               # "TCS" for "Tata Consultancy Services"
            stems.append(initials)
        if len(first) >= 3 and first.lower() not in _GENERIC and first.lower() not in _LEAD:
            stems.append(first)
    for d in domains:
        label = d.lower().split("@")[-1]
        label = re.sub(r"^(?:https?://)?(?:www\.)?", "", label).split(".")[0]
        if len(label) >= 3 and label not in _GENERIC:
            stems.append(label)
    seen, out = set(), []
    for s in sorted(stems, key=len, reverse=True):
        if s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _phones(text: str) -> list[str]:
    out = []
    for m in _PHONE.finditer(text or ""):
        value = m.group(0).strip()
        digits = _digits(value)
        if digits < 8 or digits > 15:
            continue
        if re.fullmatch(r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}", value) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            continue                                         # a date
        labelled = bool(_PHONE_LABEL.search((text or "")[: m.start()]))
        if not (value.startswith("+") or labelled or digits >= 10 or re.search(r"[\s.\-()]", value)):
            continue
        if digits == 6 and not labelled:                    # a PIN code
            continue
        out.append(value)
    return out


def _address_part(line: str) -> str:
    """The address in a header / footer line, with its icon, label, phone, e-mail and website taken out ("" if none)."""
    text = _ICON.sub("", line or "")
    for rx in (_EMAIL, _WEB):
        text = rx.sub(" ", text)
    for p in _phones(text):
        text = text.replace(p, " ")
    text = _ADDRESS_LABEL.sub("", text)
    parts = [p for p in _SEPARATORS.split(text) if p and p.strip(" ,.:;-")]
    parts = [p for p in parts if not _PHONE_LABEL.fullmatch(p.strip(" :")) and not re.fullmatch(r"(?:e-?mail|web(?:site)?|tel|ph(?:one)?|"
                                                                                                  r"mob(?:ile)?|fax)\s*[:\-]?", p.strip(), re.I)]
    text = _clean(" ".join(parts)).strip(" ,;:-")
    return text


_COUNTRY_END = re.compile(r",\s*(?:India|USA|U\.S\.A\.|United States|UK|United Kingdom|Canada|Australia|Singapore|UAE|United Arab Emirates|"
                          r"Germany|Ireland|France|Netherlands|Malaysia|New Zealand|South Africa)\.?\s*$", re.I)
_AMOUNT = re.compile(r"[₹$£€■]|\b(?:INR|Rs|USD|GBP|EUR)\b|\b\d{1,3}(?:,\d{2,3})+\b", re.I)


def _looks_like_address(text: str) -> bool:
    if len(text) < 10 or len(text) > 220 or "__" in text:
        return False
    if _AMOUNT.search(text) or (text.rstrip().endswith(".") and len(text.split()) > 14):
        return False                                         # a row of the pay table, or a sentence
    if "," in text and _COUNTRY_END.search(text) and len(text) <= 80:
        return True                                          # "Mumbai, Maharashtra, India"
    words = _ADDRESS_WORDS.search(text)
    postal = _POSTAL.search(text)
    return bool((_digits(text) and (words or "," in text)) or (postal and "," in text) or (words and "," in text and len(text.split()) >= 3))


def detect(lines: list[str], *, taken: set, org_names: Optional[list] = None) -> list[dict]:
    """The sample company's details in these lines (top to bottom): [{text, field, why}]. `taken` holds the (lower-case)
    texts already found as the person's details (the recipient's name and address): they are never the company's."""
    from app.modules.hr.offer_letter_template import PLACEHOLDER
    # a template's own spots ("[Company Street Address, City]") are filled where they are: they are no sample's details
    with_spots = {i for i, t in enumerate(lines) if PLACEHOLDER.search(t or "")}
    lines = [_clean(re.sub(r"<br\s*/?>", " ", PLACEHOLDER.sub(" ", t or ""))) for t in lines]
    found: dict = {}

    def add(text: str, field: str, why: str):
        text = _clean(text).strip(" ,;:|")
        low = text.lower()
        if len(text) < 2 or low in found or low in taken or any(low in t for t in taken if len(low) > 6):
            return
        found[low] = {"text": text, "field": field, "why": why}

    def in_recipient(line: str) -> bool:
        low = line.lower()
        return any(low and (low in t or t in low) for t in taken if len(t) >= 6)

    first_date = next((i for i, t in enumerate(lines) if _is_date_line(t)), None)
    closing = next((i for i, t in enumerate(lines) if _CLOSING.match(t) and len(t) < 40), None)
    header = set(range(0, first_date)) if first_date is not None else set(range(0, min(4, len(lines))))
    footer = set(range(closing + 1, len(lines))) if closing is not None else set(range(max(0, len(lines) - 4), len(lines)))
    zone = header | footer

    # the company's legal names, anywhere in the letter
    names: list[str] = []
    for t in lines:
        for name in company_names(t):
            if name not in names:
                names.append(name)
    headline = _headline_names(lines, header, first_date) if not any(n.lower() in t.lower() for n in org_names or [] for t in lines[:4]) else []
    names += [n for n in headline if not any(n.lower() in x.lower() for x in names)]
    # its contacts: e-mail, website, phone (not the candidate's own, in the recipient block)
    domains: list[str] = []
    for i, t in enumerate(lines):
        if in_recipient(t):
            continue
        for m in _EMAIL.finditer(t):
            email = m.group(0).strip(".,;")
            local = email.split("@")[0].lower()
            hr = bool(re.search(r"hr|career|job|recruit|talent|people|hiring|hire", local))
            add(email, "employer.hr_contact_email" if hr else "employer.email", "Your sample company's e-mail address.")
            domains.append(email)
        for m in _WEB.finditer(t):
            web = m.group(0).strip(".,;")
            if "@" in t[max(0, m.start() - 1): m.start()]:
                continue
            add(web, "employer.website", "Your sample company's website.")
            domains.append(web)
        for phone in _phones(t):
            if i in zone or _PHONE_LABEL.search(t[: t.find(phone)]) or len(t) < 80:
                add(phone, "employer.phone", "Your sample company's phone number.")
    for name in names:
        add(name, "employer.legal_name", "Your sample company's name.")
    own = {n.lower() for n in org_names or []}
    # the organisation's own letter: its short name inside its own full name is not another company's
    stems = [st for st in _stems(names, domains) if not any(st.lower() in o for o in own)]
    # the short name it goes by ("Google", "ACME"), whole words only, and header / footer lines that are only its name
    for i, t in enumerate(lines):
        if in_recipient(t):
            continue
        if i in zone and i not in with_spots and len(t.split()) <= 6 and not _digits(t) and not _EMAIL.search(t) and not _WEB.search(t):
            if any(s.lower() in t.lower().replace(" ", "") or s.lower() in t.lower() for s in stems) and not _is_title(t):
                name = re.sub(r"^\s*For\s+(?:and on behalf of\s+)?(?=\S)", "", t)       # "For Acme Ltd,": the sign-off keeps its "For"
                add(name, "employer.legal_name" if company_names(name) else "employer.trading_name", "Your sample company's name.")
                continue
        for s in stems:
            for m in re.finditer(r"(?<![\w@./])" + re.escape(s) + r"(?![\w@])", t, re.I):
                word = t[m.start(): m.end()]
                if word[:1].isupper() and word.lower() not in own and (not s.isupper() or len(s) > 5 or word.isupper()):
                    add(word, "employer.trading_name", "Your sample company's short name.")
    # its registration number ("CIN …"): the organisation's own, or nothing
    registration = set()
    for i, t in enumerate(lines):
        for piece in _SEPARATORS.split(t):
            m = _REGISTRATION.match(piece)
            if m and _digits(m.group(1)) >= 4:
                add(m.group(1), "employer.registration_number", "Your sample company's registration number.")
                registration.add(i)
    # its address: address-like lines in the letterhead and footer (several in a row are one address)
    run: list[str] = []
    prev = -1
    for i in sorted(zone) + [10 ** 6]:
        t = lines[i] if i < len(lines) else ""
        part = _address_part(t) if i < len(lines) and not in_recipient(t) and i not in registration else ""
        if part and (_looks_like_address(part) or (run and len(part) <= 60 and not _is_title(part) and not _NOT_SIGNER.search(part)
                                                   and (_POSTAL.search(part) or "," in part or len(part.split()) <= 4))):
            if run and i - prev > 1:
                add(", ".join(run), "employer.registered_address", "Your sample company's address.")
                run = []
            run.append(part.strip(" ,"))
            prev = i
            continue
        if run:
            add(", ".join(run), "employer.registered_address", "Your sample company's address.")
            run = []
    for t in lines:                                          # "Registered office: …" anywhere
        if _ADDRESS_LABEL.match(t) and not in_recipient(t):
            part = _address_part(t)
            if _looks_like_address(part):
                add(part, "employer.registered_address", "Your sample company's address.")
    # who signs: the lines after "Sincerely," / "Regards,"
    if closing is not None:
        signer = None
        for t in lines[closing + 1: closing + 7]:
            if not t or _NOT_SIGNER.search(t) or set(t) <= set("_-. ") or company_names(t) or _EMAIL.search(t) or _digits(t):
                continue
            if any(n.lower() in t.lower() for n in [*names, *(org_names or [])]):
                continue                                     # the company's own line in the block, not a person
            name, _sep, title = t.partition(", ")
            if signer is None and _PERSON.match(name.strip()) and not _TITLE_WORDS.search(name):
                signer = name.strip()
                add(signer, "employer.signatory_name", "The person who signs your sample.")
                if title and _TITLE_WORDS.search(title):
                    add(title, "employer.signatory_title", "The signer's job title.")
                    break
                continue
            if signer is not None and len(t.split()) <= 8 and _TITLE_WORDS.search(t):
                add(t, "employer.signatory_title", "The signer's job title.")
                break
            if signer is not None:
                break
    return list(found.values())


_DATE_LINE = re.compile(r"\b(?:\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|"
                        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{4}-\d{2}-\d{2})\b")


def _is_date_line(t: str) -> bool:
    return bool(_DATE_LINE.search(t or "")) and len(t) < 60


def _is_title(t: str) -> bool:
    low = (t or "").lower()
    return any(k in low for k in ("offer", "letter", "confidential", "appointment", "subject", "private"))


# ── the organisation's details ───────────────────────────────────────────────────────────────────────────────────────
def org_details(db, organization_id: Optional[int]) -> dict:
    """The organisation's own company details (Company Profile, organisation record, Onboarding logo), by employer field,
    plus "logo" (PNG/JPEG bytes or None). Used for the settings preview; letters are filled through the field registry."""
    out: dict = {"logo": None}
    if not organization_id or db is None:
        return out
    profile: dict = {}
    try:
        from app.modules.hr import company_profile as CP
        profile = CP.get_profile(db, organization_id) or {}
        out["employer.registered_address"] = CP.registered_address(profile) or ""
    except Exception:
        logger.warning("offer letter: company profile of org %s could not be read", organization_id, exc_info=True)
    org = None
    try:
        from app.modules.hr.models import Organization
        org = db.get(Organization, organization_id)
    except Exception:
        pass
    display = (getattr(org, "display_name", None) or getattr(org, "organization_name", None) or "") if org else ""
    legal = (profile.get("legal_name") or getattr(org, "organization_name", None) or display or "").strip()
    out["employer.legal_name"] = legal
    out["employer.trading_name"] = (profile.get("short_name") or display or legal or "").strip()
    out["employer.phone"] = (profile.get("phone") or "").strip()
    out["employer.email"] = (profile.get("general_email") or profile.get("hr_contact_email") or "").strip()
    out["employer.hr_contact_email"] = (profile.get("hr_contact_email") or profile.get("general_email") or "").strip()
    out["employer.website"] = re.sub(r"^https?://", "", (profile.get("website") or "").strip(), flags=re.I).rstrip("/")
    out["employer.registration_number"] = (profile.get("cin") or profile.get("other_registration_number") or "").strip()
    out["employer.signatory_name"] = (profile.get("signatory_name") or "").strip()
    out["employer.signatory_title"] = (profile.get("signatory_title") or "").strip()
    try:
        from app.modules.hr import onboarding_package
        out["logo"] = onboarding_package.logo_bytes(db, organization_id)
    except Exception:
        logger.warning("offer letter: logo of org %s could not be read", organization_id, exc_info=True)
    return out


def org_logo(db, organization_id: Optional[int]) -> Optional[bytes]:
    if not organization_id or db is None:
        return None
    try:
        from app.modules.hr import onboarding_package
        return onboarding_package.logo_bytes(db, organization_id)
    except Exception:
        logger.warning("offer letter: logo of org %s could not be read", organization_id, exc_info=True)
        return None


# ── the sample's logos ───────────────────────────────────────────────────────────────────────────────────────────────
HEADER_SHARE = 0.26        # a logo sits in the top quarter of the page …
FOOTER_SHARE = 0.86        # … or below this share of its height


def _role(box, w: float, h: float) -> Optional[str]:
    """"logo" (header / footer), "watermark" (large, mid-page) or None (a photo, an icon, a band)."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None
    area = bw * bh / (w * h)
    if area > 0.75:                                          # the whole page: a background, part of the design
        return None
    if y1 <= h * HEADER_SHARE + 2 or y0 >= h * FOOTER_SHARE - 2:
        if bw >= w * 0.04 and bh >= h * 0.015 and bw <= w * 0.62 and area <= 0.08:
            return "logo"
        return None
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if 0.12 <= bw / w <= 0.85 and area >= 0.03 and abs(cx - w / 2) < w * 0.2 and abs(cy - h / 2) < h * 0.25:
        return "watermark"
    return None


def pdf_logos(data: bytes) -> list[list[dict]]:
    """Per page: [{box: [x0,y0,x1,y1], role, xref}] for each logo picture of a PDF sample."""
    import fitz
    out = []
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        for page in doc:
            w, h = page.rect.width, page.rect.height
            boxes = []
            for info in page.get_image_info(xrefs=True):
                box = [float(v) for v in info.get("bbox") or (0, 0, 0, 0)]
                role = _role(box, w, h)
                if role:
                    boxes.append({"box": box, "role": role, "xref": int(info.get("xref") or 0)})
            out.append(boxes)
    finally:
        doc.close()
    return out


def image_logos(data: bytes, words: list) -> list[dict]:
    """[{box, role}] for the logo of a picture of a letter: a patch of graphics (not text) in its header or footer that
    does not touch the page's edges (a coloured band does), with the words printed beside it (its name) taken in."""
    import numpy as np
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    W, H = img.size
    scale = min(1.0, 360 / W)
    sw, sh = max(1, int(W * scale)), max(1, int(H * scale))
    arr = np.asarray(img.resize((sw, sh)), dtype=np.int16)
    q = (arr // 24).reshape(-1, 3)
    keys = q[:, 0] * 121 + q[:, 1] * 11 + q[:, 2]
    paper_key = int(np.bincount(keys).argmax())
    paper = np.median(arr.reshape(-1, 3)[keys == paper_key], axis=0)
    ink = np.abs(arr - paper).sum(axis=2) > 70
    # word boxes (scaled): text is not a logo, but a logo's name beside it belongs to it
    text = np.zeros((sh, sw), dtype=bool)
    for w in words or []:
        x0, y0 = int(w["x0"] * scale), int(w["y0"] * scale)
        x1, y1 = int(np.ceil(w["x1"] * scale)), int(np.ceil(w["y1"] * scale))
        text[max(0, y0): y1 + 1, max(0, x0): x1 + 1] = True
    seen = np.zeros_like(ink)
    comps = []
    for zone_y0, zone_y1 in ((0, int(sh * HEADER_SHARE)), (int(sh * FOOTER_SHARE), sh)):
        for y in range(zone_y0, zone_y1):
            for x in range(sw):
                if not ink[y, x] or seen[y, x]:
                    continue
                stack, pix = [(y, x)], []
                seen[y, x] = True
                while stack:
                    cy, cx = stack.pop()
                    pix.append((cy, cx))
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < sh and 0 <= nx < sw and ink[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                ys = [p[0] for p in pix]
                xs = [p[1] for p in pix]
                box = (min(xs), min(ys), max(xs) + 1, max(ys) + 1)
                touches = box[0] <= 0 or box[1] <= 0 or box[2] >= sw or box[3] >= sh
                if touches or len(pix) < 6:
                    continue                                 # a band or border of the design, or a speck
                in_text = sum(1 for p in pix if text[p]) / len(pix)
                comps.append({"box": box, "n": len(pix), "graphic": in_text < 0.5})
    if not comps:
        return []
    # pieces close together are one logo (its mark and the letters of its name)
    gap = sw * 0.025
    groups: list = []
    for c in sorted(comps, key=lambda c: (c["box"][1], c["box"][0])):
        for g in groups:
            b = g["box"]
            if c["box"][0] <= b[2] + gap and c["box"][2] >= b[0] - gap and c["box"][1] <= b[3] + gap and c["box"][3] >= b[1] - gap:
                g["box"] = (min(b[0], c["box"][0]), min(b[1], c["box"][1]), max(b[2], c["box"][2]), max(b[3], c["box"][3]))
                g["n"] += c["n"]
                g["graphic"] += c["n"] if c["graphic"] else 0
                break
        else:
            groups.append({"box": c["box"], "n": c["n"], "graphic": c["n"] if c["graphic"] else 0})
    out = []
    for g in groups:
        x0, y0, x1, y1 = g["box"]
        bw, bh = x1 - x0, y1 - y0
        if g["graphic"] < max(25, g["n"] * 0.25):           # mostly text: a header line, not a logo
            continue
        if bw < sw * 0.035 or bh < sh * 0.012 or bw > sw * 0.62:
            continue
        pad = 2
        box = [max(0, (x0 - pad) / scale), max(0, (y0 - pad) / scale), min(W, (x1 + pad) / scale), min(H, (y1 + pad) / scale)]
        out.append({"box": box, "role": "logo"})
    return out


def words_outside(words: list, logos: list) -> list:
    """The page's words without those inside a logo (its name drawn as part of it): the logo is replaced as a whole."""
    if not logos:
        return words
    def inside(w):
        cx, cy = (w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2
        return any(b["box"][0] <= cx <= b["box"][2] and b["box"][1] <= cy <= b["box"][3] for b in logos if b.get("role") == "logo")
    return [w for w in words if not inside(w)]


# ── drawing the organisation's logo ──────────────────────────────────────────────────────────────────────────────────
def _open(logo: Optional[bytes]):
    if not logo:
        return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(logo))
        im.load()
        return im.convert("RGBA")
    except Exception:
        return None


def _trim(im):
    """The logo without the empty margin around it (transparent or white)."""
    try:
        from PIL import ImageChops
        alpha = im.getchannel("A")
        box = alpha.getbbox()
        if box and box != (0, 0, im.width, im.height):
            im = im.crop(box)
        bg = im.convert("RGB")
        from PIL import Image
        diff = ImageChops.difference(bg, Image.new("RGB", bg.size, (255, 255, 255))).convert("L").point(lambda v: 255 if v > 12 else 0)
        box = diff.getbbox()
        if box and (box[2] - box[0]) > 4 and (box[3] - box[1]) > 4:
            im = im.crop(box)
    except Exception:
        pass
    return im


def _own_design_scale(logo: Optional[bytes]) -> float:
    """On the organisation's own design a smaller logo prints smaller; a large one stops at the room the design gives it."""
    return min(1.0, logo_size.scale_of(logo))


def fitted(box, size: tuple, page_w: float, scale: float = 1.0) -> tuple:
    """(x0, y0, x1, y1) of a logo of `size` drawn inside `box`, aspect kept: on the box's left when the box sits on the left
    of the page, on its right when on the right, else centred; vertically centred."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    lw, lh = size
    if lw <= 0 or lh <= 0 or bw <= 0 or bh <= 0:
        return tuple(box)
    s = min(bw / lw, bh / lh) * scale
    w, h = lw * s, lh * s
    cx = (x0 + x1) / 2
    if cx < page_w * 0.4:
        nx = x0
    elif cx > page_w * 0.6:
        nx = x1 - w
    else:
        nx = x0 + (bw - w) / 2
    ny = y0 + (bh - h) / 2
    return nx, ny, nx + w, ny + h


def faded(im, strength: float = 0.1):
    """The logo as a faint watermark (its own colours, mostly transparent)."""
    im = im.copy()
    alpha = im.getchannel("A").point(lambda v: int(v * strength))
    im.putalpha(alpha)
    return im


def png_bytes(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def draw_image_logos(img, logos: list, logo: Optional[bytes], name: str, font_path: str) -> None:
    """On a picture of the letter: each sample logo painted over with the paper around it and the organisation's logo
    (or, with no logo uploaded, its name) drawn in its place; a watermark is replaced by a faint copy of the logo."""
    from PIL import ImageDraw, ImageFont, ImageStat
    mark = _open(logo)
    mark = _trim(mark) if mark is not None else None
    draw = ImageDraw.Draw(img)
    for item in logos:
        x0, y0, x1, y1 = (int(round(v)) for v in item["box"])
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        if item.get("role") == "watermark":
            continue                                         # a picture's watermark sits under the text: left as it is
        pad = 3
        ring = img.crop((max(0, x0 - pad * 3), max(0, y0 - pad * 3), min(img.width, x1 + pad * 3), max(0, y0 - pad) or 1))
        try:
            paper = tuple(int(c) for c in ImageStat.Stat(ring).median) if ring.width and ring.height else (255, 255, 255)
        except Exception:
            paper = (255, 255, 255)
        draw.rectangle((x0, y0, x1, y1), fill=paper)
        if mark is not None:
            fx0, fy0, fx1, fy1 = fitted((x0, y0, x1, y1), mark.size, img.width, _own_design_scale(logo))
            w, h = max(1, int(fx1 - fx0)), max(1, int(fy1 - fy0))
            piece = mark.resize((w, h))
            img.paste(piece, (int(fx0), int(fy0)), piece)
        elif name:
            size = (y1 - y0) * 0.55
            try:
                font = ImageFont.truetype(font_path, max(8, int(size)))
                while draw.textlength(name, font=font) > (x1 - x0) and size > 8:
                    size *= 0.92
                    font = ImageFont.truetype(font_path, max(8, int(size)))
            except Exception:
                font = ImageFont.load_default()
            draw.text((x0, (y0 + y1) / 2), name, font=font, fill=(30, 30, 30), anchor="lm")


def draw_pdf_logos(page, logos: list, logo: Optional[bytes], name: str) -> None:
    """On a PDF page: each sample logo picture removed and the organisation's logo (or its name) drawn in its box."""
    import fitz
    mark = _open(logo)
    mark = _trim(mark) if mark is not None else None
    done_xrefs: set = set()
    for item in logos:
        box = fitz.Rect(*item["box"])
        xref = item.get("xref") or 0
        removed = False
        if xref and xref not in done_xrefs:
            try:
                page.delete_image(xref)
                removed = True
                done_xrefs.add(xref)
            except Exception:
                removed = False
        elif xref in done_xrefs:
            removed = True
        if not removed:
            page.add_redact_annot(box, fill=False)
            page.apply_redactions(images=2, graphics=0, text=1)   # blank the picture's pixels under the box only
        if item.get("role") == "watermark":
            if mark is not None:
                fb = fitted(item["box"], mark.size, page.rect.width)
                page.insert_image(fitz.Rect(*fb), stream=png_bytes(faded(mark)), overlay=False)
            continue
        if mark is not None:
            fb = fitted(item["box"], mark.size, page.rect.width, _own_design_scale(logo))
            page.insert_image(fitz.Rect(*fb), stream=png_bytes(mark))
        elif name:
            size = min(box.height * 0.55, 20)
            while fitz.get_text_length(name, fontname="hebo", fontsize=size) > box.width and size > 6:
                size *= 0.92
            page.insert_text((box.x0, box.y0 + box.height / 2 + size * 0.35), name, fontname="hebo", fontsize=size,
                             color=(0.12, 0.12, 0.12))


# ── a Word sample's pictures ─────────────────────────────────────────────────────────────────────────────────────────
_EMU_PAGE_W = 7772400          # 8.5 in (A4 is 8.27 in): wider than this share is a page background
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
      "v": "urn:schemas-microsoft-com:vml"}


def _docx_parts(doc):
    """(part, root element, where) for the body (first page top only) and every header / footer."""
    yield doc.part, doc.element.body, "body"
    seen = set()
    for section in doc.sections:
        for hf, where in ((section.header, "header"), (section.first_page_header, "header"), (section.even_page_header, "header"),
                          (section.footer, "footer"), (section.first_page_footer, "footer"), (section.even_page_footer, "footer")):
            try:
                if hf is None or hf.is_linked_to_previous:
                    continue
                part = hf.part
            except Exception:
                continue
            if id(part) in seen:
                continue
            seen.add(id(part))
            yield part, hf._element, where


def docx_logos(doc) -> list:
    """[(part, drawing element, role)] for the Word sample's logos: pictures in its headers / footers, and pictures at the
    top of its first page before any of its text; a large picture behind the text is its watermark."""
    out = []
    for part, root, where in _docx_parts(doc):
        if where == "body":
            text_seen = 0
            for child in root.iterchildren():
                drawings = child.findall(".//{%s}inline" % NS["wp"]) + child.findall(".//{%s}anchor" % NS["wp"])
                for d in drawings:
                    role = _docx_role(d, top=text_seen < 1)
                    if role:
                        out.append((part, d, role))
                if "".join(child.itertext()).strip():
                    text_seen += 1
                if text_seen >= 3:
                    break
            continue
        for d in root.findall(".//{%s}inline" % NS["wp"]) + root.findall(".//{%s}anchor" % NS["wp"]):
            role = _docx_role(d, top=True)
            if role:
                out.append((part, d, role))
    return out


def _docx_role(d, top: bool) -> Optional[str]:
    ext = d.find("{%s}extent" % NS["wp"])
    if ext is None or d.find(".//{%s}blip" % NS["a"]) is None:
        return None
    cx, cy = int(ext.get("cx") or 0), int(ext.get("cy") or 0)
    if cx <= 0 or cy <= 0:
        return None
    behind = d.tag.endswith("anchor") and d.get("behindDoc") == "1"
    if cx >= _EMU_PAGE_W * 0.9 and cy >= 9_000_000 * 0.8:
        return None                                          # a full-page background: part of the design
    if behind and cx >= _EMU_PAGE_W * 0.25:
        return "watermark"
    if not top:
        return None
    if cx > _EMU_PAGE_W * 0.7:                               # a band across the page
        return None
    return "logo"


def replace_docx_logos(doc, logo: Optional[bytes], name: str) -> int:
    """The Word sample's logos replaced by the organisation's (aspect kept inside the sample logo's box); with no logo
    uploaded, the picture is replaced by the organisation's name. Returns how many were replaced."""
    mark = _open(logo)
    mark = _trim(mark) if mark is not None else None
    n = 0
    for part, d, role in docx_logos(doc):
        blip = d.find(".//{%s}blip" % NS["a"])
        ext = d.find("{%s}extent" % NS["wp"])
        cx, cy = int(ext.get("cx")), int(ext.get("cy"))
        if mark is None:
            if role == "watermark":
                _remove_drawing(d)
                n += 1
                continue
            run = _run_of(d)
            if run is not None and name:
                from docx.oxml.ns import qn
                from docx.oxml import OxmlElement
                for child in list(run):
                    if child.tag != qn("w:rPr"):
                        run.remove(child)
                rpr = run.find(qn("w:rPr"))
                if rpr is None:
                    rpr = OxmlElement("w:rPr")
                    run.insert(0, rpr)
                if rpr.find(qn("w:b")) is None:
                    rpr.append(OxmlElement("w:b"))
                sz = OxmlElement("w:sz")
                sz.set(qn("w:val"), str(max(20, min(40, int(cy / 12700 * 0.9)))))
                rpr.append(sz)
                t = OxmlElement("w:t")
                t.text = name
                run.append(t)
                n += 1
            continue
        picture = faded(mark) if role == "watermark" else mark
        rid, _image = part.get_or_add_image(io.BytesIO(png_bytes(picture)))
        blip.set("{%s}embed" % NS["r"], rid)
        s = min(cx / picture.width, cy / picture.height) * (1.0 if role == "watermark" else _own_design_scale(logo))
        ncx, ncy = int(picture.width * s), int(picture.height * s)
        ext.set("cx", str(ncx))
        ext.set("cy", str(ncy))
        for a_ext in d.findall(".//{%s}xfrm/{%s}ext" % (NS["a"], NS["a"])):
            a_ext.set("cx", str(ncx))
            a_ext.set("cy", str(ncy))
        n += 1
    return n


def _run_of(d):
    el = d
    while el is not None and not el.tag.endswith("}r"):
        el = el.getparent()
    return el


def _remove_drawing(d) -> None:
    run = _run_of(d)
    target = run if run is not None else d
    parent = target.getparent()
    if parent is not None:
        parent.remove(target)
