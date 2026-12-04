"""assistant: D10 voice - speech input and read aloud are each switched on by the organization (default off)

Revision ID: f2b4d6e8a0c3
Revises: e7a1c3d5f9b2
Create Date: 2026-12-02

- controltype gets VOICE_INPUT_ENABLED and VOICE_PLAYBACK_ENABLED. With no row, the mode is off: every organization
  starts with voice off, as the Engineering Directive (D10(c)) requires. The existing voice switch still turns both off.
- Earlier yes/no voice consents (voice_consent_changed audit events) stay as history; they do not count as an
  acknowledgment of the new notices, so everyone is asked again.

No audio is stored anywhere.
"""
from alembic import op

revision = "f2b4d6e8a0c3"
down_revision = "e7a1c3d5f9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A fresh database already has these values (the baseline creates enums from the current models); ADD VALUE IF NOT
    # EXISTS keeps this safe there and on a database that already ran it.
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'VOICE_INPUT_ENABLED'")
            op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'VOICE_PLAYBACK_ENABLED'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value; remove the rows so nothing refers to the newer switches.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DELETE FROM chat_operational_controls "
                   "WHERE control_type::text IN ('VOICE_INPUT_ENABLED', 'VOICE_PLAYBACK_ENABLED')")
