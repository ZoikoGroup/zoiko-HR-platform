"""The organisation's own employment type on employees, offers and new hires.

Adds one nullable column to three tables; nothing existing changes. Skips a column that already exists (a database built from
the models). The types themselves live in the Company Profile and are set up at start-up (hr/employment_types.py).

Revision ID: m8c0e2a4b6d7
Revises: l7b9d1f3e5a6
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "m8c0e2a4b6d7"
down_revision = "l7b9d1f3e5a6"
branch_labels = None
depends_on = None

TABLES = ("employees", "recruitment_offers", "onboarding_new_hires")
COLUMN = "employment_type_key"


def _has(table: str) -> bool:
    return COLUMN in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in TABLES:
        if not _has(table):
            op.add_column(table, sa.Column(COLUMN, sa.String(64), nullable=True))


def downgrade() -> None:
    for table in reversed(TABLES):
        if _has(table):
            op.drop_column(table, COLUMN)
