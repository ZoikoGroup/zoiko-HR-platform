"""
scripts/restore_rehearsal.py — prove the backups restore (weekly, deploy/systemd/zoiko-hr-restore-check.timer).

A backup nobody has restored is a hope, not a backup. This takes the newest off-site nightly backup (or --file), decrypts it,
restores it into a brand-new scratch database, checks it, and drops the scratch database again:

  * the restore must finish without errors (pg_restore --exit-on-error);
  * alembic_version must name a revision this code knows;
  * organizations and employees must have rows, and every table of the models must exist;
  * the backup must be younger than MAX_AGE_HOURS (default 30): an old "newest" backup means the nightly job stopped.

RESTORE_CHECK_ADMIN_URL is a PostgreSQL URL for a role that may CREATE DATABASE on a server that is NOT production (a small
separate instance, or a local postgres on another VM). It refuses to run against the production database's server.
BACKUP_HEARTBEAT_URL_RESTORE (optional) is pinged like the nightly job's heartbeat.

    python scripts/restore_rehearsal.py               # newest backup in BACKUP_REMOTE
    python scripts/restore_rehearsal.py --file x.dump.gpg
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import pathlib
import re
import subprocess
import sys
import tempfile

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import nightly_backup as nb  # noqa: E402
import predeploy_backup as pre  # noqa: E402

_STAMP = re.compile(r"(\d{8}T\d{6}Z)_nightly\.dump(\.gpg)?$")


def newest_remote(base: str) -> str:
    base = base.rstrip("/")
    if base.startswith("gs://"):
        names = nb.run(["gcloud", "storage", "ls", f"{base}/"], what="gcloud storage ls").stdout.split()
    elif base.startswith("s3://"):
        out = nb.run(["aws", "s3", "ls", f"{base}/"], what="aws s3 ls").stdout.splitlines()
        names = [f"{base}/{line.split()[-1]}" for line in out if line.strip()]
    elif base.startswith("rclone:"):
        out = nb.run(["rclone", "lsf", base[len("rclone:"):]], what="rclone lsf").stdout.split()
        names = [f"{base}/{n}" for n in out]
    else:
        raise nb.BackupError("BACKUP_REMOTE must start with gs://, s3:// or rclone:")
    names = sorted(n for n in names if _STAMP.search(n))
    if not names:
        raise nb.BackupError(f"no nightly backups found in {base}")
    return names[-1]


def download(remote: str, into: pathlib.Path) -> pathlib.Path:
    local = into / remote.rsplit("/", 1)[-1]
    if remote.startswith("gs://"):
        nb.run(["gcloud", "storage", "cp", remote, str(local)], what="download")
    elif remote.startswith("s3://"):
        nb.run(["aws", "s3", "cp", "--only-show-errors", remote, str(local)], what="download")
    else:
        nb.run(["rclone", "copyto", remote[len("rclone:"):], str(local)], what="download")
    return local


def decrypt(path: pathlib.Path) -> pathlib.Path:
    if path.suffix != ".gpg":
        return path
    passfile = (os.environ.get("BACKUP_PASSPHRASE_FILE") or "").strip()
    if not passfile:
        raise nb.BackupError("BACKUP_PASSPHRASE_FILE is needed to decrypt the backup")
    out = path.with_suffix("")
    nb.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-file", passfile, "--decrypt",
            "--output", str(out), str(path)], what="gpg decrypt")
    return out


def age_hours(name: str) -> float | None:
    m = _STAMP.search(name)
    if not m:
        return None
    taken = dt.datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
    return (dt.datetime.now(dt.timezone.utc) - taken).total_seconds() / 3600


def refuse_production(admin_url: str) -> None:
    from sqlalchemy.engine import make_url
    from app.config import settings
    a = make_url(admin_url)
    for prod in (settings.DATABASE_URL, settings.MIGRATION_DATABASE_URL):
        if not prod or not str(prod).startswith("postgres"):
            continue
        p = make_url(prod)
        if (a.host or "").lower() == (p.host or "").lower() and (a.port or 5432) == (p.port or 5432):
            raise nb.BackupError("RESTORE_CHECK_ADMIN_URL points at the production database server: use a separate one")


def check_restored(url: str) -> dict:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect, text
    from app.database import Base
    import app.main  # noqa: F401  (registers every model)

    known = {s.revision for s in ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini"))).walk_revisions()}
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            versions = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            orgs = conn.execute(text("SELECT count(*) FROM organizations")).scalar()
            people = conn.execute(text("SELECT count(*) FROM employees")).scalar()
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    problems = []
    if not versions or not versions <= known:
        problems.append(f"alembic_version {sorted(versions)} is not a revision this code knows")
    if not orgs or not people:
        problems.append(f"organizations={orgs}, employees={people}: expected rows")
    missing = sorted(set(Base.metadata.tables) - tables)
    if missing and versions == set(ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini"))).get_heads()):
        problems.append(f"tables missing although the backup is at head: {', '.join(missing[:10])}")
    if problems:
        raise nb.BackupError("; ".join(problems))
    return {"revision": sorted(versions), "organizations": orgs, "employees": people, "tables": len(tables)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="a local .dump or .dump.gpg instead of the newest off-site backup")
    args = ap.parse_args()
    hb = os.environ.get("BACKUP_HEARTBEAT_URL_RESTORE")
    if hb:
        os.environ["BACKUP_HEARTBEAT_URL"] = hb
    else:
        os.environ.pop("BACKUP_HEARTBEAT_URL", None)
    scratch_db = f"zhr_restore_check_{dt.datetime.now(dt.timezone.utc):%Y%m%d%H%M%S}"
    admin = None
    try:
        admin_url = (os.environ.get("RESTORE_CHECK_ADMIN_URL") or "").strip()
        if not admin_url:
            raise nb.BackupError("RESTORE_CHECK_ADMIN_URL is not set")
        refuse_production(admin_url)
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url
        with tempfile.TemporaryDirectory(prefix="zhr-restore-") as tmp:
            tmpdir = pathlib.Path(tmp)
            if args.file:
                source = pathlib.Path(args.file)
                name = source.name
            else:
                remote = newest_remote((os.environ.get("BACKUP_REMOTE") or "").strip())
                name = remote
                source = download(remote, tmpdir)
            hours = age_hours(name)
            limit = float(os.environ.get("MAX_AGE_HOURS") or 30)
            if not args.file and (hours is None or hours > limit):
                raise nb.BackupError(f"the newest backup is {hours:.0f}h old (limit {limit:.0f}h): is the nightly job running?")
            dump = decrypt(source)

            admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
            with admin.connect() as conn:
                conn.execute(text(f'CREATE DATABASE "{scratch_db}"'))
            target = make_url(admin_url).set(database=scratch_db).render_as_string(hide_password=False)
            vec = create_engine(target, isolation_level="AUTOCOMMIT")
            try:
                with vec.connect() as conn:
                    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            except Exception:
                print("::warning::pgvector is not available on the rehearsal server: assistant tables may fail to restore")
            finally:
                vec.dispose()
            major = pre.server_major(target)
            _, pg_restore = pre.find_pg_tools(major)
            if not pg_restore:
                raise nb.BackupError(f"no pg_restore {major}+ here")
            uri, env = pre.libpq_target(target)
            nb.run([pg_restore, "--no-owner", "--no-privileges", "--exit-on-error", "--dbname", uri, str(dump)],
                   env=env, timeout=7200, what="pg_restore")
            facts = check_restored(target)
        msg = f"restore rehearsal ok: {name} -> {facts}"
        print(msg)
        nb.heartbeat(True, msg)
        return 0
    except Exception as exc:
        msg = f"restore rehearsal FAILED: {exc}"
        print(f"::error::{msg}")
        nb.heartbeat(False, msg)
        return 1
    finally:
        if admin is not None:
            try:
                with admin.connect() as conn:
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{scratch_db}" WITH (FORCE)'))
            except Exception as exc:
                print(f"::warning::could not drop the scratch database {scratch_db}: {exc}")
            admin.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
