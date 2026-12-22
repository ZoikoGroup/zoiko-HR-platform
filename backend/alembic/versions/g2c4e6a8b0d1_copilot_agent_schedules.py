"""assistant: scheduled reminders, escalations and approval chasing (chat_agent_schedules)

Revision ID: g2c4e6a8b0d1
Revises: f5b7d9e1a3c6
Create Date: 2026-12-22

- chat_agent_schedules: per organization and follow-up task (send_reminders | escalate_delays | chase_approvals), on or
  off, the local hour, weekdays only or every day, the admin it runs as, and how the last run went.
- The table gets the same tenant isolation policy as every other tenant table, including the M5 SYSTEM plane.

Re-runnable: a fresh database already has the table (the baseline 17aefc359dab creates every table from the models).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "g2c4e6a8b0d1"
down_revision = "f5b7d9e1a3c6"
branch_labels = None
depends_on = None

TABLE = "chat_agent_schedules"


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True, index=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False, index=True),
            sa.Column("goal_id", sa.String(40), nullable=False),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("run_hour", sa.Integer(), nullable=False, server_default="9"),
            sa.Column("weekdays_only", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("run_as_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True),
            sa.Column("last_run_on", sa.Date(), nullable=True),
            sa.Column("last_plan_id", sa.Integer(), sa.ForeignKey("chat_agent_plans.id", ondelete="SET NULL"), nullable=True),
            sa.Column("last_outcome", sa.String(300), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
            sa.UniqueConstraint("organization_id", "goal_id", name="uq_chat_agent_schedule_goal"),
        )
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
