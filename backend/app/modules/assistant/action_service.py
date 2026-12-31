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

LEAVE_FOR_OTHERS = ("I can only start a leave request for you, not for someone else. The person applies themselves in **Leaves → Apply "
                    "Leave**, or by asking me from their own login. Zoiko HR has no screen for adding leave for another person yet.")


def start_book_leave_workflow(db: Session, turn: ChatTurn, employee) -> ChatTurn:
    """Turn-processing entry point for the book_leave intent: creates a
    ChatWorkflow draft (best-effort field extraction from the turn text) and
    completes the turn with an ACTION response pointing at it. The client
    then drives validate -> confirm -> execute via the workflow endpoints.

    A material field that couldn't be extracted (leave type or dates) is
    never silently guessed — the response asks a targeted clarifying
    question naming exactly what's missing (AI Guardrail spec, Section 21:
    "do not guess consequence-bearing intent"), while still creating the
    draft so the user can also just fill the field in directly."""
    from app.modules.assistant.adapters.zoiko_hr.actions import leave_is_for_someone_else
    if leave_is_for_someone_else(db, turn.organization_id, employee.id, turn.user_input_text):
        from app.modules.assistant import orchestration_service
        return orchestration_service._finalize(db, turn, LEAVE_FOR_OTHERS, AnswerType.GROUNDED, ConfidenceState.SUPPORTED)

    spec = ADAPTER.actions["book_leave"]
    fields, missing = spec.draft(turn.user_input_text)

    workflow = ChatWorkflow(
        conversation_id=turn.conversation_id,
        turn_id=turn.id,
        organization_id=turn.organization_id,
        employee_id=employee.id,
        workflow_type="book_leave",
        status=WorkflowStatus.DRAFT,
        version=1,
    )
    db.add(workflow)
    db.flush()

    for name, value in fields.items():
        db.add(ChatWorkflowField(workflow_id=workflow.id, field_name=name, field_value=value))
    db.flush()

    _write_evidence(db, workflow.id, turn.organization_id, "draft", {"fields": {
        k: v for k, v in fields.items() if k != "reason"}})        # the user's own words stay out of the evidence row


    if missing:
        answer_text = (
            "I've started a leave request, but I need a bit more before you can submit it — "
            "could you tell me " + " and ".join(missing) + "? You can also fill it in directly below."
        )
        confidence_state = ConfidenceState.PARTIAL
        safety_service.record(db, turn.organization_id, "clarification_requested", turn_id=turn.id,
                               employee_id=employee.id, detail={"missing_fields": missing})
    else:
        answer_text = "I've drafted a leave request based on your message. Review the details and confirm to submit it."
        confidence_state = ConfidenceState.PARTIAL

    response = ChatResponse(
        turn_id=turn.id,
        answer_text=answer_text,
        answer_type=AnswerType.ACTION,
        confidence_state=confidence_state,
        next_actions=[{"type": "review_workflow", "label": "Review leave request", "workflow_id": workflow.id}],
    )
    db.add(response)

    turn.status = TurnStatus.COMPLETED
    turn.completed_at = datetime.datetime.utcnow()
    audit_service.record(db, turn.organization_id, "workflow_drafted", "chat_workflow", workflow.id, employee.id)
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


def _require_known_type(workflow) -> None:
    """A request started by an assistant action that no longer exists (removed from the adapter) can still be viewed, but
    not checked, confirmed or run: say so instead of failing."""
    if workflow.workflow_type not in ADAPTER.actions:
        raise BadRequestException("The assistant can no longer do this kind of request. Use the product screen for it instead.")


def validate_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int) -> ChatWorkflow:
    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    _require_known_type(workflow)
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
    _require_known_type(workflow)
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


def execute_workflow(db: Session, organization_id: int, employee_id: int, workflow_id: int,
                      idempotency_key: str) -> ChatWorkflow:
    if not guardrails.is_actions_enabled(db, organization_id, employee_id=employee_id):
        if guardrails.is_employee_processing_restricted(db, employee_id):
            raise ZoikoException(403, "ASSISTANT_ACTIONS_DISABLED", "Actions are restricted for your account per a data-privacy request you submitted.")
        raise ZoikoException(403, "ASSISTANT_ACTIONS_DISABLED", "Actions are currently disabled by an administrator.")

    workflow = _get_workflow(db, organization_id, employee_id, workflow_id)
    _require_known_type(workflow)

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

    workflow.status = WorkflowStatus.EXECUTING
    db.flush()

    fields = _fields_dict(db, workflow_id)
    try:
        record_id = _EXECUTORS[workflow.workflow_type](db, workflow, fields, employee_id)
        db.add(ChatWorkflowExecution(
            workflow_id=workflow.id, idempotency_key=idempotency_key,
            target_record_type=ADAPTER.actions[workflow.workflow_type].target_record_type,
            target_record_id=record_id, status="completed", result={"record_id": record_id},
            executed_at=datetime.datetime.utcnow(),
        ))
        db.add(ChatIdempotencyKey(
            organization_id=organization_id, employee_id=employee_id, operation="execute_workflow",
            idempotency_key=idempotency_key, response_snapshot={"workflow_id": workflow.id, "record_id": record_id},
        ))
        workflow.status = WorkflowStatus.COMPLETED
        _write_evidence(db, workflow.id, organization_id, "executed", {"record_id": record_id})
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
