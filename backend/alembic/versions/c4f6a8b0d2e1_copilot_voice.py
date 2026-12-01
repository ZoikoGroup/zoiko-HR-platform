"""assistant: voice (M4) — whether a question was spoken, and the organization's voice switch

Revision ID: c4f6a8b0d2e1
Revises: d4a9b2c6e831
Create Date: 2026-11-30

- chat_turns.input_mode and copilot_events.input_mode: "voice" when the question was spoken, else "text" / empty.
  Nullable, no backfill: older turns were typed.
- controltype gets VOICE_KILL_SWITCH, so an organization's admin can turn voice off (Copilot controls).

No audio is stored anywhere: speech becomes text in the person's browser and only the text reaches the server.
"""
from alembic import op
import sqlalchemy as sa

revision = "c4f6a8b0d2e1"
down_revision = "d4a9b2c6e831"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # A fresh database already has these: the baseline migration (17aefc359dab) creates every table and enum from the
    # current models, so only an existing database needs them added.
    for table in ("chat_turns", "copilot_events"):
        if "input_mode" not in _columns(table):
            op.add_column(table, sa.Column("input_mode", sa.String(length=10), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE controltype ADD VALUE IF NOT EXISTS 'VOICE_KILL_SWITCH'")


def downgrade() -> None:
    # The enum value stays (PostgreSQL cannot drop one); an unused value is harmless.
    for table in ("chat_turns", "copilot_events"):
        if "input_mode" in _columns(table):
            op.drop_column(table, "input_mode")
