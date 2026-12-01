"""M5 step 2 (core/privacy/db_tenant.py): what each request context tells PostgreSQL, and what the audit counts as
'row-level security would refuse'. The PostgreSQL proof is tests/privacy/test_rls_postgres.py (test_m5_*)."""
import app.main  # noqa: F401
from app.core.privacy import context as ctx, db_tenant


def _c(plane, tenant=None):
    return ctx.Ctx(plane=plane, tenant_id=tenant, actor_id=1, correlation_id="x")


def test_each_context_sets_the_organization_and_plane():
    assert db_tenant.settings_for(None) == ("", "")
    assert db_tenant.settings_for(_c(ctx.TENANT, 7)) == ("7", "TENANT")
    assert db_tenant.settings_for(_c(ctx.PLATFORM, 7)) == ("", "SYSTEM")        # the platform reads across organizations
    assert db_tenant.settings_for(_c("ANONYMOUS")) == ("", "ANONYMOUS")


def test_the_audit_flags_tenant_data_without_an_organization():
    assert db_tenant.would_refuse({"employees"}, _c(ctx.TENANT, 3)) == []
    assert db_tenant.would_refuse({"employees"}, _c("ANONYMOUS")) == ["employees"]        # e.g. sign-in by e-mail
    assert db_tenant.would_refuse({"employees"}, None) == ["employees"]                  # e.g. a scheduler
    assert db_tenant.would_refuse({"employees"}, _c(ctx.PLATFORM)) == []                 # platform: across organizations


def test_no_context_reads_nothing_not_even_organizations():
    assert db_tenant.would_refuse({"organizations"}, _c(ctx.PLATFORM)) == []
    assert db_tenant.would_refuse({"organizations"}, None) == ["organizations"]


def test_sqlite_sessions_are_untouched(monkeypatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    s = Session(create_engine("sqlite://"))
    token = ctx.set_context(ctx.TENANT, 5, 1)
    try:
        assert s.execute(text("SELECT 1")).scalar() == 1                 # no set_config on a database without it
    finally:
        ctx.reset_context(token)
        s.close()
