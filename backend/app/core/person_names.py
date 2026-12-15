"""How a person's name is written to other people (HR Admin BUG-4): "Farhan hasir" reads "Farhan Hasir" in every e-mail.

Only words typed entirely in lower case change. "McDonald", "YASWANTH BABU P" and "de la Cruz" stay as they are, and so do
e-mail addresses and the stand-ins used when there is no name ("there", "HR team").
"""
from __future__ import annotations

import re

# small words inside a surname that are written in lower case
_PARTICLES = {"de", "del", "della", "da", "das", "dos", "di", "du", "la", "le", "van", "von", "der", "den", "ter", "ten", "bin",
              "binti", "bint", "ibn", "al", "el", "y", "e", "und", "zu", "af", "av"}
_STAND_INS = {"there", "team", "the", "your", "our", "you", "someone", "colleague", "manager", "admin", "administrator", "hr",
              "everyone", "all", "user", "candidate", "employee", "unknown", "system"}


def _capital(word: str) -> str:
    # each part of "anne-marie" and "o'neil"; a short tail after an apostrophe ("d'souza" -> "D'Souza")
    return re.sub(r"(^|[-'\u2019.])([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), word)


def display_name(value):
    """The name as it is shown in a message. Anything that is not a person's name comes back unchanged."""
    if not isinstance(value, str) or not value.strip() or "@" in value or re.search(r"\d", value):
        return value
    words = value.split()
    if any(w.lower().strip(".,") in _STAND_INS for w in words):
        return value
    out = []
    for i, w in enumerate(words):
        keep = w != w.lower() or (w in _PARTICLES and 0 < i < len(words) - 1)
        out.append(w if keep else _capital(w))
    return " ".join(out)
