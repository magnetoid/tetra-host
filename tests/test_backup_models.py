"""The tables behind backups: their defaults, their limits and their migration."""

import asyncio

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from app.db.base import Base
from app.db.session import _REPO_ROOT, ALEMBIC_INI, close_db, init_db, session_scope
from app.models import Backup, BackupMailbox, BackupPlan, BackupStorage, BackupStore

TABLES = {"backup_plans", "backup_stores", "backup_storage", "backups"}
MAIL_TABLES = {"backup_mailboxes", "mailbox_restores"}


def run(work):
    async def all_of_it():
        await init_db()
        try:
            return await work()
        finally:
            await close_db()

    return asyncio.run(all_of_it())


def test_a_plan_that_nobody_set_has_the_defaults():
    plan = BackupPlan.default("env-1", "team-1")
    assert (plan.time, plan.days_here, plan.days_away, plan.paused) == ("03:00", 3, 30, [])


def test_paused_apps_are_kept_as_a_list():
    async def work():
        async with session_scope() as session:
            plan = BackupPlan.default("env-1", "team-1")
            plan.paused = ["shop", "blog", "shop"]
            session.add(plan)
        async with session_scope() as session:
            return (await session.get(BackupPlan, "env-1")).paused

    assert run(work) == ["blog", "shop"]


def test_a_backup_starts_as_waiting_and_a_storage_as_unprotected():
    async def work():
        async with session_scope() as session:
            backup = Backup(tenant_id="t", environment_id="e", stack="shop", item="files:data", kind="files")
            storage = BackupStorage(id=1)
            session.add_all([backup, storage])
            await session.flush()
            return backup.status, backup.here_id, backup.away_id, backup.away_status, storage.protected

    assert run(work) == ("waiting", "", "", "", False)


def test_a_team_has_one_store():
    async def work():
        async with session_scope() as session:
            session.add_all([BackupStore(tenant_id="t", secret="a"), BackupStore(tenant_id="t", secret="b")])

    with pytest.raises(IntegrityError):
        run(work)


def test_mail_is_backed_up_every_six_hours_unless_somebody_says_otherwise():
    async def work():
        async with session_scope() as session:
            storage = BackupStorage(id=1)
            session.add(storage)
            await session.flush()
            return storage.mail_every_hours

    assert run(work) == 6


def test_a_mailbox_is_noted_once_in_a_backup():
    async def work():
        async with session_scope() as session:
            for team in ("team-1", "team-2"):
                session.add(BackupMailbox(
                    backup_id="b1", address="ana@shop.example", domain="shop.example", tenant_id=team,
                ))

    with pytest.raises(IntegrityError):
        run(work)


class Migrations:
    """A database without some tables, and a way to move it between versions."""

    def __init__(self, path, *, without):
        self.engine = create_engine(f"sqlite:///{path}")
        self.config = Config(str(ALEMBIC_INI))
        self.config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))
        with self.engine.begin() as connection:
            Base.metadata.create_all(
                connection, [t for t in Base.metadata.sorted_tables if t.name not in without]
            )

    def move(self, step, target):
        with self.engine.begin() as connection:
            self.config.attributes["connection"] = connection
            step(self.config, target)
        with self.engine.connect() as connection:
            return inspect(connection).get_table_names()

    def assert_as_the_models_say(self, tables):
        with self.engine.connect() as connection:
            looked = inspect(connection)
            for name in tables:
                table = Base.metadata.tables[name]
                made = {c["name"]: c["nullable"] for c in looked.get_columns(name)}
                assert made == {c.name: c.nullable for c in table.columns}, name
                assert {tuple(i["column_names"]) for i in looked.get_indexes(name)} == {
                    tuple(c.name for c in index.columns) for index in table.indexes
                }, name


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    database = Migrations(tmp_path / "before.db", without=TABLES)
    database.move(command.stamp, "0020_plugin_settings")
    assert TABLES <= set(database.move(command.upgrade, "0021_backups"))
    assert not TABLES & set(database.move(command.downgrade, "0020_plugin_settings"))
    assert TABLES <= set(database.move(command.upgrade, "head"))
    database.assert_as_the_models_say(TABLES)


def test_the_migration_adds_mail_backups(tmp_path):
    database = Migrations(tmp_path / "before.db", without=TABLES | MAIL_TABLES)
    database.move(command.stamp, "0020_plugin_settings")
    assert not MAIL_TABLES & set(database.move(command.upgrade, "0026_unfinished_installs"))
    with database.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO backup_storage (id, endpoint, bucket, key_id, secret, protected, problem)"
            " VALUES (1, 'https://s3.example', 'b', 'k', 's', 0, '')"
        ))
    assert MAIL_TABLES <= set(database.move(command.upgrade, "0027_mail_backups"))
    with database.engine.connect() as connection:
        kept = connection.execute(text("SELECT bucket, mail_every_hours FROM backup_storage")).one()
    assert tuple(kept) == ("b", 6)
    assert not MAIL_TABLES & set(database.move(command.downgrade, "0026_unfinished_installs"))
    assert MAIL_TABLES <= set(database.move(command.upgrade, "head"))
    database.assert_as_the_models_say(TABLES | MAIL_TABLES)


def test_the_migration_accepts_tables_that_the_panel_made_when_it_started(tmp_path):
    database = Migrations(tmp_path / "before.db", without=set())
    database.move(command.stamp, "0026_unfinished_installs")
    database.move(command.upgrade, "head")
    database.assert_as_the_models_say(TABLES | MAIL_TABLES)
