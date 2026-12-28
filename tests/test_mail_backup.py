"""Backups of the mail server: when, what follows them, and who sees them."""

from datetime import timedelta
from pathlib import Path

import pytest
from backup_helpers import NIGHT, MailWorld, a_team, all_backups, change, one, ready, run, work_all
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import BackupMailbox, Tenant, TenantResource
from app.models.plugin_state import PluginSwitch
from app.modules.backups import runner, service
from app.modules.backups.begun import begun
from app.modules.backups.owners import CHANGED_HANDS
from app.modules.backups.restore import BackupNotFound, Restores
from app.modules.backups.runner import last_mail_time
from app.modules.backups.stores import BackupsNotReady
from app.services.docker_engine import DockerEngineError
from app.services.notifications import NotificationService
from app.services.plugin_state import PLATFORM
from app.services.refusals import Refused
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

    with pytest.raises(Refused):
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




# ── Found by the review of the whole branch ──────────────────────────────


async def gives(team, name="shop.example", kind="mail_domain"):
    async with session_scope() as session:
        for row in await session.scalars(select(TenantResource).where(TenantResource.external_id == name)):
            await session.delete(row)
        session.add(TenantResource(
            tenant_id=team, provider="mailcow", resource_type=kind, external_id=name,
        ))


async def platform_team():
    async with session_scope() as session:
        team = Tenant(name="Platform", slug="platform", is_platform_scope=True)
        session.add(team)
        await session.flush()
        return team.id


def in_store(world, place="here"):
    """Of mail. The panel is backed up with the first one."""
    return [i for i, tags in world.held[place] if "app:mail" in tags]


async def stopped_between_passes(world):
    """The first pass is in the store, and the panel is stopped before anything is written down."""
    original = world.listed

    async def stop(*args):
        raise RuntimeError("the panel was stopped")

    world.listed = stop
    with pytest.raises(RuntimeError):
        await world.runner.work()
    world.listed = original
    await world.runner.recover()


def test_what_a_stopped_backup_left_in_the_store_goes(world):
    async def work():
        await ready()
        good = await one_of_mail(world)
        world.now = NOON + timedelta(hours=6)
        cut_off = await world.runner.enqueue_mail("scheduled")
        await stopped_between_passes(world)
        assert len(in_store(world)) == 2
        await work_all(world)
        last = (await all_backups(kind="mail"))[-1]
        assert (last.id, last.status) == (cut_off.id, "ok")
        return in_store(world) == [good.here_id, last.here_id], in_store(world, "away"), begun()

    whole, away, notes = run(work)
    assert whole and len(away) == 2 and notes == []


def test_a_good_backup_that_its_row_does_not_name_stays(world):
    """An older database after a lost server, or a storage that was changed and changed back: the
    row is there without the id, and what is in the store may be the newest mail there is."""
    async def work():
        await ready()
        good = await one_of_mail(world)
        first = await world.runner.enqueue_mail("manual")
        await change(good.id, away_id="", away_status="error")
        world.held["away"].append(("whole", [f"backup:{first.id}", "app:mail", "run:elsewhere"]))
        await work_all(world)
        await one_of_mail(world, at=NOON + timedelta(hours=6))
        return in_store(world, "away")[:2], good.away_id

    kept, copy = run(work)
    assert kept == [copy, "whole"]


def test_a_copy_whose_id_was_not_written_down_stays(world):
    async def work():
        await ready()
        world.broken = {"look here": ResticError("no answer")}  # So the note stays.
        made = await one_of_mail(world)
        world.broken = {}
        await change(made.id, away_id="", away_status="error")
        await world.runner.forget_strays()
        return in_store(world, "away") == [f"far-{made.here_id}"], len(begun())

    assert run(work) == (True, 1)


def test_a_pass_that_could_not_be_forgotten_goes_later(world):
    async def work():
        await ready()
        world.holds = [3, 4, 4]
        world.broken = {"forget here": ResticError("no answer")}
        made = await one_of_mail(world)
        assert made.status == "ok" and len(in_store(world)) == 3
        world.broken = {}
        # The whole id is what restic lists: a good backup must never look like a stray.
        world.held["here"] = [(f"{i}-in-whole", tags) for i, tags in world.held["here"]]
        await world.runner.forget_strays()
        return in_store(world) == [f"{made.here_id}-in-whole"], begun()

    assert run(work) == (True, [])


def test_a_backup_is_off_the_server_before_the_stores_are_tidied(world):
    """The panel may be stopped at any moment, and nothing would copy it later."""
    async def work():
        await ready()
        world.broken = {"look here": RuntimeError("the panel was stopped")}
        await world.runner.enqueue_mail("manual")
        with pytest.raises(RuntimeError):
            await work_all(world)
        made = await one(kind="mail")
        return made.status, made.away_status, made.away_id == f"far-{made.here_id}"

    assert run(work) == ("ok", "ok", True)


def test_deleting_a_backup_takes_all_that_the_stores_have_of_it(world):
    """Somebody's mail is to be erased, and the storage didn't answer when its copy was made."""
    async def work():
        await ready()
        made = await one_of_mail(world)
        await change(made.id, away_id="", away_status="error")
        world.broken = {"look away": ResticError("no answer")}
        await service._delete(world.runner, made.id)
        assert await all_backups(kind="mail") == [] == in_store(world)
        assert len(in_store(world, "away")) == 1
        world.broken = {}
        await world.runner.forget_strays()
        return in_store(world, "away"), begun()

    assert run(work) == ([], [])


def test_a_domain_that_changes_hands_meanwhile_is_given_to_nobody(world):
    async def work():
        await ready()
        team, _ = await a_team()
        other, _ = await a_team("other", stack="blog")
        await gives(team)
        original = world.backup

        async def backup(repo, *args, **more):
            if repo.folder.name == "mail":
                await gives(other)
            return await original(repo, *args, **more)

        world.backup = backup
        return [held[2] for held in await who_was_in((await one_of_mail(world)).id)]

    # Not "", which is what a platform admin may bring back for whoever has it now.
    assert run(work) == [CHANGED_HANDS, ""]


def test_a_mailbox_goes_with_its_domain_to_another_team(world):
    """In Platform admin only the domain is given to the other team, not each mailbox."""
    async def work():
        await ready()
        team, _ = await a_team()
        other, _ = await a_team("other", stack="blog")
        await gives(team, "ana@shop.example", "mailbox")
        await gives(other)
        return other, (await who_was_in((await one_of_mail(world)).id))[0][2]

    other, whose = run(work)
    assert whose == other


def test_a_mailbox_that_a_platform_admin_made_is_its_domains_team(world):
    async def work():
        await ready()
        team, _ = await a_team()
        await gives(team)
        await gives(await platform_team(), "ana@shop.example", "mailbox")
        return team, (await who_was_in((await one_of_mail(world)).id))[0][2]

    team, whose = run(work)
    assert whose == team


def test_the_platforms_team_hears_of_mail_that_failed(world, monkeypatch):
    sent = []

    async def dispatch(self, tenant_id, event, payload):
        sent.append((tenant_id, event, payload["kind"], payload["app"]))
        return 1

    monkeypatch.setattr(NotificationService, "dispatch", dispatch)

    async def work():
        await ready()
        platform = await platform_team()
        await a_team()
        world.mail_problem = "the database is away"
        await due_at(world, NOON, NOON + timedelta(hours=6))
        for _ in range(2):  # Once a day.
            await world.runner.tell(world.now)
        good = await one(kind="panel")
        await change(good.id, away_status="error", created_at=NOON - timedelta(days=1))
        await world.runner.tell(world.now)
        return platform

    platform = run(work)
    assert sent == [(platform, "backup.failed", "mail", ""), (platform, "backup.copy_late", "panel", "")]


def test_a_mailcow_that_is_away_for_a_moment_is_waited_for(world):
    async def work():
        await ready()
        started = await due_at(world, NOON)
        later = NOON + timedelta(hours=6)
        was, world.mailcow = world.mailcow, {}
        started += await due_at(world, later, later + timedelta(minutes=5))
        world.mailcow = was
        started += await due_at(world, later + timedelta(minutes=6))
        return started, [b.status for b in await all_backups(kind="mail")]

    assert run(work) == ([True, False, False, True], ["ok", "ok"])


def test_a_mailcow_that_stays_away_is_a_failed_backup(world):
    async def work():
        await ready()
        await due_at(world, NOON)
        world.mailcow = {}
        later = NOON + timedelta(hours=7)
        started = await due_at(world, later, later + timedelta(minutes=1))
        failed = (await all_backups(kind="mail"))[-1]
        # It was taken off this server for good, and a week later nobody needs to hear it again.
        return started + await due_at(world, NOON + timedelta(days=9)), failed

    started, failed = run(work)
    assert started == [True, False, False]
    assert (failed.status, failed.error) == ("error", "Mailcow isn't on this server.")
