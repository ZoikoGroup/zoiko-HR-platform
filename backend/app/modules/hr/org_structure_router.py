"""/hr/structure and /hr/teams: the Organization Chart screen (org_structure_service.py)."""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin, get_current_user
from app.database import get_db
from app.modules.hr import org_structure_service as service

structure_router = APIRouter(prefix="/hr", tags=["🏢 Organization Chart"])


class PersonPlace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_id: Optional[int] = None
    team_id: Optional[int] = None
    designation_id: Optional[int] = None
    manager_id: Optional[int] = None
    employment_type_key: Optional[str] = Field(None, max_length=64)
    move_open_work: bool = Field(False, description="Hand the old manager's open reviews for this person to the new manager")
    reason: Optional[str] = Field(None, max_length=500)


class TeamSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(None, max_length=100)
    department_id: Optional[int] = None
    lead_employee_id: Optional[int] = None
    is_active: Optional[bool] = None

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, v):
        from app.modules.hr.schemas import _ruled
        return _ruled("org_unit", "Team name")(v) if v is not None else v


class MatchChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(..., max_length=20)
    name: str = Field(..., max_length=200)
    target_id: Optional[int] = None
    create: bool = False
    employee_id: Optional[int] = None


@structure_router.get("/structure", summary="Departments, teams, positions, people and who reports to whom")
def read_structure(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return service.structure(db, user)


@structure_router.get("/structure/employment-types", summary="The organization's employment types (Company Profile), for the employee forms")
def read_employment_types(db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.modules.hr import employment_types
    return employment_types.for_org(db, user.organization_id)


@structure_router.get("/structure/people/{employee_id}", summary="One person's place in the structure")
def read_person(employee_id: int, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.person_detail(db, user, employee_id)


@structure_router.put("/structure/people/{employee_id}", summary="Change someone's department, team, position, manager or employment type")
def update_person(employee_id: int, body: PersonPlace, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.place_person(db, user, employee_id, body.model_dump(exclude_unset=True))


@structure_router.get("/structure/matches", summary="Names that are not linked to a department, team or position yet")
def read_matches(db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.needs_matching(db, user.organization_id)


@structure_router.post("/structure/matches", summary="Link a name to a record, or add it as a new one")
def resolve_match(body: MatchChoice, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.resolve_match(db, user, body.kind, body.name, body.target_id, body.create, body.employee_id)


@structure_router.get("/teams", summary="The organization's teams")
def list_teams(include_inactive: bool = Query(False), db: Session = Depends(get_db), user=Depends(get_current_user)):
    return service.list_teams(db, user.organization_id, include_inactive)


@structure_router.post("/teams", status_code=201, summary="Add a team")
def create_team(body: TeamSave, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.save_team(db, user, body.model_dump(exclude_unset=True))


@structure_router.put("/teams/{team_id}", summary="Rename or change a team")
def update_team(team_id: int, body: TeamSave, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    return service.save_team(db, user, body.model_dump(exclude_unset=True), team_id)


@structure_router.delete("/teams/{team_id}", summary="Delete a team nobody is in")
def delete_team(team_id: int, db: Session = Depends(get_db), user=Depends(get_current_admin)):
    service.delete_team(db, user, team_id)
    return {"message": "Team deleted."}
