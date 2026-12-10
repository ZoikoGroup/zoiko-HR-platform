"""M6 workflow agent API: /assistant/agent. JSON only, HR only, tenant and requester from the session.

GET  /capabilities                 is the agent on for me, and which goals exist
GET  /plans                        my recent plans
POST /plans                        build a plan (Idempotency-Key header); runs nothing
GET  /plans/{id}                   one of my plans with its steps
POST /plans/{id}/confirm           confirm the chosen steps (fingerprint; outward steps confirmed separately)
POST /plans/{id}/run               run the confirmed steps (again: only the ones that did not complete)
POST /plans/{id}/cancel

Errors are RFC 9457 problem details with a code, never a stack trace. Every response is no-store.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.assistant import plan_gate
from app.modules.assistant.agent import service
from app.modules.assistant.agent.service import AgentError

agent_router = APIRouter(prefix="/assistant/agent", tags=["Assistant workflow agent"], dependencies=plan_gate.AGENT)

_TITLES = {403: "Not permitted", 404: "Not found", 409: "Conflict", 422: "Cannot do this", 429: "Too many"}
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanCreate(_Strict):
    goal_id: str = Field(max_length=40)
    subject_id: int


class PlanConfirm(_Strict):
    fingerprint: str = Field(min_length=64, max_length=64)
    steps: list[str] = Field(max_length=20)
    outward_confirmed: list[str] = Field(default_factory=list, max_length=20)


def _problem(e: AgentError) -> JSONResponse:
    body = {"type": f"https://zoikohr.com/problems/{e.code.lower().replace('_', '-')}",
            "title": _TITLES.get(e.status, "Error"), "status": e.status, "code": e.code}
    if e.message:
        body["detail"] = e.message
    if e.fields:
        body["fields"] = e.fields
    return JSONResponse(body, status_code=e.status, headers=_NO_STORE, media_type="application/problem+json")


def _ok(db, user, plan, status: int = 200) -> JSONResponse:
    body = service.serialize(db, user, plan)
    return JSONResponse(body, status_code=status, headers={**_NO_STORE, "ETag": body["etag"]})


@agent_router.get("/capabilities")
def capabilities(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return JSONResponse(service.capabilities(db, user), headers=_NO_STORE)


@agent_router.get("/plans")
def list_plans(limit: int = 20, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return JSONResponse([service.serialize(db, user, p) for p in service.recent(db, user, limit)], headers=_NO_STORE)


@agent_router.post("/plans")
def create_plan(payload: PlanCreate, db: Session = Depends(get_db), user=Depends(get_current_user),
                idempotency_key: Optional[str] = Header(default=None, max_length=100)):
    try:
        plan = service.create(db, user, goal_id=payload.goal_id, subject_id=payload.subject_id,
                              idempotency_key=idempotency_key)
    except AgentError as e:
        return _problem(e)
    return _ok(db, user, plan, status=201)


@agent_router.get("/plans/{plan_id}")
def get_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return _ok(db, user, service.get(db, user, plan_id))
    except AgentError as e:
        return _problem(e)


@agent_router.post("/plans/{plan_id}/confirm")
def confirm_plan(plan_id: int, payload: PlanConfirm, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        plan = service.confirm(db, user, plan_id, fingerprint=payload.fingerprint, steps=payload.steps,
                               outward_confirmed=payload.outward_confirmed)
    except AgentError as e:
        return _problem(e)
    return _ok(db, user, plan)


@agent_router.post("/plans/{plan_id}/run")
def run_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        plan = service.run(db, user, plan_id)
    except AgentError as e:
        return _problem(e)
    return _ok(db, user, plan)


@agent_router.post("/plans/{plan_id}/cancel")
def cancel_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        plan = service.cancel(db, user, plan_id)
    except AgentError as e:
        return _problem(e)
    return _ok(db, user, plan)
