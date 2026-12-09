"""assistant: D9 controlled drafting - drafts, immutable revisions, review decisions; drafting off by default

Revision ID: a3c5e7f9b1d4
Revises: f2b4d6e8a0c3
Create Date: 2026-12-02

- chat_drafts, chat_draft_revisions, chat_draft_decisions. Content is stored encrypted by the application; nothing here
  issues, sends or signs a document.
- controltype gets DRAFTING_ENABLED (the organization turns drafting on; no row = off) and DRAFTING_KILL_SWITCH.
- Each new table gets the same tenant isolation policy as every other tenant table, including the M5 SYSTEM plane.

Re-runnable: a fresh database already has the tables (the baseline 17aefc359dab creates every table from the models).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "a3c5e7f9b1d4"
down_revision = "f2b4d6e8a0c3"
branch_labels = None
depends_on = None

DRAFTS, REVISIONS, DECISIONS = "chat_drafts", "chat_draft_revisions", "chat_draft_decisions"
TABLES = (DRAFTS, REVISIONS, DECISIONS)


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False, index=True)


def _create(existing: set) -> None:
    if DRAFTS not in existing:
        op.create_table(
            DRAFTS,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            _org(),
            sa.Column("type_id", sa.String(40), nullable=False),
            sa.Column("type_version", sa.String(20), nullable=False),
            sa.Column("category", sa.String(1), nullable=False),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("requester_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=False, index=True),
            sa.Column("subject_employee_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True, index=True),
            sa.Column("purpose_enc", sa.Text(), nullable=True),
            sa.Column("instructions_enc", sa.Text(), nullable=True),
            sa.Column("locale", sa.String(35), nullable=False),
            sa.Column("jurisdiction", sa.JSON(), nullable=True),
            sa.Column("current_revision_id", sa.Integer(), nullable=True),
            sa.Column("row_version", sa.Integer(), nullable=False),
            sa.Column("idempotency_key", sa.String(100), nullable=True),
            sa.Column("request_hash", sa.String(64), nullable=True),
            sa.Column("failure_code", sa.String(40), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("handoff_reference", sa.JSON(), nullable=True),
            sa.Column("handoff_at", sa.DateTime(), nullable=True),
            sa.Column("handoff_by", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=True),
            sa.UniqueConstraint("organization_id", "requester_id", "idempotency_key", name="uq_chat_draft_idempotency"),
        )
        op.create_index("ix_chat_drafts_org_state", DRAFTS, ["organization_id", "state"])
    if REVISIONS not in existing:
        op.create_table(
            REVISIONS,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            _org(),
            sa.Column("draft_id", sa.Integer(), sa.ForeignKey("chat_drafts.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("parent_revision_id", sa.Integer(), nullable=True),
            sa.Column("author_kind", sa.String(10), nullable=False),
            sa.Column("author_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True),
            sa.Column("content_enc", sa.Text(), nullable=False),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("artifact_hash", sa.String(64), nullable=False),
            sa.Column("source_versions", sa.JSON(), nullable=True),
            sa.Column("model", sa.String(100), nullable=True),
            sa.Column("prompt_version", sa.String(30), nullable=True),
            sa.Column("validation", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("draft_id", "seq", name="uq_chat_draft_revision_seq"),
        )
    if DECISIONS not in existing:
        op.create_table(
            DECISIONS,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            _org(),
            sa.Column("draft_id", sa.Integer(), sa.ForeignKey("chat_drafts.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("revision_id", sa.Integer(), sa.ForeignKey("chat_draft_revisions.id"), nullable=False),
            sa.Column("decision", sa.String(10), nullable=False),
            sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=False),
            sa.Column("reviewer_role", sa.String(30), nullable=True),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("artifact_hash", sa.String(64), nullable=False),
            sa.Column("reason_code", sa.String(40), nullable=True),
            sa.Column("note_enc", sa.Text(), nullable=True),
            sa.Column("superseded_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        )


def upgrade() -> None:
    bind = op.get_bind()
    _create(set(sa.inspect(bind).get_table_names()))
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'DRAFTING_ENABLED'")
        op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'DRAFTING_KILL_SWITCH'")
    # the isolation policy every tenant table has after M5 (tenant, or the allow-listed SYSTEM plane)
    import app.main  # noqa: F401  (registers every model)
    from app.core.privacy import rls
    from app.database import Base
    plan = [p for p in rls.policy_plan(Base.metadata, system=True) if p["table"] in TABLES]
    force = os.environ.get("HR_RLS_FORCE", "").lower() in ("1", "true", "yes")
    for stmt in rls.enable_sql(plan, force=force):
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for t in (DECISIONS, REVISIONS, DRAFTS):
        if t in existing:
            op.drop_table(t)
    if bind.dialect.name == "postgresql":
        # PostgreSQL cannot drop an enum value; remove the rows so nothing refers to the newer switches
        op.execute("DELETE FROM chat_operational_controls "
                   "WHERE control_type::text IN ('DRAFTING_ENABLED', 'DRAFTING_KILL_SWITCH')")
