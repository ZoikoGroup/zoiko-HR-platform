"""Company facts in uploaded documents ("Set up with AI"): what a document states next to a label.

- page_chunks: a PDF page as text chunks, one per table row ("Company Legal Name | [COMPANY_LEGAL_NAME] | Acme Ltd"), so a
  value always stays next to its own label.
- facts: the label/value pairs of a chunk (a table row, or a "Label: value" line).
- company_items: those pairs as Company Profile, employment-term and offer values. An address is split into its parts.
- is_personal: whether a chunk is about the new hire. A candidate's address, phone or e-mail is never the company's.
"""
from __future__ import annotations

import re
from typing import Optional

# ── PDF pages ────────────────────────────────────────────────────────────────────────────────────────────────────────
_LINE_GAP = 18            # points between two words that belong to different columns


def _join(words: list) -> str:
    """Words (x0, y0, x1, y1, text) in reading order. Underscores drawn apart from "[COMPANY ADDRESS]" go back into it."""
    lines: list = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        mid = (w[1] + w[3]) / 2
        if lines and abs(lines[-1][0] - mid) <= 4:
            lines[-1][1].append(w)
        else:
            lines.append([mid, [w]])
    text = " ".join(w[4] for _y, ws in lines for w in sorted(ws, key=lambda w: w[0]) if not re.fullmatch(r"_{1,2}", w[4]))
    text = re.sub(r"\[[A-Z][A-Z0-9 ]+\]", lambda m: m.group(0).replace(" ", "_"), text)
    return " ".join(text.split())


def _ruled_rows(page) -> list:
    """[(y0, y1, [(x0, x1)…])] of the rows whose cells are drawn (borders or shading), top to bottom."""
    edges: dict = {}
    for d in page.get_drawings():
        r = d["rect"]
        if r.width < 25 or r.width > page.rect.width * 0.97:
            continue
        for y in {r.y0, r.y1}:
            k = next((e for e in edges if abs(e - y) <= 1.5), y)
            edges.setdefault(k, set()).add((round(r.x0), round(r.x1)))
    ys, rows = sorted(edges), []
    for top, bottom in zip(ys, ys[1:]):
        cols = sorted(c for c in edges[top] if any(abs(c[0] - o[0]) <= 2 and abs(c[1] - o[1]) <= 2 for o in edges[bottom]))
        cols = [c for c in cols if not any(o != c and o[0] >= c[0] - 1 and o[1] <= c[1] + 1 for o in cols)]    # no outer frame
        if len(cols) >= 2 and 8 <= bottom - top <= 260:
            rows.append((top, bottom, cols))
    try:
        for t in page.find_tables().tables:
            for row in t.rows:
                cells = [c for c in row.cells if c]
                if len(cells) >= 2 and not any(top < (row.bbox[1] + row.bbox[3]) / 2 < bottom for top, bottom, _c in rows):
                    rows.append((row.bbox[1], row.bbox[3], [(c[0], c[2]) for c in cells]))
    except Exception:
        pass
    return sorted(rows, key=lambda r: r[0])


def _aligned_rows(words: list) -> list:
    """Rows of a plain two-column list without borders: at least three lines in a row, each with a wide gap at the same x."""
    lines: list = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        mid = (w[1] + w[3]) / 2
        if lines and abs(lines[-1][0] - mid) <= 4:
            lines[-1][1].append(w)
        else:
            lines.append([mid, [w]])
    split = []
    for mid, ws in lines:
        ws.sort(key=lambda w: w[0])
        gaps = [i for i in range(1, len(ws)) if ws[i][0] - ws[i - 1][2] >= _LINE_GAP]
        split.append((mid, ws, ws[gaps[0]][0], gaps[0]) if len(gaps) == 1 else None)
    out, run = [], []
    for item in split + [None]:
        if item and (not run or abs(item[2] - run[-1][2]) <= 3):
            run.append(item)
            continue
        if len(run) >= 3:
            out += [(ws[:i], ws[i:]) for _m, ws, _x, i in run]
        run = [item] if item else []
    return out


def page_chunks(page) -> Optional[list]:
    """The page's texts in reading order, a table row as "a | b | c"; None when the page has no rows (it is plain text)."""
    words = [w[:5] for w in page.get_text("words")]
    left, items = list(words), []
    for top, bottom, cols in _ruled_rows(page):
        inside = [w for w in left if top - 1 <= (w[1] + w[3]) / 2 <= bottom + 1]
        cells = [[w for w in inside if x0 - 2 <= (w[0] + w[2]) / 2 <= x1 + 2] for x0, x1 in cols]
        texts = [_join(c) for c in cells]
        if sum(1 for t in texts if t) < 2:
            continue
        used = {id(w) for c in cells for w in c}
        left = [w for w in left if id(w) not in used]
        items.append((top, " | ".join(t for t in texts if t), True))
    for a, b in _aligned_rows(left):
        used = {id(w) for w in a + b}
        left = [w for w in left if id(w) not in used]
        items.append((a[0][1], f"{_join(a)} | {_join(b)}", True))
    if not items:
        return None
    lines: dict = {}
    for w in left:
        mid = (w[1] + w[3]) / 2
        lines.setdefault(next((k for k in lines if abs(k - mid) <= 4), mid), []).append(w)
    items += [(min(w[1] for w in ws), _join(ws), False) for ws in lines.values() if _join(ws)]
    return sorted(items, key=lambda i: i[0])


# ── labels and values ────────────────────────────────────────────────────────────────────────────────────────────────
_PLACEHOLDER = re.compile(r"^(\[[^\]]{1,60}\]|\{\{[^}]{1,60}\}\}|<<[^>]{1,60}>>)$")
_EMPTY = re.compile(r"^[\s_.\-–—]*$|\[[A-Za-z][^\]]{0,60}\]|\{\{|_{3,}")
_COLON = re.compile(r"^\s*([A-Z][\w &/().,'’-]{1,48}?)\s*:\s+(\S.{0,300})$")


def facts(text: str) -> list:
    """[(label, value)] stated by a chunk. The label carries its placeholder's words, which often say more than the label."""
    out = []
    if " | " in text:
        cells = [c.strip() for c in text.split(" | ") if c.strip()]
        codes = [c for c in cells if _PLACEHOLDER.match(c)]
        plain = [c for c in cells if not _PLACEHOLDER.match(c)]
        pairs = [plain[i:i + 2] for i in range(0, len(plain), 2)] if not codes and len(plain) in (2, 4) else [plain[:2]]
        for p in pairs:
            if len(p) == 2 and len(p[0]) <= 80 and not _EMPTY.search(p[1]):
                out.append((" ".join([p[0]] + [re.sub(r"[^A-Za-z]+", " ", c) for c in codes]).strip(" :"), p[1]))
        return out
    for line in text.splitlines():
        m = _COLON.match(line)
        if m and not _EMPTY.search(m.group(2)):
            out.append((m.group(1).strip(), m.group(2).strip()))
    return out


_PERSONAL = re.compile(r"(?i)\b(candidate|applicant|resid(ence|ential|ing)|personal|permanent address|(current|present|home) address|father|mother|spouse|"
                       r"emergency|nominee|date of birth|new hire|joinee|employee('s)? (name|id|address|e-?mail|phone|signature|pan)|"
                       r"passport|aadhaar|marital|blood group|tax id|corporate e-?mail)\b")
_COMPANY = re.compile(r"(?i)\b(company|employer|registered|head ?quarters?|head office|corporate office|cin|signatory|hr|human resources)\b")
# the company details that a person also has: the ones a new hire's record could be mistaken for
PERSONAL_KEYS = {"address_line1", "address_line2", "city", "district", "state", "postal_code", "country", "phone", "general_email",
                 "hr_contact_email", "hr_contact_name", "pan", "website", "onboarding_return_email", "short_name"}
ADDRESS_KEYS = ("address_line1", "city", "state", "postal_code", "country")


def is_personal(text: str) -> bool:
    """The chunk's label (its first cell, the words before a colon, else the sentence) is about a person, not the company."""
    head = text.split(" | ")[0] if " | " in text else (_COLON.match(text).group(1) if _COLON.match(text) else text)
    code = " ".join(re.sub(r"[^A-Za-z]+", " ", c) for c in text.split(" | ")[1:] if _PLACEHOLDER.match(c.strip()))
    return bool(_PERSONAL.search(f"{head} {code}")) and not _COMPANY.search(head)


def personal_document(chunks: list) -> bool:
    """A new hire's record: several of its labels are a person's (their e-mail, home address, employee ID …)."""
    return sum(1 for c in chunks if is_personal(c["text"]) and facts(c["text"])) >= 3


# ── addresses ────────────────────────────────────────────────────────────────────────────────────────────────────────
_POSTAL = re.compile(r"(?i)(?<![\w/])(\d{3}\s?\d{3}|\d{5}(?:-\d{4})?|[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}|[A-Z]\d[A-Z]\s?\d[A-Z]\d|\d{4})(?![\w/])")
_US_STATE = re.compile(r"^[A-Z]{2}$")


def _is_state(text: str, country: Optional[str] = None) -> bool:
    from app.core.business_ids import REGIONS
    low = text.strip().lower()
    named = {s.lower() for cc, names in REGIONS.items() if country in (None, cc) for s in names}
    return low in named or (country in (None, "US") and bool(_US_STATE.match(text.strip())))


def parse_address(text: str) -> dict:
    """{address_line1, city, state, postal_code, country} of a one-line address; only the parts it really states."""
    from app.core import regions
    parts = [p.strip(" .") for p in re.split(r"[,\n;]|\s[-–]\s(?=\d)", text or "") if p.strip(" .")]
    out: dict = {}
    if len(parts) > 1:
        code = regions.country_code_strict(parts[-1])
        if code:
            out["country"] = code.upper()
            parts.pop()
    for i in range(len(parts) - 1, max(-1, len(parts) - 4), -1):
        found = list(_POSTAL.finditer(parts[i]))
        if i == 0 or not found:
            continue
        m = found[-1]
        rest = (parts[i][:m.start()] + " " + parts[i][m.end():]).strip(" -–")
        if re.search(r"\d", rest):
            continue
        out["postal_code"] = " ".join(m.group(1).upper().split())
        parts[i:i + 1] = [rest] if rest else []
        break
    if len(parts) > 1 and _is_state(parts[-1], out.get("country")):
        out["state"] = parts.pop()
    if len(parts) > 1 and ("postal_code" in out or "state" in out or "country" in out) and not re.search(r"\d", parts[-1]):
        out["city"] = parts.pop()
    if parts and len(parts) >= 1 and "city" in out:
        out["address_line1"] = ", ".join(parts)
    if "country" not in out and "state" in out and re.fullmatch(r"\d{3}\s?\d{3}", out.get("postal_code", "")) and _is_state(out["state"], "IN"):
        out["country"] = "IN"                                   # an Indian state with a PIN code
    return out if "address_line1" in out else {}


# ── what a label means ───────────────────────────────────────────────────────────────────────────────────────────────
_NAME = re.compile(r"^[A-Z][A-Za-z.'’-]*(?: [A-Z][A-Za-z.'’-]*){1,3}$")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\+?\(?\d[\d\s\-().]{6,18}\d")
_URL = re.compile(r"(?i)^(https?://)?(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?$")
_DURATION = re.compile(r"(?i)\b(\d{1,3})\s*(?:\(\w+\)\s*)?(working days?|business days?|days?|weeks?|months?)\b")
_NOT_THE_SITE = re.compile(r"(?i)\b(help ?desk|support|service ?desk|portal|intranet|sso|career|careers|jobs|git|github|gitlab|slack|jira|"
                           r"linkedin|facebook|twitter|instagram|youtube|docs|wiki|mail|app|login|status|teams|zoom|calendar|forms|drive)\b")
_UNITS = {"working day": "business_days", "business day": "business_days", "day": "calendar_days", "week": "weeks", "month": "months"}


def is_company_site(url: str, label: str = "") -> bool:
    """The company's own website, not a help desk, a careers page or another company's tool."""
    return not _NOT_THE_SITE.search(re.sub(r"[./:-]", " ", url)) and not _NOT_THE_SITE.search(label)


# the company details that are a name or a title; a field guide's "what to enter here" is never one
NAME_KEYS = {"legal_name", "short_name", "signatory_name", "signatory_title"}
_SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "the", "to", "de", "la", "van", "von", "und", "et", "t/a", "dba"}


def is_description(text: str) -> bool:
    """Wording that explains a field ("Exact registered company name used in contracts.") instead of giving its value."""
    words = re.findall(r"[A-Za-z][A-Za-z'’/-]*", text or "")
    small = [w for w in words if w[0].islower() and w.lower() not in _SMALL_WORDS]
    if len(small) == len(words):
        return False                                            # a name typed in small letters
    return len(small) >= 3 or "name" in small


def _duration(text: str) -> Optional[dict]:
    m = _DURATION.search(text)
    return {"value": int(m.group(1)), "unit": _UNITS[m.group(2).lower().rstrip("s")]} if m else None


def law_facts(text: str) -> dict:
    """{jurisdiction_country, jurisdiction_city} stated by governing-law wording ("Laws of India; Courts of Hyderabad")."""
    from app.core import regions
    out = {}
    m = re.search(r"(?i)\blaws?\s+(?:of|in)\s+(?:the\s+)?([A-Z][A-Za-z ]{2,40}?)(?=[,.;:)]|\s+and\b|$)", text)
    code = regions.country_code_strict(m.group(1)) if m else None
    if not code:
        m = re.search(r"(?i)\b(indian|english)\s+law", text)
        code = {"indian": "IN", "english": "GB"}.get(m.group(1).lower()) if m else None
    if code:
        out["jurisdiction_country"] = code.upper()
    m = re.search(r"\b[Cc]ourts?\s+(?:at|in|of|situated (?:at|in)|located (?:at|in))\s+([A-Z][a-z]+(?: [A-Z][a-z]+)?)", text)
    if m and not regions.country_code_strict(m.group(1)):
        out["jurisdiction_city"] = m.group(1)
    return out


def _read(label: str, value: str, plain_ok: bool) -> list:
    """[(target, key, value)] for one stated fact. plain_ok: an unqualified "Address" or "Phone" means the company's."""
    low, v = label.lower(), value.strip()
    has = lambda rx: re.search(rx, low) is not None                     # noqa: E731
    cp = lambda k, x=v: [("company_profile", k, x)]                     # noqa: E731
    if has(r"notice"):
        out, days = [], _duration(v)
        if not days or has(r"non[- ]?solicit|compete"):
            return []
        if has(r"probation") and not has(r"after|post|confirm"):
            return cp("probation_notice", days)
        if not has(r"employer|company"):
            out += cp("employee_notice", days)
        if not has(r"employee|resign"):
            out += cp("employer_notice", days)
        m = re.search(r"(?i)\(?\s*([^()]*?)\s*(?:during|in|while on)\s+(?:the\s+)?probation", v)
        during = _duration(m.group(1).split(",")[-1].split(";")[-1]) if m else None
        return out + (cp("probation_notice", during) if during and during != days else [])
    if has(r"probation"):
        m = re.search(r"(?i)\b(\d{1,2})\s*months?\b", v)
        d = _duration(v)
        n = int(m.group(1)) if m else d["value"] // 30 if d and d["unit"] == "calendar_days" and d["value"] % 30 == 0 else None
        return [("engagement_profile", "employee.assessment_months", n)] if n and n <= 36 else []
    if has(r"working hours|work(ing)? schedule|office hours|business hours|office timing"):
        return [("engagement_profile", "employee.work_schedule", v[:300])]
    if has(r"govern\w* law|jurisdiction|applicable law"):
        law = law_facts(v)
        if has(r"law") and re.search(r"(?i)\blaws?\b", v):
            law["governing_law_text"] = v[:500]
        elif not law and has(r"jurisdiction") and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)?", v):
            law["jurisdiction_city"] = v
        return [("company_profile", k, x) for k, x in law.items()]
    if has(r"signatory") or has(r"signed (for|by) .*company"):
        if has(r"title|designation|position"):
            return cp("signatory_title")
        return cp("signatory_name") if _NAME.match(v) else []
    if has(r"\bcin\b|corporate id"):
        m = re.search(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b", v)
        return cp("cin", m.group(0)) if m else []
    if has(r"\bgstin?\b"):
        return cp("gstin", v.split()[0])
    mail, tel = _EMAIL.search(v), _PHONE.search(v)
    if has(r"\b(hr|human resources|people (ops|operations|team))\b"):
        if mail:
            return cp("hr_contact_email", mail.group(0).lower())
        if tel and not re.search(r"[A-Za-z]{3}", v):
            return cp("phone", tel.group(0).strip())
        return cp("hr_contact_name") if _NAME.match(v) and not has(r"title|designation|portal|system") else []
    ours = plain_ok or has(r"\b(company|employer|registered|head|corporate|office|principal|organi[sz]ation|business|general|official|main)\b")
    if has(r"support|\bit\b|helpdesk|portal|training|work location|branch"):
        return []
    if has(r"address|head ?quarters|registered office|head office|principal (place|office)") and ours | has(r"head ?quarters"):
        return [("company_profile", k, x) for k, x in parse_address(v).items()] if not mail else []
    if has(r"brand|trad(e|ing) name|short name|\bdba\b"):
        return cp("short_name", v[:200])
    if has(r"(company|employer|legal|registered|entity|organi[sz]ation)( legal)? name|name of (the )?(company|employer|organi[sz]ation)|legal entity$|^employer$|^company$"):
        return cp("legal_name", v[:200])
    if has(r"web ?site|^web$|\burl\b") and _URL.match(v) and is_company_site(v):
        return cp("website", v if v.lower().startswith("http") else f"https://{v}")
    if ours and has(r"e-?mail") and mail:
        return cp("general_email", mail.group(0).lower())
    if ours and has(r"phone|tel|mobile|contact number|switchboard") and tel:
        return cp("phone", tel.group(0).strip())
    return []


def company_items(chunks: list) -> list:
    """[(target, key, value, chunk, quote)] of every labelled fact about the company in one file's chunks."""
    a_person = personal_document(chunks)
    out = []
    for ch in chunks:
        if is_personal(ch["text"]):
            continue
        for label, value in facts(ch["text"]):
            if _PERSONAL.search(label) and not _COMPANY.search(label):
                continue
            quote = value if value in ch["text"] else ch["text"]
            out += [(t, k, v, ch, quote) for t, k, v in _read(label, value, not a_person)
                    if not (k in NAME_KEYS and is_description(str(v)))]
    return out


def keep_company_facts(items: list, file_chunks: dict) -> list:
    """`items` without the details that are not the company's: a new hire's home address, phone, e-mail or tax ID, and a help
    desk or careers page read as the website. An address stays whole: its parts all come from the one place that states it
    best, never a street from one document and a city from another."""
    chunks = {c["id"]: c for cs in file_chunks.values() for c in cs}
    people = {fid for fid, cs in file_chunks.items() if personal_document(cs)}

    def about_a_person(it: dict, text: str) -> bool:
        if is_personal(text) or (it["source"]["file_id"] in people and not it.get("stated")):
            return True
        at = text.find(str(it["value"])) if isinstance(it["value"], str) else -1
        before = text[max(0, at - 90):at] if at > 0 else ""
        person, company = (max((m.end() for m in rx.finditer(before)), default=-1) for rx in (_PERSONAL, _COMPANY))
        return person > company

    kept = []
    for it in items:
        if it["target"] == "company_profile" and it["target_key"] in NAME_KEYS and is_description(str(it["value"])):
            continue
        ch = chunks.get((it.get("source") or {}).get("chunk_id"))
        if it["target"] == "company_profile" and ch is not None:
            if it["target_key"] in PERSONAL_KEYS and about_a_person(it, ch["text"]):
                continue
            if it["target_key"] == "website" and not is_company_site(str(it["value"]), ch["text"].split(" | ")[0] if " | " in ch["text"] else ""):
                continue
        kept.append(it)
    places: dict = {}
    for it in kept:
        if it["target"] == "company_profile" and it["target_key"] in ADDRESS_KEYS:
            places.setdefault(it["source"]["chunk_id"], []).append(it)
    lines = [cid for cid, its in places.items() if any(i["target_key"] == "address_line1" for i in its)]
    if lines:
        best = max(lines, key=lambda c: (any(i.get("stated") for i in places[c]), len({i["target_key"] for i in places[c]})))
        stated = {i["target_key"] for i in places[best]}
        if any(i.get("stated") for i in places[best]) or len(stated) >= 3:
            kept = [it for it in kept if it["target"] != "company_profile" or it["target_key"] not in ADDRESS_KEYS
                    or it["source"]["chunk_id"] == best]
    return kept


def coded_values(chunks: list, wanted) -> dict:
    """{"[IT_SUPPORT_EMAIL]": value} of the table rows that give a coded blank its value, for the codes `wanted` matches
    (company-wide ones). A new hire's own record is never read for them."""
    if personal_document(chunks):
        return {}
    out = {}
    for ch in chunks:
        cells = [c.strip() for c in ch["text"].split(" | ")]
        codes = [c for c in cells if re.fullmatch(r"\[[A-Z0-9_]+\]", c)]
        plain = [c for c in cells if c not in codes]
        if len(codes) == 1 and len(plain) == 2 and wanted.search(codes[0].strip("[]").lower().replace("_", " ")) and not _EMPTY.search(plain[1]):
            out[codes[0]] = plain[1][:500]
    return out
