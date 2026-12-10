"""
modules/assistant/schemas.py
------------------------------
Pydantic request/response schemas for the assistant API.
"""

import re
from datetime import date, datetime
from typing import Optional, Any, Literal

from pydantic import BaseModel, Field, field_validator


class SuccessResponse(BaseModel):
    success: bool = True
    message: str = "OK"


# ── Conversations ─────────────────────────────────────────────────────────────

class ConversationCreate(BaseModel):
    title: Optional[str] = None


class ConversationResponse(BaseModel):
    id: int
    title: Optional[str]
    is_archived: bool
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class ConversationListResponse(BaseModel):
    total: int
    items: list[ConversationResponse]


class ConversationRename(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


# ── Turns ─────────────────────────────────────────────────────────────────────

class VoiceAcknowledgment(BaseModel):
    """D10: the person's choice about one voice mode, against the notice version they were shown. No audio, no text."""
    mode: Literal["input", "playback"]
    notice_version: str = Field(..., max_length=60)
    locale: str = Field("", max_length=35)
    choice: Literal["accepted", "declined", "revoked"]


class TurnCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    # Manager/admin scope: ask about an authorized team member instead of self.
    # Authorization is re-checked server-side on every turn (WF-09) — the
    # client-supplied id is never trusted on its own.
    subject_employee_id: Optional[int] = None
    # ATTACHMENT_QA: answer from this attachment's extracted text only —
    # ownership/conversation membership re-checked server-side.
    attachment_id: Optional[int] = None
    # M1-13: the app route the asker has open ("/zoiko-hr/offboarding/cases"), so "what does this page do?" works.
    # A hint only: the server maps it to a screen and uses it only if that screen is in the asker's own menu.
    # Anything that isn't a plain path is dropped, never an error.
    page_route: Optional[str] = Field(None, max_length=200)
    # M4: "voice" when the person spoke the question (the browser turned it into this text; no audio is sent).
    input_mode: Optional[Literal["text", "voice"]] = None

    @field_validator("page_route")
    @classmethod
    def _plain_route(cls, value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        path = value.split("?", 1)[0].split("#", 1)[0].strip()
        return path if re.fullmatch(r"/[A-Za-z0-9/_\-]{0,199}", path) else None


class SourceRef(BaseModel):
    label: str
    knowledge_source_id: Optional[int] = None
    knowledge_source_version_id: Optional[int] = None
    hr_record_ref: Optional[str] = None
    excerpt: Optional[str] = None
    authority_tier: Optional[str] = None
    source_type: Optional[str] = None
    version_no: Optional[int] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None


class NextAction(BaseModel):
    type: str
    label: str
    workflow_id: Optional[int] = None
    route: Optional[str] = None          # an in-app path set by the server (e.g. "Open in AI Drafts"), never from model text
    plan_id: Optional[int] = None        # M6: the workflow agent plan the chat panel shows (nothing runs until confirmed there)


class TurnResponse(BaseModel):
    id: int
    conversation_id: int
    sequence_no: int
    user_input_text: str
    intent: Optional[str]
    status: str
    error_message: Optional[str] = None
    answer_text: Optional[str] = None
    answer_type: Optional[str] = None
    confidence_state: Optional[str] = None
    sources: list[SourceRef] = []
    next_actions: list[NextAction] = []
    workflow_id: Optional[int] = None
    subject_employee_id: Optional[int] = None
    subject_name: Optional[str] = None
    # D10: may this answer be read aloud (general guidance only; never personal or pay data)
    read_aloud_allowed: bool = False
    created_at: datetime
    completed_at: Optional[datetime] = None


class TurnListResponse(BaseModel):
    total: int
    items: list[TurnResponse]


# ── Manager/delegated scope ────────────────────────────────────────────────────

class TeamMember(BaseModel):
    id: int
    full_name: str
    job_title: Optional[str] = None


class TeamScopeResponse(BaseModel):
    members: list[TeamMember]


# ── Feedback ──────────────────────────────────────────────────────────────────

class FeedbackCreate(BaseModel):
    turn_id: int
    rating: str = Field(..., pattern="^(up|down)$")
    reason_code: Optional[str] = None
    comment: Optional[str] = None


# ── Handoff ───────────────────────────────────────────────────────────────────

class HandoffCreate(BaseModel):
    conversation_id: int
    turn_id: Optional[int] = None
    reason: str
    issue_summary: str


class HandoffResponse(BaseModel):
    id: int
    status: str
    ticket_reference: Optional[str]
    created_at: datetime
    already_open: bool = False  # True when this is an existing unresolved ticket, not a newly created one


class HandoffAdminResponse(BaseModel):
    id: int
    ticket_reference: Optional[str]
    status: str
    reason: str
    issue_summary: str
    employee_id: int
    employee_name: Optional[str] = None
    conversation_id: int
    resolution_note: Optional[str] = None
    resolved_by_name: Optional[str] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime


class HandoffResolve(BaseModel):
    resolution_note: Optional[str] = None


# ── Workflow (action engine) ──────────────────────────────────────────────────

class WorkflowFieldOut(BaseModel):
    field_name: str
    field_value: Any
    is_valid: Optional[bool]
    validation_message: Optional[str]


class WorkflowResponse(BaseModel):
    id: int
    workflow_type: str
    status: str
    version: int
    fields: list[WorkflowFieldOut] = []
    validation_messages: list[str] = []
    confirmation_token: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime]
    # what the card shows (adapters/zoiko_hr/actions.py ActionSpec): the action's wording, the plan to approve, the result
    title: str = ""
    submit_label: str = ""
    confirm_label: str = ""
    success_text: str = ""
    editable: bool = True
    summary: str = ""
    plan: list[str] = []
    notes: list[str] = []
    result_lines: list[str] = []
    # second-person approval: why another person must approve, whether they have, who asked (shown to the approver)
    needs_second_approval: bool = False
    second_reason: str = ""
    second_approved: bool = False
    requested_by: str = ""


class WorkflowConfirmRequest(BaseModel):
    confirmation_token: str


class SecondApprovalRequest(BaseModel):
    approve: bool = True
    note: Optional[str] = Field(None, max_length=300)


# ── Knowledge admin ────────────────────────────────────────────────────────────

class KnowledgeSourceCreate(BaseModel):
    title: str
    source_type: str = Field(..., pattern="^(policy|faq|sop|compliance|handbook|guide|form)$")
    authority_tier: str = Field("C", pattern="^[ABCD]$")
    content_text: str
    jurisdiction_code: Optional[str] = None
    worker_type: Optional[str] = None
    audience_role: Optional[str] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_public: bool = False


class KnowledgeSourceResponse(BaseModel):
    id: int
    title: str
    source_type: str
    authority_tier: str
    status: str
    is_public: bool
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class KnowledgeSourceVersionResponse(BaseModel):
    id: int
    version_no: int
    content_hash: str
    effective_from: Optional[date]
    effective_to: Optional[date]
    published_at: Optional[datetime]

    class Config:
        from_attributes = True


class KnowledgeSourceVersionCreate(BaseModel):
    content_text: str
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    jurisdiction_code: Optional[str] = None
    worker_type: Optional[str] = None
    audience_role: Optional[str] = None


class KnowledgeSourceMetadataUpdate(BaseModel):
    title: Optional[str] = None
    source_type: Optional[str] = Field(None, pattern="^(policy|faq|sop|compliance|handbook|guide|form)$")
    authority_tier: Optional[str] = Field(None, pattern="^[ABCD]$")
    jurisdiction_code: Optional[str] = None
    worker_type: Optional[str] = None
    audience_role: Optional[str] = None
    is_public: Optional[bool] = None


# ── Public assistant (zoikohr.com, unauthenticated) ─────────────────────────

class PublicHistoryTurn(BaseModel):
    question: str = Field(..., max_length=500)
    answer: str = Field(..., max_length=2000)


class PublicAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    history: list[PublicHistoryTurn] = Field(default_factory=list, max_length=6)
    session_id: Optional[str] = Field(None, max_length=100)


class PublicSource(BaseModel):
    title: str
    excerpt: str


class PublicAskResponse(BaseModel):
    answer_text: str
    answer_type: str
    confidence_state: str
    sources: list[PublicSource] = Field(default_factory=list)


# ── Operational controls ──────────────────────────────────────────────────────

class OperationalControlUpdate(BaseModel):
    # every switch the controls page lists (AI and action switches, voice switch and the two voice modes, D9 drafting)
    control_type: Literal["generation_kill_switch", "action_kill_switch", "voice_kill_switch",
                          "voice_input_enabled", "voice_playback_enabled",
                          "drafting_enabled", "drafting_kill_switch", "agent_enabled"]
    is_enabled: bool


class OperationalControlResponse(BaseModel):
    control_type: str
    is_enabled: bool
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class CapabilitiesResponse(BaseModel):
    generation_enabled: bool
    actions_enabled: bool
    supported_workflow_types: list[str]
    employee_restricted: bool = False


# ── Data-subject rights ─────────────────────────────────────────────────────

class PrivacyRequestCreate(BaseModel):
    request_type: str = Field(..., pattern="^(export|delete|restrict)$")


class PrivacyRequestResponse(BaseModel):
    id: int
    request_type: str
    status: str
    created_at: datetime
    completed_at: Optional[datetime] = None
    result: Optional[dict] = None


# ── Attachments ────────────────────────────────────────────────────────────

class AttachmentResponse(BaseModel):
    id: int
    conversation_id: int
    file_name: str
    mime_type: Optional[str] = None
    size_bytes: int
    scan_status: str
    extraction_available: bool
    created_at: datetime
