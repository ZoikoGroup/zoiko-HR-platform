"""
modules/assistant/action_service.py
---------------------------------------
Generic draft -> validate -> confirm -> execute -> reconcile workflow engine,
proven end-to-end with one concrete action type: booking a leave request.
Additional workflow_type values plug into `_VALIDATORS`/`_EXECUTORS` below
without changing the engine itself.

Consequential writes never happen from free-form model output: the model
only ever proposes draft field values (or the user edits them directly in
the UI); every transition after that is deterministic code, gated by
explicit user confirmation and an idempotency key.
"""

import datetime
import hashlib
import re
import secrets

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException, ZoikoException
from app.modules.assistant import audit_service, guardrails, safety_service
from app.modules.assistant.models import (
    ChatTurn, ChatWorkflow, ChatWorkflowField, ChatWorkflowValidation,
    ChatWorkflowConfirmation, ChatWorkflowExecution, ChatWorkflowReconciliation,
    ChatActionEvidence, ChatIdempotencyKey, ChatResponse, TurnStatus, WorkflowStatus,
    AnswerType, ConfidenceState,
)
from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.adapters.zoiko_hr import ADAPTER

def start_book_leave_workflow(db: Session, turn: ChatTurn, employee) -> ChatTurn:
    return start_workflow(db, turn, employee, "book_leave")


def start_workflow(db: Session, turn: ChatTurn, employee, workflow_type: str) -> ChatTurn:
    """Turn-processing entry point for an action intent: creates a ChatWorkflow draft and completes the turn with an ACTION
    response pointing at it. The client then drives validate -> confirm -> execute via the workflow endpoints.

    A material field that couldn't be found (leave type or dates, which new hire) is never silently guessed — the response
    asks a targeted clarifying question naming exactly what's missing (AI Guardrail spec, Section 21: "do not guess
    consequence-bearing intent"), while still creating the draft so the person can also just fill the field in directly.

    An action that acts on someone else's record (the Workflow Agent's) first asks the adapter whether this person may use it
    at all; if not, nothing is drafted and the answer says so (no workflow, nothing to confirm)."""
    spec = ADAPTER.actions[workflow_type]
    if spec.authorize is not None:
        refusal = spec.authorize(db, employee)
        if refusal:
            audit_service.record(db, turn.organization_id, "workflow_refused", "chat_turn", turn.id, employee.id,
                                  {"workflow_type": workflow_type})
            from app.modules.assistant.orchestration_service import _finalize
            return _finalize(db, turn, refusal, AnswerType.RESTRICTED, ConfidenceState.RESTRICTED)
    if spec.draft_ctx is not None:
        fields, missing = spec.draft_ctx(db, employee, turn.user_input_text)
    else:
        fields, missing = spec.draft(turn.user_input_text)

    workflow = ChatWorkflow(
        conversation_id=turn.conversation_id,
        turn_id=turn.id,
        organization_id=turn.organization_id,
        employee_id=employee.id,
        workflow_type=workflow_type,
        status=WorkflowStatus.DRAFT,
        version=1,
    )
    db.add(workflow)
    db.flush()

    for name, value in fields.items():
        db.add(ChatWorkflowField(workflow_id=workflow.id, field_name=name, field_value=value))
    db.flush()

    _write_evidence(db, workflow.id, turn.organization_id, "draft", {"fields": {
        k: v for k, v in fields.items() if k not in ("reason", "value")}})   # the user's own words and values stay out of the evidence row

    if missing:
        answer_text = f"{spec.started}, but I need {' and '.join(missing)}." if spec.draft_ctx else (
            f"{spec.started}, but I need a bit more before you can submit it — could you tell me "
            + " and ".join(missing) + "? You can also fill it in directly below.")
        confidence_state = ConfidenceState.PARTIAL
        safety_service.record(db, turn.organization_id, "clarification_requested", turn_id=turn.id,
                               employee_id=employee.id, detail={"missing_fields": missing})
    else:
        answer_text = spec.drafted
        confidence_state = ConfidenceState.PARTIAL

    response = ChatResponse(
        turn_id=turn.id,
        answer_text=answer_text,
        answer_type=AnswerType.ACTION,
        confidence_state=confidence_state,
        next_actions=[{"type": "review_workflow", "label": f"Review: {spec.title}", "workflow_id": workflow.id}],
    )
    db.add(response)

    turn.status = TurnStatus.COMPLETED
    turn.completed_at = datetime.datetime.utcnow()
    audit_service.record(db, turn.organization_id, "workflow_drafted", "chat_workflow", workflow.id, employee.id,
                          {"workflow_type": workflow_type})
    from app.modules.assistant import analytics_service       # M1-16
    analytics_service.record(db, turn, analytics_service.ACTION, AnswerType.ACTION)
    db.commit()
    db.refresh(turn)
    return turn


def _write_evidence(db: Session, workflow_id: int, organization_id: int, evidence_type: str, payload: dict) -> None:
    db.add(ChatActionEvidence(
        workflow_id=workflow_id, organization_id=organization_id,
        evidence_type=evidence_type, payload=payload,
    ))
    db.flush()


def _get_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int) -> ChatWorkflow:
    workflow = (
        db.query(ChatWorkflow)
        .filter(ChatWorkflow.id == workflow_id, ChatWorkflow.organization_id == organization_id)
        .first()
    )
    if not workflow:
        raise NotFoundException("Workflow", workflow_id)
    if workflow.employee_id != employee_id:
        raise ForbiddenException("You may only act on your own workflow drafts.")
    return workflow


def _fields_dict(db: Session, workflow_id: int) -> dict:
    fields = db.query(ChatWorkflowField).filter(ChatWorkflowField.workflow_id == workflow_id).all()
    return {f.field_name: f.field_value for f in fields}


def _fingerprint(workflow: ChatWorkflow, fields: dict) -> str:
    canonical = f"{workflow.id}:{workflow.version}:" + ",".join(
        f"{k}={fields.get(k)}" for k in sorted(fields.keys())
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def update_fields(db: Session, organization_id: int, employee_id: int, workflow_id: int, updates: dict) -> ChatWorkflow:
    """User edits a draft field (e.g. corrects the leave dates) before
    validating. Bumps the workflow version so any previously-issued
    confirmation token is invalidated."""
    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    if workflow.status not in (WorkflowStatus.DRAFT,):
        raise BadRequestException("Only a draft workflow's fields can be edited.")
    if not ADAPTER.actions[workflow.workflow_type].editable:
        raise BadRequestException("This request's details can't be edited. Cancel it and ask again to change them.")

    existing = {f.field_name: f for f in db.query(ChatWorkflowField).filter(ChatWorkflowField.workflow_id == workflow_id).all()}
    for name, value in updates.items():
        if name in existing:
            existing[name].field_value = value
        else:
            db.add(ChatWorkflowField(workflow_id=workflow_id, field_name=name, field_value=value))
    workflow.version += 1
    db.commit()
    db.refresh(workflow)
    return workflow


def validate_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int) -> ChatWorkflow:
    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    if workflow.status not in (WorkflowStatus.DRAFT,):
        raise BadRequestException(f"Cannot validate a workflow in status '{workflow.status.value}'.")

    fields = _fields_dict(db, workflow_id)
    checks = _VALIDATORS[workflow.workflow_type](db, workflow, fields)

    db.query(ChatWorkflowValidation).filter(ChatWorkflowValidation.workflow_id == workflow_id).delete()
    for rule_name, passed, message in checks:
        db.add(ChatWorkflowValidation(workflow_id=workflow_id, rule_name=rule_name, passed=passed, message=message))

    all_passed = all(passed for _, passed, _ in checks)
    workflow.status = WorkflowStatus.VALIDATED if all_passed else WorkflowStatus.DRAFT
    db.flush()

    _write_evidence(db, workflow.id, organization_id, "validated",
                     {"passed": all_passed, "checks": [{"rule": r, "passed": p, "message": m} for r, p, m in checks]})
    audit_service.record(db, organization_id, "workflow_validated", "chat_workflow", workflow.id, employee_id,
                          {"passed": all_passed})
    db.commit()
    db.refresh(workflow)
    return workflow


def get_confirmation_token(db: Session, workflow: ChatWorkflow) -> str:
    """Fingerprint of the workflow's current version + field values. The
    client must echo this back at /confirm; if the workflow changed in the
    meantime the fingerprint won't match and confirm is rejected (409)."""
    return _fingerprint(workflow, _fields_dict(db, workflow.id))


def confirm_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int,
                      confirmation_token: str) -> ChatWorkflow:
    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    if workflow.status != WorkflowStatus.VALIDATED:
        raise BadRequestException(f"Cannot confirm a workflow in status '{workflow.status.value}'. Validate it first.")

    current_fingerprint = get_confirmation_token(db, workflow)
    if current_fingerprint != confirmation_token:
        raise ZoikoException(409, "WORKFLOW_STALE",
                              "This workflow changed since it was validated. Please re-validate before confirming.")

    db.add(ChatWorkflowConfirmation(
        workflow_id=workflow.id, confirmation_token=confirmation_token, fingerprint_hash=current_fingerprint,
        workflow_version=workflow.version, confirmed_by=employee_id,
    ))
    workflow.status = WorkflowStatus.AWAITING_CONFIRMATION  # confirmed by the user; awaiting the execute call
    db.flush()

    _write_evidence(db, workflow.id, organization_id, "confirmed", {"fingerprint": current_fingerprint})
    audit_service.record(db, organization_id, "workflow_confirmed", "chat_workflow", workflow.id, employee_id)
    db.commit()
    db.refresh(workflow)
    return workflow


# ── second-person approval ───────────────────────────────────────────────────────────────────────────────────────────
# Some actions (a change of department or reporting manager) are not done on one person's say-so. The asker confirms as usual;
# then a DIFFERENT person who may use the same action approves the exact same plan (the same fingerprint) before it can run.
# Recorded as evidence rows (no schema change); the asker can never approve their own request.
def second_approval_reason(db: Session, workflow: ChatWorkflow) -> str | None:
    spec = ADAPTER.actions.get(workflow.workflow_type)
    if spec is None or spec.second_approval is None:
        return None
    return spec.second_approval(db, workflow, _fields_dict(db, workflow.id))


def _second_decisions(db: Session, workflow: ChatWorkflow) -> list[ChatActionEvidence]:
    return (db.query(ChatActionEvidence)
            .filter(ChatActionEvidence.workflow_id == workflow.id,
                    ChatActionEvidence.evidence_type.in_(("second_approved", "second_declined")))
            .order_by(ChatActionEvidence.id).all())


def second_approved(db: Session, workflow: ChatWorkflow) -> bool:
    """True when a different person approved this exact plan (same fingerprint) and nobody declined it since."""
    fp = get_confirmation_token(db, workflow)
    last = [e for e in _second_decisions(db, workflow) if (e.payload or {}).get("fingerprint") == fp]
    return bool(last) and last[-1].evidence_type == "second_approved"


def pending_second_approvals(db: Session, organization_id: int, approver) -> list[ChatWorkflow]:
    """Requests waiting for someone other than their asker, that this person may approve (same authority as the action)."""
    rows = (db.query(ChatWorkflow)
            .filter(ChatWorkflow.organization_id == organization_id, ChatWorkflow.status == WorkflowStatus.AWAITING_CONFIRMATION,
                    ChatWorkflow.employee_id != approver.id).order_by(ChatWorkflow.id).all())
    out = []
    for wf in rows:
        spec = ADAPTER.actions.get(wf.workflow_type)
        if spec is None or spec.second_approval is None or second_approval_reason(db, wf) is None:
            continue
        if spec.authorize is not None and spec.authorize(db, approver):
            continue
        if not second_approved(db, wf):
            out.append(wf)
    return out


def decide_second_approval(db: Session, organization_id: int, approver, workflow_id: int, approve: bool,
                            note: str | None = None) -> ChatWorkflow:
    workflow = (db.query(ChatWorkflow).filter(ChatWorkflow.id == workflow_id, ChatWorkflow.organization_id == organization_id).first())
    if not workflow:
        raise NotFoundException("Workflow", workflow_id)
    if workflow.employee_id == approver.id:
        raise ForbiddenException("A second person has to approve this: you can't approve your own request.")
    spec = ADAPTER.actions.get(workflow.workflow_type)
    if spec is None or second_approval_reason(db, workflow) is None:
        raise BadRequestException("This request doesn't need a second approval.")
    if spec.authorize is not None and spec.authorize(db, approver):
        raise ForbiddenException("You don't have the access needed to approve this kind of change.")
    if workflow.status != WorkflowStatus.AWAITING_CONFIRMATION:
        raise BadRequestException(f"Cannot decide a workflow in status '{workflow.status.value}'.")
    fp = get_confirmation_token(db, workflow)
    _write_evidence(db, workflow.id, organization_id, "second_approved" if approve else "second_declined",
                     {"fingerprint": fp, "by": approver.id, **({"note": note[:300]} if note else {})})
    audit_service.record(db, organization_id, "workflow_second_approved" if approve else "workflow_second_declined",
                          "chat_workflow", workflow.id, approver.id)
    if not approve:
        workflow.status = WorkflowStatus.CANCELLED            # declined: it never runs; the asker can ask again
    db.commit()
    db.refresh(workflow)
    return workflow


def execute_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int,
                      idempotency_key: str) -> ChatWorkflow:
    if not guardrails.is_actions_enabled(db, organization_id, employee_id=employee_id):
        if guardrails.is_employee_processing_restricted(db, employee_id):
            raise ZoikoException(403, "ASSISTANT_ACTIONS_DISABLED", "Actions are restricted for your account per a data-privacy request you submitted.")
        raise ZoikoException(403, "ASSISTANT_ACTIONS_DISABLED", "Actions are currently disabled by an administrator.")

    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)

    existing_key = (
        db.query(ChatIdempotencyKey)
        .filter(ChatIdempotencyKey.organization_id == organization_id, ChatIdempotencyKey.employee_id == employee_id,
                ChatIdempotencyKey.operation == "execute_workflow", ChatIdempotencyKey.idempotency_key == idempotency_key)
        .first()
    )
    if existing_key:
        return workflow  # already executed under this key — idempotent no-op

    if workflow.status != WorkflowStatus.AWAITING_CONFIRMATION:
        raise BadRequestException(f"Cannot execute a workflow in status '{workflow.status.value}'. Confirm it first.")

    if second_approval_reason(db, workflow) and not second_approved(db, workflow):
        raise ZoikoException(409, "SECOND_APPROVAL_REQUIRED",
                              "This change needs a second person's approval before it can run.")

    workflow.status = WorkflowStatus.EXECUTING
    db.flush()

    fields = _fields_dict(db, workflow_id)
    try:
        outcome = _EXECUTORS[workflow.workflow_type](db, workflow, fields, employee_id)
        record_id, lines = outcome if isinstance(outcome, tuple) else (outcome, [])     # an action may also report what it did
        result = {"record_id": record_id, **({"lines": lines} if lines else {})}
        db.add(ChatWorkflowExecution(
            workflow_id=workflow.id, idempotency_key=idempotency_key,
            target_record_type=ADAPTER.actions[workflow.workflow_type].target_record_type,
            target_record_id=record_id, status="completed", result=result,
            executed_at=datetime.datetime.utcnow(),
        ))
        db.add(ChatIdempotencyKey(
            organization_id=organization_id, employee_id=employee_id, operation="execute_workflow",
            idempotency_key=idempotency_key, response_snapshot={"workflow_id": workflow.id, "record_id": record_id},
        ))
        workflow.status = WorkflowStatus.COMPLETED
        _write_evidence(db, workflow.id, organization_id, "executed", result)
        audit_service.record(db, organization_id, "workflow_executed", "chat_workflow", workflow.id, employee_id,
                              {"record_id": record_id})
        db.commit()
        after = ADAPTER.actions[workflow.workflow_type].after
        if after is not None:
            after(db, record_id, employee_id)                              # isolated: never fails the action
    except ActionRefused as refused:
        # the product's own checks refused it at the moment of writing (e.g. a clashing request made since
        # confirmation): nothing was written, so this is a plain failure with the reason, not a reconciliation case
        db.rollback()
        workflow.status = WorkflowStatus.FAILED
        db.add(ChatWorkflowValidation(workflow_id=workflow.id, rule_name="checked_at_execution", passed=False,
                                      message=str(refused)))
        db.add(ChatWorkflowExecution(workflow_id=workflow.id, idempotency_key=idempotency_key, status="refused",
                                     result={"refused": str(refused)}))
        _write_evidence(db, workflow.id, organization_id, "refused", {"reason": str(refused)})
        audit_service.record(db, organization_id, "workflow_execution_refused", "chat_workflow", workflow.id, employee_id)
        db.commit()
    except Exception as e:
        db.rollback()
        workflow.status = WorkflowStatus.RECONCILIATION_REQUIRED
        execution = ChatWorkflowExecution(
            workflow_id=workflow.id, idempotency_key=idempotency_key, status="failed", result={"error": str(e)},
        )
        db.add(execution)
        db.flush()
        db.add(ChatWorkflowReconciliation(workflow_execution_id=execution.id, status="unresolved"))
        _write_evidence(db, workflow.id, organization_id, "reconciled", {"error": str(e)})
        audit_service.record(db, organization_id, "workflow_execution_failed", "chat_workflow", workflow.id,
                              employee_id, {"error": str(e)})
        db.commit()

    db.refresh(workflow)
    return workflow


def cancel_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int) -> ChatWorkflow:
    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    if workflow.status in (WorkflowStatus.COMPLETED, WorkflowStatus.CANCELLED):
        raise BadRequestException(f"Workflow is already '{workflow.status.value}'.")
    workflow.status = WorkflowStatus.CANCELLED
    audit_service.record(db, organization_id, "workflow_cancelled", "chat_workflow", workflow.id, employee_id)
    db.commit()
    db.refresh(workflow)
    return workflow


def get_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int) -> ChatWorkflow:
    return _get_workflow(db, organization_id, employee_id, workflow_id)


# ── book_leave: validator + executor ──────────────────────────────────────────

# what each workflow_type means comes from the product adapter (adapters/zoiko_hr/actions.py)
_VALIDATORS = {k: a.validate for k, a in ADAPTER.actions.items()}
_EXECUTORS = {k: a.execute for k, a in ADAPTER.actions.items()}
