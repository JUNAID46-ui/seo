from datetime import datetime, timezone
from logging.config import fileConfig

import hashlib

from sqlalchemy import engine_from_config
from sqlalchemy import event
from sqlalchemy import pool

from alembic import context

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config import settings  # noqa: E402
from db.models import Base  # noqa: E402

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config
config.set_main_option('sqlalchemy.url', settings.database_url)

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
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


def _sqlite_md5(value):
    """Mirror of Postgres md5(text): hex digest of the UTF-8 bytes.

    Registered on SQLite connections only, so migration f3a8b2c7d1e5
    (expression indexes on md5(url)) runs unchanged there. Postgres is
    untouched: it has a native md5().
    """
    if value is None:
        return None
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.md5(value).hexdigest()


def _sqlite_now():
    """Mirror of Postgres now(): current UTC time.

    Several migrations default created_at/started_at/fetched_at to
    sa.text('now()'). SQLite accepts that in DDL (SQLAlchemy renders
    DEFAULT (now())) but has no now(), so the first INSERT into a
    migration-built SQLite DB fails with "no such function: now()".
    The format is the one SQLAlchemy itself stores for datetimes on
    SQLite; Postgres is untouched (it has a native now()).
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _register_sqlite_functions(dbapi_connection, _connection_record):
    # md5 is deterministic=True: SQLite only allows deterministic
    # functions in index expressions, and md5() is one. now() is
    # deliberately left non-deterministic: it is only ever used as a
    # column DEFAULT, evaluated fresh per row.
    dbapi_connection.create_function("md5", 1, _sqlite_md5, deterministic=True)
    dbapi_connection.create_function("now", 0, _sqlite_now)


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

    if connectable.dialect.name == "sqlite":
        event.listen(connectable, "connect", _register_sqlite_functions)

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
