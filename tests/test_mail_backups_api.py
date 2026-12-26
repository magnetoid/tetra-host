"""Who sees what is backed up of a mailbox, and who may bring it back."""

import asyncio
from datetime import datetime, timedelta

import pytest
from backup_helpers import NIGHT, MailWorld
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, BackupMailbox, MailboxRestore, TenantResource
from app.models.backup import MAIL, OK, Backup
from app.models.plugin_state import PluginSwitch
from app.modules.backups import nightly
from app.modules.backups.mailboxes import Mailboxes
from app.modules.backups.stores import BackupsNotReady
from app.modules.mail import backups_api
from app.services.plugin_state import PLATFORM
from tests.mail_fakes import mailcow  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tetra_cli.mcp import _TOOLS

API = "/api/v1/mail"
ANA, GONE = "ana@shop.example", "gone@shop.example"
MB = 1024**2


@pytest.fixture
def started(monkeypatch):
    """The restores that would now run, beside the request."""
    begun = []
    monkeypatch.setattr(Mailboxes, "begin", lambda self, restore_id: begun.append(restore_id))
    monkeypatch.setattr(nightly, "recover", lambda: None)

    async def nothing_in_the_way(self, backup_id, address):
        pass

    monkeypatch.setattr(Mailboxes, "look_first", nothing_in_the_way)
    return begun


@pytest.fixture
def people(client, mailcow, started):  # noqa: F811
    made = seed_people(client)
    mailcow.add_domain("shop.example")
    mailcow.add_mailbox(ANA, quota_mb=1024, used_mb=100)
    asyncio.run(_backed_up())
    return made


async def _backed_up():
    async with session_scope() as session:
        acme = await team_id("acme")
        session.add(TenantResource(
            tenant_id=acme, provider="mailcow", resource_type="mail_domain", external_id="shop.example",
        ))
        for name, at in (("old", NIGHT), ("new", NIGHT + timedelta(hours=6))):
            session.add(Backup(
                id=name, tenant_id=MAIL, environment_id="", stack=MAIL, item=MAIL, kind=MAIL,
                label="The mail server", trigger="scheduled", status=OK, here_id="s", created_at=at,
                here_until=at, away_until=at,
            ))
            for address in (ANA, GONE):
                if (name, address) != ("new", GONE):
                    session.add(BackupMailbox(
                        backup_id=name, address=address, domain="shop.example", tenant_id=acme,
                        messages=12, bytes=5 * MB, quota_bytes=512 * MB,
                    ))


def restore(client, who, address=ANA, backup="new"):
    return client.post(f"{API}/mailboxes/{address}/restore", headers=who, json={"backup_id": backup})


def rows(model):
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(model)))

    return asyncio.run(read())


def test_a_member_sees_the_backups_of_a_mailbox(client, people):
    seen = client.get(f"{API}/mailboxes/{ANA.title()}/backups", headers=people.member).json()
    assert (seen["ready"], seen["has_storage"], seen["restores"]) == (False, False, [])
    assert seen["last_away"] is False
    assert [(b["id"], b["messages"], b["bytes"], b["here"], b["away"]) for b in seen["backups"]] == [
        ("new", 12, 5 * MB, True, False), ("old", 12, 5 * MB, True, False),
    ]
    assert datetime.fromisoformat(seen["last_at"]) == NIGHT + timedelta(hours=6)


def test_a_domain_says_when_and_who_was_deleted(client, people):
    seen = client.get(f"{API}/domains/shop.example/backups", headers=people.member).json()
    assert datetime.fromisoformat(seen["last_at"]) == NIGHT + timedelta(hours=6)
    [gone] = seen["deleted"]
    assert gone["address"] == GONE and datetime.fromisoformat(gone["last_at"]) == NIGHT
    detail = client.get(f"{API}/domains/shop.example", headers=people.member).json()
    assert datetime.fromisoformat(detail["last_backup_at"]) == NIGHT + timedelta(hours=6)


def test_a_member_cannot_bring_mail_back(client, people, started):
    assert restore(client, people.member).status_code == 403
    assert started == [] == rows(MailboxRestore)


def test_another_team_finds_nothing(client, people, started):
    for path in (f"mailboxes/{ANA}/backups", "domains/shop.example/backups"):
        assert client.get(f"{API}/{path}", headers=people.other).status_code == 404
    assert restore(client, people.other).status_code == 404
    assert started == []


def test_it_works_with_the_backups_plugin_off(client, people, started):
    async def off():
        async with session_scope() as session:
            session.add(PluginSwitch(tenant_id=PLATFORM, plugin_key="backups", enabled=False))

    asyncio.run(off())
    assert client.get(f"{API}/mailboxes/{ANA}/backups", headers=people.owner).status_code == 200
    assert restore(client, people.owner).status_code == 202


def test_an_admin_of_the_team_brings_mail_back(client, people, started, mailcow):  # noqa: F811
    answer = restore(client, people.admin)
    assert answer.status_code == 202, answer.text
    said = answer.json()
    assert said["password"] == ""
    assert (said["restore"]["status"], said["restore"]["folder"]) == ("waiting", "")
    assert started == [said["restore"]["id"]]
    assert not [name for name, _, _ in mailcow.calls if name == "create_mailbox"]
    seen = client.get(f"{API}/mailboxes/{ANA}/backups", headers=people.member).json()
    assert [r["id"] for r in seen["restores"]] == started
    [event] = [e for e in rows(AuditEvent) if e.action == "mail.restore"]
    assert (event.target, event.details) == (ANA, "of 2026-12-24 09:00 UTC")
    again = restore(client, people.owner)
    assert again.status_code == 409 and "already" in again.json()["detail"]


def test_a_full_mailbox_is_said_in_words(client, people, started, mailcow):  # noqa: F811
    mailcow.add_mailbox(ANA, quota_mb=100, used_mb=98)
    answer = restore(client, people.owner)
    assert answer.status_code == 409 and "Make it larger first" in answer.json()["detail"]
    assert started == []


def test_a_deleted_mailbox_is_made_again(client, people, started, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]  # The plan allows one mailbox.
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 202, answer.text
    password = answer.json()["password"]
    assert len(password) > 15
    [(_, args, more)] = [call for call in mailcow.calls if call[0] == "create_mailbox"]
    assert args == ("gone", "shop.example") and more["quota_mb"] == 512 and more["password"] == password
    assert len(started) == 1
    [event] = [e for e in rows(AuditEvent) if e.action == "mail.restore"]
    assert event.details == "of 2026-12-24 03:00 UTC, made again"
    assert password not in " ".join(e.details for e in rows(AuditEvent))
    assert password not in client.get(f"{API}/mailboxes/{GONE}/backups", headers=people.owner).text


def held(address=GONE, **values):
    async def change():
        async with session_scope() as session:
            box = await session.get(BackupMailbox, ("old", address))
            for name, value in values.items():
                setattr(box, name, value)

    asyncio.run(change())


def made(mailcow):  # noqa: F811
    return [more["quota_mb"] for name, _, more in mailcow.calls if name == "create_mailbox"]


def test_a_mailbox_made_again_is_large_enough_for_its_mail(client, people, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]
    held(quota_bytes=0, bytes=20 * MB)
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 202
    assert answer.json()["note"] == "It had no limit. Its size is 1 GB now."
    assert made(mailcow) == [1024], "all that the plan has"


def test_a_mailbox_over_its_old_limit_gets_a_larger_one(client, people, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]
    held(quota_bytes=100 * MB, bytes=200 * MB)
    assert restore(client, people.owner, GONE, "old").status_code == 202
    assert made(mailcow) == [220]


def test_a_mailbox_is_made_smaller_when_the_plan_has_less_left(client, people, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]
    held(quota_bytes=900 * 1024 * MB, bytes=50 * MB)
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 202
    [size] = made(mailcow)
    assert 55 <= size < 900 * 1024
    # Nobody should find out when new mail is refused.
    assert answer.json()["note"].startswith("Its size is 1 GB now instead of 900 GB")


def test_mail_that_the_plan_has_no_room_for(client, people, started, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]
    held(quota_bytes=0, bytes=900 * 1024 * MB)
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 409 and "your plan has" in answer.json()["detail"]
    assert "smaller" not in answer.json()["detail"]
    assert made(mailcow) == [] == started == rows(MailboxRestore)


def test_an_address_that_is_an_alias_now(client, people, started, mailcow):  # noqa: F811
    del mailcow.mailboxes[ANA]
    client.post(f"{API}/aliases", headers=people.owner, json={"address": GONE, "goto": ANA})
    assert mailcow.aliases
    answer = restore(client, people.owner, GONE, "old")
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "This address is an alias now. Delete the alias first, then bring the mailbox back.",
    )
    assert made(mailcow) == [] == rows(MailboxRestore)


def test_a_mailbox_that_is_switched_off_is_refused_at_once(client, people, started, mailcow):  # noqa: F811
    client.patch(f"{API}/mailboxes/{ANA}", headers=people.owner, json={"active": False})
    answer = restore(client, people.owner)
    assert answer.status_code == 409 and answer.json()["detail"].endswith("Switch it on first.")
    assert started == [] == rows(MailboxRestore)


def test_what_stops_it_is_said_before_the_mailbox_is_made(client, people, started, mailcow, monkeypatch):  # noqa: F811
    async def full(self, backup_id, address):
        raise BackupsNotReady("There isn't enough space on the server: 2 GB more is needed.")

    monkeypatch.setattr(Mailboxes, "look_first", full)
    del mailcow.mailboxes[ANA]
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 409 and "space on the server" in answer.json()["detail"]
    assert made(mailcow) == [] == rows(MailboxRestore) == started


def test_the_password_is_shown_although_the_activity_was_not_saved(client, people, started, mailcow, monkeypatch):  # noqa: F811
    def broken(*args, **more):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(backups_api, "record", broken)
    del mailcow.mailboxes[ANA]
    answer = restore(client, people.owner, GONE, "old")
    assert answer.status_code == 202 and answer.json()["password"]
    assert len(started) == 1


def test_a_mailbox_that_a_platform_admin_brings_back_is_the_teams(client, people, started, mailcow):  # noqa: F811
    async def acme():
        return await team_id("acme")

    # Acme's plan allows one mailbox, and Ana has it.
    answer = restore(client, people.platform, GONE, "old")
    assert answer.status_code == 409 and "in the plan of " in answer.json()["detail"]
    assert "Your plan" not in answer.json()["detail"]
    del mailcow.mailboxes[ANA]
    assert restore(client, people.platform, GONE, "old").status_code == 202
    [row] = [r for r in rows(TenantResource) if r.external_id == GONE]
    assert row.tenant_id == asyncio.run(acme())


def test_a_domain_says_when_its_backups_are_late_or_only_here(client, people):
    path = f"{API}/domains/shop.example/backups"

    async def newest(**values):
        async with session_scope() as session:
            backup = await session.get(Backup, "new")
            for name, value in values.items():
                setattr(backup, name, value)

    seen = client.get(path, headers=people.member).json()
    assert (seen["late"], seen["last_away"]) == (True, False)
    async def another():
        async with session_scope() as session:
            session.add(Backup(
                id="now", tenant_id="mail", environment_id="", stack="", item="mail", kind="mail",
                label="The mail server", trigger="scheduled", status="ok", here_id="n",
                created_at=datetime.now(NIGHT.tzinfo) - timedelta(hours=1),
            ))

    # Without a mailbox of this domain, as it has none any more. Nothing is late then.
    asyncio.run(another())
    assert client.get(path, headers=people.member).json()["late"] is False
    asyncio.run(newest(created_at=datetime.now(NIGHT.tzinfo) - timedelta(hours=11), away_id="far"))
    seen = client.get(path, headers=people.member).json()
    assert (seen["late"], seen["last_away"]) == (False, True)


def test_a_plan_without_room_makes_nothing(client, people, started, mailcow):  # noqa: F811
    answer = restore(client, people.owner, GONE, "old")  # The plan allows one mailbox, and Ana has it.
    assert answer.status_code == 402 and "Your plan allows 1 mailbox" in answer.json()["detail"]
    assert not [call for call in mailcow.calls if call[0] == "create_mailbox"]
    assert started == [] == rows(MailboxRestore)


def test_a_mailbox_that_was_not_in_it_makes_nothing(client, people, started, mailcow):  # noqa: F811
    answer = restore(client, people.owner, GONE, "new")
    assert answer.status_code == 409 and "isn't in that backup" in answer.json()["detail"]
    assert restore(client, people.owner, backup="nothing").status_code in (404, 409)
    assert not [call for call in mailcow.calls if call[0] == "create_mailbox"]


def test_without_provider_actions_nothing_starts(client, people, started, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    assert restore(client, people.owner).status_code == 403
    assert started == []


def test_mailcow_that_is_silent_is_said_in_words(client, people, mailcow):  # noqa: F811
    mailcow.silent = True
    answer = client.get(f"{API}/domains/shop.example/backups", headers=people.owner)
    assert (answer.status_code, answer.json()["detail"]) == (503, "Mail can't be reached right now.")


def test_an_ai_app_sees_when_but_brings_nothing_back():
    names = {tool["name"] for tool in _TOOLS}
    assert "mail_domain" in names
    assert not [name for name in names if "mail" in name and ("restore" in name or "backup" in name)]


# ── Platform admins ──────────────────────────────────────────────────────


ADMIN = "/api/v1/admin/backups"


@pytest.fixture
def world(tmp_path, monkeypatch, mailcow):  # noqa: F811
    from app.modules.backups import routes

    settings = get_settings()
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path / "store"))
    made = MailWorld()
    monkeypatch.setattr(routes, "BackupRunner", lambda: made.runner)
    monkeypatch.setattr(routes, "start_work", lambda: None)
    return made


def test_platform_admins_see_the_mail_server(client, world, people):
    seen = client.get(ADMIN, headers=people.platform).json()["mail"]
    assert (seen["found"], seen["problem"], seen["every_hours"]) == (True, "", 6)
    assert [b["id"] for b in seen["backups"]] == ["new", "old"]
    world.mailcow = {}
    assert client.get(ADMIN, headers=people.platform).json()["mail"]["found"] is False
    world.mailcow = {"post": "/a", "other": "/b"}
    seen = client.get(ADMIN, headers=people.platform).json()["mail"]
    assert seen["found"] is True and "more than one" in seen["problem"]


def test_platform_admins_choose_how_often(client, world, people):
    def choose(who, hours):
        return client.put(f"{ADMIN}/mail", headers=who, json={"every_hours": hours})

    assert choose(people.owner, 24).status_code == 403
    assert choose(people.platform, 5).status_code == 422
    assert choose(people.platform, 24).json()["every_hours"] == 24
    assert client.get(ADMIN, headers=people.platform).json()["mail"]["every_hours"] == 24


def test_platform_admins_back_it_up_now(client, world, people):
    def now(who):
        return client.post(f"{ADMIN}/mail", headers=who)

    assert now(people.owner).status_code == 403
    refused = now(people.platform)
    assert refused.status_code == 409 and "recovery key" in refused.json()["detail"]
    key = client.post(f"{ADMIN}/recovery-key", headers=people.platform).json()["key"]
    client.post(f"{ADMIN}/recovery-key/confirm", headers=people.platform, json={"key": key})
    answer = now(people.platform)
    assert answer.status_code == 202 and answer.json()["kind"] == "mail"
