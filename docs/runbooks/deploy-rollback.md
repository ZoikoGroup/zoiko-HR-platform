# Deploy rollback

## Automatic

`.github/workflows/deploy.yml` records the live commit before it starts. If anything fails after the code has moved,
whether `pip install`, the pre-migration backup, `alembic upgrade`, or the 90 s health check, the backend goes back to that
commit, its requirements are reinstalled, and it is restarted and health-checked again. The run is still red, so someone
looks at it.

The frontend only switches once the backend is healthy. Each release is built into
`/var/www/zoiko-hr-platform/releases/<time>-<sha>`, and `html` is a symlink renamed over in one step, so the site never
serves a half-copied build. The previous release's hashed files are copied into the new one, so pages already open keep
loading their chunks. The newest 5 releases are kept. The first deploy with this workflow moves the old `html`
directory to `releases/initial`.

**Not rolled back: the database.** Migrations here are additive (new tables or columns), and the previous code runs on the
newer schema. If a migration damaged data, a person decides on a restore: `database-restore.md`, using the pre-migration
backup the deploy just wrote.

## Manual (the release is live but broken)

Actions → *Deploy Zoiko HR Platform* → *Run workflow* → tick **rollback**. The backend returns to the commit live before
the last deploy, and the frontend to its release (from `/var/www/zoiko-hr-backend/deploy-history`). The database is
unchanged.

Then revert the bad commit on `main`. The next deploy fast-forwards to `main`, so without the revert it would ship the
same code again.

## Checks after either

```bash
curl -s https://<api host>/super-admin/health?strict=1      # {"status":"ok","checks":{"database":"ok","redis":"ok"}}
readlink -f /var/www/zoiko-hr-platform/html                  # the release now served
tail -3 /var/www/zoiko-hr-backend/deploy-history
```
