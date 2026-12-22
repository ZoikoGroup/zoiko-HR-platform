"""Offer letters: what HR types on an offer for the spots of the organisation's own letter that no detail fills.

Adds one nullable JSON column; nothing existing changes. Skips it when it already exists (a database built from the models).

Revision ID: e5f7a9c1d3b6
Revises: d8e2f4a6b1c3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "e5f7a9c1d3b6"
down_revision = "d8e2f4a6b1c3"
branch_labels = None
depends_on = None


def _has(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return table in insp.get_table_names() and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has("recruitment_offers", "letter_values"):
        op.add_column("recruitment_offers", sa.Column("letter_values", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has("recruitment_offers", "letter_values"):
        op.drop_column("recruitment_offers", "letter_values")
