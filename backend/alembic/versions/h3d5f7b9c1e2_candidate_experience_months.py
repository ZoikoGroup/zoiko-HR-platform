"""Candidates: experience in years and months ("6 months", "1 year 6 months").

Adds one nullable integer column; `experience` keeps the whole years. Skips it when it already exists (a database built from
the models).

Revision ID: h3d5f7b9c1e2
Revises: g2c4e6a8b0d1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "h3d5f7b9c1e2"
down_revision = "g2c4e6a8b0d1"
branch_labels = None
depends_on = None


def _has(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return table in insp.get_table_names() and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has("recruitment_candidates", "experience_months"):
        op.add_column("recruitment_candidates", sa.Column("experience_months", sa.Integer(), nullable=True))


def downgrade() -> None:
    if _has("recruitment_candidates", "experience_months"):
        op.drop_column("recruitment_candidates", "experience_months")
