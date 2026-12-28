"""Employment terms read from uploaded documents ("Set up with AI"): the probation length and the leave types.

HR Admin BUG-32: headings ("Probation Policy"), dates and any sentence that mentions probation were offered as the probation
value. Only the length counts ("6 months"). A contract's own probation paragraph is still offered as clause wording.
HR Admin BUG-33: every leave type was offered as another value of one setting, so accepting one refused the rest. Each type is
its own entry with its own number of days, weeks or months.
"""
from __future__ import annotations

import re
from typing import Optional

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
          "eleven": 11, "twelve": 12, "fifteen": 15, "eighteen": 18, "twenty": 20, "thirty": 30, "ninety": 90}
_N = r"\d{1,3}(?:\.\d)?|" + "|".join(_WORDS)


def _number(text: str) -> float:
    return float(_WORDS.get(text.lower(), 0) or text)


# ── probation ───────────────────────────────────────────────────────────────────────────────────────────────────────
_LENGTH = re.compile(rf"\b({_N})\s*(?:\(\s*\w+\s*\)\s*)?[- ]?\s*(calendar days?|days?|months?|years?)\b", re.IGNORECASE)


def probation_months(text: str) -> Optional[int]:
    """The probation length a text states, in whole months: "Probation: 6 months. Notice period: 15 days" -> 6. None for a
    heading, a date, a notice period during probation or an extension."""
    for part in re.split(r"(?<=[.;])\s+|\n", str(text or "")):
        if not re.search(r"\bprobation", part, re.IGNORECASE):
            continue
        for m in _LENGTH.finditer(part):
            before = part[:m.start()].lower()
            if re.search(r"\bnotice\b|\bextend|\bextension|\bfurther\b|\badditional\b", before) or \
                    re.match(r"['’]?s?\s+(?:prior\s+|written\s+)*notice", part[m.end():], re.IGNORECASE):
                continue
            n, unit = _number(m.group(1)), m.group(2).lower()
            months = n * 12 if unit.startswith("year") else n if unit.startswith("month") else n / 30
            if months == int(months) and 1 <= months <= 36:
                return int(months)
    return None


def is_clause_wording(text: str) -> bool:
    """A sentence that binds a party, as in a contract; not a heading, a date, a table entry or a letter about one person."""
    t = " ".join(str(text or "").split())
    if re.search(r"(?i)\byou have (?:successfully )?completed\b|\bcongratulat", t):
        return False
    binding = re.search(r"(?i)\b(?:shall|will|must|may|agrees?)\b", t)
    party = re.search(r"(?i)\b(?:employees?|company|employer|either party)\b", t)
    words = len(t.split())
    return bool(binding and ((party and words >= 10) or (re.search(r"(?i)\byou\b", t) and words >= 20)))


# printed until the organisation has probation wording of its own; the length is each hire's (offer, else the setting)
PROBATION_SENTENCE = "The probation period is {{employment.probation_period}} from the start date."


# ── leave types ─────────────────────────────────────────────────────────────────────────────────────────────────────
_TYPES = {
    "casual": "casual", "sick": "sick", "medical": "medical", "earned": "earned", "privilege": "privilege",
    "privileged": "privilege", "annual": "annual", "maternity": "maternity", "paternity": "paternity", "parental": "parental",
    "adoption": "adoption", "bereavement": "bereavement", "compassionate": "compassionate", "marriage": "marriage",
    "wedding": "marriage", "study": "study", "compensatory": "compensatory", "special": "special", "childcare": "childcare",
}
_T = "|".join(sorted(_TYPES, key=len, reverse=True))
_NAME = rf"(?P<type>\b(?:{_T})(?:\s*(?:/|&|,|\band\b|\bor\b)\s*(?:{_T}))*)\s+leaves?\b"
_AMOUNT = (rf"(?P<n>{_N})\s*(?:\(\s*\w+\s*\)\s*)?(?P<kind>working\s+|business\s+|calendar\s+|paid\s+)*(?P<unit>days?|weeks?|months?)\b"
           r"(?P<per>\s*(?:per|a|an|each|every|in a|/)\s*(?:calendar\s+|financial\s+|leave\s+)?(?:year|annum|month)\b|\s*(?:annually|yearly|p\.?a\.?)(?!\w))?")
# not an entitlement: "3 days or more need approval", "2 days in advance", "2 days' notice"
_NOT_AMOUNT = r"(?!['’]?s?\s*(?:or\s+(?:more|longer)|in\s+advance|before|prior|(?:written\s+)?notice|can\s+be\s+carried|consecutive))"
_TYPE_FIRST = re.compile(_NAME + r"(?:\s*\([A-Za-z]{1,4}\))?(?:\s+entitlement)?\s*(?:[:|–—=-]|\bis\b|\bare\b|\b(?:shall|will)\s+be\b)\s*"
                         r"(?:up\s+to\s+)?" + _AMOUNT + _NOT_AMOUNT, re.IGNORECASE)
_AMOUNT_FIRST = re.compile(_AMOUNT + r"\s*(?:of\s+)?(?:(?:fully\s+)?paid\s+)?" + _NAME
                           + r"(?P<per2>\s*(?:per|a|each|every|in a)\s*(?:calendar\s+|financial\s+)?(?:year|annum|month)\b|\s*annually\b)?", re.IGNORECASE)
_ROW = re.compile(_NAME + r"(?:\s*\([A-Za-z]{1,4}\))?\s*\|\s*(?P<n>\d{1,3}(?:\.\d)?)\s*(?:\||$)", re.IGNORECASE)
KEY = "leave_entitlement"


def _amount_text(n: str, unit: str, per: Optional[str], kind: Optional[str] = None) -> str:
    n = f"{_number(n):g}"
    unit = unit.lower().rstrip("s")
    kind = " ".join((kind or "").lower().split())
    out = f"{n} {kind + ' ' if kind in ('working', 'business') else ''}{unit}{'' if n == '1' else 's'}"
    if per:
        out += " per month" if "month" in per.lower() else " per year"
    return out


def leave_types(text: str) -> list[dict]:
    """[{key, label, value, quote}] of the leave types a text gives an amount for; the first amount of a type counts, so
    "Earned leave: 18 days per year. Up to 30 days can be carried forward." is 18 days."""
    text = str(text or "")
    found: dict = {}
    for pattern in (_TYPE_FIRST, _AMOUNT_FIRST, _ROW):
        for m in pattern.finditer(text):
            g = m.groupdict()
            names = list(dict.fromkeys(_TYPES[w.lower()] for w in re.findall(rf"(?i)\b(?:{_T})\b", g["type"])))
            key = "_".join(names)
            if key in found:
                continue
            label = f"{' and '.join(names) if len(names) < 3 else ', '.join(names[:-1]) + ' and ' + names[-1]} leave"
            found[key] = {"key": key, "label": label[:1].upper() + label[1:], "quote": m.group(0).strip(" |"),
                          "value": _amount_text(g["n"], g.get("unit") or "days", g.get("per") or g.get("per2"), g.get("kind")),
                          "at": m.start()}
    return [{k: v for k, v in f.items() if k != "at"} for f in sorted(found.values(), key=lambda f: f["at"])]


def clean_leave_amount(value) -> tuple[str, Optional[str]]:
    """(value, problem) for one leave type's amount, as read or typed ("12", "12 days", "26 weeks per year")."""
    text = " ".join(str(value or "").split())
    if re.fullmatch(r"\d{1,3}(?:\.\d)?", text):
        text += " days"
    m = re.fullmatch(_AMOUNT + r"\.?", text, re.IGNORECASE)
    if not m or not 0 < _number(m.group("n")) <= 366:
        return text[:300], "Type the number of days, weeks or months, for example 12 days per year."
    return _amount_text(m.group("n"), m.group("unit"), m.group("per"), m.group("kind")), None


def leave_text(types: list) -> str:
    """The types as the documents print them: "Casual leave: 12 days per year; Sick leave: 10 days per year"."""
    return "; ".join(f"{t['label']}: {t['value']}" for t in types or [])


# ── the items of an analysis ────────────────────────────────────────────────────────────────────────────────────────
def tidy_terms(items: list[dict], chunks_by_file: dict, kinds: dict, engagement: str) -> list[dict]:
    """`items` with probation as a length and one item per leave type. kinds: {file id: detected kind}."""
    chunks = [c for cs in chunks_by_file.values() for c in cs]
    text_of = {c["id"]: c["text"] for c in chunks}
    out: list[dict] = []

    def item(target, key, label, value, chunk, quote, confidence) -> dict:
        return {"target": target, "target_key": key, "value": value, "label": label, "confidence": confidence, "origin": "rules",
                "stated": True, "source": {"file_id": chunk["file_id"], "chunk_id": chunk["id"], "page": chunk["page"],
                                           "paragraph": chunk["paragraph"], "quote": quote}}

    def months_of(it) -> Optional[int]:
        value = it["value"]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value) if value == int(value) else None
        if str(value or "").strip().isdigit():
            return int(value)
        return (probation_months(f"Probation: {value}") if len(str(value or "")) < 40 else None) \
            or probation_months(str(value)) or probation_months(it["source"].get("quote") or "")

    leave = []
    for it in items:
        target, key = it["target"], str(it["target_key"])
        if target == "engagement_profile" and key.endswith(".assessment_months"):
            months = months_of(it)
            if months:
                out.append({**it, "value": months, "label": "Probation period"})
        elif target == "clause" and key == "probation":
            if kinds.get(it["source"]["file_id"]) in ("contract", "offer_letter") and is_clause_wording(it["value"]):
                out.append({**it, "label": "Probation clause"})
        elif target == "offer_setting" and key.split(".")[0] == KEY:
            leave.append(it)
        else:
            out.append(it)

    for c in chunks:
        months = probation_months(c["text"])
        if months:
            out.append(item("engagement_profile", f"{engagement}.assessment_months", "Probation period", months, c, c["text"][:400], 0.85))

    typed, general = [], []
    for c in chunks:
        typed += [item("offer_setting", f"{KEY}.{t['key']}", t["label"], t["value"], c, t["quote"], 0.85) for t in leave_types(c["text"])]
    seen = {(t["source"]["chunk_id"], t["target_key"]) for t in typed}
    for it in leave:
        # the type may only be named in the paragraph around it; a paragraph already read above is not read twice
        parts = leave_types(str(it["value"])) or leave_types(it["source"].get("quote") or "")
        cid = it["source"]["chunk_id"]
        for t in parts:
            if (cid, f"{KEY}.{t['key']}") not in seen:
                typed.append({**it, "target_key": f"{KEY}.{t['key']}", "label": t["label"], "value": t["value"]})
        if not parts and "." not in str(it["target_key"]) and not leave_types(text_of.get(cid, "")) \
                and re.search(rf"(?i)\b(?:{_N})\b", str(it["value"])):
            general.append({**it, "label": "Leave entitlement"})
    if {t["target_key"] for t in typed} == {f"{KEY}.annual"}:
        # only one kind of leave is stated ("18 days of paid annual leave per year"): it is the leave entitlement itself
        own = [it for it in leave if "." not in str(it["target_key"]) and re.search(r"\d", str(it["value"]))]
        general = [{**it, "label": "Leave entitlement"} for it in own] or [{**t, "target_key": KEY, "label": "Leave entitlement"} for t in typed]
        typed = []
    return out + typed + general
