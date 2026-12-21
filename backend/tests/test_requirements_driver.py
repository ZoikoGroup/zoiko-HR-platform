"""The production install (requirements.txt) must carry the driver SQLAlchemy picks for HR_DATABASE_URL=postgresql://….

SQLAlchemy 2.1 made psycopg 3 the default PostgreSQL driver. It was once dropped from requirements.txt as a "duplicate"
of psycopg2; the dev install still had it, so every local test passed while the production image could not connect
("No module named 'psycopg'")."""
from pathlib import Path

import sqlalchemy

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def _packages() -> set[str]:
    names = set()
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        for sep in ("==", ">=", "<=", "~=", "<", ">", ";"):
            line = line.split(sep, 1)[0]
        names.add(line.split("[", 1)[0].strip().lower())
    return names


def test_the_default_postgres_driver_is_in_the_production_install():
    major, minor = (int(x) for x in sqlalchemy.__version__.split(".")[:2])
    default_driver = "psycopg" if (major, minor) >= (2, 1) else "psycopg2-binary"
    assert default_driver in _packages(), (
        f"SQLAlchemy {sqlalchemy.__version__} connects postgresql:// URLs with {default_driver}; add it to requirements.txt")


def test_psycopg_3_is_always_in_the_production_install():
    # requirements.txt allows any SQLAlchemy >= 2.0.31, so a fresh image gets 2.1+ whatever the dev venv has.
    assert "psycopg" in _packages()
