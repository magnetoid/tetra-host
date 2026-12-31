"""Restoring: the present state first, then the backup, and back again when that fails."""

import asyncio

import pytest
from backup_helpers import (
    DATABASE,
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
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment
from app.models.backup import Backup, BackupPlan
from app.modules.backups.restore import BackupNotFound, Restores, WrongName
from app.modules.backups.runner import GB
from app.modules.backups.service import of_environment
from app.modules.backups.stores import BackupsNotReady
from app.services.app_turns import (
    button_works,
    no_button_works,
    one_at_a_time,
    refuse_while_restored,
)
from app.services.docker_engine import DockerEngineError
from app.services.restic import ResticError


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    made = World()
    for part in (WEB, DATABASE):
        part["State"] = {"Running": True}
    return made


async def backed_up(world, *, storage=True):
    await ready(storage=storage)
    team = await a_team()
    await world.runner.enqueue(*team, "manual")
    await work_all(world)
    world.said.clear()
    return team[0]


async def restore(world, tenant, item, confirm="shop"):
    backup = await one(item=item, trigger="manual")
    restores = Restores(world.runner)
    await restores.accept(tenant, backup.id, confirm)
    await restores.run(backup.id)
    return await one(item=item, trigger="manual")


def steps(world):
    kept = ("backup", "restore", "load", "copy", "compose")
    return [s for s in world.said if s.startswith(kept)]


def test_files_the_present_state_first_then_stop_put_back_and_start(world):
    async def work():
        return await restore(world, await backed_up(world), FILES_KEY), await all_backups()

    backup, rows = run(work)
    assert (backup.restore_status, backup.restore_error) == ("ok", "") and backup.restored_at
    assert steps(world) == [
        "backup here shop_uploads", "compose -p shop stop", "restore here snap-2",
        "compose -p shop start db web", "copy snap-3",
    ]
    before = next(b for b in rows if b.trigger == "before_restore")
    assert (before.status, before.away_status, backup.restore_before_id) == ("ok", "ok", before.id)


def test_a_database_stays_up_while_the_rest_stands_still(world):
    async def work():
        return await restore(world, await backed_up(world), DB_KEY)

    assert run(work).restore_status == "ok"
    said = steps(world)
    assert said[1:] == [
        "restore here snap-1", "compose -p shop start db", "compose -p shop stop web", "load",
        "compose -p shop start db web", "copy snap-3",
    ]


def test_what_had_done_its_work_isnt_started_again(world):
    async def work():
        tenant = await backed_up(world)
        world.containers = [WEB, {**DATABASE, "State": {"Running": False}}]
        return await restore(world, tenant, FILES_KEY)

    run(work)
    assert "compose -p shop start web" in world.said


def test_nothing_is_touched_when_the_present_state_cant_be_backed_up(world):
    async def work():
        tenant = await backed_up(world)
        world.broken["backup here"] = ResticError("Some files couldn't be read.")
        return await restore(world, tenant, FILES_KEY)

    backup = run(work)
    assert backup.restore_status == "error"
    assert backup.restore_error == (
        "shop couldn't be backed up first, so nothing was changed. Some files couldn't be read."
    )
    assert steps(world) == ["backup here shop_uploads"]


def test_it_comes_from_the_storage_when_there_is_none_here(world):
    async def work():
        tenant = await backed_up(world)
        await change((await one(item=FILES_KEY)).id, here_id="")
        return await restore(world, tenant, FILES_KEY)

    assert run(work).restore_status == "ok" and "restore away far-snap-2" in world.said


@pytest.mark.parametrize("item,broken,problem", [
    (FILES_KEY, "restore", ResticError("The backups weren't found there.")),
    (DB_KEY, "load", True),
])
def test_one_that_fails_puts_back_what_was_there(world, item, broken, problem):
    async def work():
        tenant = await backed_up(world)
        world.broken[broken] = [problem]
        return await restore(world, tenant, item)

    backup = run(work)
    assert backup.restore_status == "error"
    assert backup.restore_error.startswith("The restore failed. shop is as it was.")
    assert [s for s in world.said if s.startswith("restore")][-1] == "restore here snap-3"
    assert "compose -p shop start db web" in world.said


def test_when_going_back_fails_too_it_says_which_backup_to_use(world):
    async def work():
        tenant = await backed_up(world)
        world.broken["restore"] = ResticError("no")
        return await restore(world, tenant, FILES_KEY)

    said = run(work).restore_error
    assert said.startswith("The restore failed, and so did going back. shop may be stopped.")
    assert "Restore its backup of 24 December, 03:00 UTC." in said
    assert not [s for s in world.said if "start" in s]


def test_what_cant_be_restored_is_refused_in_words(world):
    async def work():
        tenant = await backed_up(world)
        restores = Restores(world.runner)
        backup = await one(item=FILES_KEY)
        said = []

        async def refused(kind, *, team=tenant, name="shop"):
            with pytest.raises(kind) as problem:
                await restores.accept(team, backup.id, name)
            said.append(str(problem.value))

        await refused(WrongName, name="shp")
        await refused(BackupNotFound, team="another-team")
        async with session_scope() as session:
            deployment = Deployment(tenant_id=tenant, project="shop", status="building")
            session.add(deployment)
        await refused(BackupsNotReady)
        async with session_scope() as session:
            await session.delete(deployment)
        world.containers = [DATABASE]
        await refused(BackupsNotReady)
        world.containers = [WEB]
        await change((await one(item=DB_KEY)).id, restore_status="running")
        await refused(BackupsNotReady)
        return said, await one(item=FILES_KEY)

    said, backup = run(work)
    assert said[0] == "Type shop to restore it."
    assert said[2:] == [
        "shop is being deployed. Restore it when that is done.",
        "The app is gone, or no longer has this.", "shop is being restored already.",
    ]
    assert backup.restore_status == ""


def test_the_panels_own_backup_isnt_restored_from_the_panel(world):
    async def work():
        await ready()
        await world.runner.enqueue_panel("manual")
        await work_all(world)
        with pytest.raises(BackupNotFound):
            await Restores(world.runner).accept("", (await one()).id, "panel")

    run(work)


def test_an_empty_volume_becomes_empty_again(world):
    async def work():
        world.bytes = 0
        tenant = await backed_up(world)
        world.bytes = 1000
        return await restore(world, tenant, FILES_KEY)

    assert run(work).restore_status == "ok"
    said = [s for s in world.said if s.startswith(("empty", "restore"))]
    assert said == ["empty shop_uploads", "restore here snap-2"]


@pytest.mark.parametrize("item", [FILES_KEY, DB_KEY])
def test_one_that_doesnt_fit_on_the_disk_changes_nothing(world, item):
    async def work():
        world.bytes = 40 * GB
        tenant = await backed_up(world)
        world.bytes, world.free = 1000, 30 * GB
        return await restore(world, tenant, item)

    backup = run(work)
    assert backup.restore_status == "error"
    assert "Not enough space" in backup.restore_error and "nothing was changed" in backup.restore_error
    assert not [s for s in world.said if s.startswith("restore") or "stop" in s]


def test_a_database_that_is_stopped_is_started_first(world):
    async def work():
        tenant = await backed_up(world)
        DATABASE["State"] = {"Running": False}
        return await restore(world, tenant, DB_KEY)

    assert run(work).restore_status == "ok"
    assert world.said.index("compose -p shop start db") < world.said.index("dump")


def test_it_stops_again_when_nothing_could_be_restored(world):
    async def work():
        tenant = await backed_up(world)
        DATABASE["State"] = {"Running": False}
        world.broken["dump"] = [True]
        return await restore(world, tenant, DB_KEY)

    assert "nothing was changed" in run(work).restore_error
    assert "compose -p shop stop db" in world.said


def test_a_deployment_waits_until_the_restore_is_done(world):
    order = []

    async def work():
        tenant = await backed_up(world)
        original = world.engine.stop_stack

        async def stop(stack):
            async def deploy():
                async with one_at_a_time("shop"):
                    order.append(world.said[-1])

            order.append(asyncio.create_task(deploy()))
            await asyncio.sleep(0)
            with pytest.raises(DockerEngineError, match="being restored"):
                refuse_while_restored("shop")
            return await original(stack)

        world.engine.stop_stack = stop
        backup = await restore(world, tenant, FILES_KEY)
        await order[0]
        refuse_while_restored("shop")
        return backup

    assert run(work).restore_status == "ok"
    assert order[1] != "compose -p shop stop", "the data was back and the app started"
    assert "restore here snap-2" in world.said


def is_being_restored(stack: str) -> bool:
    try:
        refuse_while_restored(stack)
    except DockerEngineError:
        return True
    return False


def test_buttons_a_restore_and_a_deployment_never_wait_for_each_other_forever(world):
    """The backup that a restore makes first pauses the app too."""
    ended = []

    async def work():
        tenant = await backed_up(world)
        at_work, go = asyncio.Event(), asyncio.Event()

        async def nobody_deploys():
            return False

        async def press(button):
            try:
                async with button_works("shop", nobody_deploys):
                    at_work.set()
                    await go.wait()
                    world.said.append(f"compose {button}")
            except DockerEngineError as exc:
                ended.append((button, exc.message))

        async def deploy():
            async with one_at_a_time("shop"):
                await no_button_works("shop")
                world.said.append("compose deployed")

        async with session_scope() as session:
            backup = await one(item=FILES_KEY)
            plan = BackupPlan.default(backup.environment_id, tenant)
            plan.paused = ["shop"]
            session.add(plan)
        stop = asyncio.create_task(press("stopped"))
        await at_work.wait()
        start = asyncio.create_task(press("started"))
        await asyncio.sleep(0)
        restoring = asyncio.create_task(restore(world, tenant, FILES_KEY))
        async with asyncio.timeout(10):
            while not is_being_restored("shop"):
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
        assert steps(world) == [], "nothing is touched before the button is done"
        deployment = asyncio.create_task(deploy())
        go.set()
        async with asyncio.timeout(10):
            await asyncio.gather(stop, start, deployment)
            return await restoring

    assert run(work).restore_status == "ok"
    assert ended == [("started", "shop is being restored. Try again when that is done.")]
    assert [s for s in steps(world) if not s.startswith("copy")] == [
        "compose stopped", "compose -p shop pause", "backup here shop_uploads", "compose -p shop unpause",
        "compose -p shop stop", "restore here snap-2", "compose -p shop start db web", "compose deployed",
    ]


@pytest.mark.parametrize("broken", [None, "load"])
def test_a_database_that_was_stopped_is_stopped_again(world, broken):
    async def work():
        tenant = await backed_up(world)
        world.containers = [WEB, {**DATABASE, "State": {"Running": False}}]
        if broken:
            world.broken[broken] = [True]
        return await restore(world, tenant, DB_KEY)

    assert run(work).restore_status == ("error" if broken else "ok")
    ups_and_downs = [s for s in world.said if s.startswith("compose")]
    assert ups_and_downs[-2:] == ["compose -p shop start web", "compose -p shop stop db"]


def test_an_app_that_was_stopped_altogether_stays_so(world):
    async def work():
        tenant = await backed_up(world)
        world.containers = [{**part, "State": {"Running": False}} for part in (WEB, DATABASE)]
        return await restore(world, tenant, DB_KEY)

    assert run(work).restore_status == "ok"
    assert [s for s in world.said if s.startswith("compose")][-1] == "compose -p shop stop db"


def test_a_name_that_is_another_teams_by_now_gives_nothing_away(world):
    """The first deployment of this team's app failed and gave its name back."""
    async def work():
        tenant, environment = await a_team(runs=False)
        await a_team("other")
        await ready()
        async with session_scope() as session:
            seen = await of_environment(session, tenant, environment, world.engine)
        assert seen.apps == []
        assert await world.runner.enqueue(tenant, environment, "manual") == []

        # One from the time when the app was this team's.
        async with session_scope() as session:
            session.add(Backup(
                tenant_id=tenant, environment_id=environment, stack="shop", item=FILES_KEY, kind="files",
                label="web files, /uploads", trigger="manual", status="ok", here_id="snap-1", created_at=NIGHT,
            ))
        world.said.clear()
        async with session_scope() as session:
            old = await session.scalar(select(Backup))
        with pytest.raises(BackupsNotReady, match="The app is gone"):
            await Restores(world.runner).accept(tenant, old.id, "shop")
        assert (await world.runner.make(old, copy=False)).status == "error"
        assert world.said == []

    run(work)


def test_a_restore_that_was_cut_off_doesnt_go_on_in_another_teams_app(world):
    async def work():
        tenant, environment = await a_team(runs=False)
        await a_team("other")
        await ready()
        async with session_scope() as session:
            before = Backup(
                tenant_id=tenant, environment_id=environment, stack="shop", item=FILES_KEY, kind="files",
                label="web files, /uploads", trigger="before", status="ok", here_id="snap-2", created_at=NIGHT,
            )
            session.add(before)
            await session.flush()
            session.add(Backup(
                tenant_id=tenant, environment_id=environment, stack="shop", item=FILES_KEY, kind="files",
                label="web files, /uploads", trigger="manual", status="ok", here_id="snap-1", created_at=NIGHT,
                restore_status="running", restore_before_id=before.id,
            ))
        await Restores(world.runner).recover()
        async with session_scope() as session:
            cut_off = await session.scalar(select(Backup).where(Backup.here_id == "snap-1"))
        assert (cut_off.restore_status, cut_off.restore_error) == ("error", "This app was removed.")
        assert world.said == []

    run(work)
