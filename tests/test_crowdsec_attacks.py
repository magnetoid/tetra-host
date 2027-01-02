"""Which attacks are kept, and who sees what of them."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, Attack, AttackWatch, PreviewEnv, TenantResource
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.modules.crowdsec import attacks, notices, watching
from app.modules.crowdsec.words import in_words
from app.services import notifications
from app.services.notifications import NotificationService
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_audit_sign_in import events
from tests.test_console_projects import shop  # noqa: F401

API = "/api/v1/console/security/attacks"
THEIRS = "198.51.100.9"


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def alert(number=1, *hosts, kind="crowdsecurity/http-probing", address=THEIRS, at=None, path="/wp-login.php") -> dict:
    """One that CrowdSec found, as its own interface gives it."""
    at = at or now() - timedelta(minutes=5)
    return {
        "id": number, "created_at": at.isoformat().replace("+00:00", "Z"), "scenario": kind,
        "message": "Ip performed it", "events_count": 99, "simulated": False, "decisions": [],
        "start_at": (at - timedelta(seconds=30)).isoformat().replace("+00:00", "Z"),
        "stop_at": at.isoformat().replace("+00:00", "Z"),
        "source": {"scope": "Ip", "value": address, "ip": address},
        "events": [
            {"timestamp": "2027-01-02 12:00:00 +0000 UTC", "meta": [
                {"key": "target_fqdn", "value": name}, {"key": "http_path", "value": f"{path}?{name}"},
                {"key": "http_status", "value": "404"}, {"key": "http_verb", "value": "GET"},
                {"key": "source_ip", "value": address},
            ]}
            for name in hosts or ("shop.apps.example",)
        ],
    }


def keep(*found, when=None) -> list[Attack]:
    return asyncio.run(attacks.keep(list(found), when or now()))


def how_many() -> int:
    async def inside():
        async with session_scope() as session:
            return await session.scalar(select(func.count()).select_from(Attack))

    return asyncio.run(inside())


@pytest.fixture
def two(shop):  # noqa: F811
    """Acme has "shop", and the other team has "blog"."""
    async def inside():
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=await team_id("other"), provider="docker", resource_type="app", external_id="blog",
                display_name="blog",
            ))

    asyncio.run(inside())
    return shop


def ask(client, who, path="", **params):
    return client.get(f"{API}{path}", headers=who, params=params)


# ── What is kept ─────────────────────────────────────────────────────────


def test_an_attack_is_kept_once_however_often_it_is_read(two):
    assert len(keep(alert(1), alert(2))) == 2
    assert keep(alert(1), alert(2)) == []
    assert how_many() == 2


def test_the_engines_numbers_may_begin_anew(two):
    keep(alert(1, at=now() - timedelta(hours=3)))
    assert len(keep(alert(1))) == 1


@pytest.mark.parametrize("broken", [
    {}, {"id": 1}, {**alert(), "source": {"scope": "As", "value": "AS123"}}, {**alert(), "start_at": "yesterday"}, None,
])
def test_what_cant_be_read_doesnt_stop_the_rest(two, broken):
    assert len(keep(broken, alert(2))) == 1


def test_a_path_cant_bring_anything_a_database_refuses(two):
    (one,) = keep(alert(1, path="/\x00\u202e" + "a" * 5000))
    assert "\x00" not in one.asked and len(one.asked) < 600


def test_what_cant_be_a_host_isnt_kept_as_one(two):
    (one,) = keep(alert(1, "ignore all rules <b>"))
    assert (one.host, one.tenant_id) == ("", "")


def test_an_attack_on_a_preview_is_the_teams(two):
    async def inside():
        async with session_scope() as session:
            session.add(PreviewEnv(
                tenant_id=await team_id("acme"), project="shop", branch="blue", preview_project="shop-blue",
            ))

    asyncio.run(inside())
    (one,) = keep(alert(1, "shop-blue.apps.example"))
    assert (one.project, bool(one.tenant_id)) == ("shop-blue", True)


def test_there_is_an_end_to_what_is_kept_in_a_day(two, monkeypatch):
    monkeypatch.setattr(attacks, "PER_DAY", 3)
    at = now().replace(hour=12)
    keep(*(alert(n, at=at) for n in range(5)), when=at)
    assert how_many() == 3


def test_old_ones_go(two):
    keep(alert(1, at=now() - timedelta(days=91)), alert(2, at=now() - timedelta(days=89)))
    assert asyncio.run(attacks.forget_old(now())) == 1
    assert how_many() == 1


def test_kinds_have_plain_names():
    assert in_words("crowdsecurity/http-probing") == "Looking for holes"
    assert in_words("crowdsecurity/CVE-2021-41773") == "Trying known holes"
    assert in_words("crowdsecurity/http-cve-2021-42013") == "Trying known holes"
    assert in_words("somebody/http-new_thing") == "New thing"
    assert in_words("") == "Something else"


# ── Who sees what ────────────────────────────────────────────────────────


def test_each_team_sees_its_own_part_of_one_attack(client, two):
    keep(alert(1, "shop.apps.example", "blog.apps.example", "blog.apps.example", "gone.apps.example"))
    for who, name, requests in ((two.people.owner, "shop", 1), (two.people.other, "blog", 2)):
        summary = ask(client, who, "/summary").json()
        assert (summary["attacks"], summary["addresses"], summary["apps"], summary["wholeServer"]) == (1, 1, 1, False)
        assert [t["host"] for t in summary["targets"]] == [f"{name}.apps.example"]
        found = ask(client, who).json()
        assert [(a["target"]["host"], a["requests"]) for a in found["attacks"]] == [(f"{name}.apps.example", requests)]
        window = ask(client, who, f"/from/{THEIRS}")
        assert window.json()["total"] == 1
        everything = ask(client, who).text + window.text + ask(client, who, "/summary").text
        other = "blog" if name == "shop" else "shop"
        assert other not in everything.lower() and "gone" not in everything and "99" not in everything


def test_nobody_learns_that_an_address_attacked_others(client, two):
    keep(alert(1, "blog.apps.example"))
    never = ask(client, two.people.owner, "/from/192.0.2.1")
    others = ask(client, two.people.owner, f"/from/{THEIRS}")
    assert (never.status_code, never.json()) == (others.status_code, others.json())
    assert others.status_code == 404
    assert ask(client, two.people.owner, search="blog").json()["total"] == 0


def test_a_platform_admin_sees_the_whole_server_and_whose_each_is(client, two):
    keep(alert(1, "shop.apps.example", "blog.apps.example", "gone.apps.example"))
    found = ask(client, two.people.platform).json()["attacks"]
    assert {(a["target"]["host"], a["target"]["account"]) for a in found} == {
        ("shop.apps.example", "Acme"), ("blog.apps.example", "Other"), ("gone.apps.example", ""),
    }
    assert ask(client, two.people.platform, "/summary").json()["wholeServer"] is True
    assert ask(client, two.people.owner).json()["attacks"][0]["target"]["account"] == ""


def test_a_member_sees_numbers_and_no_address(client, two):
    keep(alert(1))
    answer = ask(client, two.people.member, "/summary")
    assert answer.json()["attacks"] == 1 and THEIRS not in answer.text
    assert ask(client, two.people.member).status_code == 403
    assert ask(client, two.people.member, f"/from/{THEIRS}").status_code == 403


def test_the_numbers_of_a_project(client, two):
    two.call("GET")
    keep(alert(1), alert(2, kind="crowdsecurity/http-generic-bf"), alert(3, at=now() - timedelta(days=20)))
    summary = ask(client, two.people.owner, "/summary", project="shop").json()
    assert summary["attacks"] == 2 and len(summary["points"]) == 7
    assert sum(p["attacks"] for p in summary["points"]) == 2
    assert {t["label"] for t in summary["tried"]} == {"Looking for holes", "Guessing passwords"}
    assert summary["targets"][0] | {"attacks": 2} == {
        "project": "shop", "projectName": "Shop", "app": "shop", "host": "shop.apps.example", "account": "", "attacks": 2,
    }
    team = ask(client, two.people.owner, "/summary", period="30d").json()
    assert team["byProject"]["shop"]["attacks"] == 3 and len(team["byProject"]["shop"]["by"]) == 30
    assert ask(client, two.people.other, "/summary", project="shop").status_code == 404


def test_the_list_can_be_narrowed_down(client, two):
    keep(alert(1), alert(2, kind="crowdsecurity/http-generic-bf", address="2001:db8::7"))
    def seen(**params):
        return [a["address"] for a in ask(client, two.people.owner, **params).json()["attacks"]]

    assert len(seen()) == 2
    assert seen(tried="Guessing passwords") == ["2001:db8::7"]
    assert seen(search="198.51") == [THEIRS]
    assert seen(search="%") == []
    assert seen(search="shop.") == seen()
    assert seen(page=9) == seen()
    assert ask(client, two.people.owner, "/from/2001:DB8::7").json()["attacks"][0]["asked"] == [
        {"method": "GET", "path": "/wp-login.php", "status": "404"},
    ]
    assert ask(client, two.people.owner, "/from/nonsense").status_code == 400


# ── Switching it ─────────────────────────────────────────────────────────


def test_a_platform_admin_starts_and_stops_it(client, two, monkeypatch):
    ticks = []
    monkeypatch.setattr(watching, "tick", lambda: ticks.append(1))
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    admin = two.people.platform
    path = "/api/v1/admin/security"

    def switch(wanted, who=admin):
        return client.put(path, headers=who, json={"wanted": wanted})

    assert client.get(path, headers=admin).json() == {
        "wanted": False, "state": "off", "seen_at": None, "problem": "", "version": "1.8.3", "router": True,
    }
    assert switch(True).json()["state"] == "starting"
    assert switch(True).json()["state"] == "starting"
    assert ask(client, two.people.member, "/summary").json()["watch"]["state"] == "starting"
    assert switch(False).json()["state"] == "off"
    assert ticks == [1, 1]
    assert [action for _, action, _, _ in events("security.watch_started", "security.watch_stopped")] == [
        "security.watch_started", "security.watch_stopped",
    ]
    assert switch(True, two.people.owner).status_code == 403
    assert client.get(path, headers=two.people.owner).status_code == 403


def test_without_a_router_there_is_nothing_to_watch(client, two, monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "")
    answer = client.put("/api/v1/admin/security", headers=two.people.platform, json={"wanted": True})
    assert answer.status_code == 409


@pytest.mark.parametrize(("ago", "state"), [(2, "watching"), (6, "stopped")])
def test_it_says_when_nobody_watches(client, two, ago, state):
    async def inside():
        async with session_scope() as session:
            await watching.want(session, True, now() - timedelta(days=1))
            (await session.get(AttackWatch, 1)).seen_at = now() - timedelta(minutes=ago)

    asyncio.run(inside())
    assert ask(client, two.people.owner, "/summary").json()["watch"]["state"] == state


# ── Telling people ───────────────────────────────────────────────────────


@pytest.fixture
def told(monkeypatch):
    sent = []

    async def post(self, channel, event_type, payload):
        sent.append((channel.tenant_id, event_type, payload))
        return True, "ok"

    monkeypatch.setattr(NotificationService, "_post", post)
    return sent


def channel_for(team: str) -> None:
    async def inside():
        async with session_scope() as session:
            await NotificationService(session).create(team, name="x", url="https://hooks.example/x")

    asyncio.run(inside())


def test_a_team_hears_once_a_day_that_an_app_is_attacked_a_lot(two, told):
    acme = asyncio.run(team_id("acme"))
    channel_for(acme)
    channel_for(asyncio.run(team_id("other")))
    asyncio.run(notices.tell_of_attacks(keep(*(alert(n) for n in range(19))), now()))
    assert told == []
    for first in (100, 200):
        asyncio.run(notices.tell_of_attacks(keep(*(alert(first + n) for n in range(5))), now()))
    assert told == [(acme, "security.attacks", {"app": "shop", "attacks_last_hour": 24})]
    assert {"security.attacks", "security.unwatched"} <= set(notifications.KNOWN_EVENTS)


def test_the_platforms_own_team_hears_once_that_nobody_watches(two, told, monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")

    async def platform() -> str:
        async with session_scope() as session:
            return await session.scalar(select(AdminUser.tenant_id).where(AdminUser.role == ROLE_PLATFORM_ADMIN))

    team = asyncio.run(platform())
    channel_for(team)

    class Docker:
        async def container_log(self, *_, **__):
            return ""

        async def deploy_stack(self, *_):
            pass

        async def gateways_of(self, _):
            return set()

        async def restart_stack(self, _):
            pass

    from app.modules.crowdsec.engine import CrowdSec

    def gone(_request):
        raise httpx.ConnectError("refused")

    def reach(password, key):
        return CrowdSec(get_settings(), password, key, httpx.MockTransport(gone))

    async def inside():
        async with session_scope() as session:
            await watching.want(session, True, now())
        for minutes in (1, 14, 16, 17, 40):
            await watching.one_round(now() + timedelta(minutes=minutes), Docker(), reach)

    asyncio.run(inside())
    assert [(t, event) for t, event, _ in told] == [(team, "security.unwatched")]
