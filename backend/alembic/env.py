import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

# Make `app` importable when alembic is invoked from backend/ (its cwd).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.database import Base, resolve_database_url  # noqa: E402
import app.modules.employee.models  # noqa: F401,E402
import app.modules.hr.models  # noqa: F401,E402
import app.modules.super_admin.models  # noqa: F401,E402
import app.modules.super_admin.command_center_models  # noqa: F401,E402
import app.modules.assistant.models  # noqa: F401,E402
import app.modules.billing.models  # noqa: F401,E402
import app.modules.integrations.models  # noqa: F401,E402
import app.modules.support_access.models  # noqa: F401,E402
import app.modules.doc_templates.models  # noqa: F401,E402
import app.modules.hr.documents.models  # noqa: F401,E402
import app.modules.hr.documents.automation.models  # noqa: F401,E402
import app.modules.hr.attendance.models  # noqa: F401,E402
import app.modules.hr.offboarding.models  # noqa: F401,E402

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Always migrate the same database the app itself connects to
# (HR_DATABASE_URL) — never a stale URL hardcoded in alembic.ini.
# M5: once the app connects as the row-level-security-bound zhr_app_tenant role, migrations run as the tables' owner
# instead: HR_MIGRATION_DATABASE_URL (zhr_migrator). Unset, it is HR_DATABASE_URL, as before.
config.set_main_option(
    "sqlalchemy.url",
    resolve_database_url(settings.MIGRATION_DATABASE_URL or None).replace("%", "%%"),
)

target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
