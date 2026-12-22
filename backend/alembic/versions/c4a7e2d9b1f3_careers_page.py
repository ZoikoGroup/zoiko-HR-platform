"""Careers page: one public page per organization, a public posting per requisition, and the applications it brings in.

New tables only; nothing existing is changed. Skips a table that already exists (a database built from the models).

Revision ID: c4a7e2d9b1f3
Revises: 0c9a1e7d4b52
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "c4a7e2d9b1f3"
down_revision = "0c9a1e7d4b52"
branch_labels = None
depends_on = None


def _has(table: str) -> bool:
    return table in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has("careers_sites"):
        op.create_table(
            "careers_sites",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("slug", sa.String(60), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("headline", sa.String(200), nullable=True),
            sa.Column("intro", sa.Text(), nullable=True),
            sa.Column("privacy_url", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
        )
        op.create_index("ix_careers_sites_id", "careers_sites", ["id"])
        op.create_index("ix_careers_sites_organization_id", "careers_sites", ["organization_id"], unique=True)
        op.create_index("ix_careers_sites_slug", "careers_sites", ["slug"], unique=True)

    if not _has("careers_postings"):
        op.create_table(
            "careers_postings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("requisition_id", sa.Integer(), sa.ForeignKey("recruitment_requisitions.id"), nullable=False),
            sa.Column("slug", sa.String(120), nullable=False),
            sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("location", sa.String(150), nullable=True),
            sa.Column("work_mode", sa.String(20), nullable=True),
            sa.Column("range_min", sa.Numeric(14, 2), nullable=True),
            sa.Column("range_max", sa.Numeric(14, 2), nullable=True),
            sa.Column("range_currency", sa.String(3), nullable=True),
            sa.Column("range_period", sa.String(10), nullable=True),
            sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
            sa.UniqueConstraint("organization_id", "slug", name="uq_careers_posting_org_slug"),
        )
        op.create_index("ix_careers_postings_id", "careers_postings", ["id"])
        op.create_index("ix_careers_postings_organization_id", "careers_postings", ["organization_id"])
        op.create_index("ix_careers_postings_requisition_id", "careers_postings", ["requisition_id"], unique=True)

    if not _has("careers_applications"):
        op.create_table(
            "careers_applications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("posting_id", sa.Integer(), sa.ForeignKey("careers_postings.id"), nullable=True),
            sa.Column("requisition_id", sa.Integer(), sa.ForeignKey("recruitment_requisitions.id"), nullable=True),
            sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("recruitment_candidates.id", ondelete="SET NULL"), nullable=True),
            sa.Column("name", sa.String(150), nullable=False),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("phone", sa.String(50), nullable=True),
            sa.Column("resume_file_name", sa.String(255), nullable=True),
            sa.Column("repeat", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("consent_at", sa.DateTime(), nullable=False),
            sa.Column("privacy_url", sa.String(500), nullable=True),
            sa.Column("source", sa.String(100), nullable=True),
            sa.Column("ip_address", sa.String(64), nullable=True),
            sa.Column("user_agent", sa.String(400), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        )
        for col in ("id", "organization_id", "posting_id", "requisition_id", "candidate_id"):
            op.create_index(f"ix_careers_applications_{col}", "careers_applications", [col])


def downgrade() -> None:
    for table in ("careers_applications", "careers_postings", "careers_sites"):
        if _has(table):
            op.drop_table(table)
