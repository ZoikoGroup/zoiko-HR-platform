"""Formats for banking and identity details typed into an employee profile.

Every function takes what a person typed and returns it cleaned up (spaces and dashes removed, letters in capitals),
or None when it is blank (so a cleared box clears the stored value), or raises ValueError with a message written for
the person filling in the form. The same rules are mirrored in the browser (frontend/src/utils/profileForm.js).
"""
import re
from datetime import date
from typing import Optional

_SEPARATORS = re.compile(r"[\s\-]")


def _blank(value) -> bool:
    return value is None or str(value).strip() == ""


def _compact(value, keep_slash: bool = False) -> str:
    text = re.sub(r"[\s\-]", "", str(value).strip())
    return text if keep_slash else text.replace("/", "")


def pan_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value).upper()
    if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", text):
        raise ValueError("Enter a valid PAN: 5 letters, 4 digits and 1 letter, for example ABCPE1234F.")
    if text[3] != "P":
        raise ValueError("That is not a personal PAN: the 4th letter of a person's PAN is P, for example ABCPE1234F.")
    return text


def aadhar_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value)
    if not re.fullmatch(r"[0-9]{12}", text):
        raise ValueError("Enter a valid Aadhar number: 12 digits, for example 2345 6789 0123.")
    if text[0] in "01":
        raise ValueError("An Aadhar number cannot start with 0 or 1.")
    return text


def ifsc_code(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value).upper()
    if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", text):
        raise ValueError("Enter a valid IFSC code: 4 letters, the digit 0, then 6 letters or digits, for example HDFC0001234.")
    return text


def bank_account(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value)
    if not re.fullmatch(r"[0-9]{9,18}", text):
        raise ValueError("Enter a valid account number: 9 to 18 digits, with no letters or symbols.")
    if len(set(text)) == 1:
        raise ValueError("That account number is not valid.")
    return text


def bank_name(value) -> Optional[str]:
    if _blank(value):
        return None
    text = " ".join(str(value).split())
    if len(text) > 100:
        raise ValueError("Bank name can be at most 100 characters.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z .,&'()\-]*", text):
        raise ValueError("Bank name can contain only letters, spaces and . , & ' ( ) - and must start with a letter.")
    return text


def uan_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value)
    if not re.fullmatch(r"[0-9]{12}", text):
        raise ValueError("Enter a valid UAN: 12 digits.")
    if text[0] != "1":
        raise ValueError("Enter a valid UAN: 12 digits starting with 1, for example 100123456789.")
    return text


def esic_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value)
    if not re.fullmatch(r"[0-9]{10}|[0-9]{17}", text):
        raise ValueError("Enter a valid ESIC number: 10 or 17 digits.")
    return text


def pf_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = re.sub(r"\s", "", str(value).strip()).upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9/\-]{4,29}", text) or not re.fullmatch(r"[A-Z]{5}[0-9]{3,17}", re.sub(r"[/\-]", "", text)):
        raise ValueError("Enter a valid PF number: the 2-letter state and 3-letter office code, then the numbers, for example MH/BAN/1234567/000/0001234.")
    return text


def passport_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value).upper()
    if not re.fullmatch(r"[A-Z0-9]{6,9}", text) or not re.search(r"[0-9]", text):
        raise ValueError("Enter a valid passport number: 6 to 9 letters and digits, for example K1234567.")
    return text


def visa_number(value) -> Optional[str]:
    if _blank(value):
        return None
    text = _compact(value).upper()
    if not re.fullmatch(r"[A-Z]{0,3}[0-9]{5,12}", text):
        raise ValueError("Enter a valid visa number: up to 3 letters followed by 5 to 12 digits, for example R1234567.")
    return text


def expiry_date(value, label: str = "Expiry date") -> Optional[date]:
    """A document's expiry must be a real date in a believable range."""
    if value is None:
        return None
    if not (2000 <= value.year <= 2100):
        raise ValueError(f"{label} must be between the years 2000 and 2100.")
    return value


def person_text(value, label: str, max_len: int = 100, letters_only: bool = True) -> Optional[str]:
    if _blank(value):
        return None
    text = " ".join(str(value).split())
    if len(text) > max_len:
        raise ValueError(f"{label} can be at most {max_len} characters.")
    if letters_only and not re.fullmatch(r"[A-Za-z][A-Za-z .'\-]*", text):
        raise ValueError(f"{label} can contain only letters, spaces and . ' - and must start with a letter.")
    return text


def free_text(value, label: str, max_len: int = 2000) -> Optional[str]:
    if _blank(value):
        return None
    text = str(value).strip()
    if len(text) > max_len:
        raise ValueError(f"{label} can be at most {max_len} characters.")
    return text


_MIXED_OK = (
    re.compile(r"[A-Za-z]+[0-9]"),                 # Python3, HTML5, S3
    re.compile(r"[A-Za-z]+(19|20)[0-9]{2}"),       # ES2015
    re.compile(r"[A-Za-z]+[0-9][A-Za-z]+"),        # Log4j, B2B
    re.compile(r"[0-9][A-Za-z]{1,3}"),             # 3M, 5G, 2FA
    re.compile(r"[A-Za-z]{1,3}[0-9]{1,4}"),        # AZ900, PL300
)


def real_text_problem(value, label: str) -> Optional[str]:
    """Free text must read as words: at least two letters, and no words that jumble letters and digits
    ("8383932bb", "nh372u2"). Product names such as Python3, Log4j, 3M or AZ900 are fine."""
    text = str(value or "").strip()
    if not text:
        return None
    if len(re.findall(r"[A-Za-z]", text)) < 2:
        return f"{label}: please enter valid information, in words rather than only numbers or symbols."
    for token in re.split(r"[\s,;/()&+\-]+", text):
        token = token.strip(".:'\"!?")
        if re.search(r"[A-Za-z]", token) and re.search(r"[0-9]", token) and not any(p.fullmatch(token) for p in _MIXED_OK):
            return f"{label}: please enter valid information. \"{token}\" mixes letters and numbers like random text."
    return None


def meaningful_text_problem(value, label: str, min_len: int = 1, max_len: int = 2000) -> Optional[str]:
    """Super Admin BUG-11/17: a title or message must read as text, not a run of symbols. HTML tags and links are
    ignored; what is left needs a word of two or more letters, and letters/digits must make up most of it."""
    raw = str(value or "")
    text = re.sub(r"<[^>]*>", " ", raw)
    text = re.sub(r"&[a-zA-Z#0-9]+;", " ", text)
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) < min_len:
        return f"{label} must be at least {min_len} characters."
    if len(text) > max_len:
        return f"{label} can be at most {max_len} characters."
    if not re.search(r"[^\W\d_]{2,}", text):
        return f"Enter a valid {label.lower()}: use words, not only numbers or symbols."
    chars = [c for c in text if not c.isspace()]
    alnum = sum(1 for c in chars if c.isalnum())
    if chars and alnum / len(chars) < 0.6:
        return f"Enter a valid {label.lower()}: it is mostly symbols."
    return None


def real_text(value, label: str, max_len: int = 2000) -> Optional[str]:
    text = free_text(value, label, max_len)
    problem = real_text_problem(text, label)
    if problem:
        raise ValueError(problem)
    return text


def pincode(value) -> Optional[str]:
    if _blank(value):
        return None
    text = re.sub(r"\s", "", str(value).strip()).upper()
    if not re.fullmatch(r"[A-Z0-9\-]{3,10}", text):
        raise ValueError("Enter a valid pincode: 3 to 10 letters or digits (for example 560001).")
    return text


BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
MARITAL_STATUSES = ("single", "married", "divorced", "widowed")


def blood_group(value) -> Optional[str]:
    if _blank(value):
        return None
    text = str(value).strip().upper()
    if text not in BLOOD_GROUPS:
        raise ValueError("Choose a blood group from the list.")
    return text


def marital_status(value) -> Optional[str]:
    if _blank(value):
        return None
    text = str(value).strip().lower()
    if text not in MARITAL_STATUSES:
        raise ValueError("Choose a marital status from the list.")
    return text


MAX_EMERGENCY_CONTACTS = 5


def _last10(phone: str) -> str:
    return re.sub(r"\D", "", phone)[-10:]


def emergency_contacts(value):
    """The list of emergency contacts, checked and cleaned. Each needs a name, relationship, valid phone and address; the
    same person (same name and relationship) or the same phone number cannot be listed twice; at most one is primary."""
    from app.core.phone import normalize_phone
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("Emergency contacts must be a list.")
    if len(value) > MAX_EMERGENCY_CONTACTS:
        raise ValueError(f"You can add at most {MAX_EMERGENCY_CONTACTS} emergency contacts.")
    out, seen_people, seen_phones = [], {}, {}
    for pos, raw in enumerate(value, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"Contact {pos} is not valid.")
        name = person_text(raw.get("name"), "Contact name", 100)
        if not name:
            raise ValueError(f"Contact {pos}: name is required.")
        label = name
        relationship = person_text(raw.get("relationship"), "Relationship", 50)
        if not relationship:
            raise ValueError(f"{label}: relationship is required.")
        try:
            primary = normalize_phone(raw.get("primaryPhone"))
            alternate = normalize_phone(raw.get("alternatePhone"))
        except ValueError as e:
            raise ValueError(f"{label}: {e}") from None
        if not primary:
            raise ValueError(f"{label}: primary phone is required.")
        address = free_text(raw.get("address"), "Address", 500)
        if not address:
            raise ValueError(f"{label}: home address is required.")
        if alternate and _last10(alternate) == _last10(primary):
            raise ValueError(f"{label}: the alternate phone cannot be the same as the primary phone.")
        person = (" ".join(name.lower().split()), relationship.lower())
        if person in seen_people:
            raise ValueError(f"{label} ({relationship}) is already in your emergency contacts.")
        seen_people[person] = True
        for ph in filter(None, (primary, alternate)):
            owner = seen_phones.get(_last10(ph))
            if owner:
                raise ValueError(f"The phone number {ph} is already used for {owner}. Each emergency contact needs their own number.")
            seen_phones[_last10(ph)] = label
        out.append({**{k: v for k, v in raw.items() if k not in ("name", "relationship", "primaryPhone", "alternatePhone", "address")},
                    "name": name, "relationship": relationship, "primaryPhone": primary, "alternatePhone": alternate or "", "address": address,
                    "isPrimary": bool(raw.get("isPrimary"))})
    if sum(c["isPrimary"] for c in out) > 1:
        raise ValueError("Only one emergency contact can be the primary contact.")
    return out
