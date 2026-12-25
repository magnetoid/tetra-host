"""What a restart of the panel cut off, what goes with an app, and who hears of a failure."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from backup_helpers import (
    DB_KEY,
    FILES_KEY,
    NIGHT,
    WEB,
    World,
    a_team,
    all_backups,
    change,
    one,
    ready,
    run,
    work_all,
)
from sqlalchemy import delete

from app.config import get_settings
from app.db import session_scope
from app.models import NotificationChannel, WorkspaceApp
from app.modules.backups import nightly
from app.modules.backups import restore as restore_module
from app.modules.backups import runner as runner_module
from app.modules.backups.restore import Restores
from app.modules.backups.runner import CUT_OFF, PAUSED
from app.modules.backups.stores import ones_turn
from app.services.docker_engine import DockerEngineError
from app.services.notifications import KNOWN_EVENTS, NotificationService
from app.services.removals import data_is_gone
from app.services.restic import ResticError

DAY = timedelta(days=1)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(runner_module, "utc_now", lambda: NIGHT)
    made = World()
    WEB["State"] = {"Running": True}
    return made


async def backed_up(world, **storage):
    await ready(**storage)
    team = await a_team()
    await world.runner.enqueue(*team, "manual")
    await work_all(world)
    world.said.clear()
    return team


def test_a_backup_that_was_cut_off_is_made_once_more_and_not_twice(world):
    async def work():
        await backed_up(world)
        backup = await one(item=FILES_KEY)
        await change(backup.id, status="running")
        await world.runner.recover()
        waiting = await one(item=FILES_KEY)
        await world.runner._claim()
        await world.runner.recover()
        return waiting, await one(item=FILES_KEY)

    waiting, given_up = run(work)
    assert (waiting.status, waiting.error) == ("waiting", CUT_OFF)
    assert (given_up.status, given_up.error) == ("error", CUT_OFF)


def test_the_second_try_forgets_why_there_was_one(world):
    async def work():
        await backed_up(world)
        await change((await one(item=FILES_KEY)).id, status="running")
        await world.runner.recover()
        await work_all(world)
        return await one(item=FILES_KEY)

    backup = run(work)
    assert (backup.status, backup.error) == ("ok", "")


def test_leftover_containers_and_dumps_are_removed(world, monkeypatch):
    asked = []

    async def docker(argv, stdin, env):
        asked.append(argv[1:])
        return 0, "tetra-backup-1\nmy-tetra-backup-2\n" if "ps" in argv else "", ""

    async def work():
        folder = Path(get_settings().backup_work_dir) / "old"
        folder.mkdir(parents=True)
        (folder / "dump.sql").write_text("secret")
        monkeypatch.setattr(world.engine, "_run", docker)
        await world.runner.recover()
        return folder.exists()

    assert run(work) is False
    assert asked[-1] == ["rm", "--force", "tetra-backup-1"]


def test_an_app_that_stood_still_goes_on(world):
    async def work():
        await backed_up(world)
        await change((await one(item=FILES_KEY)).id, status="running", step=PAUSED)
        await world.runner.recover()

    run(work)
    assert "compose -p shop unpause" in world.said


def test_a_copy_that_was_cut_off_is_tried_again_at_once(world):
    async def work():
        await backed_up(world)
        await change((await one(item=FILES_KEY)).id, away_status="running", away_id="")
        await world.runner.recover()
        return await world.runner.retry_away(world.now), await one(item=FILES_KEY)

    tried, backup = run(work)
    assert (tried, backup.away_status) == (1, "ok")


def test_a_restore_that_was_cut_off_goes_back(world):
    async def work():
        await backed_up(world)
        backup, before = await one(item=FILES_KEY), await one(item=DB_KEY)
        # Any good backup of the same thing does for the state before.
        await change(before.id, item=FILES_KEY, trigger="before_restore", here_id="was")
        await change(backup.id, restore_status="running", restore_before_id=before.id)
        await Restores(world.runner).recover()
        return await one(item=FILES_KEY, trigger="manual")

    backup = run(work)
    assert backup.restore_status == "error"
    assert backup.restore_error == (
        "The restore failed. shop is as it was. The panel restarted during the restore."
    )
    said = [s for s in world.said if s.startswith(("compose", "restore"))]
    assert said == ["compose -p shop stop", "restore here was", "compose -p shop start"]


def test_a_restore_that_had_changed_nothing_says_so(world):
    async def work():
        await backed_up(world)
        await change((await one(item=FILES_KEY)).id, restore_status="running")
        await Restores(world.runner).recover()
        return (await one(item=FILES_KEY)).restore_error

    assert run(work) == (
        "The panel restarted before anything was changed. Start the restore again."
    )
    assert not [s for s in world.said if s.startswith("compose")]


@pytest.mark.parametrize("data", [True, False])
def test_backups_here_go_with_the_data_of_an_app_and_those_away_stay(world, data):
    async def work():
        tenant, _ = await backed_up(world)
        async with session_scope() as session:
            await session.execute(delete(WorkspaceApp))
            if data:
                await data_is_gone(session, tenant, "shop")
        await world.runner.drop_old(NIGHT + timedelta(hours=1))
        return await all_backups()

    rows = run(work)
    assert [bool(b.here_id) for b in rows] == [not data] * 2
    assert all(b.away_id for b in rows)


def test_a_new_app_of_the_same_name_doesnt_keep_the_old_ones(world):
    async def work():
        tenant, _ = await backed_up(world)
        async with session_scope() as session:
            await data_is_gone(session, tenant, "shop")
        await world.runner.drop_old(NIGHT + timedelta(hours=1))
        return [b.here_id for b in await all_backups()]

    assert run(work) == ["", ""]


def test_the_team_hears_of_a_failure_once_a_day_and_without_names_of_files(world, monkeypatch):
    sent = []

    def hook(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200)

    original = NotificationService.__init__
    monkeypatch.setattr(
        NotificationService, "__init__",
        lambda self, session, **_: original(self, session, transport=httpx.MockTransport(hook)),
    )

    async def work():
        await ready()
        tenant, environment = await a_team()
        async with session_scope() as session:
            session.add(NotificationChannel(
                tenant_id=tenant, name="Chat", url="https://hooks.test", secret="s", events="*"
            ))
        world.containers = [WEB]
        world.broken["backup"] = ResticError("can't read /uploads/anna.pdf")
        counts = []
        for hours in (0, 1, 25):
            world.now = NIGHT + timedelta(hours=hours)
            await world.runner.enqueue(tenant, environment, "manual")
            await work_all(world)
            counts.append(await world.runner.tell(world.now))
        world.broken = {"copy": ResticError("no answer")}
        world.now += DAY
        await world.runner.enqueue(tenant, environment, "manual")
        await work_all(world)
        counts.append(await world.runner.tell(world.now))
        counts.append(await world.runner.tell(world.now + DAY))
        return counts

    assert run(work) == [1, 0, 1, 0, 1]
    assert [s["event"] for s in sent] == ["backup.failed", "backup.failed", "backup.copy_late"]
    assert {s["event"] for s in sent} <= set(KNOWN_EVENTS)
    assert "anna" not in json.dumps(sent) and "uploads" not in json.dumps(sent)
    assert sent[0]["data"]["app"] == "shop" and sent[0]["data"]["kind"] == "files"


def test_what_was_cut_off_is_put_right_once_docker_answers(world, monkeypatch):
    async def work():
        await backed_up(world)
        await change((await one(item=FILES_KEY)).id, status="running")
        original, answers = world.engine.remove_named, [DockerEngineError("Docker is not available", 503)]

        async def remove_named(prefix):
            if answers:
                raise answers.pop()
            return await original(prefix)

        monkeypatch.setattr(world.engine, "remove_named", remove_named)
        monkeypatch.setattr(nightly, "BackupRunner", lambda: world.runner)
        monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
        nightly.recover()
        await nightly._worker
        before = (await one(item=FILES_KEY)).status
        nightly.start_work()
        await nightly._worker
        return before, (await one(item=FILES_KEY)).status

    assert run(work) == ("running", "ok")


def test_a_restore_of_this_panel_isnt_taken_for_one_that_was_cut_off(world):
    async def work():
        tenant, _ = await backed_up(world)
        backup = await one(item=FILES_KEY)
        restores = Restores(world.runner)
        async with ones_turn():
            await restores.start(tenant, backup.id, "shop")
            done = await restores.recover()
        await asyncio.gather(*restore_module._tasks)
        return done, (await one(item=FILES_KEY, trigger="manual")).restore_status

    assert run(work) == (0, "ok")


async def _cut_off_restore(world):
    await backed_up(world)
    backup, before = await one(item=FILES_KEY), await one(item=DB_KEY)
    await change(before.id, item=FILES_KEY, trigger="before_restore", here_id="was")
    await change(backup.id, restore_status="running", restore_before_id=before.id)


def _minutes(world, monkeypatch):
    monkeypatch.setattr(nightly, "BackupRunner", lambda: world.runner)
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    async def minute():
        nightly.start_work()
        await nightly._worker
        return (await one(item=FILES_KEY, trigger="manual")).restore_status

    return minute


@pytest.mark.parametrize("broken,problem", [
    ("restore", ResticError("no answer")), ("compose -p shop start", "fail"),
])
def test_going_back_is_tried_each_minute_until_it_works(world, monkeypatch, broken, problem):
    minute = _minutes(world, monkeypatch)

    async def work():
        await _cut_off_restore(world)
        world.broken[broken] = problem
        nightly.recover()
        await nightly._worker
        seen = [(await one(item=FILES_KEY, trigger="manual")).restore_status, await minute()]
        world.broken.clear()
        return [*seen, await minute()], await one(item=FILES_KEY, trigger="manual")

    seen, backup = run(work)
    assert seen == ["running", "running", "error"]
    assert backup.restore_error.startswith("The restore failed. shop is as it was.")
    assert world.said[-1] == "compose -p shop start"


def test_going_back_is_given_up_after_an_hour_so_that_other_backups_go_on(world, monkeypatch):
    minute = _minutes(world, monkeypatch)

    async def work():
        await _cut_off_restore(world)
        world.broken["restore"] = ResticError("no answer")
        nightly.recover()
        await nightly._worker
        world.now += timedelta(minutes=59)
        seen = [await minute()]
        world.now += timedelta(minutes=2)
        return [*seen, await minute()], await one(item=FILES_KEY, trigger="manual"), nightly._half_done

    seen, backup, half_done = run(work)
    assert (seen, half_done) == (["running", "error"], False)
    assert "Restore its backup of 24 December, 03:00 UTC." in backup.restore_error


def test_what_can_never_go_back_isnt_tried_again(world):
    async def work():
        await _cut_off_restore(world)
        world.containers = []
        await Restores(world.runner).recover()
        return await one(item=FILES_KEY, trigger="manual")

    backup = run(work)
    assert backup.restore_status == "error" and "The app is gone" in backup.restore_error
