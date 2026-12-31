"""Offer letters: this offer's own edits of the letter, and its own signature and signatory.

Adds one nullable JSON column; nothing existing changes. Skips it when it already exists (a database built from the models).

Revision ID: l7b9d1f3e5a6
Revises: k6a8c0e2d4f5
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "l7b9d1f3e5a6"
down_revision = "k6a8c0e2d4f5"
branch_labels = None
depends_on = None


def _has(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return table in insp.get_table_names() and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has("recruitment_offers", "letter_edit"):
        op.add_column("recruitment_offers", sa.Column("letter_edit", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has("recruitment_offers", "letter_edit"):
        op.drop_column("recruitment_offers", "letter_edit")
