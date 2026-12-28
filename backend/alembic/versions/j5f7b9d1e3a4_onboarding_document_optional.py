"""Onboarding documents: optional requests ("if applicable" in the offer letter), which never hold up onboarding.

Adds one column. Skips it when it exists (a database built from the models).

Revision ID: j5f7b9d1e3a4
Revises: i4e6a8c0d2f3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "j5f7b9d1e3a4"
down_revision = "i4e6a8c0d2f3"
branch_labels = None
depends_on = None

TABLE, COLUMN = "onboarding_documents", "optional"


def _has() -> bool:
    insp = inspect(op.get_bind())
    return TABLE not in insp.get_table_names() or COLUMN in {c["name"] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if not _has():
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if TABLE in insp.get_table_names() and COLUMN in {c["name"] for c in insp.get_columns(TABLE)}:
        op.drop_column(TABLE, COLUMN)
