"""offer notice period (HR Admin BUG-17): the notice period printed on the offer letter

Revision ID: e3a5c7d9f1b2
Revises: d8f0b2c4e6a9
"""
import sqlalchemy as sa
from alembic import op

revision = "e3a5c7d9f1b2"
down_revision = "d8f0b2c4e6a9"
branch_labels = None
depends_on = None


def _has_column() -> bool:
    # a fresh database builds recruitment_offers from the current model in an earlier revision
    return "notice_period_days" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("recruitment_offers")}


def upgrade():
    if not _has_column():
        with op.batch_alter_table("recruitment_offers") as t:
            t.add_column(sa.Column("notice_period_days", sa.Integer(), nullable=True))


def downgrade():
    if _has_column():
        with op.batch_alter_table("recruitment_offers") as t:
            t.drop_column("notice_period_days")
