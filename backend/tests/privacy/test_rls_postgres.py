"""PostgreSQL role and row-level-security proof (ZHR-PRIV-001 C02, C03, C04, A02; T14).

Needs a real PostgreSQL with a superuser:   HR_PRIVACY_PG_ADMIN_URL=postgresql://postgres@localhost:5432/postgres
(the CI job `privacy-boundary` provides one). Skipped when the variable is not set. Every run creates and drops its own database
and its own roles' memberships; it never touches an existing database.
"""
import os
import uuid
from datetime import date

import pytest

ADMIN_URL = os.environ.get("HR_PRIVACY_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="HR_PRIVACY_PG_ADMIN_URL is not set (needs a PostgreSQL superuser)")

PW = {"migrator": "m1", "tenant": "t1", "platform": "p1", "jobs": "j1", "bi": "b1"}
ROLES = ["zhr_migrator", "zhr_app_tenant", "zhr_app_platform", "zhr_jobs", "zhr_bi_readonly"]


def _url(role, pw, db):
    from sqlalchemy.engine import make_url
    u = make_url(ADMIN_URL)
    return u.set(username=role, password=pw, database=db)


@pytest.fixture(scope="module")
def pg():
    from sqlalchemy import create_engine, text
    import app.main  # noqa: F401  (registers every model)
    from app.core.privacy import rls
    from app.database import Base

    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    db = "zhr_priv_" + uuid.uuid4().hex[:8]
    engines = []
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{db}"'))
    from sqlalchemy.engine import make_url
    su = create_engine(make_url(ADMIN_URL).set(database=db), isolation_level="AUTOCOMMIT")
    try:
        with su.connect() as c:
            try:
                c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            except Exception:
                # a server without pgvector (a local dev install): the one embedding column is created as TEXT instead; nothing
                # here depends on it
                from pgvector.sqlalchemy import Vector
                from sqlalchemy.ext.compiler import compiles

                @compiles(Vector, "postgresql")
                def _vector_as_text(type_, compiler, **kw):
                    return "TEXT"
            pass
        # the real role script, run by psql with test passwords
        import shutil, subprocess
        psql = os.environ.get("HR_PRIVACY_PSQL") or shutil.which("psql") or "C:/Program Files/PostgreSQL/17/bin/psql.exe"
        if not os.path.exists(psql) and not shutil.which(psql):
            pytest.skip("psql is not available to run scripts/privacy_db_roles.sql")
        script = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "privacy_db_roles.sql")
        done = subprocess.run([psql, str(make_url(ADMIN_URL).set(database=db).render_as_string(hide_password=False)), "-v", "ON_ERROR_STOP=1",
                               "-v", f"migrator_pw='{PW['migrator']}'", "-v", f"tenant_pw='{PW['tenant']}'", "-v", f"platform_pw='{PW['platform']}'",
                               "-v", f"jobs_pw='{PW['jobs']}'", "-v", f"bi_pw='{PW['bi']}'", "-f", script], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        with su.connect() as c:
            c.execute(text(f'GRANT CONNECT ON DATABASE "{db}" TO zhr_migrator, zhr_app_tenant, zhr_app_platform, zhr_jobs, zhr_bi_readonly'))
            c.execute(text("GRANT ALL ON SCHEMA public TO zhr_migrator"))
            c.execute(text("ALTER SCHEMA public OWNER TO zhr_migrator"))

        mig = create_engine(_url("zhr_migrator", PW["migrator"], db))
        engines.append(mig)
        Base.metadata.create_all(mig)
        plan = rls.policy_plan(Base.metadata)
        with mig.begin() as conn:
            for s in rls.enable_sql(plan) + rls.grants_sql(plan, Base.metadata):
                conn.exec_driver_sql(s)
            major = int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000
            for s in rls.composite_fk_sql(rls.tenant_fk_pairs(Base.metadata), pg_major=major):
                conn.exec_driver_sql(s)
        tenant = create_engine(_url("zhr_app_tenant", PW["tenant"], db))
        platform = create_engine(_url("zhr_app_platform", PW["platform"], db))
        bi = create_engine(_url("zhr_bi_readonly", PW["bi"], db))
        jobs = create_engine(_url("zhr_jobs", PW["jobs"], db))
        engines.extend((tenant, platform, bi, jobs))
        yield {"db": db, "plan": plan, "mig": mig, "tenant": tenant,
               "platform": platform, "bi": bi, "jobs": jobs,
               "rls": rls, "Base": Base}
    finally:
        # Close the role-specific pools before dropping the temporary database.
        # DROP DATABASE ... WITH (FORCE) otherwise terminates live connections
        # and produces misleading FATAL messages in CI service logs.
        for engine in engines:
            engine.dispose()
        su.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="module")
def seeded(pg):
    """Two synthetic tenants with people, written by the OWNER (policies are ENABLEd, not FORCEd, so the owner is not bound)."""
    from sqlalchemy.orm import sessionmaker
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
    from app.modules.hr.models import EmployeeProfile, Organization, OrganizationStatus
    s = sessionmaker(bind=pg["mig"], expire_on_commit=False)()
    s.add_all([Organization(id=1, name="TENANT-A", organization_name="TENANT-A", status=OrganizationStatus.ACTIVE),
               Organization(id=2, name="TENANT-B", organization_name="TENANT-B", status=OrganizationStatus.ACTIVE)])
    s.commit()
    def emp(email, org, role=UserRole.EMPLOYEE):
        e = Employee(email=email, hashed_password="x", employee_code="C" + email[:2].upper(), role=role, first_name="Syn", last_name="Thetic", job_title="t",
                     employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=org)
        s.add(e); s.commit(); return e
    a1, a2, b1 = emp("a1@tenant-a.example.com", 1), emp("a2@tenant-a.example.com", 1), emp("b1@tenant-b.example.com", 2)
    s.add_all([EmployeeProfile(employee_id=a1.id, organization_id=1, bank_account="CANARY-IBAN-A"), EmployeeProfile(employee_id=b1.id, organization_id=2, bank_account="CANARY-IBAN-B")])
    s.commit()
    s.close()
    return {"a1": a1.id, "b1": b1.id}


def _rows(engine, sql, tenant=None, plane=None):
    from sqlalchemy import text
    with engine.begin() as conn:
        if tenant is not None:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        if plane is not None:
            conn.execute(text("SELECT set_config('app.plane', :p, true)"), {"p": plane})
        return conn.execute(text(sql)).fetchall()


def test_no_role_is_superuser_or_bypasses_rls_and_only_the_migrator_owns_tables(pg):
    from sqlalchemy import text
    with pg["mig"].connect() as c:
        rows = c.execute(text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = ANY(:r)"), {"r": ROLES}).fetchall()
        assert {r[0] for r in rows} == set(ROLES)
        assert all(not r[1] and not r[2] for r in rows), rows
        owners = {r[0] for r in c.execute(text("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'")).fetchall()}
        assert owners == {"zhr_migrator"}, owners
        sec = {r[0] for r in c.execute(text("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity")).fetchall()}
    assert {p["table"] for p in pg["plan"]} <= sec, "every tenant table has row-level security enabled"


def test_every_tenant_table_has_the_isolation_policy_and_every_tenant_table_is_in_the_plan(pg):
    from sqlalchemy import text
    from app.core.privacy import classification as cls
    with pg["mig"].connect() as c:
        with_policy = {r[0] for r in c.execute(text("SELECT tablename FROM pg_policies WHERE policyname = 'zhr_tenant_isolation'")).fetchall()}
    wanted = {t.name for t in cls.tenant_data_tables(pg["Base"].metadata)}
    assert wanted <= with_policy, sorted(wanted - with_policy)


def test_owner_scoped_template_tables_do_not_recurse_through_self_foreign_keys(pg):
    """Template variants and clauses have self-referencing version links and owner_organization_id scope."""
    assert _rows(pg["tenant"], "SELECT count(*) FROM template_variants", tenant=1) == [(0,)]
    assert _rows(pg["tenant"], "SELECT count(*) FROM template_clauses", tenant=1) == [(0,)]


def test_T14_the_tenant_role_sees_only_its_own_tenant_and_nothing_without_a_tenant(pg, seeded):
    own = _rows(pg["tenant"], "SELECT email FROM employees ORDER BY email", tenant=1)
    assert [r[0] for r in own] == ["a1@tenant-a.example.com", "a2@tenant-a.example.com"]
    other = _rows(pg["tenant"], "SELECT email FROM employees", tenant=2)
    assert [r[0] for r in other] == ["b1@tenant-b.example.com"]
    assert _rows(pg["tenant"], "SELECT email FROM employees") == [], "no tenant context: zero rows, never all rows"
    assert _rows(pg["tenant"], "SELECT email FROM employees", tenant="") == []
    assert _rows(pg["tenant"], "SELECT bank_account FROM employee_profiles", tenant=1) == [("CANARY-IBAN-A",)]
    assert _rows(pg["tenant"], "SELECT count(*) FROM employee_profiles", tenant=99) == [(0,)]


def test_C03_a_tenant_cannot_write_or_move_a_row_into_another_tenant(pg, seeded):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        with pg["tenant"].begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', '1', true)"))
            conn.execute(text("UPDATE employees SET organization_id = 2 WHERE organization_id = 1"))
    with pg["tenant"].begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', '1', true)"))
        assert conn.execute(text("UPDATE employees SET job_title = 'x' WHERE organization_id = 2")).rowcount == 0, "another tenant's rows are not even visible to update"
        assert conn.execute(text("DELETE FROM employees WHERE organization_id = 2")).rowcount == 0


def test_T14_the_platform_role_is_denied_every_tenant_data_table(pg, seeded):
    from sqlalchemy import text
    data_tables = [p["table"] for p in pg["plan"] if p["kind"] == "DATA"]
    assert "employees" in data_tables and "employee_profiles" in data_tables and "hr_documents" in data_tables
    with pg["mig"].connect() as conn:
        denied = [t for t in data_tables
                  if not conn.execute(text("SELECT has_table_privilege(:role, :table, 'SELECT')"),
                                      {"role": "zhr_app_platform", "table": f"public.{t}"}).scalar()]
    assert denied == data_tables, "the platform role has no SELECT grant on tenant data, whatever its session claims"


def test_the_platform_role_reads_control_plane_records_across_tenants_only_as_the_platform(pg, seeded):
    from sqlalchemy import text
    orgs = _rows(pg["platform"], "SELECT id FROM organizations ORDER BY id", plane="PLATFORM")
    assert [r[0] for r in orgs] == [1, 2]
    assert _rows(pg["platform"], "SELECT id FROM organizations") == [], "without saying it is the platform, even the platform role sees nothing"
    # a tenant sees only its own organization row
    assert [r[0] for r in _rows(pg["tenant"], "SELECT id FROM organizations", tenant=1)] == [1]


def test_C04_the_bi_role_has_no_access_to_raw_tenant_tables(pg, seeded):
    from sqlalchemy import text
    for t in ("employees", "employee_profiles", "hr_documents", "recruitment_candidates"):
        with pg["mig"].connect() as conn:
            allowed = conn.execute(text("SELECT has_table_privilege(:role, :table, 'SELECT')"),
                                   {"role": "zhr_bi_readonly", "table": f"public.{t}"}).scalar()
        assert not allowed, f"BI role must not have raw SELECT access to {t}"


def test_set_local_does_not_leak_into_the_next_transaction_on_a_pooled_connection(pg, seeded):
    from sqlalchemy import text
    with pg["tenant"].connect() as conn:
        with conn.begin():
            conn.execute(text("SELECT set_config('app.tenant_id', '1', true)"))
            assert conn.execute(text("SELECT count(*) FROM employees")).scalar() == 2
        with conn.begin():                       # the same connection, next request
            assert conn.execute(text("SELECT count(*) FROM employees")).scalar() == 0
            assert (conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() or "") == ""


def test_force_binds_the_table_owner_too(pg, seeded):
    """Once the app no longer connects as the owner, FORCE closes the last gap: even the owner sees nothing without a tenant."""
    from sqlalchemy import text
    rls = pg["rls"]
    owner_before = _rows(pg["mig"], "SELECT count(*) FROM employees")
    assert owner_before == [(3,)], "ENABLE alone does not bind the owner"
    with pg["mig"].begin() as conn:
        for s in rls.enable_sql(pg["plan"], force=True):
            conn.exec_driver_sql(s)
    try:
        assert _rows(pg["mig"], "SELECT count(*) FROM employees") == [(0,)]
        assert _rows(pg["mig"], "SELECT count(*) FROM employees", tenant=1) == [(2,)]
    finally:
        with pg["mig"].begin() as conn:
            for s in rls.enable_sql(pg["plan"], force=False):
                conn.exec_driver_sql(s)


def test_the_policy_expression_fails_closed_when_the_setting_is_garbage(pg, seeded):
    rows = _rows(pg["tenant"], "SELECT email FROM employees", tenant="not-a-number")
    assert rows == [], "malformed tenant context should fail closed without a cast error"


def test_C03_the_database_refuses_a_row_that_points_into_another_tenant(pg, seeded):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    # the owner writes (policies are enabled, not forced): the constraint, not the policy, is what is under test
    with pytest.raises(DBAPIError) as err:
        with pg["mig"].begin() as conn:
            conn.execute(text("INSERT INTO leave_requests (employee_id, organization_id, leave_type, start_date, end_date, days, status) "
                              "VALUES (:e, 1, 'ANNUAL', '2026-01-01', '2026-01-01', 1, 'PENDING')"), {"e": seeded["b1"]})
    assert "foreign key" in str(err.value).lower() or "violates" in str(err.value).lower()
    with pg["mig"].begin() as conn:                                                   # the same tenant is fine
        conn.execute(text("INSERT INTO leave_requests (employee_id, organization_id, leave_type, start_date, end_date, days, status) "
                          "VALUES (:e, 1, 'ANNUAL', '2026-01-01', '2026-01-01', 1, 'PENDING')"), {"e": seeded["a1"]})


# ── M5 step 2: the application's own sessions tell PostgreSQL which organization they act for (core/privacy/db_tenant.py) ──
# These use the real app Session through the zhr_app_tenant role, with the application's own query filter (tenant_scope)
# switched OFF: whatever they see, the database alone decided.
def _app_session(engine):
    from sqlalchemy.orm import sessionmaker
    return sessionmaker(bind=engine, expire_on_commit=False)()


@pytest.fixture
def db_only(monkeypatch):
    monkeypatch.setenv("HR_TENANT_SCOPE_MODE", "off")
    monkeypatch.delenv("HR_DB_TENANT_SETTINGS", raising=False)


def test_m5_an_app_session_sees_only_its_organization_and_nothing_without_one(pg, seeded, db_only):
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            assert {e.organization_id for e in s.query(Employee).all()} == {1}
        s.commit()
        with ctx.tenant_context(2, actor_id=seeded["b1"]):
            assert {e.organization_id for e in s.query(Employee).all()} == {2}
        s.commit()
        assert s.query(Employee).all() == []                                  # no context: nothing (fail closed)
    finally:
        s.close()


def test_m5_a_context_change_inside_one_transaction_is_applied_before_the_next_query(pg, seeded, db_only):
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            assert {e.organization_id for e in s.query(Employee).all()} == {1}
            with ctx.tenant_context(2, actor_id=seeded["b1"]):                # a job moving on without committing
                assert {e.organization_id for e in s.query(Employee).all()} == {2}
    finally:
        s.close()


def test_m5_the_organization_never_outlives_its_transaction_on_a_pooled_connection(pg, seeded, db_only):
    from sqlalchemy import create_engine, text
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    one = create_engine(pg["tenant"].url, pool_size=1, max_overflow=0)       # every session reuses the same connection
    try:
        s = _app_session(one)
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            assert s.query(Employee).count() == 2
        s.commit()
        s.close()
        s = _app_session(one)
        assert s.query(Employee).count() == 0
        assert s.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() in ("", None)
        s.close()
    finally:
        one.dispose()


def test_m5_the_platform_plane_reads_across_organizations(pg, seeded, db_only):
    """Super admin manages every organization (the route boundary keeps it off tenant data routes)."""
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    from app.modules.hr.models import Organization
    s = _app_session(pg["tenant"])
    token = ctx.set_context(ctx.PLATFORM, None, 1)
    try:
        assert {o.id for o in s.query(Organization).all()} >= {1, 2}
        assert {e.organization_id for e in s.query(Employee).all()} == {1, 2}
    finally:
        ctx.reset_context(token)
        s.close()


def test_m5_a_write_for_another_organization_is_refused_by_the_database(pg, seeded, db_only):
    from app.core.privacy import context as ctx
    from app.modules.hr.models import Department
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            s.add(Department(name="Smuggled", code="SMUG-" + uuid.uuid4().hex[:6], organization_id=2))
            with pytest.raises(Exception, match="row-level security"):
                s.flush()
    finally:
        s.rollback()
        s.close()


def test_m5_without_the_session_settings_the_tenant_role_sees_nothing(pg, seeded, db_only, monkeypatch):
    """The settings are what grant access: turned off, a tenant request gets no rows (proves the hook is doing it)."""
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    monkeypatch.setenv("HR_DB_TENANT_SETTINGS", "off")
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            assert s.query(Employee).all() == []
    finally:
        s.close()


def test_m5_an_allow_listed_system_block_reads_across_organizations_and_then_ends(pg, seeded, db_only):
    from app.core.privacy import context as ctx
    from app.modules.employee.models import Employee
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            with ctx.system_context(reason="sign-in lookup by e-mail"):
                assert {e.organization_id for e in s.query(Employee).all()} == {1, 2}
            assert {e.organization_id for e in s.query(Employee).all()} == {1}      # back to its own organization
    finally:
        s.close()


def test_m5_a_statement_marked_cross_organization_runs_as_system_for_that_statement_only(pg, seeded, db_only):
    from sqlalchemy import select
    from app.core.privacy import context as ctx
    from app.core.privacy.tenant_scope import unscoped_for_system
    from app.modules.employee.models import Employee
    s = _app_session(pg["tenant"])
    try:
        with ctx.tenant_context(1, actor_id=seeded["a1"]):
            marked = unscoped_for_system(select(Employee.organization_id), reason="test: platform-wide lookup")
            assert set(s.execute(marked).scalars()) == {1, 2}
            assert {e.organization_id for e in s.query(Employee).all()} == {1}
    finally:
        s.close()


def test_m5_only_allow_listed_modules_may_enter_the_system_plane():
    from app.core.privacy import context as ctx
    code = compile("with ctx.system_context(reason='x'):\n    pass\n", "<module>", "exec")
    with pytest.raises(PermissionError):
        exec(code, {"__name__": "app.modules.hr.leave_policy", "ctx": ctx})


def test_m5_end_to_end_sign_in_and_a_people_list_through_the_tenant_role(pg, seeded, db_only, monkeypatch):
    """The real application, connected as zhr_app_tenant (row-level security binds it), with its own query filter off:
    an organization admin signs in with the password lookup across organizations (system_context), the request then
    acts as that account (identified_as), and the people list holds only its own organization."""
    from datetime import date
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    from app.config import settings
    from app.core.security import hash_password
    from app.database import get_db
    from app.main import app
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole

    monkeypatch.setattr(settings, "EMAIL_REAL_ONLY", False)
    monkeypatch.setattr("app.modules.billing.service.evaluation_access_block_reason", lambda db, org_id: None)  # no plan seeded
    owner = sessionmaker(bind=pg["mig"], expire_on_commit=False)()
    email = f"e2e-{uuid.uuid4().hex[:6]}@tenant-a.example.com"
    owner.add(Employee(email=email, hashed_password=hash_password("E2e-pass-1"), employee_code="E2E" + uuid.uuid4().hex[:5],
                       role=UserRole.ADMIN, first_name="End", last_name="ToEnd", job_title="t", is_active=True,
                       employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(),
                       organization_id=1, email_verified=True))
    owner.commit()
    owner.close()

    tenant_sessions = sessionmaker(bind=pg["tenant"], autocommit=False, autoflush=False)

    def _db():
        s = tenant_sessions()
        try:
            yield s
        finally:
            s.close()

    import app.database as app_db
    original_bind = app_db.SessionLocal.kw.get("bind")
    app_db.SessionLocal.configure(bind=pg["tenant"])           # sessions the app opens itself (middleware, background)
    app.dependency_overrides[get_db] = _db
    try:
        client = TestClient(app)
        login = client.post("/auth/login", json={"email": email, "password": "E2e-pass-1"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        r = client.get("/hr/employee-management/employees", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        body = r.json()
        rows = body.get("items", body) if isinstance(body, dict) else body
        orgs = {row.get("organization_id") for row in rows if isinstance(row, dict) and "organization_id" in row}
        assert rows and orgs <= {1}, orgs
        assert not any("tenant-b" in str(row.get("email", "")) for row in rows if isinstance(row, dict))
    finally:
        app.dependency_overrides.pop(get_db, None)
        app_db.SessionLocal.configure(bind=original_bind)


def test_m5_end_to_end_the_super_admin_lists_every_organization_through_the_tenant_role(pg, seeded, db_only, monkeypatch):
    """The platform plane reads across organizations (managing them is its job); the route boundary keeps it off tenant
    data routes. Same application, same zhr_app_tenant connection as above."""
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    import app.database as app_db
    from app.core.security import create_access_token
    from app.database import get_db
    from app.main import app
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole

    owner = sessionmaker(bind=pg["mig"], expire_on_commit=False)()
    root = Employee(email=f"root-{uuid.uuid4().hex[:6]}@zoiko.example.com", hashed_password="x", employee_code="SA" + uuid.uuid4().hex[:5],
                    role=UserRole.SUPER_ADMIN, first_name="Plat", last_name="Form", job_title="t", is_active=True,
                    employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(),
                    organization_id=None, email_verified=True)
    owner.add(root)
    owner.commit()
    owner.close()
    token = create_access_token({"sub": root.email, "role": "super_admin", "id": root.id, "organization_id": None})

    tenant_sessions = sessionmaker(bind=pg["tenant"], autocommit=False, autoflush=False)

    def _db():
        s = tenant_sessions()
        try:
            yield s
        finally:
            s.close()

    original_bind = app_db.SessionLocal.kw.get("bind")
    app_db.SessionLocal.configure(bind=pg["tenant"])
    app.dependency_overrides[get_db] = _db
    try:
        client = TestClient(app)
        r = client.get("/super-admin/organizations", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        assert "TENANT-A" in r.text and "TENANT-B" in r.text
        denied = client.get("/hr/employee-management/employees", headers={"Authorization": f"Bearer {token}"})
        assert denied.status_code == 404                                   # the platform never reaches tenant data routes
    finally:
        app.dependency_overrides.pop(get_db, None)
        app_db.SessionLocal.configure(bind=original_bind)
