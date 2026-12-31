"""Alembic migration environment for Tetra Host.

This file supports two invocation modes:

* **CLI** (``alembic upgrade head`` / ``alembic revision --autogenerate``): it
  builds its own async engine from the application ``Settings`` so migrations
  always target the same ``DATABASE_URL`` (and async-driver normalisation) as
  the running app.
* **In-process**: application code may pass a live SQLAlchemy connection via
  ``config.attributes["connection"]`` to reuse the app's engine/transaction.
  (The app's normal path is the lightweight stamp in ``app.db.session`` — this
  hook exists for completeness and for tooling that wants a shared connection.)

``target_metadata`` is the app's declarative ``Base.metadata`` with every model
imported, so ``--autogenerate`` sees the full schema.
"""

from __future__ import annotations

import asyncio
import json
from logging.config import fileConfig

from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import JSON, pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import app.models  # noqa: F401  — registers every table on Base.metadata
from alembic import context
from app.config import get_settings
from app.db import tables_at_0033, versions
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    # Read at call time so tests / env overrides are respected.
    return get_settings().database_url


def _other_default(_context, _found, column, found_default, _default, wanted_default) -> bool | None:
    """Whether a default differs. PostgreSQL can't compare JSON, which is how Alembic would ask it.
    ``None`` leaves every other column to Alembic."""
    if not isinstance(column.type, JSON):
        return None
    if found_default is None or wanted_default is None:
        return found_default is not wanted_default
    return _value(found_default) != _value(wanted_default)


def _value(default: str):
    return json.loads(default.split("::")[0].strip("'"))


def _is_a_move() -> bool:
    """`upgrade` and the like, not a question such as `current` or `check`."""
    try:
        context.get_revision_argument()
    except KeyError:
        return False
    return True


def _prepare_postgres(connection: Connection) -> None:
    """The first migrations change tables that SQLite's start made. A new PostgreSQL database gets
    the tables of a later day at once, and goes on from there."""
    # The panel still runs while a deploy migrates. Waiting without an end would stop both.
    connection.execute(text("SET LOCAL lock_timeout = '120s'"))
    if versions.is_empty(connection):
        here = context.get_context()
        tables_at_0033.create(Operations(here))
        here.stamp(ScriptDirectory.from_config(config), tables_at_0033.VERSION)


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a DB connection (``alembic upgrade --sql``)."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=_other_default,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=_other_default,
    )
    with context.begin_transaction():
        if connection.dialect.name == "postgresql" and _is_a_move():
            _prepare_postgres(connection)
        context.run_migrations()


async def _run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = _database_url()
    # The panel still runs while a deploy migrates. SQLite lets one write at a time, and gives up
    # after five seconds by itself.
    patience = {"timeout": 120} if configuration["sqlalchemy.url"].startswith("sqlite") else {}
    connectable = async_engine_from_config(
        configuration, prefix="sqlalchemy.", poolclass=pool.NullPool, connect_args=patience
    )
    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _do_run_migrations(connection)
    else:
        asyncio.run(_run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
