"""Backups of the mail server: when, what follows them, and who sees them."""

from datetime import timedelta
from pathlib import Path

import pytest
from backup_helpers import NIGHT, MailWorld, a_team, all_backups, change, one, ready, run, work_all
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import BackupMailbox, TenantResource
from app.models.plugin_state import PluginSwitch
from app.modules.backups import runner, service
from app.modules.backups.restore import BackupNotFound, Restores
from app.modules.backups.runner import last_mail_time
from app.modules.backups.stores import BackupsNotReady
from app.services.docker_engine import DockerEngineError
from app.services.plugin_state import PLATFORM
from app.services.restic import ResticError

NOON = NIGHT.replace(hour=12)


@pytest.fixture
def world(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(settings, "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "engine_stacks_dir", str(tmp_path / "stacks"))
    (tmp_path / "stacks").mkdir()
    monkeypatch.setattr(runner, "_nothing_there", {})
    return MailWorld()


async def due_at(world, *times):
    started = []
    for world.now in times:
        started.append(await world.runner.run_due_mail(world.now))
        await work_all(world)
    return started


async def one_of_mail(world, *, at=NOON):
    world.now = at
    await world.runner.enqueue_mail("scheduled")
    await work_all(world)
    return (await all_backups(kind="mail"))[-1]


async def who_was_in(backup_id):
    async with session_scope() as session:
        rows = await session.scalars(
            select(BackupMailbox).where(BackupMailbox.backup_id == backup_id)
            .order_by(BackupMailbox.address)
        )
        return [(m.address, m.domain, m.tenant_id, m.messages, m.bytes, m.quota_bytes) for m in rows]


@pytest.mark.parametrize(
    ("every", "now", "due"),
    [(6, "05:59", "00:00"), (6, "06:00", "06:00"), (6, "23:10", "18:00"), (24, "23:10", "00:00")],
)
def test_the_times_of_day(every, now, due):
    def at(clock):
        return NIGHT.replace(hour=int(clock[:2]), minute=int(clock[3:]))

    assert last_mail_time(every, at(now)) == at(due)


def test_mail_is_backed_up_every_six_hours(world):
    async def work():
        await ready()
        times = [NOON, NOON + timedelta(minutes=1), NOON + timedelta(hours=6)]
        return await due_at(world, *times), await one(kind="panel")

    assert run(work)[0] == [True, False, True]


def test_mail_is_backed_up_once_a_day_when_asked(world):
    async def work():
        await ready()
        async with session_scope() as session:
            assert (await service.set_mail_hours(session, 24)).mail_every_hours == 24
        day = timedelta(days=1)
        return await due_at(world, NOON, NOON + timedelta(hours=6), NOON + day)

    assert run(work) == [True, False, True]


def test_only_six_and_twenty_four_hours_can_be_chosen(world):
    async def work():
        await ready()
        async with session_scope() as session:
            await service.set_mail_hours(session, 1)

    with pytest.raises(ValueError):
        run(work)


def test_a_time_that_passed_while_the_panel_was_off_counts_once(world):
    async def work():
        await ready()
        late = NOON + timedelta(hours=5, minutes=10)
        return await due_at(world, late, late + timedelta(minutes=1), NOON + timedelta(hours=6))

    assert run(work) == [True, False, True]


def test_it_goes_on_with_the_plugin_off(world):
    async def work():
        await ready()
        async with session_scope() as session:
            session.add(PluginSwitch(tenant_id=PLATFORM, plugin_key="backups", enabled=False))
        return await due_at(world, NOON)

    assert run(work) == [True]


def test_it_waits_for_the_recovery_key(world):
    async def work():
        with pytest.raises(BackupsNotReady, match="recovery key"):
            await world.runner.enqueue_mail("manual")
        return await world.runner.run_due_mail(NOON), await all_backups()

    assert run(work) == (False, [])


def test_a_backup_of_mail(world, tmp_path):
    seen = {}

    async def backup(repo, source, tags, *, host, inside, moving=False):
        if tags[0].startswith("backup:") and repo.folder.name == "mail":
            seen.update(
                names=sorted(p.name for p in Path(source.source).iterdir()), moving=moving,
                store=repo.folder.name, inside=sorted(m.target for m in inside), host=host,
            )
        return await original(repo, source, tags, host=host, inside=inside)

    original, world.backup = world.backup, backup

    async def work():
        await ready()
        return await one_of_mail(world)

    made = run(work)
    assert (made.status, made.note, made.away_status, made.size_bytes) == ("ok", "", "ok", 1000)
    assert (made.tenant_id, made.stack, made.item, made.environment_id) == ("mail", "mail", "mail", "")
    parts = ["crypt", "mailcow", "postfix", "redis", "rspamd", "vmail"]
    assert seen["names"] == sorted(["dump.sql", *parts])
    assert seen["inside"] == [f"/source/{p}" for p in parts]
    assert (seen["moving"], seen["store"]) == (True, "mail")
    assert (made.here_until - made.created_at).days == 3 and (made.away_until - made.created_at).days == 30
    assert list((tmp_path / "work").iterdir()) == []


def test_the_panel_follows_when_mail_gets_its_store(world):
    """The key of the mail's store is only in the panel's database."""
    async def work():
        await ready()
        world.now = NOON
        await world.runner.enqueue_mail("scheduled")
        first = {b.kind: b.status for b in await all_backups()}
        await work_all(world)
        world.now += timedelta(hours=6)
        await world.runner.enqueue_mail("scheduled")
        await work_all(world)
        return first, [b.kind for b in await all_backups()]

    first, all_of_them = run(work)
    assert first == {"mail": "waiting", "panel": "waiting"}
    assert sorted(all_of_them) == ["mail", "mail", "panel"]
    copies = [s for s in world.said if s.startswith("init here")]
    assert len(copies) == 2
    # The panel's was the first to be made.
    order = [s for s in world.said if s.startswith("backup here")]
    assert len(order) == 3


def test_the_panel_goes_first(world):
    async def work():
        await ready()
        world.now = NOON
        await world.runner.enqueue_mail("scheduled")
        await world.runner.work()
        return (await one(kind="panel")).status, (await one(kind="mail")).status

    assert run(work) == ("ok", "waiting")


def test_what_waits_already_is_not_added_again(world):
    async def work():
        await ready()
        first = await world.runner.enqueue_mail("scheduled")
        return first.id == (await world.runner.enqueue_mail("manual")).id

    assert run(work)


def test_who_was_in_it_is_written_down_with_their_team(world):
    world.who["guest@other.example"] = (1, 10, 0)

    async def work():
        await ready()
        team, _ = await a_team()
        other, _ = await a_team("other", stack="blog")
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=team, provider="mailcow", resource_type="mail_domain",
                external_id="shop.example",
            ))
            session.add(TenantResource(
                tenant_id=other, provider="mailcow", resource_type="mailbox",
                external_id="guest@other.example",
            ))
        return team, other, await who_was_in((await one_of_mail(world)).id)

    team, other, held = run(work)
    assert held == [
        ("ana@shop.example", "shop.example", team, 206, 5000, 100_000),
        ("bob@other.example", "other.example", "", 0, 0, 0),
        ("guest@other.example", "other.example", other, 1, 10, 0),
    ]


def test_what_was_left_out_is_copied_again_at_once(world):
    world.absent = [3, 0]

    async def work():
        await ready()
        return await one_of_mail(world)

    made = run(work)
    assert (made.status, made.note, made.here_id) == ("ok", "", "snap-3")
    of_mail = [s for s in world.said if s.startswith(("backup", "forget"))][1:]
    # The first goes only when the second is there.
    assert of_mail[1].startswith("backup here") and of_mail[2] == "forget here snap-2"


@pytest.mark.parametrize(
    ("left", "note"),
    [
        (4, "4 messages came or were moved meanwhile. They are in the next backup."),
        (1, "1 message came or was moved meanwhile. It is in the next backup."),
    ],
)
def test_what_is_left_out_each_time_is_said(world, left, note):
    world.absent = [9, 7, left, 5]

    async def work():
        await ready()
        return await one_of_mail(world)

    made = run(work)
    assert (made.status, made.note) == ("ok", note)
    assert world.count == 4, "the panel's, and three of mail"


def test_the_pass_that_has_the_most_is_kept(world):
    world.holds = [4, 2, 3]

    async def work():
        await ready()
        return await one_of_mail(world)

    made = run(work)
    assert (made.status, made.here_id) == ("ok", "snap-2")
    assert made.note.startswith("1 message came")
    assert [s for s in world.said if s.startswith("forget")] == ["forget here snap-3", "forget here snap-4"]


def test_restic_that_stumbles_over_a_name_gets_another_try(world):
    async def work():
        await ready()
        world.now = NOON
        await world.runner.enqueue_mail("scheduled")
        await world.runner.work()
        world.broken = {"backup here": [ResticError("nodes are not ordered")]}
        await work_all(world)
        return await one(kind="mail")

    assert run(work).status == "ok"


def test_a_backup_that_cannot_be_compared_is_not_kept(world):
    async def broken(repo, snapshot, folder):
        raise ResticError("the list is broken")

    world.listed = broken

    async def work():
        await ready()
        return await one_of_mail(world)

    made = run(work)
    assert (made.status, made.here_id) == ("error", "")
    assert [s for s in world.said if s.startswith("forget")] == ["forget here snap-2", "forget here snap-3"]


def test_a_second_pass_that_fails_leaves_the_first(world):
    world.absent = [2]

    async def work():
        await ready()
        world.now = NOON
        await world.runner.enqueue_mail("scheduled")
        await world.runner.work()
        world.broken = {"backup here": [None, ResticError("no")]}
        await work_all(world)
        return await one(kind="mail")

    made = run(work)
    assert (made.status, made.here_id) == ("ok", "snap-2")
    assert made.note.startswith("2 messages")


def test_mailcow_that_does_not_answer_fails_with_a_reason(world):
    world.mail_problem = "the database is away"

    async def work():
        await ready()
        team, environment = await a_team()
        started = await due_at(world, NOON)
        await world.runner.enqueue(team, environment, "manual")
        await work_all(world)
        again = await due_at(world, NOON + timedelta(minutes=1), NOON + timedelta(hours=6))
        mail = await all_backups(kind="mail")
        return started + again, mail[0], await one(kind="files")

    started, mail, files = run(work)
    assert started == [True, False, True]
    assert mail.status == "error" and "the database is away" in mail.error
    assert files.status == "ok"


def test_two_mailcows_are_said_on_the_backup(world):
    world.mailcow["other"] = "/opt/other"

    async def work():
        await ready()
        return await due_at(world, NOON), await one(kind="mail")

    started, mail = run(work)
    assert started == [True] and "more than one Mailcow" in mail.error


def test_without_mailcow_nothing_is_queued(world):
    world.mailcow = {}

    async def work():
        await ready()
        started = await due_at(world, NOON, NOON + timedelta(minutes=1))
        with pytest.raises(BackupsNotReady, match="Mailcow isn't on this server"):
            await world.runner.enqueue_mail("manual")
        return started, await all_backups()

    assert run(work) == ([False, False], [])
    assert world.searched == 2, "once for the time of day, and once by hand"


def test_a_docker_that_is_down_is_asked_again_the_next_minute(world):
    async def down(service):
        raise DockerEngineError("Docker is not available", 503)

    async def work():
        await ready()
        works, world.engine.stacks_with = world.engine.stacks_with, down
        first = await due_at(world, NOON)
        world.engine.stacks_with = works
        return first + await due_at(world, NOON + timedelta(minutes=1))

    assert run(work) == [False, True]


def test_the_newest_stays_and_old_ones_go_with_their_list(world):
    async def work():
        await ready()
        old = await one_of_mail(world)
        new = await one_of_mail(world, at=NOON + timedelta(hours=6))
        world.now = NOON + timedelta(days=40)
        await world.runner.drop_old(world.now)
        left = await one(kind="mail")
        return new.id == left.id, left.here_id, left.away_id, await who_was_in(old.id), await who_was_in(new.id)

    same, here, away, of_old, of_new = run(work)
    assert same and here and away and of_old == [] and len(of_new) == 2


def test_a_list_whose_backup_was_deleted_goes(world):
    async def work():
        await ready()
        made = await one_of_mail(world)
        await service._delete(world.runner, made.id)
        await world.runner.drop_old(world.now)
        return await who_was_in(made.id)

    assert run(work) == []


def test_teams_do_not_see_it(world):
    async def work():
        await ready()
        await a_team()
        made = await one_of_mail(world)
        async with session_scope() as session:
            teams = await service.all_teams(session)
            of_mail = await service.of_the_mail(session)
        for team in ("mail", ""):
            with pytest.raises(BackupNotFound):
                await Restores(world.runner).accept(team, made.id, "mail")
        return teams, [b.id for b in of_mail] == [made.id]

    assert run(work) == ([], True)


def test_after_a_restart_it_is_made_once_more(world):
    async def work():
        await ready()
        world.now = NOON
        made = await world.runner.enqueue_mail("scheduled")
        await change(made.id, status="running")
        await world.runner.recover()
        await work_all(world)
        return await one(kind="mail"), await who_was_in(made.id)

    made, held = run(work)
    assert made.status == "ok" and len(held) == 2


