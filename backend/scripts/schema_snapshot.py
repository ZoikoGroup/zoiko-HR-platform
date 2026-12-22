"""Models <-> migrations guard.

The baseline migration (17aefc359dab) runs Base.metadata.create_all with the models *as they are today*, so a fresh database
always matches the models and `alembic check` on CI cannot notice a model change that has no migration. Production, which was
created long ago, then misses the column and the release fails at the first query.

This keeps alembic/schema_snapshot.json: every table and column of the models, stamped with the alembic head they belong to.
tests/test_migrations_cover_models.py fails when the models differ from the snapshot while the head is unchanged (a model
changed, no migration was added), and when the snapshot is stale.

    python scripts/schema_snapshot.py           # report only
    python scripts/schema_snapshot.py --write   # after adding the migration: refresh the snapshot

--write refuses when a table or column that is new since the last snapshot is not named in any migration added since then.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SNAPSHOT = BACKEND / "alembic" / "schema_snapshot.json"
sys.path.insert(0, str(BACKEND))


def _type_text(col) -> str:
    try:
        return str(col.type)
    except Exception:
        return type(col.type).__name__


def current_schema() -> dict:
    os.environ.setdefault("ENVIRONMENT", "testing")
    import app.main  # noqa: F401  (registers every model)
    from app.database import Base

    out = {}
    for name in sorted(Base.metadata.tables):
        t = Base.metadata.tables[name]
        out[name] = {c.name: f"{_type_text(c)}{'' if c.nullable else ' NOT NULL'}" for c in t.columns}
    return out


def _script():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(cfg)


def current_head() -> str:
    heads = _script().get_heads()
    if len(heads) != 1:
        raise SystemExit(f"alembic has {len(heads)} heads ({', '.join(heads)}): merge them first")
    return heads[0]


def load() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {"head": None, "schema": {}}


def diff(old: dict, new: dict) -> list[str]:
    lines = []
    for t in sorted(set(old) | set(new)):
        if t not in old:
            lines.append(f"+ table {t}")
            continue
        if t not in new:
            lines.append(f"- table {t}")
            continue
        for c in sorted(set(old[t]) | set(new[t])):
            if c not in old[t]:
                lines.append(f"+ {t}.{c} {new[t][c]}")
            elif c not in new[t]:
                lines.append(f"- {t}.{c}")
            elif old[t][c] != new[t][c]:
                lines.append(f"~ {t}.{c}: {old[t][c]} -> {new[t][c]}")
    return lines


def migrations_since(old_head: str | None, new_head: str) -> str:
    """Source text of every migration after old_head up to new_head."""
    script = _script()
    texts = []
    for rev in script.iterate_revisions(new_head, old_head or "base"):
        if old_head and rev.revision == old_head:
            continue
        texts.append(Path(rev.path).read_text(encoding="utf-8"))
    return "\n".join(texts)


def unmigrated(old_schema: dict, new_schema: dict, sources: str) -> list[str]:
    """New tables / columns not named anywhere in the given migration sources."""
    def named(name: str) -> bool:      # as a quoted string, the way a migration writes it ('col' or "col")
        return f"'{name}'" in sources or f'"{name}"' in sources

    missing = []
    for t, cols in new_schema.items():
        if t not in old_schema:
            if not named(t):
                missing.append(f"table {t}")
            continue
        for c in cols:
            if c not in old_schema[t] and not named(c):
                missing.append(f"column {t}.{c}")
    return missing


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    snap, schema, head = load(), current_schema(), current_head()
    changes = diff(snap["schema"], schema)
    print(f"snapshot head {snap['head']}, current head {head}; {len(changes)} schema change(s)")
    for line in changes:
        print("  " + line)
    if not args.write:
        return 0
    if snap["head"] and changes:
        if snap["head"] == head:
            print("The models changed but no migration was added: write one, then run this again.")
            return 1
        missing = unmigrated(snap["schema"], schema, migrations_since(snap["head"], head))
        if missing:
            print("Not named in any migration added since the last snapshot:")
            for m in missing:
                print("  " + m)
            return 1
    SNAPSHOT.write_text(json.dumps({"head": head, "schema": schema}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
