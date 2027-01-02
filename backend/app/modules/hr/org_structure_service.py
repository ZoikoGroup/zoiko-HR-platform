"""Organization Chart: the one screen where departments, teams, positions and reporting lines are set up, and the
company summary shown in the Company Profile. The rules that keep the records connected are in org_structure.py; this module
reads the structure, changes one person's place in it, manages teams and lists names that still need matching.

HR admins and organization admins edit. Everyone else signed in to the organization sees names, titles and who reports to
whom, and nothing more."""
from __future__ import annotations

import difflib
from typing import Optional

from sqlalchemy import func

from app.core.exceptions import AlreadyExistsException, BadRequestException, NotFoundException
from app.modules.employee import ownership
from app.modules.employee.models import Employee, UserRole
from app.modules.hr import org_structure as OS
from app.modules.hr.models import (Appraisal, AppraisalStatus, Department, Designation, EmployeeHistory, EmployeeReporting,
                                   PerformanceImprovementPlan, PerformanceReview, ProbationReview, RequestStatus, Team)

APPROVER_ROLES = {UserRole.MANAGER, UserRole.HR_ADMIN, UserRole.ADMIN, UserRole.SUPER_ADMIN}
CLOSED_PLAN = ("COMPLETED_SUCCESSFUL", "COMPLETED_UNSUCCESSFUL")


def _name(e) -> str:
    return f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email


def _role(e) -> str:
    return str(getattr(e.role, "value", e.role) or "")


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _people(db, organization_id: int) -> list[Employee]:
    return (db.query(Employee).filter(Employee.organization_id == organization_id, Employee.role != UserRole.SUPER_ADMIN,
                                      Employee.status.in_(list(ownership.WORKING_STATUSES)))
            .order_by(Employee.first_name, Employee.last_name, Employee.id).all())


def structure(db, user) -> dict:
    """Everything the Organization Chart screen draws. Flat lists: the screen builds the trees."""
    org, edit = user.organization_id, ownership.is_admin(user)
    if edit:
        from app.modules.hr.designation_sync import sync_organization
        sync_organization(db, org)
    people = _people(db, org)
    here = {p.id for p in people}
    leaving = {i for (i,) in ownership.departing_employee_ids(db, org).all()}
    in_dept, in_team, holds, reports = {}, {}, {}, {}
    for p in people:
        for table, value in ((in_dept, p.department_id), (in_team, p.team_id), (holds, p.designation_id),
                             (reports, p.reporting_manager_id)):
            if value:
                table[value] = table.get(value, 0) + 1
    departments = db.query(Department).filter(Department.organization_id == org).order_by(Department.name).all()
    teams = db.query(Team).filter(Team.organization_id == org).order_by(Team.name).all()
    positions = db.query(Designation).filter(Designation.organization_id == org).order_by(Designation.title).all()
    if not edit:
        departments, teams = [d for d in departments if d.is_active is not False], [t for t in teams if t.is_active]
        positions = [d for d in positions if OS.in_use(d)]
    out = {
        "can_edit": edit,
        "departments": [{"id": d.id, "name": d.name, "code": d.code, "parent_id": d.parent_id, "is_active": d.is_active is not False,
                         "head_employee_id": d.head_employee_id, "head_name": d.head_name, "people": in_dept.get(d.id, 0)} for d in departments],
        "teams": [team_out(t, in_team.get(t.id, 0)) for t in teams],
        "positions": [{"id": d.id, "title": d.title, "department_id": d.department_id, "people": holds.get(d.id, 0),
                       "is_active": OS.in_use(d), "awaiting_approval": d.approval_status == "pending"} for d in positions],
        "people": [],
    }
    for p in people:
        row = {"id": p.id, "name": _name(p), "job_title": p.job_title, "department_id": p.department_id, "team_id": p.team_id,
               "designation_id": p.designation_id, "manager_id": p.reporting_manager_id if p.reporting_manager_id in here else None,
               "reports": reports.get(p.id, 0)}
        if edit:
            row.update(employee_code=p.employee_code, leaving=p.id in leaving, can_approve=p.role in APPROVER_ROLES,
                       role=_role(p))
        out["people"].append(row)
    if edit:
        out["attention"] = {
            # somebody people report to is the top of a line; everybody else should have a manager
            "no_manager": sum(1 for r in out["people"] if not r["manager_id"] and not r["reports"]
                              and r["role"] not in ("admin", "billing_admin")),
            "no_department": sum(1 for r in out["people"] if not r["department_id"] and r["role"] not in ("admin", "billing_admin")),
            "needs_matching": len(needs_matching(db, org)),
            "managers_without_access": sorted(r["id"] for r in out["people"] if r["reports"] and not r["can_approve"])}
    return out


def summary(db, organization_id: int) -> dict:
    """The structure as the Company Profile shows it: read live, never stored there."""
    people = _people(db, organization_id)
    names = {p.id: p for p in people}
    per = {}
    for p in people:
        per[p.department_id] = per.get(p.department_id, 0) + 1
    reports = {}
    for p in people:
        if p.reporting_manager_id in names:
            reports[p.reporting_manager_id] = reports.get(p.reporting_manager_id, 0) + 1
    departments = (db.query(Department).filter(Department.organization_id == organization_id, Department.is_active.isnot(False))
                   .order_by(Department.name).all())
    return {
        "departments": [{"id": d.id, "name": d.name, "head_name": d.head_name, "people": per.get(d.id, 0)} for d in departments],
        "teams": db.query(func.count(Team.id)).filter(Team.organization_id == organization_id, Team.is_active.is_(True)).scalar() or 0,
        "positions": sum(1 for d in db.query(Designation).filter(Designation.organization_id == organization_id) if OS.in_use(d)),
        "managers": [{"id": i, "name": _name(names[i]), "job_title": names[i].job_title, "reports": n}
                     for i, n in sorted(reports.items(), key=lambda x: (-x[1], _name(names[x[0]])))],
        "people": len(people),
        # who the HR contact and the signatory can be chosen from
        "choices": [{"id": p.id, "name": _name(p), "job_title": p.job_title, "email": p.work_email or p.email} for p in people],
    }


# ── one person's place ───────────────────────────────────────────────────────────────────────────────────────────────

def _person(db, organization_id: int, employee_id: int) -> Employee:
    p = db.query(Employee).filter(Employee.id == employee_id, Employee.organization_id == organization_id).first()
    if p is None:
        raise NotFoundException("Employee", employee_id)
    return p


def _open_work(db, person: Employee, manager_id: Optional[int]) -> list[tuple]:
    """[(label, rows, the column naming the manager)] the manager still has open for this person."""
    if not manager_id:
        return []
    org = person.organization_id
    sets = [
        ("review", db.query(Appraisal).filter(Appraisal.employee_id == person.id, Appraisal.organization_id == org,
                                              Appraisal.reviewer_id == manager_id,
                                              Appraisal.status.in_([AppraisalStatus.DRAFT, AppraisalStatus.SUBMITTED])), "reviewer_id"),
        ("review", db.query(PerformanceReview).filter(PerformanceReview.employee_id == person.id, PerformanceReview.organization_id == org,
                                                      PerformanceReview.reviewer_id == manager_id,
                                                      PerformanceReview.status == RequestStatus.PENDING), "reviewer_id"),
        ("probation review", db.query(ProbationReview).filter(ProbationReview.employee_id == person.id, ProbationReview.organization_id == org,
                                                              ProbationReview.reviewer_id == manager_id,
                                                              ProbationReview.status == "SCHEDULED"), "reviewer_id"),
        ("improvement plan", db.query(PerformanceImprovementPlan).filter(
            PerformanceImprovementPlan.employee_id == person.id, PerformanceImprovementPlan.organization_id == org,
            PerformanceImprovementPlan.manager_id == manager_id, PerformanceImprovementPlan.completed_at.is_(None),
            PerformanceImprovementPlan.status.notin_(CLOSED_PLAN)), "manager_id"),
    ]
    return [(label, q.all(), column) for label, q, column in sets]


def person_detail(db, user, employee_id: int) -> dict:
    """What the edit panel needs: the person's place, employment type, and work their manager still has open for them."""
    from app.modules.hr import employment_types, notice_terms
    p = _person(db, user.organization_id, employee_id)
    counts: dict = {}
    for label, rows, _column in _open_work(db, p, p.reporting_manager_id):
        if rows:
            counts[label] = counts.get(label, 0) + len(rows)
    return {"id": p.id, "name": _name(p), "department_id": p.department_id, "team_id": p.team_id, "designation_id": p.designation_id,
            "job_title": p.job_title, "manager_id": p.reporting_manager_id,
            "employment_type_key": p.employment_type_key, "effective_employment_type": notice_terms.for_record(db, p),
            "employment_types": employment_types.for_org(db, p.organization_id),
            "open_work": [{"label": k, "count": n} for k, n in counts.items()]}


def move_open_work(db, person: Employee, old_manager_id: Optional[int], new_manager_id: Optional[int]) -> int:
    """Hand the old manager's open reviews and plans for this person to the new one. Finished ones are never touched."""
    if not new_manager_id or not old_manager_id or new_manager_id == old_manager_id:
        return 0
    moved = 0
    for _label, rows, column in _open_work(db, person, old_manager_id):
        for row in rows:
            setattr(row, column, new_manager_id)
            moved += 1
    return moved


HISTORY_NAMES = {"department_id": Department, "team_id": Team, "designation_id": Designation, "reporting_manager_id": Employee}


def _shown(db, field: str, value) -> Optional[str]:
    if value is None:
        return None
    row = db.get(HISTORY_NAMES[field], value)
    if row is None:
        return str(value)
    return _name(row) if field == "reporting_manager_id" else getattr(row, "title", None) or row.name


def place_person(db, user, employee_id: int, values: dict) -> dict:
    """Change someone's department, team, position, manager or employment type. Only what is sent changes."""
    from app.modules.employee import service as employee_service
    from app.modules.super_admin.activity_service import changes_from, snapshot
    p = _person(db, user.organization_id, employee_id)
    move_work, reason = bool(values.pop("move_open_work", False)), (values.pop("reason", None) or "").strip()[:500] or None
    type_sent, type_key = "employment_type_key" in values, values.pop("employment_type_key", None)
    wanted = {("reporting_manager_id" if k == "manager_id" else k): v for k, v in values.items()}
    changes = {k: v for k, v in wanted.items() if getattr(p, k) != v}
    if changes.get("reporting_manager_id"):
        ownership.get_org_employee_or_404(db, p.organization_id, changes["reporting_manager_id"])       # working here, not leaving
    for field, model in (("department_id", Department), ("team_id", Team), ("designation_id", Designation)):
        if changes.get(field):
            row = db.get(model, changes[field])
            if row is not None and row.organization_id == p.organization_id and not OS.in_use(row):
                raise BadRequestException(f"“{getattr(row, 'title', None) or row.name}” is not active. Choose another {OS.LABEL[model.__name__]}.")
    old_manager = p.reporting_manager_id
    if changes:
        before = snapshot(p, changes.keys())
        for field, value in changes.items():
            db.add(EmployeeHistory(employee_id=p.id, organization_id=p.organization_id, field_name=field,
                                   old_value=_shown(db, field, getattr(p, field)),
                                   new_value=_shown(db, field, value) if _mine(db, field, value, p.organization_id) else None,
                                   changed_by=user.id, change_reason=reason or "Changed on Organization Chart"))
            setattr(p, field, value)
        if changes.get("designation_id") and _mine(db, "designation_id", changes["designation_id"], p.organization_id):
            p.job_title = db.get(Designation, changes["designation_id"]).title
        moved = move_open_work(db, p, old_manager, p.reporting_manager_id) if move_work and "reporting_manager_id" in changes else 0
        db.commit()
        employee_service._record(db, "employee.updated", user, p.organization_id, **employee_service._employee_target(p),
                                 changes=changes_from(before, changes))
    else:
        moved = 0
    if type_sent and (type_key or None) != p.employment_type_key:
        from app.modules.doc_templates import entities
        entities.update_jurisdiction(db, user, p, {"employment_type_key": type_key, "change_reason": reason or "Changed on Organization Chart"})
    return {**person_detail(db, user, p.id), "moved": moved}


def _mine(db, field: str, value, organization_id: int) -> bool:
    row = db.get(HISTORY_NAMES[field], value) if value is not None else None
    return value is None or (row is not None and row.organization_id == organization_id)


# ── teams ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def team_out(t: Team, people: int = 0) -> dict:
    return {"id": t.id, "name": t.name, "department_id": t.department_id, "lead_employee_id": t.lead_employee_id,
            "is_active": bool(t.is_active), "people": people}


def _team(db, organization_id: int, team_id: int) -> Team:
    t = db.query(Team).filter(Team.id == team_id, Team.organization_id == organization_id).first()
    if t is None:
        raise NotFoundException("Team", team_id)
    return t


def members(db, team_id: int) -> int:
    return db.query(func.count(Employee.id)).filter(Employee.team_id == team_id,
                                                    Employee.status.in_(list(ownership.WORKING_STATUSES))).scalar() or 0


def list_teams(db, organization_id: int, include_inactive: bool = False) -> list[dict]:
    q = db.query(Team).filter(Team.organization_id == organization_id)
    if not include_inactive:
        q = q.filter(Team.is_active.is_(True))
    counts = dict(db.query(Employee.team_id, func.count(Employee.id)).filter(
        Employee.organization_id == organization_id, Employee.team_id.isnot(None),
        Employee.status.in_(list(ownership.WORKING_STATUSES))).group_by(Employee.team_id).all())
    return [team_out(t, counts.get(t.id, 0)) for t in q.order_by(Team.name).all()]


def save_team(db, user, values: dict, team_id: Optional[int] = None) -> dict:
    org = user.organization_id
    t = _team(db, org, team_id) if team_id else Team(organization_id=org, is_active=True)
    if "name" in values or not team_id:
        name = OS.clean(values.get("name"))
        if not name:
            raise BadRequestException("Enter the team's name.")
        if any(OS.key(x.name) == OS.key(name) and x.id != t.id for x in db.query(Team).filter(Team.organization_id == org)):
            raise AlreadyExistsException("Team", "name")
        t.name = name
    if values.get("lead_employee_id") and values["lead_employee_id"] != t.lead_employee_id:
        ownership.get_org_employee_or_404(db, org, values["lead_employee_id"])
    for field in ("department_id", "lead_employee_id"):
        if field in values:
            setattr(t, field, values[field])
    if values.get("is_active") is not None and values["is_active"] != t.is_active:
        if not values["is_active"] and team_id and members(db, t.id):
            raise BadRequestException(f"“{t.name}” still has {members(db, t.id)} people. Move them to another team first.")
        t.is_active = values["is_active"]
    db.add(t)
    db.commit()
    if not team_id:
        link_exact(db, org)
    return team_out(t, members(db, t.id))


def delete_team(db, user, team_id: int) -> None:
    t = _team(db, user.organization_id, team_id)
    n = members(db, t.id)
    if n:
        raise BadRequestException(f"“{t.name}” still has {n} {'person' if n == 1 else 'people'}. Move them to another team first.")
    # people who left keep the team's name as text (a direct update: the link-keeping hook would clear it, or link it again)
    db.query(Employee).filter(Employee.team_id == t.id).update({"team_id": None}, synchronize_session="fetch")
    db.delete(t)
    db.commit()


# ── names that still need matching ───────────────────────────────────────────────────────────────────────────────────

WHERE = {"Employee": "employees", "Designation": "positions", "Asset": "assets", "LearningCourse": "courses",
         "LearningTrainingProgram": "training programs", "RecruitmentRequisition": "requisitions",
         "RecruitmentCandidate": "candidates", "RecruitmentOffer": "draft offers", "OnboardingNewHire": "new hires"}


def _unlinked(db, organization_id: int):
    """(kind, model name, row, text) for every open record whose name is not linked to a record yet."""
    from app.modules.hr import models as M
    for model_name, links in OS.LINKS.items():
        model = Employee if model_name == "Employee" else getattr(M, model_name)
        for text_col, id_col, kind in links:
            q = db.query(model).filter(model.organization_id == organization_id, getattr(model, id_col).is_(None),
                                       getattr(model, text_col).isnot(None))
            if model is Employee:
                q = q.filter(Employee.status.in_(list(ownership.WORKING_STATUSES)))
            for column in ("is_deleted", "deleted_at"):
                if hasattr(model, column):
                    q = q.filter(getattr(model, column).is_(None) if column == "deleted_at" else getattr(model, column).isnot(True))
            still_open = OS.unfinished(model)
            if still_open is not None:
                q = q.filter(still_open)
            for row in q.all():
                text = OS.clean(getattr(row, text_col))
                if text and text != "None":                    # "None": a blank cell of an older Excel import
                    yield kind, model_name, row, text, id_col


def link_exact(db, organization_id: int) -> int:
    """Link every open record whose name is now exactly one department, team or position (one was just added, say)."""
    names, linked = OS._Names(db), 0
    for kind, _model, row, text, id_col in list(_unlinked(db, organization_id)):
        target = names.find(organization_id, kind, text)
        if target is not None:
            setattr(row, id_col, target.id)
            linked += 1
    if linked:
        db.commit()
    return linked


def needs_matching(db, organization_id: int) -> list[dict]:
    """Names typed before the structure was connected (or on an import) that match no single record, and reporting lines
    the old table disagrees about. Each can be linked to a record, or added as a new one."""
    link_exact(db, organization_id)
    groups: dict = {}
    for kind, model_name, _row, text, _id_col in _unlinked(db, organization_id):
        g = groups.setdefault((kind, OS.key(text)), {"kind": kind.lower(), "name": text, "where": {}})
        g["where"][WHERE[model_name]] = g["where"].get(WHERE[model_name], 0) + 1
    records = {k: [r for r in db.query(OS._models()[k]).filter(OS._models()[k].organization_id == organization_id) if OS.in_use(r)]
               for k in {kind for kind, _ in groups}}
    out = []
    for (kind, k), g in sorted(groups.items()):
        by_key = {OS.key(getattr(r, OS.NAME_OF[kind])): r for r in records[kind]}
        close = difflib.get_close_matches(k, list(by_key), n=1, cutoff=0.6)
        g["suggestion"] = {"id": by_key[close[0]].id, "name": getattr(by_key[close[0]], OS.NAME_OF[kind])} if close else None
        g["where"] = [{"label": w, "count": n} for w, n in g["where"].items()]
        out.append(g)
    for r, e in (db.query(EmployeeReporting, Employee).join(Employee, Employee.id == EmployeeReporting.employee_id)
                 .filter(EmployeeReporting.organization_id == organization_id, EmployeeReporting.manager_id.isnot(None),
                         Employee.status.in_(list(ownership.WORKING_STATUSES)))
                 .filter((Employee.reporting_manager_id.is_(None)) | (Employee.reporting_manager_id != EmployeeReporting.manager_id)).all()):
        m = db.get(Employee, r.manager_id)
        if m is not None and m.organization_id == organization_id:
            now = db.get(Employee, e.reporting_manager_id) if e.reporting_manager_id else None
            out.append({"kind": "manager", "name": _name(e), "employee_id": e.id, "where": [],
                        "current": _name(now) if now else None, "suggestion": {"id": m.id, "name": _name(m)}})
    return out


def resolve_match(db, user, kind: str, name: str, target_id: Optional[int], create: bool, employee_id: Optional[int] = None) -> dict:
    org = user.organization_id
    if kind == "manager":
        p = _person(db, org, employee_id)
        if target_id and target_id != p.reporting_manager_id:
            place_person(db, user, p.id, {"manager_id": target_id, "reason": "Reporting line confirmed by HR"})
        else:                                                                # keep the employee record as it is
            row = db.query(EmployeeReporting).filter(EmployeeReporting.employee_id == p.id).first()
            if row is not None:
                row.manager_id = p.reporting_manager_id
            db.commit()
        return {"linked": 1}
    wanted = {k.lower(): k for k in OS.NAME_OF}.get(kind)
    if wanted is None:
        raise BadRequestException("Choose a department, team or position.")
    rows = [(row, id_col) for k, _m, row, text, id_col in _unlinked(db, org) if k == wanted and OS.key(text) == OS.key(name)]
    if not rows:
        raise BadRequestException(f"“{name}” is already matched. Refresh the page.")
    if create:
        target_id = _create(db, user, wanted, OS.clean(name))
    target = db.get(OS._models()[wanted], target_id) if target_id else None
    if target is None or target.organization_id != org or not OS.in_use(target):
        raise BadRequestException(f"Choose one of your active {OS.LABEL[wanted]}s.")
    for row, id_col in rows:
        setattr(row, id_col, target.id)                                      # its name follows (org_structure)
    db.commit()
    return {"linked": len(rows)}


def _create(db, user, kind: str, name: str) -> int:
    from app.modules.hr import schemas as S, service
    org = user.organization_id
    if kind == "Team":
        return save_team(db, user, {"name": name})["id"]
    if kind == "Designation":
        return service.create_designation(db, S.DesignationCreate(title=name), organization_id=org, created_by=user.id).id
    return service.create_department(db, S.DepartmentCreate(name=name, code=free_code(db, org, name)), org).id


def free_code(db, organization_id: int, name: str) -> str:
    """A short code from a department's name (initials, or the first letters of one word), free in this organization."""
    import re
    words = re.sub(r"[^A-Z0-9 ]+", " ", name.upper()).split()
    base = "".join(w[0] for w in words[:4]) if len(words) > 1 else (words[0] if words else "")[:4]
    base = base if len(base) >= 2 else (base + "DEPT")[:4]
    used = {str(c or "").upper() for (c,) in db.query(Department.code).filter(Department.organization_id == organization_id)}
    return base if base not in used else next(f"{base}{n}" for n in range(2, 10000) if f"{base}{n}" not in used)
