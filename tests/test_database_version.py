"""On PostgreSQL the tables come from migrations alone, and the panel starts only on a database that has them."""

import asyncio

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from app.db import close_db, get_engine, init_db, versions
from app.db.base import Base

HOW = "Run: .venv/bin/alembic upgrade head"


@pytest.fixture
def database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'some.db'}")
    with engine.begin() as connection:
        yield connection
    engine.dispose()


def is_at(database, version: str) -> None:
    database.execute(text("CREATE TABLE tenants (id INTEGER)"))
    database.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
    database.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": version})


def refusal(database) -> str:
    with pytest.raises(versions.DatabaseNotReady) as refused:
        versions.ready_to_start(database)
    return str(refused.value)


def test_an_empty_database_is_refused(database):
    assert refusal(database) == f"The panel's database is empty. {HOW}"


def test_one_that_is_behind_is_refused(database):
    is_at(database, "0032_app_volumes")
    assert refusal(database) == (
        f"The panel's database is at 0032_app_volumes and needs {versions.newest()}. {HOW}"
    )


def test_tables_without_a_version_are_refused(database):
    database.execute(text("CREATE TABLE tenants (id INTEGER)"))
    assert refusal(database) == "The panel's database has tables but no version. Nothing was changed."


def test_the_newest_starts(database):
    is_at(database, versions.newest())
    versions.ready_to_start(database)


def test_one_that_is_newer_than_the_code_starts(database, monkeypatch):
    """After a deployment is taken back, the old code meets the new tables."""
    said = []
    monkeypatch.setattr(versions.logger, "warning", lambda text, *values: said.append(text % values))
    is_at(database, "9999_from_tomorrow")
    versions.ready_to_start(database)
    assert len(said) == 1 and "9999_from_tomorrow" in said[0]


# ── With a server ────────────────────────────────────────────────


def upgrade() -> None:
    command.upgrade(Config("alembic.ini"), "head")


def ask(question):
    async def go():
        async with get_engine().connect() as connection:
            answer = await connection.run_sync(question)
        await close_db()
        return answer

    return asyncio.run(go())


def tables() -> set[str]:
    return ask(lambda connection: set(inspect(connection).get_table_names()))


@pytest.mark.needs_postgres
@pytest.mark.empty_database
def test_upgrade_makes_a_new_database():
    upgrade()
    assert ask(versions.of) == versions.newest()
    assert tables() == set(Base.metadata.tables) | {"alembic_version"}
    upgrade()
    assert ask(versions.of) == versions.newest()


@pytest.mark.needs_postgres
@pytest.mark.empty_database
def test_the_models_and_the_migrations_agree():
    upgrade()
    command.check(Config("alembic.ini"))


@pytest.mark.needs_postgres
@pytest.mark.empty_database
def test_asking_for_the_version_makes_no_table():
    command.current(Config("alembic.ini"))
    assert tables() == set()


@pytest.mark.needs_postgres
@pytest.mark.empty_database
def test_init_db_makes_no_table():
    with pytest.raises(versions.DatabaseNotReady):
        asyncio.run(init_db())
    asyncio.run(close_db())
    assert tables() == set()


@pytest.mark.needs_postgres
@pytest.mark.empty_database
def test_upgrade_leaves_tables_without_a_version_alone():
    async def somebody_elses() -> None:
        async with get_engine().begin() as connection:
            await connection.execute(text("CREATE TABLE theirs (id INTEGER)"))
        await close_db()

    asyncio.run(somebody_elses())
    with pytest.raises(versions.DatabaseNotReady, match="has tables but no version"):
        upgrade()
    assert tables() == {"theirs"}


@pytest.mark.needs_postgres
def test_a_change_of_a_model_without_a_migration_is_noticed(monkeypatch):
    from alembic.util import CommandError
    from sqlalchemy import Column, Integer, MetaData, Table

    more = MetaData()
    for table in Base.metadata.tables.values():
        table.to_metadata(more)
    Table("forgotten", more, Column("id", Integer, primary_key=True))
    monkeypatch.setattr(Base, "metadata", more)
    with pytest.raises(CommandError):
        command.check(Config("alembic.ini"))

