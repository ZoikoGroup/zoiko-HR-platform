"""Every tenant table gets an index leading with organization_id.

Nearly every query is scoped to one organization (app/core/privacy/tenant_scope.py adds `organization_id = :org` to each
SELECT), so a table without such an index is read in full for every organization's request. Production was stamped onto the
migration history rather than built by it, so tables that only came from the baseline (benefits, pay_grades,
salary_components, payroll_verifications, ...) or from a migration that created none (employee_compensations, allowances)
have no organization_id index there, whatever the models say.

This reads the live database, not the models: for each table with an organization_id column and no index (or primary key /
unique constraint) whose first column is organization_id, it creates ix_<table>_organization_id. On PostgreSQL the index is
built CONCURRENTLY, so a deploy never locks a large table against writes. Downgrade drops only the indexes this created.

Revision ID: 0c9a1e7d4b52
Revises: 5e551a0c7d21
"""
import zlib

from alembic import op
from sqlalchemy import inspect, text

revision = "0c9a1e7d4b52"
down_revision = "5e551a0c7d21"
branch_labels = None
depends_on = None

_MARK = "zhr:org-index"


def _index_name(table: str) -> str:
    name = f"ix_{table}_organization_id"
    return name if len(name) <= 63 else f"ix_{table[:44]}_org_{zlib.crc32(table.encode()) % 10**6}"


def _needs_index(insp, table: str) -> bool:
    cols = {c["name"] for c in insp.get_columns(table)}
    if "organization_id" not in cols:
        return False
    leading = []
    leading += [(ix.get("column_names") or [None])[0] for ix in insp.get_indexes(table)]
    leading += [(uc.get("column_names") or [None])[0] for uc in insp.get_unique_constraints(table)]
    pk = insp.get_pk_constraint(table) or {}
    leading.append((pk.get("constrained_columns") or [None])[0])
    return "organization_id" not in leading


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    todo = [t for t in sorted(insp.get_table_names()) if t != "alembic_version" and _needs_index(insp, t)]
    if not todo:
        return
    if bind.dialect.name == "postgresql":
        # CREATE INDEX CONCURRENTLY cannot run inside a transaction
        with op.get_context().autocommit_block():
            for t in todo:
                name = _index_name(t)
                bind.execute(text(f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "{name}" ON "{t}" (organization_id)'))
                bind.execute(text(f"COMMENT ON INDEX \"{name}\" IS '{_MARK}'"))
    else:
        for t in todo:
            op.create_index(_index_name(t), t, ["organization_id"], if_not_exists=True)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    rows = bind.execute(text(
        "SELECT c.relname FROM pg_class c JOIN pg_description d ON d.objoid = c.oid "
        "WHERE c.relkind = 'i' AND d.description = :mark"), {"mark": _MARK}).scalars().all()
    with op.get_context().autocommit_block():
        for name in rows:
            bind.execute(text(f'DROP INDEX CONCURRENTLY IF EXISTS "{name}"'))
