"""billing: discounts carry a real value (percent or amount) and the Stripe coupon that applies it

Revision ID: b4d6f8a0c2e5
Revises: a3c5e7f9b1d4
Create Date: 2026-12-11

A discount record used to hold only a campaign id, approver and dates: nothing reduced what the customer paid.
These columns hold what the discount takes off and where it was applied in Stripe. Existing rows keep no value
(discount_type NULL) and are left alone: they are shown as "No value set" until a Super Admin edits them.

Re-runnable: a column that already exists (a fresh database built from the models) is skipped.
"""
import sqlalchemy as sa
from alembic import op

revision = "b4d6f8a0c2e5"
down_revision = "a3c5e7f9b1d4"
branch_labels = None
depends_on = None

TABLE = "billing_discounts"
COLUMNS = (
    sa.Column("discount_type", sa.String(10), nullable=True),
    sa.Column("percent_off", sa.Numeric(5, 2), nullable=True),
    sa.Column("amount_off_cents", sa.Integer(), nullable=True),
    sa.Column("stripe_coupon_id", sa.String(255), nullable=True),
    sa.Column("applied_subscription_id", sa.String(255), nullable=True),
    sa.Column("applied_at", sa.DateTime(), nullable=True),
    sa.Column("apply_error", sa.Text(), nullable=True),
    sa.Column("updated_at", sa.DateTime(), nullable=True),
)


def _existing():
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade():
    have = _existing()
    for column in COLUMNS:
        if column.name not in have:
            op.add_column(TABLE, column.copy())


def downgrade():
    have = _existing()
    for column in reversed(COLUMNS):
        if column.name in have:
            op.drop_column(TABLE, column.name)
