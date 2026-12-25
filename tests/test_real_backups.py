"""Backups with a real Docker, restic and Postgres: GitHub's machines run this (`real-docker` in
ci.yml). A second folder stands in for the storage off the server."""

import asyncio
import os
import subprocess
import time

import pytest
from backup_helpers import a_team, all_backups, change, ready

from app.config import get_settings
from app.db import close_db, init_db
from app.modules.backups import stores
from app.modules.backups.restore import Restores
from app.modules.backups.runner import BackupRunner
from app.services.restic import Repo

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

APP = "shop-real-backups"
COMPOSE = """
services:
  web:
    image: busybox:1.36
    command: ["sleep", "infinity"]
    volumes: ["files:/files", "empty:/empty"]
  once:
    image: busybox:1.36
    command: ["true"]
  db:
    image: postgres:16-alpine
    environment: {POSTGRES_USER: shop, POSTGRES_PASSWORD: "it's a \\"secret\\"", POSTGRES_DB: main}
    volumes: ["db:/var/lib/postgresql/data"]
volumes: {files: {}, empty: {}, db: {}}
"""
FILES = """cd /files && mkdir -p 'a b/c' && printf one > 'a b/c/with space.txt' \
&& printf two > "$(printf 'new\\nline.txt')" && printf three > ./-dash.txt && printf four > .hidden \
&& chmod 600 .hidden && chown 1000:1000 .hidden && ln -s .hidden link"""
SPOILT = "cd /files && rm -rf 'a b' ./-dash.txt && printf changed > .hidden && printf new > later.txt"
LOOK = "cd /files && find . | sort | cat -A && find . -type f -exec md5sum {} + | sort && ls -ln .hidden"


def compose(*args: str, given: str | None = None) -> str:
    done = subprocess.run(
        ["docker", "compose", "-p", APP, *args], input=given, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, (args, done.stdout, done.stderr)
    return done.stdout


def web(script: str) -> str:
    return compose("exec", "-T", "web", "sh", "-c", script)


def sql(database: str, statement: str) -> str:
    for _ in range(60):
        try:
            return compose("exec", "-T", "db", "psql", "-U", "shop", "-d", database, "-Atc", statement)
        except AssertionError as exc:
            if "starting up" not in str(exc) and "No such file" not in str(exc) and "refused" not in str(exc):
                raise
            time.sleep(1)
    raise AssertionError("Postgres didn't start")


def running() -> set[str]:
    return set(compose("ps", "--services", "--status", "running").split())


@pytest.fixture
def app():
    compose("-f", "-", "up", "-d", given=COMPOSE)
    # The image starts Postgres once for itself first, and only then for others.
    time.sleep(8)
    try:
        yield
    finally:
        subprocess.run(["docker", "compose", "-p", APP, "down", "--volumes"], check=False)


def test_everything_comes_back_as_it_was(app, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(get_settings(), "backup_keep_free_gb", 0)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setattr(
        stores, "away", lambda *args: Repo(location="/repo", password=args[-1], folder=elsewhere)
    )

    web(FILES)
    before = web(LOOK)
    assert "new$" in before and "with space" in before
    sql("main", "create table orders (id int, note text)")
    sql("main", "insert into orders values (1, 'it''s here'), (2, null)")
    sql("main", "create database second")
    sql("second", "create table visits as select generate_series(1, 1000) as n")

    asyncio.run(_there_and_back(before))


async def _there_and_back(before: str) -> None:
    await init_db()
    try:
        await ready()
        tenant, environment = await a_team(stack=APP)
        runner = BackupRunner()
        restores = Restores(runner)
        await runner.enqueue(tenant, environment, "manual")
        while await runner.work():
            pass
        made = {b.item: b for b in await all_backups()}
        assert set(made) == {"database:db", f"files:{APP}_files", f"files:{APP}_empty"}
        for backup in made.values():
            assert (backup.status, backup.away_status) == ("ok", "ok"), (backup.item, backup.error, backup.away_error)
            assert backup.here_id and backup.away_id and backup.here_id != backup.away_id

        async def restore(item: str) -> None:
            await restores.accept(tenant, made[item].id, APP)
            await restores.run(made[item].id)
            (now,) = [b for b in await all_backups() if b.id == made[item].id]
            assert (now.restore_status, now.restore_error) == ("ok", ""), item
            assert running() == {"web", "db"}, "what had done its work isn't started again"

        # From this server first, then from the storage alone.
        for only_away in (False, True):
            if only_away:
                for backup in made.values():
                    await change(backup.id, here_id="")
            web(SPOILT)
            web("printf new > /empty/later.txt")
            sql("main", "drop table orders")
            sql("main", "create table made_later (n int)")
            sql("second", "delete from visits")

            await restore(f"files:{APP}_files")
            assert web(LOOK) == before
            await restore(f"files:{APP}_empty")
            assert web("ls -A /empty") == ""
            await restore("database:db")
            assert sql("main", "select * from orders order by id") == "1|it's here\n2|\n"
            assert sql("second", "select count(*), sum(n) from visits") == "1000|500500\n"
            assert sql("main", "select to_regclass('made_later') is null") == "t\n"

        # Forgetting one leaves the others whole, in both places.
        await runner.drop([made["database:db"]], "away")
        left = subprocess.run(
            ["docker", "ps", "-a", "--filter", "name=tetra-backup-", "-q"],
            capture_output=True, text=True, check=True,
        ).stdout
        assert left == ""
    finally:
        await close_db()
