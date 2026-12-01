"""learning: a training program can be built around a course (learning_training_programs.course_id)

Assigning the course to someone puts them in the course's open programs, and adding someone to such a program enrolls
them in its course, so Courses, Enrollments, Training Programs and Assessments show the same assignment.

Revision ID: b7c4e2a91d05
Revises: 9a3d5f7b1c28
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c4e2a91d05"
down_revision = "9a3d5f7b1c28"
branch_labels = None
depends_on = None

TABLE = "learning_training_programs"


def _has_column(name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(c["name"] == name for c in insp.get_columns(TABLE))


def upgrade() -> None:
    if not _has_column("course_id"):
        op.add_column(TABLE, sa.Column("course_id", sa.Integer(), nullable=True))
        op.create_foreign_key("fk_learning_training_programs_course_id", TABLE, "learning_courses", ["course_id"], ["id"],
                              ondelete="SET NULL")
        op.create_index("ix_learning_training_programs_course_id", TABLE, ["course_id"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # tenant-safe key, like every reference between two organisation tables: a program links only its own org's course
        from app.core.privacy import rls
        major = int(bind.exec_driver_sql("SHOW server_version_num").scalar()) // 10000
        pairs = [{"child": TABLE, "column": "course_id", "parent": "learning_courses", "ondelete": "SET NULL"}]
        for stmt in rls.composite_fk_sql(pairs, pg_major=major):
            op.execute(stmt)


def downgrade() -> None:
    if _has_column("course_id"):
        op.drop_index("ix_learning_training_programs_course_id", table_name=TABLE)
        op.drop_constraint("fk_learning_training_programs_course_id", TABLE, type_="foreignkey")
        op.drop_column(TABLE, "course_id")
