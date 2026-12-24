"""
modules/assistant/models.py
----------------------------
SQLAlchemy models for the HR Assistant (chatbot) module.

Follows the same convention as app.modules.hr.models: Integer autoincrement
PKs, organization_id FK for tenant scoping, created_at/updated_at timestamps.
Table names are prefixed `chat_`/`knowledge_` to keep them visually grouped
and to avoid any collision with existing HR tables.
"""

import enum

from sqlalchemy import (
    Column, Integer, String, Numeric, Boolean, Date, DateTime,
    Text, Enum, ForeignKey, JSON, UniqueConstraint, Index,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector

from app.database import Base

EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5


# ── Enums ────────────────────────────────────────────────────────────────────

class TurnStatus(str, enum.Enum):
    ACCEPTED = "accepted"
    CLASSIFYING = "classifying"
    RETRIEVING = "retrieving"
    GENERATING = "generating"
    VALIDATING = "validating"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    EXECUTING = "executing"
    COMPLETED = "completed"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    RESTRICTED = "restricted"
    FAILED = "failed"


class AnswerType(str, enum.Enum):
    GROUNDED = "grounded"
    PARTIAL = "partial"
    NO_ANSWER = "no_answer"
    ACTION = "action"
    RESTRICTED = "restricted"


class ConfidenceState(str, enum.Enum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    NO_RELIABLE_ANSWER = "no_reliable_answer"
    CONFLICT = "conflict"
    RESTRICTED = "restricted"


class AttachmentScanStatus(str, enum.Enum):
    PENDING = "pending"
    CLEAN = "clean"
    INFECTED = "infected"
    REJECTED = "rejected"


class EligibilityState(str, enum.Enum):
    ELIGIBLE = "eligible"
    INELIGIBLE_SCOPE = "ineligible_scope"
    INELIGIBLE_STALE = "ineligible_stale"


class ProvenanceSourceType(str, enum.Enum):
    KNOWLEDGE = "knowledge"
    HR_RECORD = "hr_record"


class KnowledgeStatus(str, enum.Enum):
    DRAFT = "draft"
    REVIEW = "review"
    PUBLISHED = "published"
    SUPERSEDED = "superseded"
    RETIRED = "retired"


class WorkflowStatus(str, enum.Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    CANCELLED = "cancelled"


class HandoffStatus(str, enum.Enum):
    OPEN = "open"
    SENT = "sent"
    RESOLVED = "resolved"


class ControlType(str, enum.Enum):
    GENERATION_KILL_SWITCH = "generation_kill_switch"
    ACTION_KILL_SWITCH = "action_kill_switch"
    VOICE_KILL_SWITCH = "voice_kill_switch"           # M4: voice off (platform-wide or the organization's), overrides the two below
    VOICE_INPUT_ENABLED = "voice_input_enabled"       # D10: the organization turns speech input ON (cloud transcription; default off)
    VOICE_PLAYBACK_ENABLED = "voice_playback_enabled" # D10: the organization turns on-device read aloud ON (default off)
    DRAFTING_ENABLED = "drafting_enabled"             # D9: the organization turns Category A drafting ON (default off)
    DRAFTING_KILL_SWITCH = "drafting_kill_switch"     # D9: drafting off (platform-wide or the organization's); overrides the above
    AGENT_ENABLED = "agent_enabled"                   # M6: the organization lets the Copilot run confirmed workflow steps (default off);
                                                      # ACTION_KILL_SWITCH stops it, as it stops every Copilot action


class PrivacyRequestType(str, enum.Enum):
    EXPORT = "export"
    DELETE = "delete"
    RESTRICT = "restrict"


class PrivacyRequestStatus(str, enum.Enum):
    PENDING = "pending"
    COMPLETED = "completed"


# ── Conversation domain ──────────────────────────────────────────────────────

class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    title           = Column(String(200), nullable=True)
    is_archived     = Column(Boolean, default=False)
    created_at      = Column(DateTime, server_default=func.now())
    updated_at      = Column(DateTime, onupdate=func.now())

    employee = relationship("Employee", foreign_keys=[employee_id])
    turns    = relationship("ChatTurn", back_populates="conversation", order_by="ChatTurn.sequence_no")


class ChatTurn(Base):
    __tablename__ = "chat_turns"
    __table_args__ = (Index("ix_chat_turns_conversation_seq", "conversation_id", "sequence_no"),)

    id              = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    sequence_no     = Column(Integer, nullable=False)
    user_input_text = Column(Text, nullable=False)
    # M1-13: the app route the asker had open (a hint for "this page" questions; validated in TurnCreate)
    page_route      = Column(String(200), nullable=True)
    input_mode      = Column(String(10), nullable=True)    # M4: "voice" when the question was spoken (no audio is kept)
    intent          = Column(String(50), nullable=True)
    status          = Column(Enum(TurnStatus), default=TurnStatus.ACCEPTED, nullable=False)
    error_message   = Column(Text, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())
    completed_at    = Column(DateTime, nullable=True)

    conversation = relationship("ChatConversation", back_populates="turns")
    response     = relationship("ChatResponse", back_populates="turn", uselist=False)
    workflow     = relationship("ChatWorkflow", back_populates="turn", uselist=False)


class ChatResponse(Base):
    __tablename__ = "chat_responses"

    id               = Column(Integer, primary_key=True, index=True)
    turn_id          = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, unique=True, index=True)
    answer_text      = Column(Text, nullable=True)
    answer_type      = Column(Enum(AnswerType), nullable=False)
    confidence_state = Column(Enum(ConfidenceState), nullable=False)
    next_actions     = Column(JSON, default=list, nullable=True)
    created_at       = Column(DateTime, server_default=func.now())

    turn = relationship("ChatTurn", back_populates="response")
    provenance = relationship("ChatResponseProvenance", back_populates="response")


class ChatModelRun(Base):
    __tablename__ = "chat_model_runs"

    id               = Column(Integer, primary_key=True, index=True)
    turn_id          = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, index=True)
    provider         = Column(String(30), nullable=False, default="groq")
    model_name       = Column(String(100), nullable=False)
    purpose          = Column(String(30), nullable=False)  # classify | generate
    prompt_tokens    = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    latency_ms       = Column(Integer, nullable=True)
    created_at       = Column(DateTime, server_default=func.now())


class ChatToolCall(Base):
    __tablename__ = "chat_tool_calls"

    id          = Column(Integer, primary_key=True, index=True)
    turn_id     = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, index=True)
    tool_name   = Column(String(100), nullable=False)
    arguments   = Column(JSON, nullable=True)
    result_ref  = Column(String(200), nullable=True)
    created_at  = Column(DateTime, server_default=func.now())


# ── Attachments ──────────────────────────────────────────────────────────────

class ChatAttachment(Base):
    __tablename__ = "chat_attachments"

    id              = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id"), nullable=False, index=True)
    uploaded_by     = Column(Integer, ForeignKey("employees.id"), nullable=False)
    file_path       = Column(String(500), nullable=False)
    file_name       = Column(String(255), nullable=False)
    mime_type       = Column(String(100), nullable=True)
    size_bytes      = Column(Integer, nullable=False)
    scan_status     = Column(Enum(AttachmentScanStatus), default=AttachmentScanStatus.PENDING, nullable=False)
    created_at      = Column(DateTime, server_default=func.now())


class ChatAttachmentProcessing(Base):
    __tablename__ = "chat_attachment_processing"

    id            = Column(Integer, primary_key=True, index=True)
    attachment_id = Column(Integer, ForeignKey("chat_attachments.id"), nullable=False, index=True)
    stage         = Column(String(30), nullable=False)  # scan | extract | classify
    status        = Column(String(30), nullable=False)
    detail        = Column(Text, nullable=True)
    created_at    = Column(DateTime, server_default=func.now())


# ── Retrieval / knowledge ─────────────────────────────────────────────────────

class ChatRetrievalRun(Base):
    __tablename__ = "chat_retrieval_runs"

    id         = Column(Integer, primary_key=True, index=True)
    turn_id    = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, index=True)
    query_text = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    hits = relationship("ChatRetrievalHit", back_populates="retrieval_run")


class ChatRetrievalHit(Base):
    __tablename__ = "chat_retrieval_hits"

    id                  = Column(Integer, primary_key=True, index=True)
    retrieval_run_id    = Column(Integer, ForeignKey("chat_retrieval_runs.id"), nullable=False, index=True)
    knowledge_fragment_id = Column(Integer, ForeignKey("knowledge_fragments.id"), nullable=False, index=True)
    rank                = Column(Integer, nullable=False)
    score                = Column(Numeric(6, 5), nullable=False)
    eligibility_state    = Column(Enum(EligibilityState), default=EligibilityState.ELIGIBLE, nullable=False)

    retrieval_run = relationship("ChatRetrievalRun", back_populates="hits")


class ChatResponseProvenance(Base):
    __tablename__ = "chat_response_provenance"

    id                        = Column(Integer, primary_key=True, index=True)
    response_id               = Column(Integer, ForeignKey("chat_responses.id"), nullable=False, index=True)
    source_type               = Column(Enum(ProvenanceSourceType), nullable=False)
    knowledge_source_version_id = Column(Integer, ForeignKey("knowledge_source_versions.id"), nullable=True)
    hr_record_ref             = Column(String(200), nullable=True)  # e.g. "leave_balances:employee_id=12"

    response = relationship("ChatResponse", back_populates="provenance")


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    title           = Column(String(255), nullable=False)
    source_type     = Column(String(30), nullable=False)  # policy | faq | sop | compliance | handbook | guide | form
    authority_tier  = Column(String(1), nullable=False, default="C")  # A | B | C | D
    status          = Column(Enum(KnowledgeStatus), default=KnowledgeStatus.DRAFT, nullable=False)
    owner_employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    # Visible to the public, unauthenticated assistant (zoikohr.com) regardless
    # of which organization owns/authors it — decoupled from organization_id
    # so public content never needs a fake tenant. See retrieval_service.retrieve_public().
    is_public       = Column(Boolean, nullable=False, default=False)
    # Published company policies (Prompt 3): the policy hub and Mira read the same released version. policy_audience is the
    # distribution audience ({"type": "all"|"departments"|..., "ids": [...]}); retrieval only serves it to people inside it.
    policy_canonical_id    = Column(String(20), nullable=True, index=True)
    policy_version         = Column(Integer, nullable=True)
    policy_audience        = Column(JSON, nullable=True)
    policy_distribution_id = Column(Integer, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())
    updated_at      = Column(DateTime, onupdate=func.now())

    versions = relationship("KnowledgeSourceVersion", back_populates="source", order_by="KnowledgeSourceVersion.version_no")


class KnowledgeSourceVersion(Base):
    __tablename__ = "knowledge_source_versions"
    __table_args__ = (UniqueConstraint("knowledge_source_id", "version_no", name="uq_knowledge_source_version"),)

    id                 = Column(Integer, primary_key=True, index=True)
    knowledge_source_id = Column(Integer, ForeignKey("knowledge_sources.id"), nullable=False, index=True)
    version_no         = Column(Integer, nullable=False)
    content_text       = Column(Text, nullable=False)
    content_hash       = Column(String(64), nullable=False)
    effective_from     = Column(Date, nullable=True)
    effective_to       = Column(Date, nullable=True)
    published_at       = Column(DateTime, nullable=True)
    published_by       = Column(Integer, ForeignKey("employees.id"), nullable=True)
    created_at         = Column(DateTime, server_default=func.now())

    source    = relationship("KnowledgeSource", back_populates="versions")
    applicability = relationship("KnowledgeApplicability", back_populates="version")
    fragments = relationship("KnowledgeFragment", back_populates="version")


class KnowledgeApplicability(Base):
    __tablename__ = "knowledge_applicability"

    id                          = Column(Integer, primary_key=True, index=True)
    knowledge_source_version_id = Column(Integer, ForeignKey("knowledge_source_versions.id"), nullable=False, index=True)
    jurisdiction_code           = Column(String(10), nullable=True)  # null = all
    worker_type                 = Column(String(30), nullable=True)  # null = all
    audience_role               = Column(String(30), nullable=True)  # null = all roles

    version = relationship("KnowledgeSourceVersion", back_populates="applicability")


class KnowledgeFragment(Base):
    __tablename__ = "knowledge_fragments"

    id                          = Column(Integer, primary_key=True, index=True)
    knowledge_source_version_id = Column(Integer, ForeignKey("knowledge_source_versions.id"), nullable=False, index=True)
    chunk_index                 = Column(Integer, nullable=False)
    text                        = Column(Text, nullable=False)
    embedding                   = Column(Vector(EMBEDDING_DIM), nullable=True)
    token_count                 = Column(Integer, nullable=True)
    created_at                  = Column(DateTime, server_default=func.now())

    version = relationship("KnowledgeSourceVersion", back_populates="fragments")


class KnowledgeIngestionRun(Base):
    __tablename__ = "knowledge_ingestion_runs"

    id                  = Column(Integer, primary_key=True, index=True)
    knowledge_source_id = Column(Integer, ForeignKey("knowledge_sources.id"), nullable=False, index=True)
    status              = Column(String(20), nullable=False, default="pending")  # pending|running|completed|failed
    started_at          = Column(DateTime, server_default=func.now())
    completed_at        = Column(DateTime, nullable=True)
    error_message       = Column(Text, nullable=True)


# ── Actions / workflow engine ─────────────────────────────────────────────────

class ChatWorkflow(Base):
    __tablename__ = "chat_workflows"

    id              = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id"), nullable=False, index=True)
    turn_id         = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, unique=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    workflow_type   = Column(String(50), nullable=False)  # e.g. "book_leave"
    status          = Column(Enum(WorkflowStatus), default=WorkflowStatus.DRAFT, nullable=False)
    version         = Column(Integer, nullable=False, default=1)
    created_at      = Column(DateTime, server_default=func.now())
    updated_at      = Column(DateTime, onupdate=func.now())

    turn         = relationship("ChatTurn", back_populates="workflow")
    fields       = relationship("ChatWorkflowField", back_populates="workflow")
    validations  = relationship("ChatWorkflowValidation", back_populates="workflow")
    confirmation = relationship("ChatWorkflowConfirmation", back_populates="workflow", uselist=False)
    execution    = relationship("ChatWorkflowExecution", back_populates="workflow", uselist=False)


class ChatWorkflowField(Base):
    __tablename__ = "chat_workflow_fields"

    id          = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("chat_workflows.id"), nullable=False, index=True)
    field_name  = Column(String(100), nullable=False)
    field_value = Column(JSON, nullable=True)
    is_valid    = Column(Boolean, nullable=True)
    validation_message = Column(Text, nullable=True)

    workflow = relationship("ChatWorkflow", back_populates="fields")


class ChatWorkflowValidation(Base):
    __tablename__ = "chat_workflow_validations"

    id          = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("chat_workflows.id"), nullable=False, index=True)
    rule_name   = Column(String(100), nullable=False)
    passed      = Column(Boolean, nullable=False)
    message     = Column(Text, nullable=True)
    created_at  = Column(DateTime, server_default=func.now())

    workflow = relationship("ChatWorkflow", back_populates="validations")


class ChatWorkflowConfirmation(Base):
    __tablename__ = "chat_workflow_confirmations"

    id                = Column(Integer, primary_key=True, index=True)
    workflow_id       = Column(Integer, ForeignKey("chat_workflows.id"), nullable=False, unique=True, index=True)
    confirmation_token = Column(String(64), nullable=False)
    fingerprint_hash  = Column(String(64), nullable=False)
    workflow_version  = Column(Integer, nullable=False)
    confirmed_by      = Column(Integer, ForeignKey("employees.id"), nullable=False)
    confirmed_at      = Column(DateTime, server_default=func.now())

    workflow = relationship("ChatWorkflow", back_populates="confirmation")


class ChatWorkflowExecution(Base):
    __tablename__ = "chat_workflow_executions"

    id                = Column(Integer, primary_key=True, index=True)
    workflow_id       = Column(Integer, ForeignKey("chat_workflows.id"), nullable=False, unique=True, index=True)
    idempotency_key   = Column(String(100), nullable=False)
    target_record_type = Column(String(50), nullable=True)  # e.g. "leave_requests"
    target_record_id  = Column(Integer, nullable=True)
    status            = Column(String(30), nullable=False, default="pending")  # pending|completed|failed
    result            = Column(JSON, nullable=True)
    executed_at       = Column(DateTime, nullable=True)

    workflow = relationship("ChatWorkflow", back_populates="execution")


class ChatWorkflowReconciliation(Base):
    __tablename__ = "chat_workflow_reconciliations"

    id                    = Column(Integer, primary_key=True, index=True)
    workflow_execution_id = Column(Integer, ForeignKey("chat_workflow_executions.id"), nullable=False, index=True)
    status                = Column(String(30), nullable=False, default="unresolved")  # unresolved|resolved
    checked_at            = Column(DateTime, server_default=func.now())
    resolution            = Column(Text, nullable=True)


class ChatActionEvidence(Base):
    """Immutable audit trail for a consequential action. Never cascade-deleted
    with its conversation — evidence must survive conversation deletion."""
    __tablename__ = "chat_action_evidence"

    id           = Column(Integer, primary_key=True, index=True)
    workflow_id  = Column(Integer, nullable=False, index=True)  # no FK cascade on purpose
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    evidence_type = Column(String(50), nullable=False)  # draft|validated|confirmed|executed|reconciled
    payload       = Column(JSON, nullable=True)
    created_at    = Column(DateTime, server_default=func.now())


# ── Support / governance ──────────────────────────────────────────────────────

class ChatHandoff(Base):
    __tablename__ = "chat_handoffs"

    id              = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id"), nullable=False, index=True)
    turn_id         = Column(Integer, ForeignKey("chat_turns.id"), nullable=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    reason          = Column(String(50), nullable=False)  # no_reliable_answer|restricted|user_requested
    issue_summary   = Column(Text, nullable=False)
    status          = Column(Enum(HandoffStatus), default=HandoffStatus.OPEN, nullable=False)
    ticket_reference = Column(String(50), nullable=True)
    resolution_note = Column(Text, nullable=True)
    resolved_by     = Column(Integer, ForeignKey("employees.id"), nullable=True)
    resolved_at     = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())
    # Super Admin support desk (ZHR-34). status maps: sent=new, open=in progress, resolved.
    priority        = Column(String(20), nullable=False, default="normal", server_default="normal")
    assigned_to     = Column(Integer, ForeignKey("employees.id"), nullable=True, index=True)
    updated_at      = Column(DateTime, nullable=True)


class ChatHandoffMessage(Base):
    """A reply on a support ticket (the ticket's own issue_summary is message zero)."""
    __tablename__ = "chat_handoff_messages"

    id          = Column(Integer, primary_key=True, index=True)
    handoff_id  = Column(Integer, ForeignKey("chat_handoffs.id"), nullable=False, index=True)
    author_id   = Column(Integer, ForeignKey("employees.id"), nullable=False)
    author_role = Column(String(20), nullable=False, default="staff")  # staff | requester
    body        = Column(Text, nullable=False)
    created_at  = Column(DateTime, server_default=func.now())


class ChatFeedback(Base):
    __tablename__ = "chat_feedback"

    id          = Column(Integer, primary_key=True, index=True)
    turn_id     = Column(Integer, ForeignKey("chat_turns.id"), nullable=False, index=True)
    response_id = Column(Integer, ForeignKey("chat_responses.id"), nullable=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    rating      = Column(String(10), nullable=False)  # up | down
    reason_code = Column(String(30), nullable=True)  # incorrect|outdated|not_enough_detail|other
    comment     = Column(Text, nullable=True)
    created_at  = Column(DateTime, server_default=func.now())


class CopilotEvent(Base):
    """One row per finished assistant answer, for copilot analytics (M1-16).

    Deliberately holds NO message text and NO person: no question, no answer, no employee id — only what kind of
    question it was (intent), where it was asked (the menu screen, never the raw route with record ids), how it
    ended (outcome), how long it took, which model answered, and the asker's thumbs up/down. turn_id is a plain
    integer, not a foreign key: these rows outlive the conversation itself (retention deletes chat turns)."""
    __tablename__ = "copilot_events"
    __table_args__ = (Index("ix_copilot_events_org_created", "organization_id", "created_at"),)

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    turn_id         = Column(Integer, nullable=True, index=True)
    created_at      = Column(DateTime, server_default=func.now(), nullable=False)
    asker_role      = Column(String(20), nullable=True)    # employee | manager | hr_admin | admin
    intent          = Column(String(50), nullable=True)    # e.g. navigation_guide, policy_qa:leave_attendance
    page_screen     = Column(String(200), nullable=True)   # menu href of the open screen, if any (M1-13)
    outcome         = Column(String(20), nullable=False)   # answered | general_guidance | no_answer | refused | action | failed
    answer_type     = Column(String(20), nullable=True)
    latency_ms      = Column(Integer, nullable=True)       # question received -> answer finished
    provider        = Column(String(30), nullable=True)    # empty for answers built without a model
    model           = Column(String(100), nullable=True)
    feedback        = Column(String(10), nullable=True)    # up | down (the asker's thumbs)
    feedback_code   = Column(String(30), nullable=True)    # incorrect | outdated | not_enough_detail | other
    handed_off      = Column(Boolean, nullable=False, default=False)   # a Talk-to-HR ticket was raised from it
    # M1-17 monitoring
    first_token_ms  = Column(Integer, nullable=True)       # time to the first visible word of a streamed answer
    prompt_tokens   = Column(Integer, nullable=True)       # summed over every model call for the answer
    completion_tokens = Column(Integer, nullable=True)
    fallback_used   = Column(Boolean, nullable=False, default=False)   # the main model failed; the backup answered
    provider_error  = Column(Boolean, nullable=False, default=False)   # the model provider failed: no answer
    input_mode      = Column(String(10), nullable=True)    # M4: voice | text


class ChatIdempotencyKey(Base):
    __tablename__ = "chat_idempotency_keys"
    __table_args__ = (
        UniqueConstraint("organization_id", "employee_id", "operation", "idempotency_key",
                          name="uq_chat_idempotency_key"),
    )

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False)
    operation       = Column(String(50), nullable=False)
    idempotency_key = Column(String(100), nullable=False)
    response_snapshot = Column(JSON, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())


class ChatAuditEvent(Base):
    """Append-only. Never updated or deleted."""
    __tablename__ = "chat_audit_events"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    actor_employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    event_type       = Column(String(50), nullable=False)
    entity_type      = Column(String(50), nullable=False)
    entity_id        = Column(Integer, nullable=True)
    payload          = Column(JSON, nullable=True)
    created_at       = Column(DateTime, server_default=func.now())


class ChatSafetyEvent(Base):
    """Append-only guardrail signal log: restricted-category hits, prompt-
    injection pattern detections, disclosure blocks, citation-validation
    failures, source conflicts. Feeds the production monitoring signals in
    the AI Guardrail spec (Section 32) — never stores raw message content,
    only category + minimal structured detail."""
    __tablename__ = "chat_safety_events"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    turn_id         = Column(Integer, ForeignKey("chat_turns.id"), nullable=True, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=True)
    category        = Column(String(50), nullable=False, index=True)
    detail          = Column(JSON, nullable=True)
    created_at      = Column(DateTime, server_default=func.now())


class ChatOperationalControl(Base):
    __tablename__ = "chat_operational_controls"
    __table_args__ = (UniqueConstraint("organization_id", "control_type", name="uq_chat_control_org_type"),)

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=True, index=True)  # null = platform-wide
    control_type    = Column(Enum(ControlType), nullable=False)
    is_enabled      = Column(Boolean, default=False)  # True = kill switch ON (blocking)
    updated_by      = Column(Integer, ForeignKey("employees.id"), nullable=True)
    updated_at      = Column(DateTime, onupdate=func.now(), server_default=func.now())


class ChatPrivacyRequest(Base):
    __tablename__ = "chat_privacy_requests"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    employee_id     = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    request_type    = Column(Enum(PrivacyRequestType), nullable=False)
    status          = Column(Enum(PrivacyRequestStatus), default=PrivacyRequestStatus.PENDING, nullable=False)
    created_at      = Column(DateTime, server_default=func.now())
    completed_at    = Column(DateTime, nullable=True)


class PublicRateLimit(Base):
    """Shared rate-limit counter for the unauthenticated public assistant
    endpoint, backed by Postgres rather than in-memory. The in-process
    slowapi limiter on that route is per-worker-process — production runs
    this app under multiple gunicorn workers, so an in-memory-only limit
    would let a single visitor get up to (worker_count x limit) requests
    through. One row per (ip_hash, window) minute; ip_hash never stores a
    raw IP, matching this module's existing logging-privacy convention."""
    __tablename__ = "public_rate_limits"
    __table_args__ = (UniqueConstraint("ip_hash", "window_start", name="uq_public_rate_limit_window"),)

    id             = Column(Integer, primary_key=True, index=True)
    ip_hash        = Column(String(64), nullable=False, index=True)
    window_start   = Column(DateTime, nullable=False)
    request_count  = Column(Integer, nullable=False, default=0)


# ── D9 controlled drafting (app/modules/assistant/drafting) ─────────────────
# Content (what the requester wrote and every revision's text) is stored encrypted; the audit trail holds metadata only.

class ChatDraft(Base):
    """One drafting request and its workflow state. The state only changes through drafting.states.check()."""
    __tablename__ = "chat_drafts"
    __table_args__ = (
        UniqueConstraint("organization_id", "requester_id", "idempotency_key", name="uq_chat_draft_idempotency"),
        Index("ix_chat_drafts_org_state", "organization_id", "state"),
    )

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    type_id             = Column(String(40), nullable=False)
    type_version        = Column(String(20), nullable=False)
    category            = Column(String(1), nullable=False)
    state               = Column(String(24), nullable=False)
    requester_id        = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    subject_employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True, index=True)
    purpose_enc         = Column(Text, nullable=True)       # what the requester wrote, encrypted
    instructions_enc    = Column(Text, nullable=True)
    locale              = Column(String(35), nullable=False, default="en")
    jurisdiction        = Column(JSON, nullable=True)       # {entity_id, country, region} from authoritative records
    current_revision_id = Column(Integer, nullable=True)
    row_version         = Column(Integer, nullable=False, default=1)   # the ETag
    idempotency_key     = Column(String(100), nullable=True)
    request_hash        = Column(String(64), nullable=True)
    failure_code        = Column(String(40), nullable=True)
    expires_at          = Column(DateTime, nullable=True)
    handoff_reference   = Column(JSON, nullable=True)       # receipt from the document workflow; never an issue/send/sign
    handoff_at          = Column(DateTime, nullable=True)
    handoff_by          = Column(Integer, ForeignKey("employees.id"), nullable=True)
    created_at          = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at          = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ChatDraftRevision(Base):
    """Immutable: an edit adds a revision, nothing is updated in place."""
    __tablename__ = "chat_draft_revisions"
    __table_args__ = (UniqueConstraint("draft_id", "seq", name="uq_chat_draft_revision_seq"),)

    id                 = Column(Integer, primary_key=True, index=True)
    organization_id    = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    draft_id           = Column(Integer, ForeignKey("chat_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    seq                = Column(Integer, nullable=False)
    parent_revision_id = Column(Integer, nullable=True)
    author_kind        = Column(String(10), nullable=False)  # "model" | "person"
    author_id          = Column(Integer, ForeignKey("employees.id"), nullable=True)
    content_enc        = Column(Text, nullable=False)        # canonical JSON manifest (facts, slots, citations), encrypted
    content_hash       = Column(String(64), nullable=False)  # sha256 of the canonical manifest
    artifact_hash      = Column(String(64), nullable=False)  # sha256 of the rendered preview bytes
    source_versions    = Column(JSON, nullable=True)         # type/template/fact/policy versions it was built from
    model              = Column(String(100), nullable=True)
    prompt_version     = Column(String(30), nullable=True)
    validation         = Column(JSON, nullable=True)
    created_at         = Column(DateTime, server_default=func.now(), nullable=False)


class ChatDraftDecision(Base):
    """A reviewer's approve/reject, bound to the exact revision and hashes. Superseded when a newer revision appears."""
    __tablename__ = "chat_draft_decisions"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    draft_id        = Column(Integer, ForeignKey("chat_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id     = Column(Integer, ForeignKey("chat_draft_revisions.id"), nullable=False)
    decision        = Column(String(10), nullable=False)     # "approved" | "rejected"
    reviewer_id     = Column(Integer, ForeignKey("employees.id"), nullable=False)
    reviewer_role   = Column(String(30), nullable=True)
    review_stage    = Column(String(10), nullable=True)      # "review" | "legal" (drafting/legal_review.py); NULL = review
    content_hash    = Column(String(64), nullable=False)
    artifact_hash   = Column(String(64), nullable=False)
    reason_code     = Column(String(40), nullable=True)
    note_enc        = Column(Text, nullable=True)
    superseded_at   = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, server_default=func.now(), nullable=False)


# ── M6 workflow agent (app/modules/assistant/agent) ──────────────────────────
# A plan is built by code from the record (never by the model), shown to the HR person, and runs nothing until they confirm
# it. Each step then runs through the product's own service, in its own transaction, with its own result. The rows hold
# references and reason codes only: no document text, no personal free text.

class ChatAgentPlan(Base):
    """One goal for one subject ("prepare the onboarding for Jane"). The state only changes through agent.service."""
    __tablename__ = "chat_agent_plans"
    __table_args__ = (
        UniqueConstraint("organization_id", "requester_id", "idempotency_key", name="uq_chat_agent_plan_idempotency"),
        Index("ix_chat_agent_plans_org_state", "organization_id", "state"),
    )

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    goal_id         = Column(String(40), nullable=False)       # e.g. "prepare_onboarding"
    goal_version    = Column(String(20), nullable=False)
    subject_type    = Column(String(30), nullable=False)       # e.g. "new_hire"
    subject_id      = Column(Integer, nullable=False)
    requester_id    = Column(Integer, ForeignKey("employees.id"), nullable=False, index=True)
    turn_id         = Column(Integer, nullable=True)           # the chat turn it came from, if any
    state           = Column(String(24), nullable=False)       # proposed|confirmed|running|completed|partial|failed|stopped|cancelled|expired|stale
    snapshot_hash   = Column(String(64), nullable=False)       # sha256 of what the plan was built from (record state)
    fingerprint     = Column(String(64), nullable=False)       # sha256 of goal, subject, snapshot and steps: echoed at confirm
    row_version     = Column(Integer, nullable=False, default=1)
    idempotency_key = Column(String(100), nullable=True)
    expires_at      = Column(DateTime, nullable=True)
    confirmed_at    = Column(DateTime, nullable=True)
    finished_at     = Column(DateTime, nullable=True)
    stop_code       = Column(String(40), nullable=True)        # why a run stopped early (e.g. AGENT_SWITCHED_OFF)
    created_at      = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at      = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ChatAgentStep(Base):
    """One step of a plan. A completed step is never run again (idempotency key = plan + step)."""
    __tablename__ = "chat_agent_steps"
    __table_args__ = (UniqueConstraint("plan_id", "step_id", name="uq_chat_agent_step"),)

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    plan_id         = Column(Integer, ForeignKey("chat_agent_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    seq             = Column(Integer, nullable=False)
    step_id         = Column(String(40), nullable=False)
    kind            = Column(String(10), nullable=False)       # "internal" | "outward" (e-mails or notifies someone)
    state           = Column(String(16), nullable=False)       # proposed|not_needed|not_selected|pending|done|skipped|refused|failed|blocked|not_run
    selected        = Column(Boolean, nullable=False, default=False)
    outward_confirmed_at = Column(DateTime, nullable=True)     # the separate confirmation an outward step needs
    detail          = Column(String(300), nullable=True)       # what it will do / did, in words built by code (no free text)
    result          = Column(JSON, nullable=True)              # references only, e.g. {"record_type": "...", "record_id": 7}
    failure_code    = Column(String(40), nullable=True)
    failure_message = Column(String(500), nullable=True)       # the product's own refusal message, for the person
    started_at      = Column(DateTime, nullable=True)
    finished_at     = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, server_default=func.now(), nullable=False)


class ChatAgentSchedule(Base):
    """An organization-wide follow-up task (send reminders, escalate delays, chase approvals) that the workflow agent runs
    by itself once a day at the organization's chosen local hour. Turning it on is the confirmation: the plan is built,
    confirmed and run as the admin who turned it on, and only while that person may still use the agent."""
    __tablename__ = "chat_agent_schedules"
    __table_args__ = (UniqueConstraint("organization_id", "goal_id", name="uq_chat_agent_schedule_goal"),)

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    goal_id         = Column(String(40), nullable=False)       # send_reminders | escalate_delays | chase_approvals
    is_enabled      = Column(Boolean, nullable=False, default=False)
    run_hour        = Column(Integer, nullable=False, default=9)          # 0-23, the organization's own time zone
    weekdays_only   = Column(Boolean, nullable=False, default=True)
    run_as_id       = Column(Integer, ForeignKey("employees.id"), nullable=True)   # the admin who turned it on
    last_run_on     = Column(Date, nullable=True)                         # the organization's local date of the last run
    last_plan_id    = Column(Integer, ForeignKey("chat_agent_plans.id", ondelete="SET NULL"), nullable=True)
    last_outcome    = Column(String(300), nullable=True)                  # in words built by code
    updated_by      = Column(Integer, ForeignKey("employees.id"), nullable=True)
    created_at      = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at      = Column(DateTime, server_default=func.now(), onupdate=func.now())


# ── IMP-10 Copilot event outbox ──────────────────────────────────────────────
# One row per Copilot event (draft lifecycle, voice preference, policy revocation), written in the SAME transaction as
# the change it describes, so it exists exactly when the change is committed and disappears with it on rollback.
# Consumers read their own organization's events in order (GET /assistant/events?after=<id>) and de-duplicate by
# event_id; nothing here triggers issuing, sending or signing. Metadata only: no document text, audio or transcript.

class ChatOutboxEvent(Base):
    __tablename__ = "chat_outbox_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_chat_outbox_event_id"),
        Index("ix_chat_outbox_events_org_id", "organization_id", "id"),
    )

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    event_id         = Column(String(32), nullable=False)       # uuid4 hex: the consumer's de-duplication key
    event_type       = Column(String(60), nullable=False)       # e.g. "DraftRequested"
    schema_version   = Column(String(8), nullable=False)
    resource_ref     = Column(String(60), nullable=False)       # e.g. "chat_draft:12"
    actor_ref        = Column(String(40), nullable=False)       # "employee:5" or "service:copilot"
    correlation_id   = Column(String(64), nullable=True)
    resource_version = Column(Integer, nullable=True)
    policy_decision_id = Column(String(64), nullable=True)
    outcome          = Column(String(40), nullable=True)        # e.g. the draft's state after the change
    attributes       = Column(JSON, nullable=True)              # allow-listed metadata (type, category, revision, hash)
    occurred_at      = Column(DateTime, nullable=False)
