"""candidate resume file (HR Admin BUG-12): keep the imported / uploaded CV with the candidate

Revision ID: d8f0b2c4e6a9
Revises: c7e9a1b3d5f7
"""
import sqlalchemy as sa
from alembic import op

revision = "d8f0b2c4e6a9"
down_revision = "c7e9a1b3d5f7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("recruitment_candidates") as t:
        t.add_column(sa.Column("resume_file_path", sa.String(500), nullable=True))
        t.add_column(sa.Column("resume_file_name", sa.String(255), nullable=True))
        t.add_column(sa.Column("resume_file_size", sa.Integer(), nullable=True))
        t.add_column(sa.Column("resume_mime_type", sa.String(120), nullable=True))


def downgrade():
    with op.batch_alter_table("recruitment_candidates") as t:
        t.drop_column("resume_mime_type")
        t.drop_column("resume_file_size")
        t.drop_column("resume_file_name")
        t.drop_column("resume_file_path")
