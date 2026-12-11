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


_COLUMNS = (
    ("resume_file_path", lambda: sa.String(500)),
    ("resume_file_name", lambda: sa.String(255)),
    ("resume_file_size", lambda: sa.Integer()),
    ("resume_mime_type", lambda: sa.String(120)),
)


def _existing():
    # a fresh database builds recruitment_candidates from the current model in an earlier revision, so the
    # columns may already be there: add only the missing ones (and drop only the present ones)
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("recruitment_candidates")}


def upgrade():
    have = _existing()
    missing = [(n, t) for n, t in _COLUMNS if n not in have]
    if not missing:
        return
    with op.batch_alter_table("recruitment_candidates") as t:
        for name, type_ in missing:
            t.add_column(sa.Column(name, type_(), nullable=True))


def downgrade():
    have = _existing()
    present = [n for n, _ in reversed(_COLUMNS) if n in have]
    if not present:
        return
    with op.batch_alter_table("recruitment_candidates") as t:
        for name in present:
            t.drop_column(name)
