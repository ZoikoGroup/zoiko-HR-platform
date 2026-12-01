"""row-level security: let an allow-listed cross-organization block through (M5, SYSTEM plane)

Revision ID: e7a1c3d5f9b2
Revises: c4f6a8b0d2e1
Create Date: 2026-12-01

Re-creates the `zhr_tenant_isolation` policy on every tenant table (core/privacy/rls.py) with one more way in:
`app.plane = 'SYSTEM'`, which the application sets only inside context.system_context() or for one statement marked
tenant_scope.unscoped_for_system(), both limited to allow-listed modules (sign-in by e-mail, schedulers, the assistant's
platform-wide knowledge). Everything else still sees only its own organization.

PostgreSQL only; a no-op on SQLite. Nothing changes for the application yet: it connects as the tables' owner, which
row-level security does not bind (see docs/privacy/rls_switch_runbook.md). FORCE is kept as the first RLS migration
decided it (HR_RLS_FORCE). Re-runnable: each policy is dropped and created again.
"""
import os
from typing import Sequence, Union

from alembic import op

revision: str = "e7a1c3d5f9b2"
down_revision: Union[str, Sequence[str], None] = "c4f6a8b0d2e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _apply(system: bool) -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    import app.main  # noqa: F401  (registers every model)
    from app.core.privacy import rls
    from app.database import Base
    existing = {r[0] for r in conn.exec_driver_sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    plan = [p for p in rls.policy_plan(Base.metadata, system=system) if p["table"] in existing]
    force = os.environ.get("HR_RLS_FORCE", "").lower() in ("1", "true", "yes")
    for stmt in rls.enable_sql(plan, force=force):
        op.execute(stmt)


def upgrade() -> None:
    _apply(system=True)


def downgrade() -> None:
    _apply(system=False)
