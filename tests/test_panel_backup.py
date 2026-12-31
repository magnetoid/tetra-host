"""The panel's own backup: what is in it, and that it doesn't depend on the plugin."""

import asyncio
import sqlite3
from datetime import timedelta
from pathlib import Path

import databases
import pytest
from backup_helpers import NIGHT, World, one, ready, run, work_all

from app.config import get_settings
from app.db import session_scope
from app.models.plugin_state import PluginSwitch
from app.modules.backups import panel
from app.modules.backups.stores import BackupsNotReady
from app.services.plugin_state import PLATFORM


@pytest.fixture
def world(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(settings, "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "engine_stacks_dir", str(tmp_path / "stacks"))
    (tmp_path / "stacks").mkdir()
    return World()


def watched(world, monkeypatch):
    """What restic would see at the moment it copies."""
    seen = {}

    async def backup(repo, source, tags, *, host, inside=None):
        folder = Path(source.source)
        seen["names"] = sorted(p.name for p in folder.iterdir())
        if databases.ON_POSTGRES:
            seen["dump"] = (folder / panel.DUMP).read_bytes()
        else:
            with sqlite3.connect(folder / panel.DATABASE) as copy:
                seen["tables"] = {r[0] for r in copy.execute("select name from sqlite_master")}
        seen["inside"] = [(m.target, m.read_only) for m in inside]
        return await original(repo, source, tags, host=host)

    original = world.backup
    monkeypatch.setattr(world, "backup", backup)
    return seen


@pytest.mark.needs_sqlite
def test_it_holds_the_database_the_settings_and_the_files_of_apps(world, monkeypatch, tmp_path):
    (tmp_path / "secret.env").write_text("APP_SECRET=x")
    monkeypatch.setattr(panel, "_SETTINGS", (str(tmp_path / "secret.env"), str(tmp_path / "gone.env")))
    seen = watched(world, monkeypatch)

    async def work():
        await ready()
        await world.runner.enqueue_panel("manual")
        await work_all(world)
        return await one(kind="panel")

    backup = run(work)
    assert (backup.status, backup.away_status, backup.tenant_id) == ("ok", "ok", "")
    assert seen["names"] == ["secret.env", "stacks", "tetra_host.db"]
    assert {"tenants", "backups", "backup_stores"} <= seen["tables"]
    assert seen["inside"] == [("/source/stacks", True)]
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.needs_postgres
def test_it_holds_a_dump_the_settings_and_the_files_of_apps(world, monkeypatch, tmp_path):
    (tmp_path / "secret.env").write_text("APP_SECRET=x")
    monkeypatch.setattr(panel, "_SETTINGS", (str(tmp_path / "secret.env"),))
    seen = watched(world, monkeypatch)

    async def work():
        await ready()
        await world.runner.enqueue_panel("manual")
        await work_all(world)
        return await one(kind="panel")

    backup = run(work)
    assert (backup.status, backup.away_status) == ("ok", "ok")
    assert seen["names"] == ["secret.env", "stacks", "tetra_host.dump"]
    assert seen["dump"] == world.dumped
    assert seen["inside"] == [("/source/stacks", True)]
    assert list((tmp_path / "work").iterdir()) == []


SERVER = "postgresql+asyncpg://panel:s3cret@127.0.0.1:5433/tetra%27s"


def test_a_dump_is_read_back_and_no_command_holds_the_password(world, monkeypatch, tmp_path):
    """Everybody on the server can see the words of a command."""
    monkeypatch.setattr(get_settings(), "database_url", SERVER)
    (tmp_path / "copy").mkdir()
    asyncio.run(panel.copy_into(tmp_path / "copy", world.engine))
    dump, read = world.scripts
    assert dump == """exec pg_dump --format=custom --username=panel --dbname='tetra'"'"'s'"""
    assert read.startswith("pg_restore --list")
    assert (tmp_path / "copy" / panel.DUMP).read_bytes() == world.dumped


@pytest.mark.parametrize("part", ["dump", "load"])
def test_a_dump_that_failed_or_cant_be_read_is_no_backup(world, monkeypatch, tmp_path, part):
    monkeypatch.setattr(get_settings(), "database_url", SERVER)
    world.broken[part] = "fail"
    with pytest.raises(BackupsNotReady, match="^The panel's database couldn't be copied.$"):
        asyncio.run(panel.copy_into(tmp_path, world.engine))


@pytest.mark.needs_postgres
def test_what_failed_never_reaches_the_store(world):
    async def work():
        await ready()
        await world.runner.enqueue_panel("manual")
        world.broken["load"] = "fail"
        await work_all(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.error) == ("error", "The panel's database couldn't be copied.")
    assert not [what for what in world.said if what.startswith("backup ")]


def test_another_database_is_said_in_words(world, monkeypatch):
    async def work():
        await ready()
        await world.runner.enqueue_panel("manual")
        monkeypatch.setattr(get_settings(), "database_url", "mysql://db/x")
        with pytest.raises(BackupsNotReady):
            await panel.copy_into(Path("/nowhere"), world.engine)
        await work_all(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.error) == (
        "error", "The panel's database is of a kind that can't be backed up.",
    )


def test_it_runs_each_night_even_with_the_plugin_off(world):
    async def work():
        await ready()
        async with session_scope() as session:
            session.add(PluginSwitch(tenant_id=PLATFORM, plugin_key="backups", enabled=False))
        times = [
            NIGHT.replace(hour=2, minute=30), NIGHT.replace(hour=2, minute=31),
            NIGHT + timedelta(days=1),
        ]
        started = []
        for world.now in times:
            started.append(await world.runner.run_due_panel(world.now))
            await work_all(world)
        return started

    assert run(work) == [True, False, True]


def test_it_waits_for_the_recovery_key(world):
    async def work():
        with pytest.raises(BackupsNotReady):
            await world.runner.enqueue_panel("manual")
        return await world.runner.run_due_panel(NIGHT)

    assert run(work) is False
