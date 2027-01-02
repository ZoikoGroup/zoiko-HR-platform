"""One organisation structure for the whole platform: departments, teams, positions (designations) and managers.

Each of them is one record. Everything else points at it by id and, where older screens, exports and letters read a name,
also keeps the record's name next to the id. This module keeps that true whichever screen, import or API call saves:

* a save that names a department, team, position or manager of another organisation is refused;
* reporting lines, parent departments and position levels can never form a loop (A reports to B reports to A);
* a name that matches exactly one record links to it, and choosing a record fills in its name;
* renaming a record renames it everywhere it is used, except in what is finished: closed requisitions, hired or rejected
  candidates, offers already sent and completed onboardings keep the words they were agreed with.

The manager on the employee record (employees.reporting_manager_id) is the only reporting line. employee_reporting keeps the
dotted-line manager and follows it. All of it runs in one session `before_flush` hook.
"""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException

_SPACES = re.compile(r"\s+")

# model: [(name column, id column, the record it points at)]
LINKS: dict[str, list[tuple[str, str, str]]] = {
    "Employee": [("team", "team_id", "Team")],
    "Designation": [("department_name", "department_id", "Department")],
    "Asset": [("department", "department_id", "Department")],
    "LearningCourse": [("department", "department_id", "Department")],
    "LearningTrainingProgram": [("department", "department_id", "Department")],
    "RecruitmentRequisition": [("department", "department_id", "Department"), ("title", "designation_id", "Designation")],
    "RecruitmentCandidate": [("position", "designation_id", "Designation")],
    "RecruitmentOffer": [("position", "designation_id", "Designation")],
    "OnboardingNewHire": [("position", "designation_id", "Designation")],
}
NAME_OF = {"Department": "name", "Team": "name", "Designation": "title"}
LABEL = {"Department": "department", "Team": "team", "Designation": "position", "Employee": "person"}

# columns that hand someone a role over other people: the person must belong to the same organisation
PEOPLE = {
    "Employee": ("reporting_manager_id",),
    "EmployeeReporting": ("manager_id", "dotted_manager_id"),
    "Department": ("head_employee_id",),
    "Team": ("lead_employee_id",),
    "RecruitmentRequisition": ("hiring_manager_id", "replaces_employee_id"),
    "RecruitmentOffer": ("reporting_manager_id",),
    "OnboardingNewHire": ("manager_id",),
}
PEOPLE_LABEL = {"reporting_manager_id": "manager", "manager_id": "manager", "dotted_manager_id": "second manager",
                "head_employee_id": "head of department", "lead_employee_id": "team lead",
                "hiring_manager_id": "hiring manager", "replaces_employee_id": "person being replaced"}

# a record that points at another of its own kind: (column, message when the chain comes back to it)
CHAINS = {
    "Employee": ("reporting_manager_id", "{a} can't report to {b}, because {b} already reports to {a} (directly or through others)."),
    "Department": ("parent_id", "“{a}” can't be placed under “{b}”, because “{b}” is already inside “{a}”."),
    "Designation": ("reports_to_designation_id", "“{a}” can't report to “{b}”, because “{b}” already reports to “{a}”."),
}
SELF_MESSAGE = {"Employee": "Someone can't be their own manager.", "Department": "A department can't be inside itself.",
                "Designation": "A position can't report to itself."}


def clean(name) -> str:
    return _SPACES.sub(" ", str(name or "")).strip()


def key(name) -> str:
    return clean(name).casefold()


def _models() -> dict:
    from app.modules.employee.models import Employee
    from app.modules.hr import models as M
    return {"Department": M.Department, "Team": M.Team, "Designation": M.Designation, "Employee": Employee}


def _label(kind: str, row) -> str:
    if kind == "Employee":
        return f"{row.first_name or ''} {row.last_name or ''}".strip() or row.email or "This person"
    return getattr(row, NAME_OF[kind]) or "this record"


def unfinished(model):
    """The rows a rename still reaches (None: all of them)."""
    from app.modules.hr import models as M
    if model is M.RecruitmentRequisition:
        return model.status != M.RequisitionStatus.CLOSED
    if model is M.RecruitmentCandidate:
        return model.status.notin_([M.RecruitmentCandidateStatus.HIRED, M.RecruitmentCandidateStatus.REJECTED])
    if model is M.RecruitmentOffer:
        return model.status == M.OfferStatus.DRAFT
    if model is M.OnboardingNewHire:
        return model.status.notin_(["completed", "cancelled"])
    return None


class _Names:
    """{name key: record} per organisation and kind, loaded once per flush. A name two records share links to neither,
    unless only one of them is in use."""

    def __init__(self, session: Session):
        self.session = session
        self.tables: dict[tuple, dict] = {}

    def find(self, org_id: int, kind: str, name):
        k = key(name)
        if not k:
            return None
        if (org_id, kind) not in self.tables:
            model = _models()[kind]
            table: dict[str, list] = {}
            for row in self.session.query(model).filter(model.organization_id == org_id).all():
                table.setdefault(key(getattr(row, NAME_OF[kind])), []).append(row)
            self.tables[(org_id, kind)] = table
        rows = self.tables[(org_id, kind)].get(k) or []
        if len(rows) > 1:
            rows = [r for r in rows if in_use(r)]
        return rows[0] if len(rows) == 1 else None


def in_use(row) -> bool:
    active = getattr(row, "is_active", None)
    if active is not None:
        return bool(active)
    return (getattr(row, "status", None) or "active") == "active"


def _changed(obj, attr: str, is_new: bool) -> bool:
    if is_new:
        return getattr(obj, attr, None) is not None
    return bool(inspect(obj).attrs[attr].history.has_changes())


def _check_reference(session: Session, obj, column: str, kind: str) -> None:
    value = getattr(obj, column, None)
    org_id = getattr(obj, "organization_id", None)
    if value is None or org_id is None:
        return
    row = session.get(_models()[kind], value)
    if row is None or row.organization_id != org_id:
        what = PEOPLE_LABEL.get(column) or LABEL[kind]
        raise BadRequestException(f"The chosen {what} was not found in your organization. Pick one from the list.")


def creates_loop(session: Session, kind: str, row_id: Optional[int], above_id: Optional[int]) -> bool:
    """Would `row_id` placed under `above_id` end up above itself? Reads unsaved changes of the session too."""
    if row_id is None or above_id is None:
        return False
    model, column = _models()[kind], CHAINS[kind][0]
    seen, current = set(), above_id
    while current is not None and current not in seen:
        if current == row_id:
            return True
        seen.add(current)
        row = session.get(model, current)
        current = getattr(row, column, None) if row is not None else None
    return False


def _check_chain(session: Session, kind: str, obj) -> None:
    column, message = CHAINS[kind]
    above = getattr(obj, column, None)
    if above is None or obj.id is None:
        return
    if above == obj.id:
        raise BadRequestException(SELF_MESSAGE[kind])
    if creates_loop(session, kind, obj.id, above):
        raise BadRequestException(message.format(a=_label(kind, obj), b=_label(kind, session.get(_models()[kind], above))))


def _link(names: _Names, obj, text_col: str, id_col: str, kind: str, is_new: bool) -> None:
    org_id = getattr(obj, "organization_id", None)
    if org_id is None:
        return
    if _changed(obj, id_col, is_new):
        row_id = getattr(obj, id_col)
        if row_id is not None:                                  # a record was chosen: its name is the name
            row = names.session.get(_models()[kind], row_id)
            if row is not None and row.organization_id == org_id:
                setattr(obj, text_col, getattr(row, NAME_OF[kind]))
            return
        if not _changed(obj, text_col, is_new):                 # the choice was cleared
            if type(obj).__mapper__.columns[text_col].nullable:
                setattr(obj, text_col, None)
            return
    if _changed(obj, text_col, is_new) or (not is_new and getattr(obj, text_col) is None and getattr(obj, id_col) is not None):
        row = names.find(org_id, kind, getattr(obj, text_col))
        setattr(obj, id_col, row.id if row is not None else None)
        if row is not None and row.id is not None:
            setattr(obj, text_col, getattr(row, NAME_OF[kind]))  # "design " becomes the record's own "Design"


def _rename(session: Session, kind: str, row) -> None:
    """The record's new name reaches everything linked to it that is not finished."""
    from app.modules.hr import models as M
    from app.modules.employee.models import Employee
    new = getattr(row, NAME_OF[kind])
    for model_name, links in LINKS.items():
        model = Employee if model_name == "Employee" else getattr(M, model_name)
        for text_col, id_col, target in links:
            if target != kind:
                continue
            q = session.query(model).filter(getattr(model, id_col) == row.id, model.organization_id == row.organization_id)
            open_only = unfinished(model) if kind == "Designation" else None
            if open_only is not None:
                q = q.filter(open_only)
            for obj in q.all():
                setattr(obj, text_col, new)


def _follow_reporting(session: Session, emp) -> None:
    from app.modules.hr.models import EmployeeReporting
    row = session.query(EmployeeReporting).filter(EmployeeReporting.employee_id == emp.id).first()
    if row is not None:
        row.manager_id = emp.reporting_manager_id


_WATCHED = set(LINKS) | set(PEOPLE) | set(CHAINS) | set(NAME_OF)


@event.listens_for(Session, "before_flush")
def _keep_structure_consistent(session: Session, flush_context, instances) -> None:
    rows = [(o, True) for o in session.new if type(o).__name__ in _WATCHED]
    rows += [(o, False) for o in session.dirty
             if type(o).__name__ in _WATCHED and session.is_modified(o, include_collections=False)]
    if not rows:
        return
    names = _Names(session)
    with session.no_autoflush:
        for obj, is_new in rows:                                # renames first, so links made below read the new names
            kind = type(obj).__name__
            if not is_new and kind in NAME_OF and _changed(obj, NAME_OF[kind], False):
                _rename(session, kind, obj)
        for obj, is_new in rows:
            kind = type(obj).__name__
            for fk in _references(type(obj)):
                if _changed(obj, fk[0], is_new):
                    _check_reference(session, obj, *fk)
            if kind in CHAINS and not is_new and _changed(obj, CHAINS[kind][0], False):
                _check_chain(session, kind, obj)
            for text_col, id_col, target in LINKS.get(kind, ()):
                _link(names, obj, text_col, id_col, target, is_new)
            if kind == "Employee" and not is_new and _changed(obj, "reporting_manager_id", False):
                _follow_reporting(session, obj)


_reference_cache: dict[type, list[tuple[str, str]]] = {}


def _references(model) -> list[tuple[str, str]]:
    """[(column, kind)] of the structure records this model points at."""
    if model not in _reference_cache:
        tables = {"departments": "Department", "teams": "Team", "designations": "Designation"}
        found = []
        for column in model.__table__.columns:
            for fk in column.foreign_keys:
                target = fk.target_fullname.split(".")[0]
                if target in tables:
                    found.append((column.key, tables[target]))
        found += [(c, "Employee") for c in PEOPLE.get(model.__name__, ())]
        _reference_cache[model] = list(dict.fromkeys(found))
    return _reference_cache[model]
