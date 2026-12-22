"""Careers page: the organization's own application form, and the answers each application was sent with.

Adds two nullable JSON columns; nothing existing changes. Skips a column that already exists (a database built from the models).

Revision ID: d8e2f4a6b1c3
Revises: c4a7e2d9b1f3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "d8e2f4a6b1c3"
down_revision = "c4a7e2d9b1f3"
branch_labels = None
depends_on = None


def _has(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return table in insp.get_table_names() and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has("careers_sites", "application_form"):
        op.add_column("careers_sites", sa.Column("application_form", sa.JSON(), nullable=True))
    if not _has("careers_applications", "answers"):
        op.add_column("careers_applications", sa.Column("answers", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has("careers_applications", "answers"):
        op.drop_column("careers_applications", "answers")
    if _has("careers_sites", "application_form"):
        op.drop_column("careers_sites", "application_form")
