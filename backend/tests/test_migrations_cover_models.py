"""A model change must come with a migration (scripts/schema_snapshot.py explains why `alembic check` alone cannot see it)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("schema_snapshot", Path(__file__).resolve().parents[1] / "scripts" / "schema_snapshot.py")
snap_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snap_mod)


def test_models_match_the_snapshot_of_the_current_migration_head():
    snap = snap_mod.load()
    head = snap_mod.current_head()
    changes = snap_mod.diff(snap["schema"], snap_mod.current_schema())
    if snap["head"] == head:
        assert not changes, (
            "The models changed but no migration was added. Write an alembic migration for:\n  "
            + "\n  ".join(changes) + "\nthen run: python scripts/schema_snapshot.py --write")
    else:
        assert False, (
            f"A migration was added (head {snap['head']} -> {head}); refresh the snapshot: python scripts/schema_snapshot.py "
            f"--write (it checks the new tables/columns are in the new migrations). Pending changes:\n  " + "\n  ".join(changes))


def test_new_columns_must_be_named_in_a_new_migration():
    old = {"t": {"a": "INTEGER"}}
    new = {"t": {"a": "INTEGER", "b": "TEXT"}, "u": {"id": "INTEGER NOT NULL"}}
    assert snap_mod.unmigrated(old, new, "op.add_column('t', sa.Column('b'))") == ["table u"]
    assert snap_mod.unmigrated(old, new, "create_table('u') add_column('t', 'b')") == []
    assert snap_mod.diff(old, new) == ["+ t.b TEXT", "+ table u"]
