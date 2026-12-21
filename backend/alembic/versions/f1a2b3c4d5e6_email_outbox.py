"""email_outbox: durable outgoing mail (sent by the email worker and the leader's sweep, retried with backoff)

Revision ID: f1a2b3c4d5e6
Revises: e3a5c7d9f1b2

Idempotent and reversible: a database built by create_all already has the table.
"""
import sqlalchemy as sa
from alembic import op

revision = "f1a2b3c4d5e6"
down_revision = "e3a5c7d9f1b2"
branch_labels = None
depends_on = None

_TABLE = "email_outbox"


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table(_TABLE)


def _indexes() -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(_TABLE)}


def upgrade():
    if not _has_table():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("org_id", sa.Integer(), nullable=True),
            sa.Column("to_address", sa.String(320), nullable=False),
            sa.Column("envelope_from", sa.String(320), nullable=False),
            sa.Column("subject", sa.String(500), nullable=True),
            sa.Column("template_name", sa.String(255), nullable=True),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("log_context", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("last_error", sa.String(500), nullable=True),
            sa.Column("next_attempt_at", sa.DateTime(), nullable=False),
            sa.Column("claimed_at", sa.DateTime(), nullable=True),
            sa.Column("claimed_by", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("sent_at", sa.DateTime(), nullable=True),
        )
    existing = _indexes()
    if "ix_email_outbox_org_id" not in existing:
        op.create_index("ix_email_outbox_org_id", _TABLE, ["org_id"])
    if "ix_email_outbox_status_next_attempt_at" not in existing:
        op.create_index("ix_email_outbox_status_next_attempt_at", _TABLE, ["status", "next_attempt_at"])


def downgrade():
    if _has_table():
        op.drop_table(_TABLE)
