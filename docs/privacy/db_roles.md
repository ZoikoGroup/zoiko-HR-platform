# Database roles

## Today (could not be inspected)
`backend/.env` points at a remote PostgreSQL that looks live. It was deliberately not connected to. What is believed from the code: the application connects with one role (the one in `HR_DATABASE_URL`), that role created and owns the tables (`create_all` / Alembic), and no row-level security existed before this work. **Status: unverified (U).** Run these as an administrator and record the answer here:

```sql
SELECT rolname, rolsuper, rolbypassrls FROM pg_roles ORDER BY 1;
SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public';
SELECT tablename, rowsecurity FROM pg_tables WHERE schemaname = 'public' AND rowsecurity;
```

## Target (scripts/privacy_db_roles.sql)
| Role | Purpose | Owns tables | BYPASSRLS | Tenant data tables |
|---|---|---|---|---|
| `zhr_migrator` | migrations only | yes | no | owner |
| `zhr_app_tenant` | tenant / organization / user API | no | no | read/write, bound by row-level security |
| `zhr_app_platform` | platform (super admin) API | no | no | **no grant at all** |
| `zhr_jobs` | background workers | no | no | read/write, bound by row-level security |
| `zhr_bi_readonly` | BI | no | no | no grant (approved aggregate views only) |

Policies: `core/privacy/rls.py` (162 tables). Applied by migration `d5e6f7a8b9c0` (ENABLE, not FORCE) and re-applied by `scripts/privacy_apply_rls.py`. `FORCE` is opt-in (`HR_RLS_FORCE=true` or `--force`) because it also binds the table owner, which would blank the application while it still connects as the owner. Composite (reference, organization) foreign keys: migration `e6f7a8b9c0d1`, added NOT VALID; list existing violations with `scripts/privacy_check_cross_tenant.py`, then `VALIDATE CONSTRAINT`.

Proven on a real PostgreSQL 17 by `tests/privacy/test_rls_postgres.py`: no role is a superuser or has BYPASSRLS; only the migrator owns tables; a tenant role sees only its tenant and nothing without one; a cross-tenant write is refused; the platform role is denied on every data table; the BI role is denied on raw tables; `SET LOCAL` does not leak between transactions on a reused connection; FORCE binds the owner; a row cannot reference another tenant's row. The three migrations were also run up, down and up again on PostgreSQL 17.

## Switching the application over (M5 — step by step: `rls_switch_runbook.md`)
1. Create the roles, run migrations as `zhr_migrator`, run `privacy_apply_rls.py --grants`. **Prepared:** migrations, the
   pre-deploy backup and `privacy_apply_rls.py` use `HR_MIGRATION_DATABASE_URL` when it is set, and the deploy re-applies
   policies and grants after every migration once it is. The roles themselves need the database administrator (D8).
2. `SET LOCAL app.tenant_id` / `app.plane` per transaction. **Done:** `core/privacy/db_tenant.py` sets both from the request
   context at the start of every transaction (and again if the context changes mid-transaction); proven through the
   zhr_app_tenant role by `tests/privacy/test_rls_postgres.py::test_m5_*`. One application role (`zhr_app_tenant`) for
   all traffic first: the platform plane already sees only CONTROL tables through the policies. Separate platform and
   jobs engines are later hardening.
3. Move behind an allow-listed path first: sign-in lookup by e-mail, e-mail uniqueness, platform account management, the
   schedulers, and the platform's employee counts. **Done (M5):** the policies also admit `app.plane = 'SYSTEM'`
   (migration `e7a1c3d5f9b2`), which only these enter, each from a module in `tenant_scope.ALLOWED_SYSTEM_MODULES`
   (a test fails the build otherwise):

   | Entry point (`core/privacy/context.py`) | Used for |
   |---|---|
   | `system_context(reason=...)` | the lookup itself: sign-in by e-mail, Google sign-in, token refresh, registration's uniqueness checks and the new organization, platform second factor |
   | `identified_as(account)` / `identified_as(organization_id=...)` | once the account (or the new organization) is known, the REST of that request acts for it - including the response, through a per-request holder the middleware opens |
   | `@system_function(reason=...)` | identity primitives whose whole job is a cross-organization lookup: password reset, e-mailed one-time links, support sign-in, the demo form's platform recipients |
   | `request_as_system(reason=...)` | public, token-gated routers: candidate document signing and verification, a leaver's document link |
   | `scheduled(fn, reason=...)` | every APScheduler job (each run visits every organization; jobs that already loop organizations set a tenant context per organization inside) |
   | `unscoped_for_system(statement)` | one statement (the assistant's platform-wide knowledge): SYSTEM for that statement only |

   The platform plane (super admin) reads across organizations in the database too; the route boundary keeps platform
   tokens off every tenant data route. Background threads started by a request carry its organization
   (`jobs.run_in_thread`). **Work list / regression check:** run the suite with `HR_RLS_AUDIT=<file.json>`; it lists
   every read and write row-level security would refuse, by code location. **Proof:** `test_rls_postgres.py::test_m5_*`,
   including a real sign-in and people list, and a super admin's organization list, through `zhr_app_tenant`.
4. Switch the application's connection to `zhr_app_tenant` (runbook step 6). FORCE afterwards, as hardening.

Raw SQL in the code (`text(`, `.raw(`, `.extra(`) was found by search; the uses are in the billing reconciliation and report services and run under the same database role as the ORM. They need review when step 2 happens. Django admin does not exist here, and `manage.py shell` has no equivalent: use the migrator role for maintenance, never the application roles.
