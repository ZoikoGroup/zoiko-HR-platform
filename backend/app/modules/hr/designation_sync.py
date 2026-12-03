"""Designations are built from the employees' job titles (2026-12-01).

The job title on each employee record is the source of truth:

* every distinct job title in an organization is a designation, created automatically the first time someone holds it
  (source "employee"); titles match case- and spacing-insensitively ("Data  analyst" = "Data Analyst");
* every employee is linked to the designation of their job title, whichever code path saved them (Add User, import,
  edit, onboarding conversion, promotion …): a session `before_flush` hook keeps the two in step;
* a designation set explicitly (Add User, Edit with a designation, a promotion) is kept as given; organization admin
  and super admin accounts are not staff positions and are left alone;
* `sync_organization` links existing people who have no designation yet (called by the Designations pages), so
  organizations created before this rule fill in on first view. Links HR already made are never overwritten.

Nobody creates or assigns designations by hand any more; HR still edits a designation's details (level, salary range,
department, description), and renaming one renames its holders' job titles.
"""
from __future__ import annotations

import re

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

SOURCE = "employee"
_SPACES = re.compile(r"\s+")


def clean_title(title) -> str:
    return _SPACES.sub(" ", str(title or "")).strip()[:150]


def title_key(title) -> str:
    return clean_title(title).casefold()


def _prefer(a, b):
    """Of two designations with the same title, the active, approved, older one wins."""
    def rank(d):
        return ((d.status or "active") != "active", d.approval_status == "pending", d.id or 0)
    return a if rank(a) <= rank(b) else b


class _OrgDesignations:
    """The designations of the organizations touched by one flush, by title key (loaded once per organization)."""

    def __init__(self, session: Session):
        self.session = session
        self.by_org: dict[int, dict[str, object]] = {}

    def table(self, org_id: int) -> dict:
        if org_id not in self.by_org:
            from app.modules.hr.models import Designation
            table: dict[str, object] = {}
            with self.session.no_autoflush:
                rows = self.session.query(Designation).filter(Designation.organization_id == org_id).all()
            for d in rows:
                k = title_key(d.title)
                if k:
                    table[k] = _prefer(table[k], d) if k in table else d
            # designations added earlier in this same flush
            for obj in self.session.new:
                if type(obj).__name__ == "Designation" and obj.organization_id == org_id and title_key(obj.title):
                    table.setdefault(title_key(obj.title), obj)
            self.by_org[org_id] = table
        return self.by_org[org_id]

    def for_title(self, org_id: int, title: str, department_name=None):
        from app.modules.hr.models import Designation
        table = self.table(org_id)
        k = title_key(title)
        if k not in table:
            d = Designation(title=clean_title(title), organization_id=org_id, status="active", source=SOURCE,
                            department_name=department_name)
            self.session.add(d)
            table[k] = d
        return table[k]


def _changed(state, attr: str) -> bool:
    return bool(state.attrs[attr].history.has_changes())


def _department_name(session: Session, emp):
    if not getattr(emp, "department_id", None):
        return None
    from app.modules.hr.models import Department
    with session.no_autoflush:
        dept = session.get(Department, emp.department_id)
    return dept.name if dept is not None else None


# organization admin and super admin accounts own the account; they are not staff positions
_NOT_STAFF = {"admin", "super_admin"}


def _role(emp) -> str:
    r = getattr(emp, "role", None)
    return str(getattr(r, "value", r) or "").lower()


def _sync_employee(session: Session, emp, cache: _OrgDesignations, is_new: bool) -> None:
    org_id = getattr(emp, "organization_id", None)
    if not org_id or _role(emp) in _NOT_STAFF:
        return
    has_designation = emp.designation_id is not None or getattr(emp, "designation", None) is not None
    if is_new:
        # a new person given a designation explicitly keeps it; otherwise their job title picks (or creates) one
        follow_title = not has_designation
    else:
        state = inspect(emp)
        # a new job title moves the person, unless the same save also set the designation explicitly
        follow_title = (_changed(state, "job_title") and not _changed(state, "designation_id")) or not has_designation
    if not follow_title:
        return
    title = clean_title(emp.job_title)
    if not title:
        if not is_new and has_designation:
            emp.designation_id = None    # the job title was cleared: so is the designation that came from it
        return
    d = cache.for_title(org_id, title, _department_name(session, emp))
    if d.id is not None:
        emp.designation_id = d.id
    else:
        emp.designation = d          # created in this flush: linked through the relationship …
        session.info.setdefault("_designation_linked", []).append(emp)   # … which is let go once the flush is done


@event.listens_for(Session, "before_flush")
def _designations_follow_job_titles(session: Session, flush_context, instances) -> None:
    from app.modules.employee.models import Employee
    pending = [(o, True) for o in session.new if isinstance(o, Employee)]
    pending += [(o, False) for o in session.dirty if isinstance(o, Employee) and session.is_modified(o, include_collections=False)]
    if not pending:
        return
    cache = _OrgDesignations(session)
    for emp, is_new in pending:
        _sync_employee(session, emp, cache, is_new)


@event.listens_for(Session, "after_flush_postexec")
def _forget_linked_designations(session: Session, flush_context) -> None:
    """The relationship used to link a designation created in the same flush stays loaded on the employee; code that
    serialises raw employee objects would then follow employee → designation → employees … forever. Expire it: the
    designation_id is set, and the relationship loads again on demand."""
    linked = session.info.pop("_designation_linked", None)
    for emp in linked or ():
        if emp in session and "designation" in emp.__dict__:
            session.expire(emp, ["designation"])


def sync_organization(db: Session, organization_id: int) -> int:
    """Link every employee of the organization who has no designation yet to the one of their job title (creating the
    missing ones). Links HR already made are kept. Returns how many were linked. Cheap when nothing is missing."""
    from app.modules.employee.models import Employee

    rows = (db.query(Employee.id, Employee.job_title)
            .filter(Employee.organization_id == organization_id, Employee.designation_id.is_(None)).all())
    stale = [eid for eid, title in rows if clean_title(title)]
    if stale:
        stale = [e.id for e in db.query(Employee).filter(Employee.id.in_(stale)).all() if _role(e) not in _NOT_STAFF]
    if not stale:
        return 0
    cache = _OrgDesignations(db)
    for emp in db.query(Employee).filter(Employee.id.in_(stale)).all():
        d = cache.for_title(organization_id, emp.job_title, _department_name(db, emp))
        if d.id is None:
            db.flush()
        emp.designation_id = d.id
    db.commit()
    return len(stale)


def rename_holders(db: Session, designation, old_title: str) -> None:
    """A designation was renamed: its holders' job titles follow, so the next save doesn't relink them to the old name."""
    from app.modules.employee.models import Employee
    if title_key(old_title) == title_key(designation.title):
        return
    for emp in db.query(Employee).filter(Employee.designation_id == designation.id).all():
        emp.job_title = clean_title(designation.title)
