"""
adapters/zoiko_hr/whose_record.py — whose attendance or leave a question is about.

"How many leaves does Esha have left?" asked by Esha's manager was answered with the manager's own balance. Here the
question is read for a colleague's name; whether the asker may see that person is decided by scope_service (direct
reports for a manager, the organization for HR and organization admins), never by the wording.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.hr.models import Employee, EmployeeStatus

SELF, PERSON, TEAM, REFUSED = "self", "person", "team", "refused"

_MINE = re.compile(r"\b(?:i|me|mine|myself|i['’]?m|i['’]?ve)\b|\bmy\b(?!\s+(?:team|people|staff|reports?|reportees?|employees?|direct))", re.I)
# "how do I see …", "can I check …", "show me …": who is asking, not whose record
_ASKING = re.compile(r"\b(?:do|can|could|should|may|would)\s+i\s+(?:also\s+)?(?:see|view|check|find|know|get|open|export|download|change|edit|look|track|monitor|pull)\b"
                     r"|\b(?:show|tell|give|send|get)\s+me\b|\bi\s+(?:want|need|would\s+like)\s+to\s+(?:see|know|check|view)\b", re.I)
# "their attendance", "my team's leave": more than one person, so a team screen
_GROUP = re.compile(r"\b(?:their|them|they|everyone|everybody|(?:my|the|our)\s+(?:team|people|staff|reports?|reportees?|employees?|direct\s+reports?))\b", re.I)
_ONE = re.compile(r"\b(?:his|her|him|he|she|hers)\b", re.I)
# first names that are also everyday words: only a name with 's or after for/of/does/is/has
_ALSO_WORDS = frozenset("will may mark grace hope joy june april august rose bill sunny rich dean art drew pat sue faith summer amber "
                        "general day week month leave sick casual annual holiday anna-l man long young early late".split())

# someone is named, but no colleague has that name: never answered with the asker's own figures
_SOMEBODY = re.compile(r"\b(?:does|has|is|did|was)\s+([a-z]{3,30})(?:\s+[a-z]{1,30})?\s+(?:have|has|got|left|taken?|late|absent|present|on\s+leave|clock|check|come|came)\b"
                       r"|\b([a-z]{3,30})['’]s\s+(?:\w+\s+)?(?:leaves?|attendance|balance|days)\b", re.I)
_NOT_SOMEBODY = frozenset("the this that these those there employee employees staff person people everyone everybody someone anyone company organisation "
                          "organization zoiko today yesterday tomorrow week month year sick casual annual unpaid earned leave leaves balance attendance "
                          "what how many much who which any all each every new one policy system team manager".split())

ONLY_YOURS = "I can only show you your own attendance and leave. For a colleague's, please ask them or HR."
ONLY_TEAM = "I can show attendance and leave for you and the people who report to you directly. For anyone else, an HR admin can help."


@dataclass
class Asked:
    kind: str = SELF
    person: Optional[Employee] = None
    message: str = ""


def names_someone_else(text: str) -> bool:
    return bool(_ONE.search(text or ""))


def _named(db: Session, organization_id: int, text: str) -> list[Employee]:
    lowered = (text or "").lower()
    words = set(re.findall(r"[^\W\d_]{2,40}", lowered))
    if not words:
        return []
    rows = (db.query(Employee).filter(Employee.organization_id == organization_id, Employee.status == EmployeeStatus.ACTIVE,
                                      func.lower(Employee.first_name).in_(words)).limit(50).all())

    def named(e) -> bool:
        first = e.first_name.lower()
        return first not in _ALSO_WORDS or bool(re.search(rf"\b(?:for|of|does|is|has|did|was)\s+{re.escape(first)}\b|\b{re.escape(first)}['’]s\b", lowered))
    rows = [e for e in rows if named(e)]
    full = [e for e in rows if re.search(rf"\b{re.escape((e.first_name + ' ' + (e.last_name or '')).strip().lower())}\b", lowered)]
    return full or rows


def asked_about(db: Session, asker, text: str) -> Asked:
    from app.core.exceptions import ForbiddenException
    from app.modules.assistant import scope_service
    if _MINE.search(_ASKING.sub(" ", text or "")):
        return Asked()
    role = str(getattr(asker.role, "value", asker.role))
    people = [e for e in _named(db, asker.organization_id, text) if e.id != asker.id]
    if people:
        allowed = []
        for e in people:
            try:
                allowed.append(scope_service.resolve_authorized_subject(db, asker, e.id))
            except ForbiddenException:
                continue
        if len(allowed) == 1:
            return Asked(PERSON, allowed[0])
        if allowed:
            return Asked(REFUSED, message="More than one person has that name: " + ", ".join(e.full_name for e in allowed[:6])
                         + ". Ask again with the full name.")
        return Asked(REFUSED, message=ONLY_TEAM if role == "manager" else ONLY_YOURS)
    if role != "employee" and (_GROUP.search(text or "") or _ONE.search(text or "")):
        return Asked(TEAM)
    unknown = next((n for m in _SOMEBODY.finditer(text or "") for n in m.groups() if n and n.lower() not in _NOT_SOMEBODY), None)
    if unknown:
        return Asked(REFUSED, message=f"I couldn't find anyone called {unknown.capitalize()} whose attendance or leave you can see. "
                     + ("Check the spelling, or use the full name." if role in ("hr_admin", "admin") else ONLY_TEAM if role == "manager" else ONLY_YOURS))
    return Asked()
