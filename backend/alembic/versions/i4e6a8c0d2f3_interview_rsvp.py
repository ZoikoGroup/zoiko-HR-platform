"""Interviews: the candidate's answer to the invitation (accepted / maybe / declined).

Adds three nullable columns and an index on the link token. Skips what already exists (a database built from the models).

Revision ID: i4e6a8c0d2f3
Revises: h3d5f7b9c1e2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "i4e6a8c0d2f3"
down_revision = "h3d5f7b9c1e2"
branch_labels = None
depends_on = None

TABLE, INDEX = "recruitment_interviews", "ix_recruitment_interviews_rsvp_token"
COLUMNS = {"rsvp_token": sa.String(64), "rsvp_status": sa.String(20), "rsvp_at": sa.DateTime()}


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if TABLE not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns(TABLE)}
    for name, kind in COLUMNS.items():
        if name not in have:
            op.add_column(TABLE, sa.Column(name, kind, nullable=True))
    if INDEX not in {i["name"] for i in insp.get_indexes(TABLE)}:
        op.create_index(INDEX, TABLE, ["rsvp_token"], unique=True)


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if INDEX in {i["name"] for i in insp.get_indexes(TABLE)}:
        op.drop_index(INDEX, table_name=TABLE)
    have = {c["name"] for c in insp.get_columns(TABLE)}
    for name in COLUMNS:
        if name in have:
            op.drop_column(TABLE, name)
