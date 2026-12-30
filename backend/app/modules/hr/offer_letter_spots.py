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
                       r"deductions?|variable|incentives?|lta|leave travel|professional tax|tds|reimbursements?|perquisites?|component pay)\b", re.I)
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


def component_code(label: str) -> str:
    """The spot of a part of the pay in a sample's pay table ("House Rent Allowance" -> "[HOUSE_RENT_ALLOWANCE]"): a value in
    every letter, typed on each offer, since an offer holds only the whole pay."""
    words = [w.upper() for w in re.findall(r"[A-Za-z][A-Za-z0-9]*", re.sub(r"\(.*?\)", " ", str(label or "")))][:5]
    code = "_".join(words)
    if not (is_component(code) or _BASIC.search(code.replace("_", " "))) or not is_code(code):
        code = f"{code}_COMPONENT_PAY" if code else "COMPONENT_PAY"
    return f"[{code}]"


def is_component(label: str, components_in_table: int = 0) -> bool:
    label = str(label or "").replace("_", " ")
    return bool(COMPONENT.search(label or "") or (components_in_table and _BASIC.search(label or "")))


def pay_amount(own: str, value: str, currency: str = None, country: str = None) -> str:
    """A bare number typed for a part of the pay ("600000"), written the way the letter writes the whole pay
    ("6,00,000.00 INR"). Anything else is the person's own wording and is kept."""
    if not re.fullmatch(r"\d{4,12}(\.\d{1,2})?", str(value or "")) \
            or not (is_component(own, 1) or "COMPONENT_PAY" in str(own or "")):
        return value
    from app.modules.doc_templates.formatting import format_money
    code, _, amount = format_money(value, currency, "en", country).rpartition(" ")
    return f"{amount} {code}".strip()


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


_TITLE_WORD = re.compile(r"\b(title|designation|position|role)\b", re.I)
_MANAGER = re.compile(r"\b(manager|supervisor|reporting|reports? to)\b", re.I)
_SIGNATORY = re.compile(r"\b(signatory|signer|signed by|authori[sz]ed)\b", re.I)
_BOTH = re.compile(r"\bname\b|\b(?:manager|supervisor|signatory|signer|to)\s*(?:&|/|,|\(|and\b)", re.I)
_CLOSING = re.compile(r"^\W*(?:sincerely|yours (?:sincerely|faithfully|truly)|(?:best |kind |warm |with )*regards|for and on behalf|"
                      r"for,? .{2,60}(?:ltd|limited|llp|inc)\b|authori[sz]ed signatory)", re.I)
_CANDIDATES = re.compile(r"\b(accept|acceptance|accepted|candidate|employee|applicant|dear|job|offered|appointee)\b", re.I)


def person_field(label: str) -> str:
    """The manager's or the signatory's name or job title, when a spot's label asks for it: "[Signatory Designation]" and
    "[Reporting Manager Designation]" are never the job being offered. "" for any other label."""
    text = str(label or "").replace("_", " ")
    if not _TITLE_WORD.search(text) or _CANDIDATES.search(re.sub(r"\bjob (?=title|role|position)", "", text, flags=re.I)):
        return ""
    who = "signatory" if _SIGNATORY.search(text) else "manager" if _MANAGER.search(text) else ""
    if not who:
        return ""
    name = bool(_BOTH.search(text))                  # "[Reporting Manager Name / Designation]": the person's name
    return {"signatory": ("employer.signatory_title", "employer.signatory_name"),
            "manager": ("employment.manager_title", "employment.manager_name")}[who][name]


def _whose(own: str, own_field: str, before: str, label: str, above) -> str:
    """Whose name or job title a bare "[Designation]" / "[Name]" is, from its place: after the manager's name, on a
    "Reporting to:" line, or in the block where the company signs. "" when nothing says it is another person's."""
    from app.modules.hr.offer_letter_template import PLACEHOLDER, field_for_label
    title = own_field == "employment.position_title"
    if not (title or (own_field == "candidate.full_name" and is_generic(own))) or _CANDIDATES.search(own):
        return ""
    closing = False
    for line in [x for x in (" ".join(str(t or "").split()) for t in reversed(list(above or []))) if x][:6]:
        if _CLOSING.search(line):
            closing = True
            break
        if _CANDIDATES.search(line) or len(line.split()) > 12:
            break
    last = None
    for last in PLACEHOLDER.finditer(before or ""):
        pass
    if title and last is not None and len(before) - last.end() <= 4:          # "[Manager Name], [Designation]"
        person = field_for_label(next(g for g in last.groups() if g), before[: last.start()])
        if person == "employment.manager_name":
            return "employment.manager_title"
        if person == "employer.signatory_name" or (closing and person == "candidate.full_name"):
            return "employer.signatory_title"
        return ""
    if title and _MANAGER.search(label or ""):
        return "employment.manager_title" if _TITLE_WORD.search(label) else "employment.manager_name"
    if _SIGNATORY.search(label or ""):
        return "employer.signatory_title" if title else "employer.signatory_name"
    if closing and (not (before or "").strip() or label):
        return "employer.signatory_title" if title else "employer.signatory_name"
    return ""


def resolve(own: str, before: str = "", row_label: str = "", mapped: str = "", above=()) -> str:
    """The detail a spot stands for, or "" when nothing in the letter says. `own`: the words inside its brackets ("" for an
    empty cell); `mapped`: the detail a person confirmed for it in Recruitment Settings; `above`: the lines before it."""
    from app.modules.hr.offer_letter_template import field_for_label
    context = row_label or context_label(before)
    if not mapped and is_component(own, 1 if is_code(own) else 0):
        return ""
    own_field = field_for_label(own, before) if own else ""
    context_field = field_for_label(context) if context and not is_component(context) else ""
    field = mapped or own_field
    deliberate = bool(mapped) and mapped != own_field          # someone chose another detail than the suggested one
    if own and not deliberate:
        whose = _whose(own, own_field, before, context, above)
        if whose:
            return whose
    if deliberate and mapped in _DATES and is_generic(own):
        # one "[Date]" is chosen for the whole letter, yet it stands for another date in each place that says which
        if context_field in _DATES or own_field == "offer.response_deadline":
            deliberate = False
            field = context_field or own_field
        elif not (before or "").strip() and not row_label:
            return "document.date"                            # alone on its line: the letter's own date
    if not deliberate and not own_field and context_field in PAY and _OFTEN.search(own or ""):
        return ""                                              # "Base Salary: … paid on a [monthly / bi-weekly] schedule"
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


_OFTEN = re.compile(r"\b(monthly|weekly|bi-?weekly|fortnightly|semi-?monthly|quarterly)\b", re.I)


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


# an example value starts with its number ("4 years", "INR 50,000") or counts something ("up to 10%")
_EXAMPLE = re.compile(r"^(?:₹|[$£€]|Rs\.?|INR|USD|GBP|EUR|AUD|CAD|AED|SGD)?\s*\d|"
                      r"\d[\d,.]*[\s-]*(?:%|(?:years?|yrs?|months?|weeks?|days?|hours?|hrs?|minutes?)\b)", re.I)


def example_choice(own: str) -> list[str]:
    """A spot written as an example value ("[4 years]", "[1-year]"): it may simply be kept. A numbered label
    ("[Responsibility 1]", "[Address Line 2]") is not a value, so it is never offered as one."""
    text = re.sub(r"^e\.g\.,?\s*", "", " ".join(str(own or "").split()), flags=re.I)
    return [text] if len(text) <= 30 and _EXAMPLE.search(text) else []


_TIMINGS = re.compile(r"\b(timings?|shift|working days|work days|days of work|work schedule|working schedule|office hours)\b", re.I)
# what to type in a spot, by its words (the first that matches)
_EXAMPLES = [
    (_TIMINGS, "Monday to Friday, 9 AM to 6 PM"),
    (re.compile(r"\bpercent(age)?\b|%", re.I), "10"),
    (re.compile(r"\b(amount|budget|stipend|bonus|allowance|salary|contribution|value)\b", re.I), "INR 50,000"),
    (re.compile(r"\b(vesting|duration|tenure|term|period)\b", re.I), "12 months"),
    (re.compile(r"\btime\b", re.I), "9 AM"),
    (re.compile(r"\bdate\b", re.I), "15 January 2027"),
    (re.compile(r"\b(number|count|how many)\b", re.I), "24"),
]


def example_for(own: str) -> str:
    """An example of what goes in a spot ("[Working Days and Timings]" -> "Monday to Friday, 9 AM to 6 PM"), or ""."""
    text = str(own or "").replace("_", " ")
    if is_duty(text):
        return "Prepare weekly status reports for the team"
    return next((example for pattern, example in _EXAMPLES if pattern.search(text)), "")


def wrong_value(key: str, value: str) -> str:
    """Why `value` cannot go in the spot with this key ("" when it can): a bare "40" is not the working days and timings,
    the letter would read "40 hours, 40"."""
    words = str(key or "").split("|")[0].replace("-", " ")
    if str(value or "").strip() and _TIMINGS.search(words) and not re.search(r"[^\W\d_]", re.sub(r"\b(hours?|hrs?)\b", "", str(value), flags=re.I)) \
            and ":" not in str(value):
        return "Type the working days and timings here, for example: Monday to Friday, 9 AM to 6 PM. The hours per week are already in the letter."
    return ""


_WEEKLY_HOURS = re.compile(r"[\s,;:|–—-]*\(?\b\d+(?:\.\d+)?\s*(?:hours?|hrs?)\b(?:\s*(?:(?:per|an?|each|/)\s*week\b|weekly\b)|(?=\s*\)?\s*$))\)?", re.I)


def asks_timings(own: str) -> bool:
    """Does this spot stand for the working days and timings ("[Working Days and Timings]", "[Shift]")?"""
    return bool(_TIMINGS.search(str(own or "").replace("_", " ")))


def timings_of(pattern: str) -> str:
    """The offer's Working pattern as it goes in a timings spot, without the weekly hours the letter prints itself
    ("Mon–Fri, 40 hours per week" -> "Mon–Fri"); "" when no days or times are left ("40")."""
    text = _WEEKLY_HOURS.sub("", str(pattern or "")).strip(" ,;:|–—-")
    return "" if not text or wrong_value("timings", text) else text


_DUTY = re.compile(r"^(?:(?:key|main|core|primary|job|role)\s+)*(?:responsibilit(?:y|ies)|dut(?:y|ies)|tasks?)[\s#:.()\d]*$", re.I)


def is_duty(own: str) -> bool:
    """Does this spot stand for one of the role's responsibilities ("[Responsibility 1]", "[Key Duty]")?"""
    return bool(_DUTY.match(" ".join(str(own or "").replace("_", " ").split())))


def filled_snippet(spot: dict, spots: list[dict], value_of: Callable[[str], str]) -> str:
    """A spot's sentence as this offer's letter prints it: the other spots on its line show their values, the ones still to
    be filled in stay as written ("Working hours: 40 hours, [Working Days and Timings]"). `spots`: every spot of the letter."""
    from app.modules.hr.offer_letter_template import PLACEHOLDER
    before, needle, after = spot["line"]
    whole = before + needle + after
    by_place = {(s["own"], " ".join(s["line"][0].split())): s["field"] for s in spots if s.get("line")}

    def fill(text: str, start: int) -> str:
        out, at = "", 0
        for m in PLACEHOLDER.finditer(text):
            own = next(g for g in m.groups() if g)
            field = by_place.get((own, " ".join(whole[: start + m.start()].split())))
            out += text[at: m.start()]
            at = m.end()
            value, eaten = written(field, out, text[m.end():], value_of) if field and field != NOT_OFFERED else ("", 0)
            if value.strip():
                out = (out[:-eaten] if eaten else out) + value
            else:
                out += m.group(0)
        return out + text[at:]
    return snippet(spot["own"], fill(before, 0), fill(after, len(before) + len(needle)))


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
_WEEK = re.compile(r"\bweek(?:ly)?\b", re.I)
_WEEK_AFTER = re.compile(r"^\s*\(?(?:(?:per|an?|each|every|/)\s*)?week(?:ly)?\b", re.I)
_VALUE = re.compile(r"^(?:([A-Z]{3})\s+)?(-?\d[\d,. ]*?)(?:\s+([A-Z]{3}))?(?:\s+(per \w+|one-off))?$")


def _currency_of(token: str) -> set:
    t = token.strip().upper()
    if t == "$":
        return _DOLLARS
    return {_SYMBOLS.get(t, t)}


def list_items(value: str) -> list[str]:
    """The items of a detail typed as a list, one per line, without the marks typed in front of them."""
    return [t for t in (re.sub(r"^\s*(?:[-*•▪◦–—·]|\d{1,2}[.)])\s*", "", line).strip() for line in str(value or "").splitlines()) if t]


def listed(value: str, before: str = "") -> str:
    """A list as the letter prints it: after a label ("Benefits:") it starts on a new line, every item with the same bullet;
    inside a sentence it runs on, separated by semicolons."""
    items = list_items(value)
    if len(items) < 2:
        return items[0] if items else ""
    if (before or "").strip() and not re.search(r"[:\-–—]\s*$", before):
        return "; ".join(i.rstrip(".;,") for i in items)
    return ("\n" if (before or "").strip() else "") + "\n".join(f"• {i}" for i in items)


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
        text = f"{value} {UNITS[field]}{'' if float(value) == 1 else 's'}"
        if field == "offer.hours_per_week" and not _WEEK.search((before or "")[-40:]) and not _WEEK_AFTER.match(after or ""):
            text += " per week"
        return text, 0
    if field == "offer.benefits_summary":
        return listed(value_of(field) or "", before), 0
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
