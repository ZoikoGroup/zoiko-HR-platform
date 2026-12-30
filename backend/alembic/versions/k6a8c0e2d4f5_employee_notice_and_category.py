"""employee notice period and employee category (engagement profile), used first when someone leaves

Revision ID: k6a8c0e2d4f5
Revises: j5f7b9d1e3a4
"""
import sqlalchemy as sa
from alembic import op

revision = "k6a8c0e2d4f5"
down_revision = "j5f7b9d1e3a4"
branch_labels = None
depends_on = None

COLUMNS = (("engagement_profile_slug", sa.String(60)), ("notice_period_value", sa.Integer()), ("notice_period_unit", sa.String(20)))


def _existing() -> set:
    # a fresh database builds employees from the current model in an earlier revision
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("employees")}


def upgrade():
    have = _existing()
    for name, kind in COLUMNS:
        if name not in have:
            op.add_column("employees", sa.Column(name, kind, nullable=True))


def downgrade():
    have = _existing()
    with op.batch_alter_table("employees") as t:
        for name, _kind in reversed(COLUMNS):
            if name in have:
                t.drop_column(name)
