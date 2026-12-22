"""auth sessions and per-account sign-in throttling (audit 2026-12-17)

auth_sessions: one row per sign-in; its id is in the access and refresh tokens (`sid`), so logout and reuse of a spent
refresh token end both at once (app/core/privacy/sessions.py).
auth_throttles: failed sign-in and code attempts counted per account, not only per IP (app/core/privacy/throttle.py).

Revision ID: 5e551a0c7d21
Revises: f1a2b3c4d5e6
"""
import sqlalchemy as sa
from alembic import op

revision = "5e551a0c7d21"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def _tables() -> set:
    # a fresh database builds these from the current models in the baseline revision
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade():
    tables = _tables()
    if "auth_sessions" not in tables:
        op.create_table(
            "auth_sessions",
            sa.Column("id", sa.String(43), primary_key=True),
            sa.Column("employee_id", sa.Integer(), sa.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False),
            sa.Column("refresh_jti", sa.String(43), nullable=False),
            sa.Column("previous_refresh_jti", sa.String(43), nullable=True),
            sa.Column("rotated_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("last_used_at", sa.DateTime(), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("revoke_reason", sa.String(40), nullable=True),
            sa.Column("ip_address", sa.String(64), nullable=True),
            sa.Column("user_agent", sa.String(255), nullable=True),
        )
        op.create_index("ix_auth_sessions_employee_id", "auth_sessions", ["employee_id"])
        op.create_index("ix_auth_sessions_revoked_at", "auth_sessions", ["revoked_at"])
    if "auth_throttles" not in tables:
        op.create_table(
            "auth_throttles",
            sa.Column("key", sa.String(80), primary_key=True),
            sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("window_started_at", sa.DateTime(), nullable=False),
            sa.Column("locked_until", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )


def downgrade():
    tables = _tables()
    if "auth_throttles" in tables:
        op.drop_table("auth_throttles")
    if "auth_sessions" in tables:
        op.drop_index("ix_auth_sessions_revoked_at", table_name="auth_sessions")
        op.drop_index("ix_auth_sessions_employee_id", table_name="auth_sessions")
        op.drop_table("auth_sessions")
