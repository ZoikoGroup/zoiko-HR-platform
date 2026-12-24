"""Which detail a fill-in spot of an uploaded offer letter stands for, read from its place in the letter (HR Admin BUG-2).

A spot's own words are often not enough: "[DD/MM/YYYY]", "[Full-time / Part-time]" or an empty cell say nothing, and
"[Date]" in the row "Date of Joining" is not the letter's date. The label beside it (the row's first cell, or "Label:" before
it on the line) does. Letters used to be sent with those spots silently blank.

Also here: how a value is written beside the words the letter already prints, so a letter never reads "₹18,000 INR per month
per month", shows monthly pay in an "Annual CTC" row, or prints a bare "6" for a probation period.

Plain functions on text; used by offer_letter_overlay (drawing) and offer_letter_template (what must be filled in).
"""
from __future__ import annotations

import re
from typing import Callable, Optional

# a part of the pay an offer does not hold separately: its row is left out of the letter instead of printing a blank
COMPONENT = re.compile(r"\b(hra|house rent|allowances?|conveyance|bonus|gratuity|provident|e?pf|esic?|insurance|medical|"
                       r"deductions?|variable|incentives?|lta|leave travel|professional tax|tds|reimbursements?|perquisites?)\b", re.I)
_BASIC = re.compile(r"\bbasic\b", re.I)
SIGNING = re.compile(r"\b(sign|signature|signed|signatory|witness)\b", re.I)        # a table to sign in: left to write on
# spots that are not a detail of the offer: removing them leaves nothing blank
EXEMPT = re.compile(r"\b(logo|seal|stamp|letterhead|photo|image|picture|insert|optional|note|sign|signature|signed|page|"
                    r"delete|remove|if applicable)\b", re.I)
BLANK_CELL = re.compile(r"^[\s_.…\-–—]*$")
_CONTEXT = re.compile(r"([A-Za-z][\w .'/&()\-]{1,48}?)\s*[:–]\s*(?:₹|Rs\.?|[A-Z]{3}|[$£€])?\s*$")
_GENERIC_WORDS = {"date", "name", "title", "amount", "value", "number", "text", "here", "details", "detail", "enter", "the",
                  "of", "a", "an", "dd", "mm", "mmm", "month", "day", "year", "yy", "yyyy", "xx", "xxx", "x"}
_DATE_LIKE = re.compile(r"\b(dd|yyyy|date)\b|\bd{1,2}\s*[/. -]\s*m", re.I)
_START = re.compile(r"\b(start|starts|starting|join|joining|commence|commences|commencing|commencement|effective)\b", re.I)

PAY = ("employment.pay_summary", "offer.pay_monthly", "offer.pay_annual")
# details derived from another one: what HR fills in is the detail on the right
BASE_FIELD = {"offer.pay_monthly": "employment.pay_summary", "offer.pay_annual": "employment.pay_summary"}
UNITS = {"offer.probation_months": "month", "offer.notice_period_days": "day", "offer.hours_per_week": "hour"}
NOT_APPLICABLE = "Not applicable"
NOT_OFFERED = "__not_offered__"      # a part of the pay the offer does not hold, on a page whose rows cannot be left out
_DATES = ("document.date", "employment.start_date", "offer.response_deadline")

_MONTHLY = re.compile(r"\b(month|monthly|p\.?m)\b", re.I)
_ANNUAL = re.compile(r"\b(annual|annually|annum|year|yearly|p\.?a|ctc|lpa|cost to company)\b", re.I)


def is_generic(label: str) -> bool:
    """Does this spot's own label leave open which detail it is ("Date", "Amount", "DD/MM/YYYY")?"""
    words = re.findall(r"[a-z]+", str(label or "").lower())
    return all(w in _GENERIC_WORDS for w in words)


_CODE = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$|^(HRA|PF|EPF|LTA|ESI|ESIC|TDS)$")


def is_code(own: str) -> bool:
    """A spot written as a field code ("[BASIC_SALARY]", "[HRA]"): the template means a value there in every letter."""
    return bool(_CODE.match(str(own or "").strip()))


def is_component(label: str, components_in_table: int = 0) -> bool:
    label = str(label or "").replace("_", " ")
    return bool(COMPONENT.search(label or "") or (components_in_table and _BASIC.search(label or "")))


def context_label(before: str) -> str:
    """The "Label:" right before a spot on its line ("Date of Joining: " -> "Date of Joining"), or ""."""
    m = _CONTEXT.search(before or "")
    return m.group(1).strip() if m else ""


def for_period(field: str, text: str) -> str:
    """The pay in the period the letter names beside it ("Annual CTC", "per month")."""
    if field not in PAY:
        return field
    if _MONTHLY.search(text or ""):
        return "offer.pay_monthly"
    return "offer.pay_annual" if _ANNUAL.search(text or "") else field


def resolve(own: str, before: str = "", row_label: str = "", mapped: str = "") -> str:
    """The detail a spot stands for, or "" when nothing in the letter says. `own`: the words inside its brackets ("" for an
    empty cell); `mapped`: the detail a person confirmed for it in Recruitment Settings."""
    from app.modules.hr.offer_letter_template import field_for_label
    context = row_label or context_label(before)
    if not mapped and is_component(own, 1 if is_code(own) else 0):
        return ""
    own_field = field_for_label(own, before) if own else ""
    context_field = field_for_label(context) if context and not is_component(context) else ""
    field = mapped or own_field
    deliberate = bool(mapped) and mapped != own_field          # someone chose another detail than the suggested one
    if deliberate and mapped in _DATES and is_generic(own):
        # one "[Date]" is chosen for the whole letter, yet it stands for another date in each place that says which
        if context_field in _DATES or own_field == "offer.response_deadline":
            deliberate = False
            field = context_field or own_field
        elif not (before or "").strip() and not row_label:
            return "document.date"                            # alone on its line: the letter's own date
    if not deliberate and context_field and (not own_field or is_generic(own)):
        field = context_field
    elif not deliberate and field in PAY and is_generic(own) and not about_pay(before):
        return ""                                              # "a learning budget of [Amount]" is not the salary
    elif not deliberate and own and _DATE_LIKE.search(own) and field in ("", "document.date") and _START.search((before or "")[-60:]):
        field = "employment.start_date"                        # "You will join us on [DD/MM/YYYY]"
    return for_period(field, f"{own} {context}")


_PAY_WORDS = re.compile(r"\b(salary|salaries|ctc|compensation|remuneration|pay|paid|wage|wages|stipend|fee|fees|package|earnings?)\b", re.I)
_NOT_PAY = re.compile(r"\b(budget|equipment|gear|home[- ]office|allowance|reimburse\w*|bonus|relocation|learning|training|"
                      r"stock|equity|options?|vacation|leave|holiday|days|insurance|cover)\b", re.I)


def about_pay(before: str) -> bool:
    """Do the words just before a bare "[Amount]" say it is the pay ("Your salary will be [Amount]")?"""
    near = (before or "")[-70:]
    return bool(_PAY_WORDS.search(near)) and not _NOT_PAY.search(near)


# ── one spot among several with the same words ───────────────────────────────────────────────────────────────────────
ASK = "ask:"                 # "ask:<spot key>": typed on each offer (offer.letter_values)
TEXT = "text:"               # "text:<words>": the same words in every letter (chosen in Recruitment Settings)


def _key_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def spot_key(own: str, before: str = "", after: str = "") -> str:
    """A spot's identity in its letter: its own words and the words around it, so "[Number] stock options" and "[Number]
    days of paid vacation" are told apart. The same for every letter made from the template."""
    parts = ["-".join(_key_words(own))[:40] or "blank", "-".join(_key_words(before)[-3:])[:40], "-".join(_key_words(after)[:3])[:40]]
    return "|".join(parts)


def snippet(own: str, before: str = "", after: str = "") -> str:
    """The spot in its sentence, for the person filling it in: "…bonus of up to [Percentage]% of your…"."""
    b = " ".join(str(before or "").split()[-7:])
    a = " ".join(str(after or "").split()[:6])
    if "]" in b and ("[" not in b or b.rfind("]") < b.find("[") or b.find("]") < b.find("[")):
        b = b[b.find("]") + 1:].strip()                # never start inside another spot ("…& Amount] per year")
    if "[" in a and "]" not in a[a.rfind("["):]:
        a = a[: a.rfind("[")].strip()
    return f"{'…' if b else ''}{b} [{own}]{a and (' ' if a[:1].isalnum() else '') + a}{'…' if a else ''}".strip()


def example_choice(own: str) -> list[str]:
    """A spot written as an example value ("[4 years]", "[1-year]"): it may simply be kept."""
    text = " ".join(str(own or "").split())
    m = re.match(r"^(?:e\.g\.,?\s*)?(.*\d.*)$", text, re.I)
    return [m.group(1).strip()] if m and len(text) <= 30 else []


# ── writing a value beside the letter's own words ────────────────────────────────────────────────────────────────────
_SYMBOLS = {"₹": "INR", "RS": "INR", "RS.": "INR", "£": "GBP", "€": "EUR", "US$": "USD", "A$": "AUD", "C$": "CAD", "S$": "SGD"}
_DOLLARS = {"USD", "AUD", "CAD", "SGD", "NZD", "HKD"}
_CODES = "INR|USD|GBP|EUR|AUD|CAD|AED|SGD|NZD|HKD|SAR|QAR|ZAR|JPY|CHF|NOK|SEK|DKK"
_CURRENCY_BEFORE = re.compile(rf"(₹|\bRs\.?|US\$|A\$|C\$|S\$|[$£€]|\b(?:{_CODES})\b)\s*$", re.I)
_CURRENCY_AFTER = re.compile(rf"^\s*\(?({_CODES}|₹|Rs\.?)(?![A-Za-z])\)?", re.I)
_PERIOD_AFTER = re.compile(r"^\s*(?:/-)?\s*\(?(?:(?:per|an?|each|every|/)\s*(month|annum|year|week|hour|day)\b|(monthly|annually|yearly|p\.?m|p\.?a|lpa)\b)", re.I)
_PERIODS = {"annum": "year", "annually": "year", "yearly": "year", "pa": "year", "lpa": "year", "monthly": "month", "pm": "month"}
_UNIT_AFTER = re.compile(r"^[\s\-]*\(?(?:calendar |working |business )?(months?|days?|weeks?|hours?|hrs?)\b", re.I)
_UNIT_BEFORE = re.compile(r"\((?:in )?(months?|days?|hours?|hrs?)\)|\bin (months|days|hours)\b", re.I)
_VALUE = re.compile(r"^(?:([A-Z]{3})\s+)?(-?\d[\d,. ]*?)(?:\s+([A-Z]{3}))?(?:\s+(per \w+|one-off))?$")


def _currency_of(token: str) -> set:
    t = token.strip().upper()
    if t == "$":
        return _DOLLARS
    return {_SYMBOLS.get(t, t)}


def written(key: str, before: str, after: str, value_of: Callable[[str], str], *, can_eat: bool = True) -> tuple[str, int]:
    """(the text to write in a spot, how many characters just before it that text replaces).

    Pay: the currency and the period are written once and are the offer's own. Probation, notice and hours get their unit
    when the letter does not print it."""
    from app.modules.hr.offer_letter_template import BLANK, keep_field
    if key in ("", BLANK):
        return "", 0
    if key == NOT_OFFERED:
        sign = _CURRENCY_BEFORE.search(before or "") if can_eat else None
        return NOT_APPLICABLE, len(sign.group(0)) if sign else 0          # never "₹Not applicable"
    label, field = keep_field(key)
    if label:
        return value_of(key) or "", 0
    if field in UNITS:
        value = str(value_of(field) or "").strip()
        if not re.fullmatch(r"\d+(\.\d+)?", value) or _UNIT_AFTER.match(after or "") or _UNIT_BEFORE.search(before or ""):
            return value, 0
        if float(value) == 0:
            return NOT_APPLICABLE, 0
        return f"{value} {UNITS[field]}{'' if float(value) == 1 else 's'}", 0
    if field not in PAY:
        return value_of(field) or "", 0

    after = after or ""
    currency_after = _CURRENCY_AFTER.match(after)
    rest = after[currency_after.end():] if currency_after else after
    period_after = _PERIOD_AFTER.match(rest)
    wanted = for_period(field, period_after.group(0)) if period_after else field
    value = str(value_of(wanted) or value_of("employment.pay_summary") or "").strip()
    m = _VALUE.match(value)
    if not m:
        return value, 0
    code, amount, period = m.group(1) or m.group(3) or "", m.group(2).strip(), m.group(4) or ""
    if period_after:
        said = (period_after.group(1) or period_after.group(2) or "").lower().replace(".", "")
        if period.endswith(_PERIODS.get(said, said)):
            period = ""                                        # the letter prints "per month" itself
    tail = f" {period}" if period else ""
    if currency_after and code in _currency_of(currency_after.group(1)):
        return f"{amount}{tail}", 0
    printed = _CURRENCY_BEFORE.search(before or "")
    if printed and code in _currency_of(printed.group(1)):
        return f"{amount}{tail}", 0                            # "₹[Amount]": the sign is already there
    if printed and can_eat and code:
        return f"{code} {amount}{tail}", len(printed.group(0))     # the letter's "₹" on a USD offer: the offer's currency
    if m.group(1):
        return f"{code} {amount}{tail}", 0
    return f"{amount}{' ' + code if code else ''}{tail}", 0


def row_spots(label: str, text: str, mapped: dict, components: int = 0) -> Optional[list]:
    """The spots in a table's value cell beside its label: [{needle, own, field, component}]. None: the cell is not a spot.
    `needle` "" is an empty cell. `mapped`: {placeholder text in lower case: confirmed detail}."""
    from app.modules.hr.offer_letter_template import PLACEHOLDER, field_for_label
    label = " ".join(str(label or "").split()).strip(" :")
    if not label or len(label) > 60 or PLACEHOLDER.search(label):
        return None
    component = is_component(label, components)
    if BLANK_CELL.match(text or ""):
        if component:
            return [{"needle": "", "own": "", "field": "", "component": True}]
        if is_generic(label) or not field_for_label(label):
            return None                                        # nothing says a detail belongs here
        return [{"needle": "", "own": "", "field": resolve("", "", label), "component": False}]
    out = []
    for m in PLACEHOLDER.finditer(text or ""):
        own = next(g for g in m.groups() if g)
        chosen = mapped.get(m.group(0).lower(), "")
        # "[HRA]" someone chose a detail for is filled; a code nobody chose one for is typed on each offer
        absent = component and not (chosen and is_component(own)) and not is_code(own)
        field = "" if absent else resolve(own, text[: m.start()], label, chosen)
        out.append({"needle": m.group(0), "own": own, "field": field, "component": absent})
    return out or None


# ── a job title that is really a sentence (read from a CV by mistake) ────────────────────────────────────────────────
_SENTENCE = re.compile(r"\b(grow as|grow my|seeking|looking for|looking to|to work|where i|my skills|my career|i am|we are|team and|"
                       r"contribute|opportunity|responsible for|passionate|an? \w+ (?:company|organi[sz]ation) )\b", re.I)


def reads_like_a_sentence(title: Optional[str]) -> bool:
    return bool(title) and bool(_SENTENCE.search(str(title)) or len(str(title).split()) > 12)
