"""What the Usage page reads: a team's measured use, by project and service."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import (
    AiUsageEvent,
    AnalyticsSite,
    AppRequests,
    Environment,
    ManagedDatabase,
    PluginSettings,
    PluginSwitch,
    RemovedTraffic,
    UsageDay,
    UsageHour,
    WorkspaceApp,
)
from app.modules.analytics import counting
from app.modules.analytics import service as analytics
from app.modules.mail.service import MailService
from app.services.deployment_history import remove_app_data
from app.services.http import ProviderAPIError
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

NOW = datetime(2026, 12, 23, 14, 30, tzinfo=UTC)
HOUR = int(NOW.timestamp()) // 3600
DAY = int(NOW.timestamp()) // 86_400
USAGE = "/console/usage"
NOTHING = {"average": None, "most": None, "by": [None] * 7}


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(analytics, "time", lambda: NOW.timestamp())


def add(*rows) -> None:
    async def work():
        async with session_scope() as session:
            session.add_all(rows)

    asyncio.run(work())


def use(table, team, at, stack, samples, cpu, memory, most, **more):
    return table(
        tenant_id=team, at=at, stack=stack, samples=samples, cpu=cpu, memory=memory, memory_most=most, **more
    )


@pytest.fixture
def acme(shop) -> str:  # noqa: F811
    """Two days of the app "shop" and its database, and of an app that is gone."""
    team = asyncio.run(team_id("acme"))

    async def database():
        async with session_scope() as session:
            place = await session.scalar(select(Environment.id).where(Environment.tenant_id == team))
            session.add(ManagedDatabase(
                tenant_id=team, name="orders", engine="postgres", project="shop-db", environment_id=place,
            ))

    async def long_ago():
        async with session_scope() as session:
            await session.execute(update(WorkspaceApp).values(created_at=NOW - timedelta(days=30)))

    asyncio.run(database())
    shop.call_api("GET", USAGE)  # Puts both on record.
    asyncio.run(long_ago())
    add(
        use(UsageDay, team, DAY - 1, "*", 10, 1000, 10_000, 2000),
        use(UsageDay, team, DAY - 1, "shop", 10, 600, 6000, 900, disk=70),
        use(UsageDay, team, DAY - 1, "gone", 10, 400, 4000, 500, disk=30),
        use(UsageDay, team, DAY, "*", 10, 500, 6000, 1500),
        use(UsageDay, team, DAY, "shop", 5, 500, 6000, 1300, disk=80),
        use(UsageHour, team, HOUR, "*", 2, 100, 800, 600),
        use(UsageHour, team, HOUR, "shop", 2, 100, 800, 600),
        AnalyticsSite(id="s1", tenant_id=team, project="shop"),
        AnalyticsSite(id="s2", tenant_id=team, project="gone"),
        AppRequests(site_id="s1", hour=HOUR, requests=3, robots=0, failed=0, bytes=300),
        AppRequests(site_id="s1", hour=HOUR - 24, requests=1, robots=0, failed=0, bytes=50),
        AppRequests(site_id="s2", hour=HOUR - 24, requests=1, robots=0, failed=0, bytes=7),
        AppRequests(site_id="s1", hour=HOUR - 24 * 20, requests=1, robots=0, failed=0, bytes=1000),
        AiUsageEvent(tenant_id=team, billed_micro_usd=2_000_000, created_at=NOW - timedelta(minutes=5)),
        AiUsageEvent(tenant_id=team, billed_micro_usd=1_000_000, created_at=NOW - timedelta(days=1)),
        AiUsageEvent(tenant_id="somebody", billed_micro_usd=9_000_000, created_at=NOW),
    )
    return team


def test_a_week_by_project_and_service(shop, acme):  # noqa: F811
    seen = shop.call_api("GET", USAGE).json()
    assert seen["period"] == "7d" and seen["dates"][-1] == "2026-12-23"
    empty = [None] * 5
    assert seen["memory"] == {"average": 800, "most": 2000, "by": [*empty, 1000, 600]}
    assert seen["cpu"] == {"average": 75, "by": [*empty, 100, 50]}
    # What is gone was there yesterday, and takes no room now. The database wasn't measured yet.
    assert seen["disk"] == {"now": 80, "missing": 1, "by": [*empty, 100, 80]}
    assert seen["traffic"] == {"total": 357, "by": [0, 0, 0, 0, 0, 57, 300]}
    assert seen["ai"] == {"total": 3_000_000, "by": [0, 0, 0, 0, 0, 1_000_000, 2_000_000]}
    [project] = seen["projects"]
    services = project.pop("services")
    assert project == {"slug": "shop", "name": "Shop", "memory": 600, "cpu": 55, "disk": 80, "traffic": 350}
    assert services == [
        {"name": "shop", "ref": "shop", "kind": "app", "environment": "Production", "memory": 600,
         "memoryMost": 1300, "cpu": 55, "disk": 80, "traffic": 350},
        # Stopped, which is known. A database has no traffic of its own.
        {"name": "orders", "ref": "shop-db", "kind": "database", "environment": "Production", "memory": 0,
         "memoryMost": 0, "cpu": 0, "disk": None, "traffic": None},
    ]
    assert seen["removed"] == {"memory": 200, "cpu": 20, "traffic": 7}


def test_a_day_goes_by_the_hour(shop, acme):  # noqa: F811
    seen = shop.call_api("GET", f"{USAGE}?period=24h").json()
    assert (len(seen["dates"]), seen["dates"][-1]) == (24, "2026-12-23T14:00:00Z")
    assert seen["memory"] == {"average": 400, "most": 600, "by": [None] * 23 + [400]}
    # The disk is measured once a day.
    assert seen["disk"] == {"now": 80, "missing": 1, "by": []}
    assert seen["traffic"]["total"] == 300
    assert shop.call_api("GET", f"{USAGE}?period=90d").json()["period"] == "7d"


def test_what_wasnt_measured_is_unknown_and_not_zero(shop):  # noqa: F811
    seen = shop.call_api("GET", USAGE).json()
    assert seen["memory"] == NOTHING
    assert seen["cpu"] == {"average": None, "by": [None] * 7}
    assert seen["disk"] == {"now": None, "missing": 1, "by": [None] * 7}
    assert seen["traffic"] == {"total": None, "by": [None] * 7}
    [service] = seen["projects"][0]["services"]
    assert {service[k] for k in ("memory", "memoryMost", "cpu", "disk", "traffic")} == {None}
    assert seen["removed"] is None


def test_nobody_sees_another_teams_use(shop, acme):  # noqa: F811
    other = shop.call_api("GET", USAGE, who=shop.people.other).json()
    assert other["memory"] == NOTHING and other["projects"] == []
    assert other["ai"]["total"] == 0


def test_ai_is_unknown_where_its_plugin_is_off(shop, acme):  # noqa: F811
    add(PluginSwitch(plugin_key="ai", tenant_id=acme, enabled=False))
    assert shop.call_api("GET", USAGE).json()["ai"] == {"total": None, "by": [None] * 7}


def test_traffic_is_unknown_where_analytics_is_off(shop, acme):  # noqa: F811
    add(PluginSwitch(plugin_key="analytics", tenant_id=acme, enabled=False))
    seen = shop.call_api("GET", USAGE).json()
    assert seen["traffic"] == {"total": None, "by": [None] * 7}
    assert {s["traffic"] for s in seen["projects"][0]["services"]} == {None}
    assert seen["removed"]["traffic"] is None


def test_traffic_stays_when_an_app_is_removed(shop, acme):  # noqa: F811
    async def remove():
        async with session_scope() as session:
            await remove_app_data(session, acme, "gone")
            await remove_app_data(session, acme, "shop")
        async with session_scope() as session:
            assert (await session.scalars(select(AppRequests))).all() == []

    asyncio.run(remove())
    seen = shop.call_api("GET", USAGE).json()
    assert seen["traffic"] == {"total": 357, "by": [0, 0, 0, 0, 0, 57, 300]}
    assert seen["removed"]["traffic"] == 357
    # An app that has the name now starts from nothing.
    assert seen["projects"][0]["services"][0]["traffic"] is None
    assert shop.call_api("GET", USAGE, who=shop.people.other).json()["traffic"]["total"] is None


def test_traffic_of_removed_apps_goes_when_analytics_forgets(shop, acme, monkeypatch):  # noqa: F811
    async def go():
        async with session_scope() as session:
            session.add(AppRequests(site_id="s1", hour=HOUR - 24 * 40, requests=1, robots=0, failed=0, bytes=9))
            await session.flush()
            await remove_app_data(session, acme, "gone")
            await remove_app_data(session, acme, "shop")
            session.add(PluginSettings(plugin_key="analytics", tenant_id=acme, values={"keep_days": "30"}))
        await counting.delete_old_views()
        async with session_scope() as session:
            return sorted(await session.scalars(select(RemovedTraffic.bytes)))

    monkeypatch.setattr(counting, "time", lambda: NOW.timestamp())
    assert asyncio.run(go()) == [7, 50, 300, 1000]


def test_a_new_app_is_unknown_until_it_was_measured(shop, acme):  # noqa: F811
    add(ManagedDatabase(tenant_id=acme, name="fresh", engine="postgres", project="fresh-db"))
    shop.call_api("GET", USAGE)
    fresh = next(
        s for p in shop.call_api("GET", USAGE).json()["projects"] for s in p["services"] if s["ref"] == "fresh-db"
    )
    assert (fresh["memory"], fresh["memoryMost"], fresh["cpu"]) == (None, None, None)


def test_platform_admins_see_an_app_that_no_project_has_yet(shop, acme):  # noqa: F811
    add(
        ManagedDatabase(tenant_id=acme, name="fresh", engine="postgres", project="fresh-db"),
        use(UsageDay, acme, DAY, "fresh-db", 5, 5, 5, 5),
    )
    seen = shop.call_api("GET", "/admin/usage/acme", who=shop.people.platform).json()
    assert "fresh-db" in {s["ref"] for p in seen["projects"] for s in p["services"]}


def test_platform_admins_see_the_same_of_every_account(shop, acme):  # noqa: F811
    own = shop.call_api("GET", USAGE).json()
    assert shop.call_api("GET", "/admin/usage/acme", who=shop.people.platform).json() == own
    assert shop.call_api("GET", "/admin/usage/acme").status_code == 403
    assert shop.call_api("GET", "/admin/usage/nobody", who=shop.people.platform).status_code == 404


def test_mailboxes_are_unknown_when_the_mail_server_is_silent(shop, monkeypatch):  # noqa: F811
    async def silent(*_args, **_kwargs):
        raise ProviderAPIError("mailcow", "no answer")

    monkeypatch.setattr(MailService, "usage_for_tenant", silent)
    seen = shop.call_api("GET", "/usage").json()
    assert (seen["mailboxes_used"], seen["mail_storage_mb_used"]) == (None, None)
