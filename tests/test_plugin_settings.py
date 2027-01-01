"""A team's settings of a plugin: who may set them, what is refused, and that each one is kept to."""

import asyncio
import os
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AuditEvent,
    ManagedDatabase,
    ScheduledJob,
    UptimeMonitor,
)
from app.modules.analytics import summing
from app.plugins import registry
from app.services.plugin_settings import plugin_settings
from app.services.scheduler import run_due_jobs
from app.services.uptime import APP_DOWN, APP_UP, UptimeService
from tests import test_analytics_counting as counted
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import seed_people, set_plugin, team_id
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_ai_apps import call, connect
from tests.test_analytics_counting import count, kept, router, sums  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401
from tests.test_databases import engine_fakes  # noqa: F401

API = "/api/v1/plugins"


@pytest.fixture
def people(client):
    return seed_people(client)


def put(client, headers, plugin: str, **changes) -> httpx.Response:
    return client.patch(f"{API}/{plugin}/settings", headers=headers, json=changes)


def test_every_plugin_of_a_team_answers_with_the_settings_it_declares(client, people):
    for plugin in client.get(API, headers=people.platform).json():
        answer = client.get(f"{API}/{plugin['key']}/settings", headers=people.platform)
        assert answer.json() == {s["key"]: s["default"] for s in plugin["settings"]}, plugin["key"]
    assert client.get(f"{API}/importers/settings", headers=people.platform).status_code == 404
    assert client.get(f"{API}/nope/settings", headers=people.platform).status_code == 404
    assert client.get(f"{API}/analytics/settings").status_code == 401


def test_only_platform_admins_see_and_set_them(client, people):
    for who in (people.owner, people.admin, people.member):
        assert client.get(f"{API}/analytics/settings", headers=who).status_code == 403
        assert put(client, who, "analytics", keep_days="30").status_code == 403
    assert put(client, people.platform, "analytics", keep_days="30").json() == {"keep_days": "30", "own_addresses": ""}
    put(client, people.platform, "analytics", own_addresses="203.0.113.7 , 2001:DB8::1;10.0.0.9/8, 203.0.113.7")
    seen = client.get(f"{API}/analytics/settings", headers=people.platform).json()
    assert seen == {"keep_days": "30", "own_addresses": "203.0.113.7, 2001:db8::1, 10.0.0.0/8"}

    async def of_acme():
        async with session_scope() as session:
            return await plugin_settings(session, "analytics", await team_id("acme"))

    assert asyncio.run(of_acme())["keep_days"] == "365"

    async def recorded():
        async with session_scope() as session:
            rows = await session.scalars(select(AuditEvent).where(AuditEvent.action == "plugin.settings"))
            return [(r.actor_email, r.details) for r in rows]

    assert asyncio.run(recorded())[0] == (os.environ["ADMIN_BOOTSTRAP_EMAIL"], "Keep numbers for: 30")


@pytest.mark.parametrize(("plugin", "changes", "why"), [
    ("analytics", {"keep_days": "31"}, "Keep numbers for: choose one of the options."),
    ("analytics", {"own_addresses": "office"}, "Don't count visits from: office isn't an IP address."),
    ("databases", {"backup_time": "3 am"}, "Back up new databases at: enter a time such as 03:00."),
    ("databases", {"backup_keep": "0"}, "Backups to keep of a new database: enter a whole number from 1 to 90."),
    ("databases", {"backup_keep": "٣"}, "Backups to keep of a new database: enter a whole number from 1 to 90."),
    ("cron", {"nope": "1"}, "There is no setting called nope."),
])
def test_what_is_refused_changes_nothing(client, people, plugin, changes, why):
    before = client.get(f"{API}/{plugin}/settings", headers=people.platform).json()
    answer = put(client, people.platform, plugin, **changes)
    assert (answer.status_code, answer.json()["detail"]) == (422, why)
    assert client.get(f"{API}/{plugin}/settings", headers=people.platform).json() == before


def test_they_are_kept_while_the_plugin_is_off(client, people):
    put(client, people.platform, "uptime", failures="3")
    client.put(f"{API}/uptime", headers=people.platform, json={"enabled": False})
    assert client.get(f"{API}/uptime/settings", headers=people.platform).json() == {"failures": "3"}


# ── Each one is kept to ────────────────────────────────────────────────────


def test_analytics_leaves_out_the_teams_own_visits(router, client, shop):  # noqa: F811
    set_plugin("acme", "analytics", own_addresses="203.0.113.0/24")
    router.serves("/ours")
    router.serves("/theirs", address="198.51.100.4")
    router.serves("/unknown", address="not an address")
    count(router)
    assert [v.path for v in kept()] == ["/theirs", "/unknown"]
    assert sums()[0][1] == 3


def test_analytics_keeps_numbers_as_long_as_the_team_wants(router, client, shop, monkeypatch):  # noqa: F811
    set_plugin("acme", "analytics", keep_days="30")
    for days in (29, 31):
        router.now = counted.NOON - days * counted.counting.DAY
        router.serves(f"/{days}")
    router.now = counted.NOON
    monkeypatch.setattr(summing, "time", lambda: router.now)
    count(router)
    assert asyncio.run(summing.delete_old()) == 1
    assert [v.path for v in kept()] == ["/29"]


def test_a_new_database_is_backed_up_when_the_team_wants(client, people, engine_fakes, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    set_plugin("acme", "databases", backup_time="22:15", backup_keep="30")
    made = client.post("/api/v1/databases", headers=people.owner, json={"name": "orders", "engine": "postgres"})
    assert made.status_code in (200, 201), made.text

    async def schedule():
        async with session_scope() as session:
            db = (await session.scalars(select(ManagedDatabase))).one()
            return db.backup_cron, db.backup_keep

    assert asyncio.run(schedule()) == ("15 22 * * *", 30)


def test_a_site_is_down_after_as_many_failed_checks_as_the_team_wants(client, people):
    set_plugin("acme", "uptime", failures="3")
    told = []

    async def notify(tenant_id, event, payload):
        told.append(event)

    async def check(*answers) -> list[str]:
        seen = []
        async with session_scope() as session:
            monitor = (await session.scalars(select(UptimeMonitor))).first()
            if monitor is None:
                monitor = await UptimeService(session).create(await team_id("acme"), name="Shop", url="https://s.example")
            for status in answers:
                transport = httpx.MockTransport(lambda _, code=status: httpx.Response(code))
                seen.append(await UptimeService(session, transport=transport).check_one(monitor, notify))
        return seen

    assert asyncio.run(check(200, 500, 500, 200)) == ["up"] * 4
    assert told == []
    assert asyncio.run(check(500, 500, 500, 500, 200)) == ["up", "up", "down", "down", "up"]
    assert told == [APP_DOWN, APP_UP]


def test_a_cron_job_waits_as_long_as_the_team_wants(client, people):
    set_plugin("acme", "cron", patience="10")
    waited = {}

    def answer(request: httpx.Request) -> httpx.Response:
        waited[request.url.host] = request.extensions["timeout"]["read"]
        return httpx.Response(200)

    async def tick():
        async with session_scope() as session:
            for slug in ("acme", "other"):
                session.add(ScheduledJob(
                    tenant_id=await team_id(slug), name="ping", url=f"https://{slug}.example/", cron="* * * * *",
                ))
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            await run_due_jobs(http, datetime(2026, 12, 24, 12, tzinfo=UTC))

    asyncio.run(tick())
    assert waited == {"acme.example": 10.0, "other.example": 30.0}


def test_a_key_costs_at_most_what_the_team_allows(shop, client, providers):  # noqa: F811
    set_plugin("acme", "ai", most="25")
    too_much = shop.call("POST", "/ai-access", {"label": "Chat", "limit": 26})
    assert (too_much.status_code, too_much.json()["detail"]) == (
        422, "Your team allows at most $25 a month for one key.",
    )
    assert providers.keys == {}
    assert shop.call("POST", "/ai-access", {"label": "Chat", "limit": 25}).status_code == 201
    assert shop.call("PATCH", "/ai-access/h1", {"limit": 30}).status_code == 422
    # Nothing about the limit changes here.
    assert shop.call("PATCH", "/ai-access/h1", {"disabled": True}).status_code == 200


def test_ai_apps_only_look_when_the_team_wants_that(client, people):
    secret = connect(client, people.owner, changes=True)["secret"]
    # It may, once its person says yes.
    assert "confirm=true" in call(client, secret, "restart_app", project="acme-web")[1]
    set_plugin("acme", "mcp", changes="no")
    # Also a key from before.
    worked, said = call(client, secret, "restart_app", project="acme-web", confirm=True)
    assert worked is False and "only look" in said
    refused = client.post(
        "/api/v1/console/ai-apps", headers=people.owner, json={"name": "New", "changes": True, "days": 30}
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, "Your team lets AI apps only look.")


def test_every_setting_has_a_test_here():
    declared = {(p.meta.key, s.key) for p in registry.plugins() for s in p.meta.settings}
    assert declared == {
        ("analytics", "keep_days"), ("analytics", "own_addresses"), ("databases", "backup_time"),
        ("databases", "backup_keep"), ("uptime", "failures"), ("cron", "patience"), ("ai", "most"),
        ("mcp", "changes"),
    }
