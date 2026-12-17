"""D9 verified facts and jurisdiction (IMP-05, Assurance D-04/D-05), the Zoiko HR adapter side (drafting/facts.py re-exports it).

Facts come from the authoritative records only (employee, offboarding case, employer entity, organization), never from
what the requester typed or from the model. A missing required fact blocks generation. Pay is never read: Category A
documents do not contain it.

Jurisdiction is the employee's employing entity plus work country/region. It is never taken from the UI language, IP
address or nationality; when the record does not settle it, generation is blocked with JURISDICTION_UNRESOLVED.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import Base
from app.modules.employee.models import Employee, EmployeeStatus
from app.modules.hr.models import Organization

# offboarding cases whose last working day is settled (not just requested)
_SETTLED_EXIT = ("approved", "exited", "closed")
_STATUS_LABEL = {
    EmployeeStatus.ACTIVE: "Currently employed", EmployeeStatus.ON_LEAVE: "Currently employed (on leave)",
    EmployeeStatus.RESIGNED: "No longer employed", EmployeeStatus.TERMINATED: "No longer employed",
    EmployeeStatus.ARCHIVED: "No longer employed", EmployeeStatus.DEACTIVATED: "No longer employed",
}

FACT_LABELS = {
    "full_name": "Name", "employee_code": "Employee ID", "job_title": "Job title", "department": "Department",
    "date_of_joining": "Date of joining", "date_of_leaving": "Last working day", "employment_status": "Employment status",
    "organization_name": "Employer", "work_location": "Work location",
}


# Why the jurisdiction could not be settled (FactsBlocked.missing for JURISDICTION_UNRESOLVED; no personal data)
JURISDICTION_PROBLEMS = ("no_employing_entity", "entity_country", "entity_legal_name", "work_country", "cross_border")


class FactsBlocked(ValueError):
    def __init__(self, code: str, missing: list[str] | None = None):
        super().__init__(code)
        self.code, self.missing = code, missing or []


@dataclass
class Facts:
    values: dict = field(default_factory=dict)       # fact key -> display string
    sources: dict = field(default_factory=dict)      # fact key -> "table:id@updated_at" (what it was read from)
    jurisdiction: dict | None = None                 # {entity_id, country, region}


def _iso(d) -> str | None:
    return d.isoformat() if isinstance(d, (dt.date, dt.datetime)) else None


def _stamp(row) -> str:
    when = getattr(row, "updated_at", None) or getattr(row, "created_at", None)
    return f"{row.__tablename__}:{row.id}@{_iso(when) or '-'}"


def _entity(db: Session, organization_id: int, entity_id: int | None):
    """The same rule as the document engine (preflight.resolve_entity): the employee's own entity when set, otherwise the
    organization's default; only an active entity counts. Kept in step so a draft and its handoff agree on the employer."""
    table = Base.metadata.tables.get("employer_entities")
    if table is None:
        return None
    q = select(table).where(table.c.organization_id == organization_id, table.c.status == "active")
    if entity_id is not None:
        return db.execute(q.where(table.c.id == entity_id)).first()
    return db.execute(q.order_by(table.c.is_default.desc(), table.c.id).limit(1)).first()


def _leaving_date(db: Session, organization_id: int, employee_id: int):
    from app.modules.hr.offboarding.models import OffboardingCase
    case = (db.query(OffboardingCase)
            .filter(OffboardingCase.organization_id == organization_id, OffboardingCase.employee_id == employee_id,
                    OffboardingCase.status.in_(_SETTLED_EXIT), OffboardingCase.last_working_day.isnot(None))
            .order_by(OffboardingCase.id.desc()).first())
    return case


JOINING_WINDOW_DAYS = 30


def not_joining(db: Session, organization_id: int, subject_id: int, today=None) -> str | None:
    """Why this person is not someone joining, or None when they are: a joining / welcome letter or onboarding checklist
    is for a person who starts in the future or started in the last JOINING_WINDOW_DAYS days, and is not on their way
    out. "leaving" (an exit case not withdrawn or rejected) or "joined_earlier"."""
    from app.modules.hr.offboarding.models import OffboardingCase
    emp = db.query(Employee).filter(Employee.id == subject_id, Employee.organization_id == organization_id).first()
    if emp is None:
        return None                                    # the facts check answers "not found"
    exiting = (db.query(OffboardingCase.id)
               .filter(OffboardingCase.organization_id == organization_id, OffboardingCase.employee_id == emp.id,
                       OffboardingCase.status.notin_(("withdrawn", "rejected", "cancelled")))
               .first())
    if exiting is not None:
        return "leaving"
    today = today or dt.date.today()
    if emp.date_of_joining and emp.date_of_joining < today - dt.timedelta(days=JOINING_WINDOW_DAYS):
        return "joined_earlier"
    return None


def resolve_jurisdiction(db: Session, organization_id: int, emp: Employee) -> dict:
    """The employing entity and work location from the employee record; blocks when they are missing or disagree.

    The block carries which part is wrong (JURISDICTION_PROBLEMS), so the person is told exactly what to fix."""
    entity = _entity(db, organization_id, emp.employing_entity_id)
    country = (emp.work_country or "").upper() or None
    problems = []
    if entity is None:
        problems.append("no_employing_entity")
    else:
        if not (entity.country or "").strip():
            problems.append("entity_country")
        if not getattr(entity, "legal_name", None):
            problems.append("entity_legal_name")
    if not country:
        problems.append("work_country")
    if problems:
        raise FactsBlocked("JURISDICTION_UNRESOLVED", problems)
    # an entity in one country employing someone who works in another is a cross-border case: not settled here
    if entity.country.strip().upper() != country:
        raise FactsBlocked("JURISDICTION_UNRESOLVED", ["cross_border"])
    return {"entity_id": entity.id, "country": country, "region": emp.work_region or entity.region or None}


def for_subject(db: Session, organization_id: int, subject_id: int, required: tuple[str, ...]) -> Facts:
    """Verified facts about one employee of this organization; raises FactsBlocked when anything required is missing."""
    emp = db.query(Employee).filter(Employee.id == subject_id, Employee.organization_id == organization_id).first()
    if emp is None:
        raise FactsBlocked("SUBJECT_NOT_FOUND")
    out = Facts()
    out.jurisdiction = resolve_jurisdiction(db, organization_id, emp)
    entity = _entity(db, organization_id, emp.employing_entity_id)
    es = _stamp(emp)

    def put(key, value, source=es):
        if value not in (None, ""):
            out.values[key], out.sources[key] = value, source

    put("full_name", " ".join(p for p in (emp.first_name, emp.last_name) if p))
    put("employee_code", emp.employee_code)
    put("job_title", emp.job_title)
    dept = getattr(emp, "department", None)
    put("department", getattr(dept, "name", None))
    put("date_of_joining", _iso(emp.date_of_joining))
    put("employment_status", _STATUS_LABEL.get(emp.status))
    put("work_location", ", ".join(p for p in (emp.work_city, emp.work_region, out.jurisdiction["country"]) if p))
    put("organization_name", entity.legal_name, f"employer_entities:{entity.id}")
    if "date_of_leaving" in required:
        case = _leaving_date(db, organization_id, emp.id)
        if case is not None:
            put("date_of_leaving", _iso(case.last_working_day), _stamp(case))

    missing = [k for k in required if k not in out.values]
    if missing:
        raise FactsBlocked("MISSING_FACTS", missing)
    return out


def for_organization(db: Session, organization_id: int) -> Facts:
    """Documents about no one (communications, job descriptions, policy summaries): only the employer's name."""
    org = db.get(Organization, organization_id)
    out = Facts()
    name = getattr(org, "organization_name", None) or getattr(org, "name", None)
    if name:
        out.values["organization_name"], out.sources["organization_name"] = name, f"organizations:{organization_id}"
    return out
