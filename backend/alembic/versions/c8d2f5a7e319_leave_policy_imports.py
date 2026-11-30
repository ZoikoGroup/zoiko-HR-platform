"""leave policy: uploaded handbooks read by AI (leave_policy_imports), per-type rules and organisation-wide leave rules

Revision ID: c8d2f5a7e319
Revises: b7c4e2a91d05
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "c8d2f5a7e319"
down_revision = "b7c4e2a91d05"
branch_labels = None
depends_on = None

TABLE = "leave_policy_imports"


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("content_type", sa.String(length=120), nullable=True),
            sa.Column("size_bytes", sa.Integer(), nullable=True),
            sa.Column("file_data", sa.LargeBinary(), nullable=True),
            sa.Column("text_chars", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
            sa.Column("draft", sa.JSON(), nullable=True),
            sa.Column("applied", sa.JSON(), nullable=True),
            sa.Column("ai_model", sa.String(length=80), nullable=True),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("applied_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=True),
            sa.Column("applied_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_leave_policy_imports_id", TABLE, ["id"])
        op.create_index("ix_leave_policy_imports_organization_id", TABLE, ["organization_id"])
        if bind.dialect.name == "postgresql":
            # the same isolation policy as every organisation table
            from app.core.privacy import rls
            for stmt in rls.enable_sql([{"table": TABLE, "using": rls.TENANT_EXPR}]):
                op.execute(stmt)
    if "rules" not in _columns("leave_type_configs"):
        op.add_column("leave_type_configs", sa.Column("rules", sa.JSON(), nullable=True))
    if "policy_rules" not in _columns("leave_settings"):
        op.add_column("leave_settings", sa.Column("policy_rules", sa.JSON(), nullable=True))


def downgrade() -> None:
    if "policy_rules" in _columns("leave_settings"):
        op.drop_column("leave_settings", "policy_rules")
    if "rules" in _columns("leave_type_configs"):
        op.drop_column("leave_type_configs", "rules")
    if TABLE in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table(TABLE)
