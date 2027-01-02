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
        answer_text = _leave_question(missing)
        confidence_state = ConfidenceState.PARTIAL
        safety_service.record(db, turn.organization_id, "clarification_requested", turn_id=turn.id,
                               employee_id=employee.id, detail={"missing_fields": missing})
    else:
        answer_text = _leave_review(fields, _reason_needed(db, workflow, fields))
        confidence_state = ConfidenceState.PARTIAL

    audit_service.record(db, turn.organization_id, "workflow_drafted", "chat_workflow", workflow.id, employee.id)
    return _workflow_reply(db, turn, workflow, answer_text, confidence_state)


REASON_QUESTION = "Your company asks for a reason. What should I put?"


def _leave_question(missing: list[str]) -> str:
    return ("I've started a leave request, but I need a bit more before you can submit it — could you tell me "
            + " and ".join(missing) + "? You can also fill it in directly below.")


def _reason_needed(db: Session, workflow: ChatWorkflow, fields: dict) -> str:
    """The company's own rule when it wants a reason and none was given ("Give a reason of at least 10 characters."), else ""."""
    if fields.get("reason"):
        return ""
    failed = [m for _, ok, m in ADAPTER.actions["book_leave"].validate(db, workflow, fields) if not ok]
    return failed[0] if len(failed) == 1 and re.search(r"\breason\b", failed[0], re.IGNORECASE) else ""


def _leave_review(fields: dict, reason_rule: str = "") -> str:
    from app.modules.assistant.adapters.zoiko_hr.actions import leave_summary
    if reason_rule:
        return (f"I've drafted a leave request: **{leave_summary(fields)}**. Nothing has been sent yet. {REASON_QUESTION} "
                f"({reason_rule.rstrip('.')}.)")
    return (f"I've drafted a leave request: **{leave_summary(fields)}**. Nothing has been sent yet. Check the details below, "
            "then submit it there or reply \"yes, submit it\". To change it, tell me the new dates or leave type.")


def _workflow_reply(db: Session, turn: ChatTurn, workflow: ChatWorkflow, answer_text: str,
                    confidence_state: ConfidenceState = ConfidenceState.PARTIAL) -> ChatTurn:
    """The turn's answer, with the request it is about. `version` says which state of the request the person was shown."""
    db.add(ChatResponse(
        turn_id=turn.id, answer_text=answer_text, answer_type=AnswerType.ACTION, confidence_state=confidence_state,
        next_actions=[{"type": "review_workflow", "label": "Review leave request", "workflow_id": workflow.id,
                       "version": workflow.version, **({"asked": "reason"} if REASON_QUESTION in answer_text else {})}],
    ))
    workflow.turn_id = turn.id                     # the form is shown once, under the newest message about it
    turn.intent = "book_leave"
    turn.status = TurnStatus.COMPLETED
    turn.completed_at = datetime.datetime.utcnow()
    from app.modules.assistant import analytics_service       # M1-16
    analytics_service.record(db, turn, analytics_service.ACTION, AnswerType.ACTION)
    db.commit()
    db.refresh(turn)
    return turn


# ── a message about the request or plan that is open in this chat ─────────────────────────────────────────────────────
_POLITE = r"(?:please|pls|now|then|thanks|thank\s+you|mira|ok|okay|it|that|this|the|my|request|leave|draft|plan|reminders?|all|both)"
_YES_RE = re.compile(rf"^\s*(?:(?:ok|okay|yes|yep|yeah|yup|sure|looks?\s+good|perfect|correct)[\s,.!]*)*"
                     rf"(?:yes|yep|yeah|yup|confirm(?:ed)?|submit|go\s+ahead|send|book|apply|do\s+it|proceed)"
                     rf"(?:[\s,.!]+{_POLITE})*[\s.!]*$", re.IGNORECASE)
_NO_RE = re.compile(rf"^\s*(?:(?:no|nope|ok|okay|actually|sorry|wait)[\s,.!]*)*(?:no|nope|cancel|stop|discard|forget|never\s*mind|leave\s+it|drop|abort|"
                    rf"(?:do\s+not|don['’]?t)\s+(?:send|submit|book|do|run|start)(?:\s+(?:anything|any))?)"
                    rf"(?:[\s,.!]+(?:{_POLITE}|(?:do\s+not|don['’]?t)\s+(?:send|submit|book|do|run|start)|anything|any|about))*[\s.!]*$", re.IGNORECASE)
_QUESTION_RE = re.compile(r"\?|^\s*(?:how|what|when|where|why|who|which|can|could|do|does|did|is|are|am|will|would|show|list|tell)\b", re.IGNORECASE)
_OPEN_WORKFLOW = (WorkflowStatus.DRAFT, WorkflowStatus.VALIDATED, WorkflowStatus.AWAITING_CONFIRMATION)


def _previous_action(db: Session, turn: ChatTurn, kind: str) -> dict | None:
    """The request or plan the answer just before this message offered, if any: only that one can be meant."""
    before = (db.query(ChatTurn).filter(ChatTurn.conversation_id == turn.conversation_id, ChatTurn.organization_id == turn.organization_id,
                                        ChatTurn.sequence_no < turn.sequence_no)
              .order_by(ChatTurn.sequence_no.desc()).first())
    actions = (before.response.next_actions or []) if before is not None and before.response else []
    return next((a for a in actions if a.get("type") == kind), None)


def continue_open_action(db: Session, turn: ChatTurn, employee) -> ChatTurn | None:
    """"casual", "next monday to wednesday", "yes, submit it", "cancel that": the answer to what Mira just asked about a
    leave request or an agent plan. None when the message is about something else, so it is answered normally."""
    text = turn.user_input_text or ""
    offered = _previous_action(db, turn, "review_workflow")
    if offered:
        return _continue_leave(db, turn, employee, offered, text)
    plan = _previous_action(db, turn, "agent_plan")
    if plan and _NO_RE.match(text):
        return _cancel_plan(db, turn, employee, plan)
    return None


def _continue_leave(db: Session, turn: ChatTurn, employee, offered: dict, text: str) -> ChatTurn | None:
    workflow = (db.query(ChatWorkflow).filter(ChatWorkflow.id == offered.get("workflow_id"), ChatWorkflow.employee_id == employee.id,
                                              ChatWorkflow.organization_id == turn.organization_id,
                                              ChatWorkflow.conversation_id == turn.conversation_id).first())
    if workflow is None or workflow.workflow_type != "book_leave" or workflow.status not in _OPEN_WORKFLOW:
        return None
    from app.modules.assistant.adapters.zoiko_hr.actions import missing_leave_details
    org, me = turn.organization_id, employee.id
    if _NO_RE.match(text):
        cancel_workflow(db, org, me, workflow.id)
        return _workflow_reply(db, turn, workflow, "Okay, I've dropped that leave request. Nothing was submitted.", ConfidenceState.SUPPORTED)

    fields = _fields_dict(db, workflow.id)
    if _YES_RE.match(text):
        missing = missing_leave_details(fields)
        if missing:
            return _workflow_reply(db, turn, workflow, _leave_question(missing))
        rule = _reason_needed(db, workflow, fields) if workflow.status == WorkflowStatus.DRAFT else ""
        if rule or offered.get("version") != workflow.version:   # changed in the form since it was last said back
            return _workflow_reply(db, turn, workflow, _leave_review(fields, rule))
        return _submit_leave(db, turn, employee, workflow, fields)

    if _QUESTION_RE.search(text) or len(text.split()) > 25:
        return None
    said, _ = ADAPTER.actions["book_leave"].draft(text)
    updates = {k: v for k, v in said.items() if v}
    if offered.get("asked") == "reason" and not updates.get("start_date"):    # "family function at home": the whole answer is the reason
        updates = {"reason": " ".join(text.split())[:500]}
    if not updates or (set(updates) == {"reason"} and missing_leave_details(fields)):
        return None
    if workflow.status != WorkflowStatus.DRAFT:                  # checked already: a change needs the checks again
        workflow.status = WorkflowStatus.DRAFT
        db.flush()
    workflow = update_fields(db, org, me, workflow.id, updates)
    fields = _fields_dict(db, workflow.id)
    missing = missing_leave_details(fields)
    return _workflow_reply(db, turn, workflow, _leave_question(missing) if missing else _leave_review(
        fields, _reason_needed(db, workflow, fields)))


def _submit_leave(db: Session, turn: ChatTurn, employee, workflow: ChatWorkflow, fields: dict) -> ChatTurn:
    """The person said yes to exactly the dates just shown: the same check → confirm → execute steps as the form."""
    from app.modules.assistant.adapters.zoiko_hr.actions import leave_summary
    org, me = turn.organization_id, employee.id
    if not guardrails.is_actions_enabled(db, org, employee_id=me):
        return _workflow_reply(db, turn, workflow, "I can't submit requests at the moment: actions are switched off for the assistant. "
                               "You can apply in **Leaves → Apply Leave**.")
    if workflow.status == WorkflowStatus.DRAFT:
        workflow = validate_workflow(db, org, me, workflow.id)
        if workflow.status != WorkflowStatus.VALIDATED:
            problems = [v.message for v in db.query(ChatWorkflowValidation).filter(
                ChatWorkflowValidation.workflow_id == workflow.id, ChatWorkflowValidation.passed.is_(False)).all()]
            return _workflow_reply(db, turn, workflow, "I couldn't submit it: " + " ".join(problems)
                                   + " Tell me what to change, or edit it below.")
    if workflow.status == WorkflowStatus.VALIDATED:
        workflow = confirm_workflow(db, org, me, workflow.id, get_confirmation_token(db, workflow))
    workflow = execute_workflow(db, org, me, workflow.id, f"chat-turn-{turn.id}")
    if workflow.status == WorkflowStatus.COMPLETED:
        return _workflow_reply(db, turn, workflow, f"Done. Your leave request is submitted: **{leave_summary(fields)}**. "
                               "It's waiting for approval; you can follow it in **Leaves**.", ConfidenceState.SUPPORTED)
    problems = [v.message for v in db.query(ChatWorkflowValidation).filter(
        ChatWorkflowValidation.workflow_id == workflow.id, ChatWorkflowValidation.passed.is_(False)).all()]
    return _workflow_reply(db, turn, workflow, "The request could not be submitted. " + " ".join(problems)
                           + " Please check it in **Leaves → Apply Leave**.")


def _cancel_plan(db: Session, turn: ChatTurn, employee, offered: dict) -> ChatTurn | None:
    from app.modules.assistant import orchestration_service
    from app.modules.assistant.agent import service as agent
    try:
        unused = agent.get(db, employee, offered.get("plan_id")).state == agent.PROPOSED
        agent.cancel(db, employee, offered.get("plan_id"))
        text = ("Okay, I've cancelled that plan. Nothing was sent and nothing was changed." if unused else
                "Okay, I've stopped that plan. The steps that had already run stay done; the plan above shows which.")
    except agent.AgentError:                                      # already run, cancelled or expired
        text = "That plan is no longer open, so there is nothing to cancel. The plan above shows what was done."
    turn.intent = "agent_plan"
    return orchestration_service._finalize(db, turn, text, AnswerType.GROUNDED, ConfidenceState.SUPPORTED)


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
