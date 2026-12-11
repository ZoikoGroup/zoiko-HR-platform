"""assistant: M6 workflow agent - plans and their steps; the agent is off by default

Revision ID: b4d6f8a0c2e5
Revises: a3c5e7f9b1d4
Create Date: 2026-12-07

- chat_agent_plans, chat_agent_steps: a plan built from the record, confirmed by a person, run step by step through the
  product's own services. References and reason codes only; no document text.
- controltype gets AGENT_ENABLED (the organization lets the Copilot run confirmed steps; no row = off). The existing
  ACTION_KILL_SWITCH stops it.
- Each new table gets the same tenant isolation policy as every other tenant table, including the M5 SYSTEM plane.

Re-runnable: a fresh database already has the tables (the baseline 17aefc359dab creates every table from the models).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "b4d6f8a0c2e5"
down_revision = "a3c5e7f9b1d4"
branch_labels = None
depends_on = None

PLANS, STEPS = "chat_agent_plans", "chat_agent_steps"
TABLES = (PLANS, STEPS)


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False, index=True)


def _create(existing: set) -> None:
    if PLANS not in existing:
        op.create_table(
            PLANS,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            _org(),
            sa.Column("goal_id", sa.String(40), nullable=False),
            sa.Column("goal_version", sa.String(20), nullable=False),
            sa.Column("subject_type", sa.String(30), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("requester_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=False, index=True),
            sa.Column("turn_id", sa.Integer(), nullable=True),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("snapshot_hash", sa.String(64), nullable=False),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column("row_version", sa.Integer(), nullable=False),
            sa.Column("idempotency_key", sa.String(100), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(), nullable=True),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("stop_code", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=True),
            sa.UniqueConstraint("organization_id", "requester_id", "idempotency_key", name="uq_chat_agent_plan_idempotency"),
        )
        op.create_index("ix_chat_agent_plans_org_state", PLANS, ["organization_id", "state"])
    if STEPS not in existing:
        op.create_table(
            STEPS,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            _org(),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("chat_agent_plans.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("step_id", sa.String(40), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("state", sa.String(16), nullable=False),
            sa.Column("selected", sa.Boolean(), nullable=False),
            sa.Column("outward_confirmed_at", sa.DateTime(), nullable=True),
            sa.Column("detail", sa.String(300), nullable=True),
            sa.Column("result", sa.JSON(), nullable=True),
            sa.Column("failure_code", sa.String(40), nullable=True),
            sa.Column("failure_message", sa.String(500), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("plan_id", "step_id", name="uq_chat_agent_step"),
        )


def upgrade() -> None:
    bind = op.get_bind()
    _create(set(sa.inspect(bind).get_table_names()))
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'AGENT_ENABLED'")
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
    for t in (STEPS, PLANS):
        if t in existing:
            op.drop_table(t)
    if bind.dialect.name == "postgresql":
        # PostgreSQL cannot drop an enum value; remove the rows so nothing refers to the newer switch
        op.execute("DELETE FROM chat_operational_controls WHERE control_type::text = 'AGENT_ENABLED'")
