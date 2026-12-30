"""The queue: what is backed up, when, in which of the two places, and what is dropped."""

import asyncio
from datetime import timedelta
from pathlib import Path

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

from app.config import get_settings
from app.db import session_scope
from app.models.backup import BackupPlan, BackupStorage
from app.models.plugin_state import PluginSwitch
from app.modules.backups import runner as runner_module
from app.modules.backups.runner import GB, NO_ROOM_HERE, STILL
from app.services.app_turns import button_works, standing_still
from app.services.docker_engine import DockerEngineError
from app.services.restic import ResticError
from app.times import aware

DAY = timedelta(days=1)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(runner_module, "_nothing_there", {})
    return World()


def leftovers():
    folder = Path(get_settings().backup_work_dir)
    return list(folder.iterdir()) if folder.exists() else []


async def backed_up(world, trigger="manual", **more):
    team = await a_team()
    await world.runner.enqueue(*team, trigger, **more)
    await work_all(world)
    return team


def test_nothing_runs_by_itself_until_the_recovery_key_was_confirmed(world):
    async def work():
        await a_team()
        async with session_scope() as session:
            session.add(BackupStorage(id=1))
        return await world.runner.run_due(NIGHT)

    assert run(work) == 0


def test_a_backup_is_made_here_and_then_copied(world):
    async def work():
        await ready()
        await backed_up(world)
        return await all_backups()

    database, files = run(work)
    for backup in (database, files):
        assert (backup.status, backup.away_status) == ("ok", "ok")
        assert backup.away_id == f"far-{backup.here_id}" and backup.finished_at
        assert (backup.size_bytes, backup.added_bytes, backup.note) == (1000, 10, "")
    made = [s for s in world.said if s.startswith(("dump", "backup", "copy", "init"))]
    assert made == [
        "init here", "dump", f"backup here {database.id}", "init away like here", "copy snap-1",
        "backup here shop_uploads", "copy snap-2",
    ]
    assert leftovers() == []


def test_without_storage_backups_stay_on_the_server(world):
    async def work():
        await ready(storage=False)
        await backed_up(world)
        return await all_backups()

    assert [(b.status, b.away_status, b.away_id) for b in run(work)] == [("ok", "", "")] * 2


def test_a_copy_that_failed_is_tried_again_each_hour_until_its_days_are_over(world):
    async def work():
        await ready()
        world.containers = [WEB]
        world.broken["copy"] = ResticError("The storage didn't answer.")
        await backed_up(world)
        first = await one()
        tries = []
        for later in (timedelta(minutes=30), timedelta(hours=1), 31 * DAY):
            world.now = NIGHT + later
            tries.append(await world.runner.retry_away(world.now))
        world.broken, world.now = {}, NIGHT + timedelta(hours=3)
        tries.append(await world.runner.retry_away(world.now))
        return first, tries, await one()

    first, tries, last = run(work)
    assert (first.status, first.away_status) == ("ok", "error") and first.here_id
    assert first.away_error == "The storage didn't answer."
    assert tries == [0, 1, 0, 1]
    assert (last.away_status, last.away_error, last.away_id) == ("ok", "", "far-snap-1")


def test_a_full_disk_sends_it_straight_to_the_storage(world):
    async def work():
        await ready()
        world.containers, world.bytes, world.free = [WEB], 8 * GB, 21 * GB
        await backed_up(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.here_id, backup.away_id) == ("ok", "", "snap-1")
    assert (backup.away_status, backup.note) == ("ok", NO_ROOM_HERE)


@pytest.mark.parametrize("containers,storage", [([WEB], False), ([DATABASE], True)])
def test_a_full_disk_without_another_way_says_how_much_is_missing(world, containers, storage):
    """A dump has to be written to the disk first, so a storage doesn't help there."""
    async def work():
        await ready(storage=storage)
        world.containers, world.bytes, world.free = containers, 8 * GB, 21 * GB
        await backed_up(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.error) == ("error", "Not enough space: 7 GB more is needed.")
    assert not [s for s in world.said if s.startswith(("dump", "backup"))]


def test_a_large_app_that_is_here_already_needs_room_only_for_what_changed(world):
    async def work():
        await ready(storage=False)
        world.containers, world.bytes = [WEB], 30 * GB
        team = await backed_up(world)
        world.free = 24 * GB
        world.now += DAY
        await world.runner.enqueue(*team, "manual")
        await work_all(world)
        return await all_backups()

    assert [b.status for b in run(work)] == ["ok", "ok"]


def test_a_dump_that_breaks_off_makes_no_backup_and_leaves_no_file(world):
    async def work():
        await ready()
        world.containers, world.broken["dump"] = [DATABASE], True
        await backed_up(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.here_id) == ("error", "")
    assert "the database said no" in backup.error
    assert not [s for s in world.said if s.startswith("backup")] and leftovers() == []


def test_a_stopped_panel_leaves_no_dump_behind(world):
    async def work():
        await ready()
        world.containers, world.broken["dump"] = [DATABASE], asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError):
            await backed_up(world)
        return await one()

    assert run(work).status == "running" and leftovers() == []


def test_only_the_panel_may_read_the_folder_for_dumps(world):
    async def work():
        await ready()
        await backed_up(world)

    run(work)
    assert Path(get_settings().backup_work_dir).stat().st_mode & 0o777 == 0o700


def test_files_that_couldnt_be_read_fail_the_backup(world):
    async def work():
        await ready()
        world.containers = [WEB]
        world.broken["backup"] = ResticError("Some files couldn't be read.", 3)
        await backed_up(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.error) == ("error", "Some files couldn't be read.")


def test_each_place_drops_by_its_own_date_and_keeps_the_newest(world):
    async def work():
        await ready()
        world.containers = [WEB]
        team = await backed_up(world)
        world.now += DAY
        await world.runner.enqueue(*team, "manual")
        await work_all(world)
        counts = [await world.runner.drop_old(NIGHT + n * DAY) for n in (2, 5, 40)]
        return counts, await all_backups()

    counts, left = run(work)
    assert counts == [0, 1, 1]
    assert [s for s in world.said if s.startswith("forget")] == [
        "forget here snap-1", "forget away far-snap-1",
    ]
    # The older one is in no place any more, so its row went too.
    assert [(b.here_id, b.away_id) for b in left] == [("snap-2", "far-snap-2")]


def test_what_is_being_restored_stays(world):
    async def work():
        await ready()
        world.containers = [WEB]
        team = await backed_up(world)
        world.now += DAY
        await world.runner.enqueue(*team, "manual")
        await work_all(world)
        await change((await all_backups())[0].id, restore_status="running")
        return await world.runner.drop_old(NIGHT + 9 * DAY)

    assert run(work) == 0


def test_a_store_that_doesnt_answer_keeps_its_old_ones_on_the_list(world):
    async def work():
        await ready()
        world.containers = [WEB]
        team = await backed_up(world)
        world.now += DAY
        await world.runner.enqueue(*team, "manual")
        await work_all(world)
        world.broken["forget"] = ResticError("no")
        return await world.runner.drop_old(NIGHT + 5 * DAY), await all_backups()

    dropped, left = run(work)
    assert dropped == 0 and [b.here_id for b in left] == ["snap-1", "snap-2"]


@pytest.mark.parametrize("before,after,small", [
    (10_000_000, 4_000_000, True), (10_000_000, 6_000_000, False), (900_000, 10, False),
])
def test_one_that_is_much_smaller_than_the_last_is_marked(world, before, after, small):
    async def work():
        await ready()
        world.containers, world.bytes = [WEB], before
        team = await backed_up(world)
        world.bytes, world.now = after, NIGHT + DAY
        await world.runner.enqueue(*team, "manual")
        await work_all(world)
        return [b.suspicious for b in await all_backups()]

    assert run(work) == [False, small]


def test_a_time_that_passed_while_the_panel_was_off_starts_once(world):
    async def work():
        await ready()
        await a_team()
        world.now = NIGHT + timedelta(hours=9)
        counts = [await world.runner.run_due(world.now)]
        await work_all(world)
        world.now += timedelta(minutes=1)
        counts.append(await world.runner.run_due(world.now))
        world.now = NIGHT + DAY
        counts.append(await world.runner.run_due(world.now))
        return counts

    assert run(work) == [2, 0, 2]


def test_the_time_of_the_project_counts(world):
    async def work():
        await ready()
        tenant, environment = await a_team()
        async with session_scope() as session:
            plan = BackupPlan.default(environment, tenant)
            plan.time, plan.days_here, plan.days_away = "12:30", 7, 90
            session.add(plan)
        world.now = NIGHT.replace(hour=12, minute=30)
        await world.runner.run_due(world.now)
        backup = (await all_backups())[0]
        return backup.here_until - backup.created_at, backup.away_until - backup.created_at

    assert run(work) == (7 * DAY, 90 * DAY)


def test_an_app_without_data_is_looked_at_once_a_night(world):
    async def work():
        await ready()
        await a_team()
        world.containers = []
        first = await world.runner.run_due(NIGHT)
        world.containers = [WEB]
        return first, await world.runner.run_due(NIGHT), await world.runner.run_due(NIGHT + DAY)

    assert run(work) == (0, 0, 1)


def test_docker_that_is_down_is_asked_again(world, monkeypatch):
    async def work():
        await ready()
        await a_team()
        real = world.engine.inspect_stack

        async def down(stack):
            raise DockerEngineError(message="down", code=503)

        monkeypatch.setattr(world.engine, "inspect_stack", down)
        first = await world.runner.run_due(NIGHT)
        monkeypatch.setattr(world.engine, "inspect_stack", real)
        return first, await world.runner.run_due(NIGHT + timedelta(minutes=1))

    assert run(work) == (0, 2)


def test_asking_twice_gives_one_backup_and_the_longer_time(world):
    async def work():
        await ready()
        team = await a_team()
        first = await world.runner.enqueue(*team, "scheduled")
        second = await world.runner.enqueue(*team, "manual", days_away=365)
        rows = await all_backups()
        return [b.id for b in first], [b.id for b in second], rows

    first, second, rows = run(work)
    assert sorted(first) == sorted(second) == sorted(b.id for b in rows)
    assert {b.away_until - b.created_at for b in rows} == {365 * DAY}


def test_a_team_that_switched_it_off_gets_none(world):
    async def work():
        await ready()
        tenant, _ = await a_team()
        await a_team("other", stack="blog")
        async with session_scope() as session:
            session.add(PluginSwitch(tenant_id=tenant, plugin_key="backups", enabled=False))
        await world.runner.run_due(NIGHT)
        return {b.stack for b in await all_backups()}

    assert run(work) == {"blog"}


@pytest.mark.parametrize("fails", [False, True])
def test_an_app_may_stand_still_while_its_files_are_read(world, fails):
    async def work():
        await ready(storage=False)
        tenant, environment = await a_team()
        async with session_scope() as session:
            plan = BackupPlan.default(environment, tenant)
            plan.paused = ["shop"]
            session.add(plan)
        if fails:
            world.broken["backup here shop_uploads"] = ResticError("no")
        await world.runner.enqueue(tenant, environment, "manual")
        await work_all(world)
        return await one(item=FILES_KEY), await one(item=DB_KEY)

    files, database = run(work)
    said = [s.replace(database.id, "dump") for s in world.said]
    at = said.index("compose -p shop pause")
    assert said[at:at + 3] == [
        "compose -p shop pause", "backup here shop_uploads", "compose -p shop unpause",
    ]
    # The database is copied before, because one that stands still can't answer.
    assert said.index("dump") < at
    assert (files.status, files.step) == ("error" if fails else "ok", "")


def test_a_volume_that_is_gone_isnt_made_anew(world):
    async def work():
        await ready()
        team = await a_team()
        world.containers = [WEB]
        await world.runner.enqueue(*team, "manual")
        world.containers = []
        await work_all(world)
        return await one()

    backup = run(work)
    assert (backup.status, backup.error) == ("error", "The app is gone, or no longer has this.")
    assert not [s for s in world.said if s.startswith("backup")]


def test_files_of_an_unknown_database_say_so(world):
    async def work():
        await ready()
        world.containers, world.names = [WEB], ["PG_VERSION", "base"]
        await backed_up(world)
        return (await one()).note

    assert run(work) == "Copied as files, may not restore"


def test_each_store_is_tidied_once_a_week_in_both_places(world):
    async def work():
        await ready()
        await backed_up(world)
        return [await world.runner.tidy_week(NIGHT + n * DAY) for n in (0, 6, 7)]

    assert run(work) == [1, 0, 1]
    assert [s for s in world.said if s.startswith("tidy")] == ["tidy here", "tidy away"] * 2


def test_two_workers_never_take_the_same_one(world):
    async def work():
        await ready()
        await world.runner.enqueue(*await a_team(), "manual")
        await asyncio.gather(*(world.new_runner().work() for _ in range(4)))
        return [b.status for b in await all_backups()]

    assert run(work) == ["ok", "ok"] and world.count == 2


def test_an_app_that_doesnt_go_on_is_shown_and_tried_again(world):
    async def work():
        await ready(storage=False)
        tenant, environment = await a_team()
        async with session_scope() as session:
            plan = BackupPlan.default(environment, tenant)
            plan.paused = ["shop"]
            session.add(plan)
        world.broken["unpause"] = "fail"
        await world.runner.enqueue(tenant, environment, "manual")
        await work_all(world)
        stuck = await one(item=FILES_KEY)
        await world.runner.wake()
        still = await one(item=FILES_KEY)
        world.broken.clear()
        await world.runner.wake()
        return stuck, still, await one(item=FILES_KEY)

    stuck, still, fine = run(work)
    assert (stuck.status, stuck.step, stuck.error) == ("ok", "paused", STILL)
    assert still.step == "paused"
    assert (fine.step, fine.error) == ("", "")


async def a_pausing_app_waits_for_its_backup(world):
    await ready(storage=False)
    tenant, environment = await a_team()
    async with session_scope() as session:
        plan = BackupPlan.default(environment, tenant)
        plan.paused = ["shop"]
        session.add(plan)
    world.containers = [WEB]
    await world.runner.enqueue(tenant, environment, "manual")


async def press(world, button):
    """What the panel answers when it refuses, else None."""
    async def nobody_deploys():
        return False

    try:
        async with button_works("shop", nobody_deploys):
            world.said.append(button)
    except DockerEngineError as exc:
        return exc.code, exc.message
    return None


def test_no_button_wakes_an_app_while_a_backup_reads_its_files(world):
    """Docker wakes a paused app to restart it, and the backup would hold half written files."""
    answers = []

    async def work():
        await a_pausing_app_waits_for_its_backup(world)
        read = world.backup

        async def reads(*args, **more):
            answers.append(await press(world, "restart"))
            return await read(*args, **more)

        world.backup = reads
        await work_all(world)
        answers.append(await press(world, "restart"))
        return await one()

    assert run(work).status == "ok"
    assert answers == [(409, "A backup of shop is reading its files. Try again when that is done."), None]
    assert world.said[-4:] == ["compose -p shop pause", "backup here shop_uploads", "compose -p shop unpause", "restart"]


def test_an_app_that_doesnt_go_on_after_its_backup_can_be_restarted(world):
    """Also at the moment when the panel tries once more to wake it."""
    async def work():
        await a_pausing_app_waits_for_its_backup(world)
        world.broken["unpause"] = "fail"
        await work_all(world)
        stuck = await one()
        async with standing_still("shop"):
            return stuck, await press(world, "restart")

    stuck, answer = run(work)
    assert (stuck.step, stuck.error) == ("paused", STILL)
    assert answer is None and world.said[-1] == "restart"


def test_a_backup_waits_for_a_button_before_it_pauses_the_app(world):
    """The second half of a restart would wake it."""
    async def work():
        await a_pausing_app_waits_for_its_backup(world)
        reached, go = asyncio.Event(), asyncio.Event()

        async def nobody_deploys():
            return False

        async def restart():
            async with button_works("shop", nobody_deploys):
                reached.set()
                await go.wait()
                world.said.append("restarted")

        restarting = asyncio.create_task(restart())
        await reached.wait()
        backup = asyncio.create_task(work_all(world))
        while "init here" not in world.said:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        go.set()
        async with asyncio.timeout(10):
            await asyncio.gather(restarting, backup)
        return await one()

    assert run(work).status == "ok"
    assert world.said[-4:] == [
        "restarted", "compose -p shop pause", "backup here shop_uploads", "compose -p shop unpause",
    ]


def test_a_database_that_is_still_starting_is_waited_for(world, monkeypatch):
    monkeypatch.setattr(runner_module, "_MOMENT", 0)
    world.asleep = 3

    async def work():
        await backed_up(world)
        return await one(item=DB_KEY)

    assert run(work).status == "ok" and world.asleep == -1


def test_one_made_by_hand_stays_a_month_whatever_the_plan_says(world):
    async def work():
        await ready()
        tenant, environment = await a_team()
        async with session_scope() as session:
            plan = BackupPlan.default(environment, tenant)
            plan.days_away = 7
            session.add(plan)
        await world.runner.enqueue(tenant, environment, "manual")
        return await one(item=FILES_KEY)

    assert aware(run(work).away_until) == world.now + timedelta(days=30)


def test_a_backup_waits_until_the_app_is_deployed(world):
    """A deployment may be copying the app's files, or have it stopped."""
    async def work():
        await ready(storage=False)
        tenant, environment = await a_team()
        async with session_scope() as session:
            plan = BackupPlan.default(environment, tenant)
            plan.paused = ["shop"]
            session.add(plan)
        await world.runner.enqueue(tenant, environment, "manual")
        async with standing_still("shop"):
            task = asyncio.create_task(work_all(world))
            await asyncio.sleep(0.5)
            before = list(world.said)
        await task
        return before

    assert "compose -p shop pause" not in run(work)
    assert "compose -p shop pause" in world.said


@pytest.mark.parametrize("how", ["wake", "recover"])
def test_waking_a_cut_off_backup_after_a_restart_waits_too(world, how):
    async def work():
        await ready(storage=False)
        await world.runner.enqueue(*await a_team(), "manual")
        backup = await one(item=FILES_KEY)
        await change(backup.id, step="paused", status="running" if how == "recover" else "ok")
        async with standing_still("shop"):
            task = asyncio.create_task(getattr(world.runner, how)())
            await asyncio.sleep(0.5)
            before = [s for s in world.said if "unpause" in s]
        await task
        return before

    assert run(work) == []
    assert "compose -p shop unpause" in world.said
