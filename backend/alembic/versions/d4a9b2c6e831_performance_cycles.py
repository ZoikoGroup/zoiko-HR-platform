"""performance: review cycles (performance_cycles) and the cycle each appraisal belongs to

Revision ID: d4a9b2c6e831
Revises: c8d2f5a7e319
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "d4a9b2c6e831"
down_revision = "c8d2f5a7e319"
branch_labels = None
depends_on = None

TABLE = "performance_cycles"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if TABLE not in insp.get_table_names():
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=50), nullable=False),
            sa.Column("kind", sa.String(length=20), nullable=False, server_default="annual"),
            sa.Column("period_start", sa.Date(), nullable=True),
            sa.Column("period_end", sa.Date(), nullable=True),
            sa.Column("self_review_due", sa.Date(), nullable=True),
            sa.Column("manager_review_due", sa.Date(), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=True),
            sa.Column("closed_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_performance_cycles_id", TABLE, ["id"])
        op.create_index("ix_performance_cycles_organization_id", TABLE, ["organization_id"])
    cols = {c["name"] for c in sa.inspect(bind).get_columns("performance_appraisals")}
    if "cycle_id" not in cols:
        op.add_column("performance_appraisals", sa.Column("cycle_id", sa.Integer(), nullable=True))
        op.create_foreign_key("fk_performance_appraisals_cycle_id", "performance_appraisals", TABLE, ["cycle_id"], ["id"],
                              ondelete="SET NULL")
        op.create_index("ix_performance_appraisals_cycle_id", "performance_appraisals", ["cycle_id"])
    if bind.dialect.name == "postgresql":
        from app.core.privacy import rls
        for stmt in rls.enable_sql([{"table": TABLE, "using": rls.TENANT_EXPR}]):
            op.execute(stmt)
        major = int(bind.exec_driver_sql("SHOW server_version_num").scalar()) // 10000
        pairs = [{"child": "performance_appraisals", "column": "cycle_id", "parent": TABLE, "ondelete": "SET NULL"}]
        for stmt in rls.composite_fk_sql(pairs, pg_major=major):
            op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("performance_appraisals")}
    if "cycle_id" in cols:
        if bind.dialect.name == "postgresql":
            from app.core.privacy import rls
            for stmt in rls.composite_fk_drop_sql([{"child": "performance_appraisals", "column": "cycle_id", "parent": TABLE}]):
                op.execute(stmt)
        op.drop_index("ix_performance_appraisals_cycle_id", table_name="performance_appraisals")
        op.drop_constraint("fk_performance_appraisals_cycle_id", "performance_appraisals", type_="foreignkey")
        op.drop_column("performance_appraisals", "cycle_id")
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
