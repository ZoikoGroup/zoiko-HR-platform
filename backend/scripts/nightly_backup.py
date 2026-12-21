"""
scripts/nightly_backup.py — the nightly, off-site database backup.

The pre-deploy backup (predeploy_backup.py) only runs when a deploy carries a migration and keeps the dump on the same VM:
a lost disk or VM loses the database and every backup of it together. This runs every night (systemd timer,
deploy/systemd/zoiko-hr-backup.timer) and:

  1. pg_dump --format=custom of the database (same version-matched tools as the pre-deploy backup), checked with
     pg_restore --list;
  2. encrypts it with gpg (AES-256, passphrase from BACKUP_PASSPHRASE_FILE) — the dump holds every organisation's personal
     data, so it never leaves the server unencrypted;
  3. uploads it to BACKUP_REMOTE and checks the uploaded size:
       gs://bucket/prefix        (gcloud storage — the VM's service account needs Storage Object Creator on the bucket)
       s3://bucket/prefix        (aws cli)
       rclone:<remote>:<path>    (rclone, any provider)
  4. keeps KEEP_LOCAL_DAYS (default 3) of local copies; off-site retention is the bucket's lifecycle rule (e.g. 35 days),
     so a compromised server cannot delete old backups (give the VM create-only access to the bucket);
  5. pings BACKUP_HEARTBEAT_URL (healthchecks.io / Cronitor / Better Stack style) on success, and <url>/fail on failure,
     so a night without a backup alerts someone instead of going unnoticed.

Settings come from the environment (the systemd unit reads /etc/zoiko-hr/backup.env) plus backend/.env for the database URL.
Restore: docs/runbooks/database-restore.md. Proof that restores work: scripts/restore_rehearsal.py (weekly).
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.request

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import predeploy_backup as pre  # noqa: E402  (version-matched pg_dump, PGPASSWORD handling)


class BackupError(Exception):
    pass


def heartbeat(ok: bool, message: str = "") -> None:
    url = (os.environ.get("BACKUP_HEARTBEAT_URL") or "").strip().rstrip("/")
    if not url:
        return
    try:
        req = urllib.request.Request(url if ok else f"{url}/fail", data=message[:1000].encode() or None, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as exc:  # the heartbeat must never hide the real outcome
        print(f"(heartbeat not delivered: {type(exc).__name__})")


def run(cmd: list[str], *, env=None, timeout=3600, what: str) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        last = (r.stderr.strip().splitlines() or ["no output"])[-1]
        raise BackupError(f"{what} failed (exit {r.returncode}): {last}")
    return r


def database_url() -> str:
    from app.config import settings
    url = (settings.MIGRATION_DATABASE_URL or settings.DATABASE_URL or "").strip()
    if not url.startswith(("postgresql", "postgres")):
        raise BackupError("HR_DATABASE_URL is not a PostgreSQL URL")
    return url


def pg_tools(url: str) -> tuple[str, str]:
    major = pre.server_major(url)
    pg_dump, pg_restore = pre.find_pg_tools(major)
    if not pg_dump:
        raise BackupError(f"no pg_dump {major}+ on this server: sudo apt-get install -y postgresql-client-{major}")
    return pg_dump, pg_restore


def dump(url: str, directory: pathlib.Path) -> pathlib.Path:
    pg_dump, pg_restore = pg_tools(url)
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    target = directory / f"{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_nightly.dump"
    partial = target.with_suffix(".partial")
    uri, env = pre.libpq_target(url)
    try:
        run([pg_dump, "--format=custom", "--no-owner", "--no-privileges", f"--file={partial}", uri], env=env, what="pg_dump")
        run([pg_restore, "--list", str(partial)], timeout=600, what="pg_restore --list")
        if partial.stat().st_size == 0:
            raise BackupError("the dump is empty")
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    partial.rename(target)
    os.chmod(target, 0o600)
    return target


def encrypt(path: pathlib.Path) -> pathlib.Path:
    passfile = (os.environ.get("BACKUP_PASSPHRASE_FILE") or "").strip()
    if not passfile:
        if (os.environ.get("BACKUP_ALLOW_UNENCRYPTED") or "").lower() == "true":
            print("::warning::uploading WITHOUT encryption (BACKUP_ALLOW_UNENCRYPTED=true)")
            return path
        raise BackupError("BACKUP_PASSPHRASE_FILE is not set: refusing to send an unencrypted dump off the server")
    if not os.path.isfile(passfile):
        raise BackupError("BACKUP_PASSPHRASE_FILE does not exist")
    out = path.with_name(path.name + ".gpg")
    run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-file", passfile, "--symmetric",
         "--cipher-algo", "AES256", "--output", str(out), str(path)], timeout=3600, what="gpg encrypt")
    os.chmod(out, 0o600)
    return out


def remote_size(remote: str) -> int | None:
    if remote.startswith("gs://"):
        r = run(["gcloud", "storage", "ls", "-l", remote], what="gcloud storage ls")
        return int(r.stdout.split()[0])
    if remote.startswith("s3://"):
        bucket, _, key = remote[5:].partition("/")
        r = run(["aws", "s3api", "head-object", "--bucket", bucket, "--key", key, "--query", "ContentLength",
                 "--output", "text"], what="aws s3api head-object")
        return int(r.stdout.strip())
    if remote.startswith("rclone:"):
        r = run(["rclone", "size", "--json", remote[len("rclone:"):]], what="rclone size")
        import json
        return int(json.loads(r.stdout)["bytes"])
    return None


def upload(path: pathlib.Path, base: str) -> str:
    remote = f"{base.rstrip('/')}/{path.name}"
    if base.startswith("gs://"):
        run(["gcloud", "storage", "cp", "--no-clobber", str(path), remote], what="upload (gcloud storage cp)")
    elif base.startswith("s3://"):
        run(["aws", "s3", "cp", "--only-show-errors", str(path), remote], what="upload (aws s3 cp)")
    elif base.startswith("rclone:"):
        run(["rclone", "copyto", str(path), remote[len("rclone:"):]], what="upload (rclone copyto)")
    else:
        raise BackupError("BACKUP_REMOTE must start with gs://, s3:// or rclone:")
    size = remote_size(remote)
    if size != path.stat().st_size:
        raise BackupError(f"uploaded size {size} does not match local size {path.stat().st_size}")
    return remote


def prune_local(directory: pathlib.Path, keep_days: int) -> None:
    cutoff = dt.datetime.now().timestamp() - keep_days * 86400
    for f in [*directory.glob("*_nightly.dump"), *directory.glob("*_nightly.dump.gpg"), *directory.glob("*.partial")]:
        if f.stat().st_mtime < cutoff:
            f.unlink()


def main() -> int:
    started = dt.datetime.now(dt.timezone.utc)
    try:
        remote_base = (os.environ.get("BACKUP_REMOTE") or "").strip()
        if not remote_base:
            raise BackupError("BACKUP_REMOTE is not set: a backup kept only on this server is not a backup")
        directory = pathlib.Path(os.environ.get("BACKUP_DIR") or pathlib.Path.home() / "zoiko-hr-backups") / "nightly"
        dump_path = dump(database_url(), directory)
        sealed = encrypt(dump_path)
        remote = upload(sealed, remote_base)
        if sealed != dump_path:
            dump_path.unlink(missing_ok=True)        # keep only the encrypted copy at rest
        prune_local(directory, int(os.environ.get("KEEP_LOCAL_DAYS") or 3))
        took = (dt.datetime.now(dt.timezone.utc) - started).seconds
        msg = f"nightly backup ok: {remote} ({sealed.stat().st_size / 1_048_576:.1f} MB, {took}s)"
        print(msg)
        heartbeat(True, msg)
        return 0
    except Exception as exc:
        msg = f"nightly backup FAILED: {exc}"
        print(f"::error::{msg}")
        heartbeat(False, msg)
        return 1


if __name__ == "__main__":
    if shutil.which("pg_dump") is None and not list(pathlib.Path("/usr/lib/postgresql").glob("*/bin/pg_dump")):
        print("::warning::no pg_dump found yet; the version check below will say which client to install")
    raise SystemExit(main())
