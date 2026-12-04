# Runbook: switching the application to row-level security (M5, decision D8)

**Who:** a person with administrator access to the production PostgreSQL (D8), together with the developer.
**How long:** about an hour, in a quiet period. **Downtime:** one backend restart (seconds).
**Undo:** one line in `.env` and a restart (step 7).

## What changes
Today the application connects as the role that **owns** the tables, and PostgreSQL does not apply row-level security
to a table's owner. The tenant rules (`app/core/privacy/rls.py`, 160+ tables) exist but do not bind.

After this runbook:

| Role | Used by | Effect |
|---|---|---|
| `zhr_migrator` | migrations, policy/grant refresh, pre-deploy backup (`HR_MIGRATION_DATABASE_URL`) | owns every table |
| `zhr_app_tenant` | the running application (`HR_DATABASE_URL`) | every row it reads or writes is limited by the database to the organization the request acts for |

Every transaction already tells PostgreSQL which organization it acts for (`app/core/privacy/db_tenant.py`, M5 step 2).
Once the application connects as `zhr_app_tenant`, that setting **is** the boundary: a query with a missing or wrong
organization filter returns nothing from another organization, and a write for another organization is refused.

## Before you start (developer)
- [ ] M5 step 3 is merged and deployed: every path in the audit work list (`HR_RLS_AUDIT`) that legitimately crosses
      organizations (sign-in by e-mail, schedulers, platform pages, public pages) is on an allow-listed path.
- [ ] The live application has run for at least one working day with `HR_RLS_AUDIT=/var/log/zoiko/rls_audit.json`
      (still connected as the owner, so nothing is refused) and the file, written on restart, lists no request path.
      The test-suite audit cannot settle this alone: most tests replace sign-in with a stand-in user and carry no
      token, so they appear as ANONYMOUS without being real gaps (full run, 2026-12-01: 4,050 passed, only the
      known `test_dt_signing` failure; its ANONYMOUS entries are in modules those tests exercise, but were not traced one by one).
- [ ] The CI proof `tests/privacy/test_rls_postgres.py` (including `test_m5_*`) is green on `main`.
- [ ] A fresh backup exists (`python scripts/predeploy_backup.py --force --label pre-rls`).
- [ ] Strong passwords are generated for the five roles and kept in the password manager (never in chat or git).

## 1. Record the current state (administrator)
```sql
SELECT rolname, rolsuper, rolbypassrls FROM pg_roles ORDER BY 1;
SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public';
SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND rowsecurity;   -- row-level security enabled (expected > 150)
```
Write the answers into `docs/privacy/db_roles.md` ("Today").

## 2. Create the roles (administrator, once)
```bash
psql "$ADMIN_URL" -v ON_ERROR_STOP=1 \
  -v migrator_pw="'...'" -v tenant_pw="'...'" -v platform_pw="'...'" -v jobs_pw="'...'" -v bi_pw="'...'" \
  -f backend/scripts/privacy_db_roles.sql
psql "$ADMIN_URL" -c 'GRANT CONNECT ON DATABASE zoikohr TO zhr_migrator, zhr_app_tenant, zhr_app_platform, zhr_jobs, zhr_bi_readonly'
```

## 3. Hand the tables to the migrator (administrator)
Replace `zoikohr_admin` with the current owner from step 1.
```sql
ALTER SCHEMA public OWNER TO zhr_migrator;
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'zoikohr_admin' LOOP
    EXECUTE format('ALTER TABLE public.%I OWNER TO zhr_migrator', r.tablename);
  END LOOP;
  FOR r IN SELECT sequence_name FROM information_schema.sequences WHERE sequence_schema = 'public' LOOP
    EXECUTE format('ALTER SEQUENCE public.%I OWNER TO zhr_migrator', r.sequence_name);
  END LOOP;
  FOR r IN SELECT typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
           WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP
    EXECUTE format('ALTER TYPE public.%I OWNER TO zhr_migrator', r.typname);
  END LOOP;
END $$;
SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public';   -- expect only zhr_migrator
```
(Sequences owned by a table column follow the table automatically; the loop covers the rest.)

## 4. Apply the policies and grants (developer, on the server)
```bash
cd /var/www/zoiko-hr-backend/app/backend && source venv/bin/activate
HR_MIGRATION_DATABASE_URL='postgresql://zhr_migrator:...@HOST:5432/zoikohr' python scripts/privacy_apply_rls.py --grants
```

## 5. Check as the application role, before switching (developer)
```bash
psql 'postgresql://zhr_app_tenant:...@HOST:5432/zoikohr' <<'SQL'
SELECT count(*) FROM employees;                                     -- expect 0: no organization set
BEGIN;
SELECT set_config('app.tenant_id', '<Zoiko Industries org id>', true);
SELECT count(*), count(DISTINCT organization_id) FROM employees;    -- expect that organization's people, 1 organization
ROLLBACK;
SQL
```

## 6. Switch (developer)
In `/var/www/zoiko-hr-backend/app/backend/.env`:
```
HR_MIGRATION_DATABASE_URL=postgresql://zhr_migrator:...@HOST:5432/zoikohr?sslmode=require
HR_DATABASE_URL=postgresql://zhr_app_tenant:...@HOST:5432/zoikohr?sslmode=require
```
`sudo systemctl restart zoiko-hr-backend`, then check:
- [ ] `/super-admin/health` answers.
- [ ] Sign in as an employee, a manager, HR and an organization admin of Zoiko Industries: dashboards, employees, leave,
      attendance, onboarding, documents and the AI Copilot load with the usual data.
- [ ] Sign in as super admin: organizations, billing and platform pages load.
- [ ] The public website chatbot answers.
- [ ] The backend log has no `permission denied` or `row-level security` errors (`sudo journalctl -u zoiko-hr-backend -n 200`).
- [ ] The next deploy's log shows the backup and `privacy_apply_rls.py --grants` running as the migrator.

## 7. Undo (developer, any time)
Put the previous owner URL back in `HR_DATABASE_URL`, remove `HR_MIGRATION_DATABASE_URL`, restart. The owner is not
bound by row-level security, so everything behaves exactly as before. The roles, policies and grants can stay; they are
inert while the app connects as the owner. (To give the tables back as well, run step 3 with the roles swapped.)

## Later hardening (not needed for the switch)
- Separate connections for platform traffic (`zhr_app_platform`, no grant on tenant data) and background jobs (`zhr_jobs`).
- `FORCE ROW LEVEL SECURITY` (`privacy_apply_rls.py --force`), so even the migrator is bound outside migrations.
- Validate the composite foreign keys (`scripts/privacy_check_cross_tenant.py`, then `VALIDATE CONSTRAINT`).
