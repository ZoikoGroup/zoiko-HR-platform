"""
modules/assistant/operations_router.py
------------------------------------------
Admin kill-switch controls. organization_id=None rows are platform-wide
(super_admin only); org-scoped rows are managed by that org's admins.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.dependencies import get_current_admin, get_scoped_organization_id as get_organization_id

from app.modules.assistant import plan_gate
from app.modules.assistant import audit_service
from app.modules.assistant.models import ChatOperationalControl, ControlType
from app.modules.assistant.schemas import AgentScheduleUpdate, OperationalControlUpdate, OperationalControlResponse

operations_router = APIRouter(prefix="/assistant/admin/controls", tags=["Assistant Admin - Controls"], dependencies=plan_gate.CONTROLS_ADMIN)


@operations_router.get("/usage")
def copilot_usage(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    """M1-10: today's AI assistant usage against the organization's daily token budget, for HR and org admins."""
    from app.modules.assistant import analytics_service
    return analytics_service.budget_status(db, organization_id)


@operations_router.get("", response_model=list[OperationalControlResponse])
def list_controls(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    controls = (
        db.query(ChatOperationalControl)
        .filter(ChatOperationalControl.organization_id == organization_id)
        .all()
    )
    by_type = {c.control_type: c for c in controls}
    return [
        {
            "control_type": ct.value,
            "is_enabled": by_type[ct].is_enabled if ct in by_type else False,
            "updated_at": by_type[ct].updated_at if ct in by_type else None,
        }
        for ct in ControlType
    ]


@operations_router.post("", response_model=OperationalControlResponse)
def set_control(
    payload: OperationalControlUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    control_type = ControlType(payload.control_type)
    control = (
        db.query(ChatOperationalControl)
        .filter(ChatOperationalControl.organization_id == organization_id, ChatOperationalControl.control_type == control_type)
        .first()
    )
    if not control:
        control = ChatOperationalControl(organization_id=organization_id, control_type=control_type)
        db.add(control)
    control.is_enabled = payload.is_enabled
    control.updated_by = current_user.id
    db.flush()

    row = audit_service.record(db, organization_id, "operational_control_changed", "chat_operational_control",
                               control.id, current_user.id, {"control_type": control_type.value, "is_enabled": payload.is_enabled})
    # IMP-10: a kill switch turned on, or an opt-in turned off, takes a capability away: PolicyRevoked, same transaction
    revokes = control_type.value.endswith("_kill_switch") == bool(payload.is_enabled)
    if revokes:
        from app.modules.assistant import outbox
        outbox.publish(db, organization_id, outbox.POLICY_REVOKED, resource_ref=f"chat_operational_control:{control.id}",
                       actor_id=current_user.id, outcome="switched_on" if payload.is_enabled else "switched_off",
                       policy_decision_id=f"chat_audit_events:{row.id}", attributes={"control_type": control_type.value,
                                                                                    "scope": "organization"})
    db.commit()
    db.refresh(control)
    return {"control_type": control.control_type.value, "is_enabled": control.is_enabled, "updated_at": control.updated_at}


@operations_router.get("/schedules")
def list_schedules(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    """Scheduled follow-ups (send reminders, escalate delays, chase approvals): on or off, the hour in the organization's
    time zone, who they run as and how the last run went."""
    from app.modules.assistant.agent import schedules
    return schedules.listing(db, organization_id)


@operations_router.put("/schedules/{goal_id}")
def update_schedule(
    goal_id: str,
    payload: AgentScheduleUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    """Turn a scheduled follow-up on or off, or change its time. Turning it on is the confirmation for every run, which
    runs as the person turning it on, so they must be able to use the workflow agent now."""
    from fastapi import HTTPException

    from app.modules.assistant.agent import schedules
    if getattr(current_user, "organization_id", None) != organization_id:
        raise HTTPException(status_code=403, detail={"code": "ROLE_NOT_PERMITTED",
                                                     "message": "Schedules are set by the organization's own admins."})
    try:
        return schedules.update(db, current_user, goal_id, is_enabled=payload.is_enabled, run_hour=payload.run_hour,
                                weekdays_only=payload.weekdays_only)
    except schedules.ScheduleError as e:
        raise HTTPException(status_code=e.status, detail={"code": e.code, "message": e.message})


@operations_router.get("/events")
def copilot_events(
    after: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    organization_id: int = Depends(get_organization_id),
):
    """IMP-10: this organization's Copilot events (draft lifecycle, voice preference, policy revoked), oldest first, after
    the `after` cursor. Consumers de-duplicate by event_id and replay from any cursor. Metadata only. The organization's
    own admins and HR admins only: platform staff have no standing access (support goes through a just-in-time grant)."""
    from fastapi.responses import JSONResponse

    from app.core.exceptions import ForbiddenException
    from app.modules.assistant import outbox
    role = getattr(current_user.role, "value", current_user.role)
    if role not in ("admin", "hr_admin"):
        raise ForbiddenException("Only this organization's admins can read its Copilot events.")
    return JSONResponse(outbox.read(db, organization_id, after=after, limit=limit), headers={"Cache-Control": "no-store"})
