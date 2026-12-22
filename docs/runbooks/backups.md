# Nightly off-site backups and the weekly restore rehearsal

The pre-deploy backup (`database-restore.md`) runs only when a deploy carries a migration and stays on the VM. These two
jobs are the real backup:

| Job | When | What | Script |
|---|---|---|---|
| `zoiko-hr-backup.timer` | every night 02:30 UTC | `pg_dump` → verified → gpg AES-256 → uploaded off-site, size checked | `backend/scripts/nightly_backup.py` |
| `zoiko-hr-restore-check.timer` | Sundays 05:00 UTC | newest off-site backup → decrypted → restored into a scratch DB → checked → dropped | `backend/scripts/restore_rehearsal.py` |

Both ping a heartbeat URL on success and `<url>/fail` on failure, so a missed or failed night alerts someone.

## One-time setup (on the VM, as an admin)

1. **Bucket.** In a *different* project or account from the VM if possible:
   - Google Cloud: `gcloud storage buckets create gs://<name> --location=<region> --uniform-bucket-level-access`.
     Add a lifecycle rule deleting objects after 35 days. Turn on Object Versioning or a retention policy (7 days) so a
     compromised VM cannot delete backups.
   - Give the VM's service account **Storage Object Creator** and **Storage Object Viewer** on that bucket only (not Admin).
     The restore rehearsal needs Viewer.
   - S3 or any rclone remote works the same (`s3://…`, `rclone:<remote>:<path>`).
2. **Passphrase.** Generate it and keep a copy in the company password manager. Without it, no backup can be restored.
   ```bash
   sudo mkdir -p /etc/zoiko-hr
   openssl rand -base64 48 | sudo tee /etc/zoiko-hr/backup.passphrase >/dev/null
   sudo chown root:<deploy user> /etc/zoiko-hr/backup.passphrase && sudo chmod 440 /etc/zoiko-hr/backup.passphrase
   ```
3. **Settings.** Copy `deploy/systemd/backup.env.example` to `/etc/zoiko-hr/backup.env` and fill it in, then
   `chown root:<deploy user>` and `chmod 640` it.
4. **Heartbeats.** Create two checks (e.g. healthchecks.io): *nightly backup*, period 1 day with 2 hours grace; and
   *restore rehearsal*, period 7 days with 6 hours grace. Point their alerts at the on-call email or Slack, and put the
   URLs in `backup.env`.
5. **Scratch server for rehearsals.** A small PostgreSQL that is **not production**, with pgvector installed and a role
   that may `CREATE DATABASE`. The script refuses to run against the production server.
6. **Install the timers.**
   ```bash
   cd /var/www/zoiko-hr-backend/app
   sudo cp deploy/systemd/zoiko-hr-*.service deploy/systemd/zoiko-hr-*.timer /etc/systemd/system/
   sudo sed -i 's/REPLACE_WITH_DEPLOY_USER/<deploy user>/' /etc/systemd/system/zoiko-hr-*.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now zoiko-hr-backup.timer zoiko-hr-restore-check.timer
   sudo systemctl start zoiko-hr-backup.service && journalctl -u zoiko-hr-backup -n 20 --no-pager    # first run now
   sudo systemctl start zoiko-hr-restore-check.service && journalctl -u zoiko-hr-restore-check -n 20 --no-pager
   ```

## Restoring from an off-site backup

The rehearsal job does steps 1–3 every week. A real restore follows `database-restore.md` ("Real restore"), using a
file fetched like this:

```bash
gcloud storage ls gs://<bucket>/nightly/ | tail -3              # newest last
gcloud storage cp gs://<bucket>/nightly/<file>.dump.gpg .
gpg --batch --pinentry-mode loopback --passphrase-file /etc/zoiko-hr/backup.passphrase -o backup.dump -d <file>.dump.gpg
pg_restore --list backup.dump | head
```

Recovery point: at most one day of data, or since the last pre-deploy backup if that is newer. Record each rehearsal
(the job's log says how long the restore took) so the recovery time is known before it is needed.
