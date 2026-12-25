"""The tables behind backups: their defaults, their limits and their migration."""

import asyncio

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError

from alembic import command
from app.db.base import Base
from app.db.session import _REPO_ROOT, ALEMBIC_INI, close_db, init_db, session_scope
from app.models import Backup, BackupPlan, BackupStorage, BackupStore

TABLES = {"backup_plans", "backup_stores", "backup_storage", "backups"}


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


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'before.db'}")
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))

    def move(step, target):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, target)
        with engine.connect() as connection:
            return inspect(connection).get_table_names()

    with engine.begin() as connection:
        Base.metadata.create_all(
            connection, [t for t in Base.metadata.sorted_tables if t.name not in TABLES]
        )
    move(command.stamp, "0020_plugin_settings")
    assert TABLES <= set(move(command.upgrade, "0021_backups"))
    with engine.connect() as connection:
        looked = inspect(connection)
        for name in TABLES:
            made = {c["name"]: c["nullable"] for c in looked.get_columns(name)}
            meant = {c.name: c.nullable for c in Base.metadata.tables[name].columns}
            assert made == meant, name
    assert not TABLES & set(move(command.downgrade, "0020_plugin_settings"))
    assert TABLES <= set(move(command.upgrade, "head"))
