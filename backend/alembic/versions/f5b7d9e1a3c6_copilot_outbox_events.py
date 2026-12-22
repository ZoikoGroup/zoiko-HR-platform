"""assistant: IMP-10 Copilot event outbox (chat_outbox_events) and the D9 Legal review stage

Revision ID: f5b7d9e1a3c6
Revises: e5f7a9c1d3b6
Create Date: 2026-12-21

- chat_outbox_events: one row per Copilot event (draft lifecycle, voice preference, policy revoked), written in the same
  transaction as the change; metadata only. Consumers read their own organization's events after a cursor.
- chat_draft_decisions.review_stage: "review" or "legal" (the optional Legal review step; NULL = review).
- The table gets the same tenant isolation policy as every other tenant table, including the M5 SYSTEM plane.

Re-runnable: a fresh database already has the table (the baseline 17aefc359dab creates every table from the models).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "f5b7d9e1a3c6"
down_revision = "e5f7a9c1d3b6"   # follows main's migrations (2026-12-22 merge)
branch_labels = None
depends_on = None

TABLE = "chat_outbox_events"


def _has_stage(bind) -> bool:
    return "review_stage" in {c["name"] for c in sa.inspect(bind).get_columns("chat_draft_decisions")}


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_stage(bind):
        with op.batch_alter_table("chat_draft_decisions") as t:
            t.add_column(sa.Column("review_stage", sa.String(10), nullable=True))
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False, index=True),
            sa.Column("event_id", sa.String(32), nullable=False),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("schema_version", sa.String(8), nullable=False),
            sa.Column("resource_ref", sa.String(60), nullable=False),
            sa.Column("actor_ref", sa.String(40), nullable=False),
            sa.Column("correlation_id", sa.String(64), nullable=True),
            sa.Column("resource_version", sa.Integer(), nullable=True),
            sa.Column("policy_decision_id", sa.String(64), nullable=True),
            sa.Column("outcome", sa.String(40), nullable=True),
            sa.Column("attributes", sa.JSON(), nullable=True),
            sa.Column("occurred_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("event_id", name="uq_chat_outbox_event_id"),
        )
        op.create_index("ix_chat_outbox_events_org_id", TABLE, ["organization_id", "id"])
    if bind.dialect.name != "postgresql":
        return
    import app.main  # noqa: F401  (registers every model)
    from app.core.privacy import rls
    from app.database import Base
    plan = [p for p in rls.policy_plan(Base.metadata, system=True) if p["table"] == TABLE]
    force = os.environ.get("HR_RLS_FORCE", "").lower() in ("1", "true", "yes")
    for stmt in rls.enable_sql(plan, force=force):
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE in set(sa.inspect(bind).get_table_names()):
        op.drop_table(TABLE)
    if _has_stage(bind):
        with op.batch_alter_table("chat_draft_decisions") as t:
            t.drop_column("review_stage")
