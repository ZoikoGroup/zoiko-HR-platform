"""The careers page's application form: what an applicant is asked when they apply, set by the organization's admins.

Name, email and consent to the privacy notice are always asked: a candidate can't be created or contacted without them.
Everything else is the organization's choice:

* Standard fields: phone, CV, cover letter and LinkedIn profile, each "required", "optional" or "off" (the CV cannot be off:
  it is what the CV reader fills the candidate in from, so it is at least optional).
* Questions of their own: short or long text, number, yes/no, one choice, several choices, date or web address; required or
  not, with help text, and asked on every job or only on the jobs chosen.

The form is stored on the careers site (`careers_sites.application_form`). Each application keeps a copy of the questions as
they were asked, with the answers (`careers_applications.answers`), so editing the form later never changes what an applicant
was shown or what they answered.
"""
from __future__ import annotations

import re
import secrets
from datetime import date
from typing import Optional

from fastapi import HTTPException

MODES = ("required", "optional", "off")
STANDARD = {
    # key: (label, default mode, modes allowed)
    "phone": ("Phone", "optional", MODES),
    "resume": ("CV / résumé", "required", ("required", "optional")),
    "cover_letter": ("Cover letter", "off", MODES),
    "linkedin": ("LinkedIn profile", "off", MODES),
}
TYPES = {
    "short_text": "Short answer",
    "long_text": "Paragraph",
    "number": "Number",
    "yes_no": "Yes / No",
    "single_choice": "One choice",
    "multi_choice": "Several choices",
    "date": "Date",
    "url": "Web address",
}
CHOICE_TYPES = ("single_choice", "multi_choice")
MAX_QUESTIONS = 30
MAX_OPTIONS = 30
LABEL_MAX, HELP_MAX, OPTION_MAX = 200, 300, 100
SHORT_MAX, LONG_MAX = 300, 5000
COVER_LETTER_MAX = 5000
_URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.I)
_ID_RE = re.compile(r"^q_[a-z0-9]{4,16}$")


def default_form() -> dict:
    return {"standard": {k: v[1] for k, v in STANDARD.items()}, "questions": []}


def _bad(field: str, message: str):
    raise HTTPException(422, {"field": field, "message": message})


def stored_form(site) -> dict:
    """The site's form, filled out with defaults (also for a site saved before the form existed, or no site yet)."""
    raw = (getattr(site, "application_form", None) or {}) if site is not None else {}
    form = default_form()
    std = raw.get("standard") if isinstance(raw, dict) else None
    if isinstance(std, dict):
        for key, (_label, _default, allowed) in STANDARD.items():
            if std.get(key) in allowed:
                form["standard"][key] = std[key]
    qs = raw.get("questions") if isinstance(raw, dict) else None
    form["questions"] = [q for q in (qs or []) if isinstance(q, dict) and q.get("id") and q.get("type") in TYPES]
    return form


def normalize(data: dict, valid_requisition_ids: set[int]) -> dict:
    """Check an admin's form and return it cleaned. Errors name the field (`standard.phone`, `questions.2.label`, ...)."""
    if not isinstance(data, dict):
        _bad("form", "The form could not be read.")
    out = default_form()
    std = data.get("standard") or {}
    if not isinstance(std, dict):
        _bad("standard", "The standard fields could not be read.")
    for key, (label, default, allowed) in STANDARD.items():
        mode = std.get(key, default)
        if mode not in allowed:
            _bad(f"standard.{key}", f"{label}: choose {', '.join(allowed[:-1])} or {allowed[-1]}.")
        out["standard"][key] = mode

    questions = data.get("questions") or []
    if not isinstance(questions, list):
        _bad("questions", "The questions could not be read.")
    if len(questions) > MAX_QUESTIONS:
        _bad("questions", f"Ask at most {MAX_QUESTIONS} questions.")
    seen_ids, seen_labels = set(), set()
    for i, q in enumerate(questions):
        where = f"questions.{i}"
        if not isinstance(q, dict):
            _bad(where, f"Question {i + 1} could not be read.")
        label = " ".join(str(q.get("label") or "").split())
        if not label:
            _bad(f"{where}.label", f"Question {i + 1}: write the question.")
        if len(label) > LABEL_MAX:
            _bad(f"{where}.label", f"Question {i + 1}: keep the question under {LABEL_MAX} characters.")
        if label.lower() in seen_labels:
            _bad(f"{where}.label", f"Question {i + 1}: “{label}” is asked twice. Remove one or reword it.")
        seen_labels.add(label.lower())
        qtype = q.get("type")
        if qtype not in TYPES:
            _bad(f"{where}.type", f"Question {i + 1}: choose what kind of answer it takes.")
        help_text = str(q.get("help") or "").strip()
        if len(help_text) > HELP_MAX:
            _bad(f"{where}.help", f"Question {i + 1}: keep the help text under {HELP_MAX} characters.")
        options: list[str] = []
        if qtype in CHOICE_TYPES:
            for opt in q.get("options") or []:
                text = " ".join(str(opt or "").split())
                if not text:
                    continue
                if len(text) > OPTION_MAX:
                    _bad(f"{where}.options", f"Question {i + 1}: keep each choice under {OPTION_MAX} characters.")
                if text.lower() in (o.lower() for o in options):
                    _bad(f"{where}.options", f"Question {i + 1}: the choice “{text}” is listed twice.")
                options.append(text)
            if len(options) < 2:
                _bad(f"{where}.options", f"Question {i + 1}: give at least two choices.")
            if len(options) > MAX_OPTIONS:
                _bad(f"{where}.options", f"Question {i + 1}: give at most {MAX_OPTIONS} choices.")
        jobs = []
        for rid in q.get("requisition_ids") or []:
            try:
                rid = int(rid)
            except (TypeError, ValueError):
                _bad(f"{where}.requisition_ids", f"Question {i + 1}: one of the chosen jobs could not be read.")
            if rid not in valid_requisition_ids:
                _bad(f"{where}.requisition_ids", f"Question {i + 1}: one of the chosen jobs no longer exists. Choose the jobs again.")
            if rid not in jobs:
                jobs.append(rid)
        if q.get("scope") == "selected" and not jobs:
            _bad(f"{where}.requisition_ids", f"Question {i + 1}: choose at least one job, or ask it on every job.")
        qid = str(q.get("id") or "")
        if not _ID_RE.match(qid) or qid in seen_ids:
            qid = f"q_{secrets.token_hex(4)}"
        seen_ids.add(qid)
        out["questions"].append({"id": qid, "label": label, "type": qtype, "required": bool(q.get("required")),
                                 "help": help_text, "options": options, "requisition_ids": jobs})
    return out


def public_form(site, requisition_id: int) -> dict:
    """What the apply form of one job shows: the standard fields that are on and the questions asked on this job."""
    form = stored_form(site)
    return {
        "standard": form["standard"],
        "questions": [{k: q[k] for k in ("id", "label", "type", "required", "help", "options")}
                      for q in form["questions"] if not q.get("requisition_ids") or requisition_id in q["requisition_ids"]],
    }


def _answer(q: dict, raw) -> tuple[Optional[object], Optional[str]]:
    """(the cleaned answer or None when blank, an error message or None)."""
    qtype = q["type"]
    if qtype == "multi_choice":
        values = raw if isinstance(raw, list) else ([raw] if raw not in (None, "") else [])
        values = [" ".join(str(v).split()) for v in values if str(v or "").strip()]
        bad = [v for v in values if v not in q["options"]]
        if bad:
            return None, "Choose from the choices listed."
        return (values or None), None
    text = " ".join(str(raw).split()) if qtype != "long_text" else str(raw or "").strip()
    if raw is None or text == "":
        return None, None
    if qtype == "short_text":
        return (text, None) if len(text) <= SHORT_MAX else (None, f"Keep the answer under {SHORT_MAX} characters.")
    if qtype == "long_text":
        return (text, None) if len(text) <= LONG_MAX else (None, f"Keep the answer under {LONG_MAX:,} characters.")
    if qtype == "number":
        try:
            num = float(text.replace(",", ""))
        except ValueError:
            return None, "Enter a number."
        if num != num or abs(num) > 1e12:
            return None, "Enter a number."
        return (int(num) if num.is_integer() else round(num, 4)), None
    if qtype == "yes_no":
        low = text.lower()
        if low in ("yes", "true", "1"):
            return "Yes", None
        if low in ("no", "false", "0"):
            return "No", None
        return None, "Choose Yes or No."
    if qtype == "single_choice":
        return (text, None) if text in q["options"] else (None, "Choose one of the choices listed.")
    if qtype == "date":
        try:
            return date.fromisoformat(text[:10]).isoformat(), None
        except ValueError:
            return None, "Enter a date."
    if qtype == "url":
        return (text[:500], None) if _URL_RE.match(text) else (None, "Enter a full web address, starting with https://.")
    return None, "This answer could not be read."


def check_answers(form: dict, answers: dict, *, cover_letter: str, linkedin: str) -> tuple[list[dict], dict]:
    """Check an applicant's answers against the job's form. Returns (what to store, errors by field name)."""
    errors: dict[str, str] = {}
    stored: list[dict] = []
    std = form["standard"]

    cover = (cover_letter or "").strip()
    if std["cover_letter"] != "off":
        if not cover and std["cover_letter"] == "required":
            errors["cover_letter"] = "Write a short cover letter."
        elif len(cover) > COVER_LETTER_MAX:
            errors["cover_letter"] = f"Keep the cover letter under {COVER_LETTER_MAX:,} characters."
        elif cover:
            stored.append({"key": "cover_letter", "label": "Cover letter", "type": "long_text", "value": cover})
    link = (linkedin or "").strip()
    if std["linkedin"] != "off":
        if not link and std["linkedin"] == "required":
            errors["linkedin"] = "Add the address of your LinkedIn profile."
        elif link and not (_URL_RE.match(link) and "linkedin." in link.lower()):
            errors["linkedin"] = "Enter your LinkedIn profile address, like https://www.linkedin.com/in/your-name."
        elif link:
            stored.append({"key": "linkedin", "label": "LinkedIn profile", "type": "url", "value": link[:500]})

    answers = answers if isinstance(answers, dict) else {}
    for q in form["questions"]:
        value, err = _answer(q, answers.get(q["id"]))
        if err:
            errors[q["id"]] = err
        elif value is None:
            if q["required"]:
                errors[q["id"]] = "Answer this question." if q["type"] not in CHOICE_TYPES + ("yes_no",) else "Choose an answer."
        else:
            stored.append({"key": q["id"], "label": q["label"], "type": q["type"], "value": value})
    return stored, errors
