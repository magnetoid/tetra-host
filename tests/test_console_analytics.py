"""An app's visitors in the console: the Analytics tab, the Overview card and the page of all apps."""

import asyncio
from collections import Counter
from datetime import UTC, datetime

import pytest

from app.db import session_scope
from app.models import (
    AnalyticsSite,
    AppRequests,
    Deployment,
    Domain,
    PageView,
    TenantResource,
    WorkspaceApp,
)
from app.modules.analytics import service
from app.modules.console.service import ConsoleService
from app.services import slow_answers
from app.services.cloudflare import CloudflareClient
from app.services.http import ProviderAPIError
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import API, never_live, shop  # noqa: F401
from tests.test_mail_roles import _own

ALL = "/console/analytics"
NOW = datetime(2026, 12, 23, 14, 30, tzinfo=UTC)
MINUTE, HOUR, DAY = 60, 3600, 86_400


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(service, "time", lambda: NOW.timestamp())


def opened(app, *views, team="acme") -> str:
    """Pages that were opened: (seconds ago, visitor, path, came from). Each came with a picture,
    and a robot looked at it too."""
    async def add():
        async with session_scope() as session:
            tenant = await team_id(team)
            site = AnalyticsSite(tenant_id=tenant, project=app)
            session.add(site)
            await session.flush()
            for ago, visitor, path, referrer in views:
                session.add(PageView(
                    site_id=site.id, at=int(NOW.timestamp()) - ago, visitor=visitor, path=path, referrer=referrer,
                ))
            hours = Counter((int(NOW.timestamp()) - ago) // HOUR for ago, *_ in views)
            for hour, pages in hours.items():
                session.add(AppRequests(
                    site_id=site.id, hour=hour, requests=pages * 3, robots=pages, failed=0, bytes=pages * 100,
                ))
            return site.id

    return asyncio.run(add())


VIEWS = [
    # Ada looks at three pages in four minutes, and comes back an hour later for one.
    (3 * HOUR, "ada", "/", "google.com"),
    (3 * HOUR - 2 * MINUTE, "ada", "/menu", ""),
    (3 * HOUR - 4 * MINUTE, "ada", "/menu", ""),
    (2 * HOUR - 4 * MINUTE, "ada", "/", ""),
    # Yesterday somebody else read one page.
    (DAY, "bo", "/menu", "google.com"),
    # Longer ago than a week.
    (10 * DAY, "cy", "/old", ""),
]


def test_the_tab_counts_visitors_visits_and_pages(shop):  # noqa: F811
    opened("shop", *VIEWS)
    body = shop.call("GET", "/analytics").json()
    days = body.pop("days")
    assert [d["date"] for d in days] == [f"2026-12-{n}" for n in range(17, 24)]
    assert [(d["requests"], d["pageviews"], d["visits"]) for d in days[-3:]] == [(0, 0, 0), (3, 1, 1), (12, 4, 2)]
    assert body == {
        "note": "", "period": "7d", "app": "shop", "counted": True,
        "requests": 15, "robots": 5, "failed": 0, "bytes": 500,
        # Two of the three visits were one page. The other took four minutes.
        "visitors": 2, "pageviews": 5, "visits": 3, "bounceRate": 67, "averageSeconds": 80,
        "topPages": [{"label": "/menu", "count": 3}, {"label": "/", "count": 2}],
        "topReferrers": [{"label": "google.com", "count": 2}, {"label": "(direct)", "count": 1}],
    }


def test_the_periods(shop):  # noqa: F811
    opened("shop", *VIEWS)
    day = shop.call("GET", "/analytics", period="24h").json()
    assert len(day["days"]) == 24
    assert (day["days"][0]["date"], day["days"][-1]["date"]) == ("2026-12-22T15:00:00Z", "2026-12-23T14:00:00Z")
    assert day["pageviews"] == 4
    assert [d["pageviews"] for d in day["days"]][-4:] == [3, 1, 0, 0]
    month = shop.call("GET", "/analytics", period="30d").json()
    assert (len(month["days"]), month["pageviews"], month["visitors"]) == (30, 6, 3)
    assert len(shop.call("GET", "/analytics", period="90d").json()["days"]) == 90
    assert shop.call("GET", "/analytics", period="forever").json()["period"] == "7d"


def test_a_visit_ends_after_half_an_hour_without_a_page(shop):  # noqa: F811
    opened("shop", (90 * MINUTE, "ada", "/", ""), (60 * MINUTE, "ada", "/", ""), (29 * MINUTE, "ada", "/", ""))
    assert shop.call("GET", "/analytics").json()["visits"] == 2


def test_an_app_nobody_asked_for_yet(shop):  # noqa: F811
    first, again = (shop.call("GET", "/analytics").json() for _ in range(2))
    assert first == again and first["counted"] is False
    assert (first["note"], first["visitors"], first["pageviews"], len(first["days"])) == ("", 0, 0, 7)


def test_the_card_counts_a_week_of_visitors(shop):  # noqa: F811
    opened("shop", *VIEWS)
    assert shop.call("GET", "/cards/visitors").json() == {"total": 2, "days": [0, 0, 0, 0, 0, 1, 2], "note": ""}


def test_a_project_without_an_app_says_so(client, shop):  # noqa: F811
    made = client.post(
        "/api/v1/teams/acme/projects/shop/environments", headers=shop.people.owner, json={"name": "Staging"}
    )
    assert made.status_code == 201, made.text
    seen = shop.call("GET", "/analytics", env="staging").json()
    assert (seen["note"], seen["app"]) == ("Add an app first. Visitors are counted per app.", None)
    assert shop.call("GET", "/cards/visitors", env="staging").json()["note"] == seen["note"]


def test_another_team_gets_404(shop):  # noqa: F811
    assert shop.call("GET", "/analytics", who=shop.people.other).status_code == 404
    assert shop.call("GET", "/cards/visitors", who=shop.people.other).status_code == 404


def test_an_app_that_was_never_live_says_so(client, shop):  # noqa: F811
    slug = never_live(client, shop)
    note = "Visitors are counted once the app has been live."
    tab = client.get(f"{API}/{slug}/analytics", headers=shop.people.owner)
    assert (tab.status_code, tab.json()["note"], tab.json()["app"]) == (200, note, slug)
    card = client.get(f"{API}/{slug}/cards/visitors", headers=shop.people.owner)
    assert card.json() == {"total": 0, "days": [], "note": note}


# ── All apps at once ───────────────────────────────────────────────────────


def second_app(shop) -> None:  # noqa: F811
    """The project gets a second service, "blog"."""
    async def add():
        async with session_scope() as session:
            environment = (await session.get(WorkspaceApp, shop.call("GET").json()["services"][0]["id"])).environment_id
            session.add_all([
                WorkspaceApp(
                    tenant_id=await team_id("acme"), environment_id=environment, name="blog",
                    driver="engine", external_id="blog", domain="blog.apps.example",
                ),
                TenantResource(
                    tenant_id=await team_id("acme"), provider="docker", resource_type="app",
                    external_id="blog", display_name="blog",
                ),
            ])

    asyncio.run(add())


def test_every_project_with_each_of_its_apps(client, shop):  # noqa: F811
    second_app(shop)
    never_live(client, shop)
    opened("shop", *VIEWS)
    opened("blog", (HOUR, "ada", "/post", ""))
    body = shop.call_api("GET", ALL).json()
    assert body == {
        "period": "7d", "requests": 18, "visitors": 3, "pageviews": 6,
        "projects": [
            {"slug": "new", "name": "New", "requests": 0, "visitors": 0, "pageviews": 0, "days": [0] * 7, "requestsBy": [0] * 7, "apps": [
                {"name": "new", "address": "", "requests": 0, "visitors": 0, "pageviews": 0, "counted": False},
            ]},
            {"slug": "shop", "name": "Shop", "requests": 18, "visitors": 3, "pageviews": 6, "days": [0, 0, 0, 0, 0, 1, 3], "requestsBy": [0, 0, 0, 0, 0, 3, 15], "apps": [
                {"name": "blog", "address": "blog.apps.example", "requests": 3, "visitors": 1, "pageviews": 1, "counted": True},
                {"name": "shop", "address": "shop.apps.example", "requests": 15, "visitors": 2, "pageviews": 5, "counted": True},
            ]},
        ],
    }
    day = shop.call_api("GET", f"{ALL}?period=24h").json()
    assert (day["period"], day["pageviews"], len(day["projects"][1]["days"])) == ("24h", 5, 24)
    assert (len(day["projects"][1]["requestsBy"]), sum(day["projects"][1]["requestsBy"])) == (24, day["projects"][1]["requests"])


def test_all_apps_shows_only_the_own_team(shop):  # noqa: F811
    opened("shop", *VIEWS)
    # Another team's app of the same name.
    opened("shop", (HOUR, "eve", "/secret", ""), team="other")
    seen = shop.call_api("GET", ALL, who=shop.people.other).json()
    assert (seen["projects"], seen["visitors"], seen["pageviews"]) == ([], 0, 0)
    assert shop.call_api("GET", ALL).json()["pageviews"] == 5


@pytest.mark.parametrize("path", [ALL, "/console/usage"])
def test_a_kept_answer_is_only_for_the_team_that_asked(shop, monkeypatch, path):  # noqa: F811
    monkeypatch.setattr(slow_answers, "SLOW", -1)
    monkeypatch.setattr(slow_answers, "KEPT_FOR", 300)
    ours = shop.call_api("GET", path).json()
    assert [p["slug"] for p in ours["projects"]] == ["shop"]
    assert shop.call_api("GET", path, who=shop.people.other).json()["projects"] == []
    opened("shop", *VIEWS)
    assert shop.call_api("GET", path).json() == ours
    assert shop.call_api("GET", f"{path}?period=24h").json()["period"] == "24h"


@pytest.mark.parametrize("path", [ALL, "/console/usage"])
def test_waiting_for_the_database_isnt_slow_work(shop, monkeypatch, path):  # noqa: F811
    now = [0.0]
    monkeypatch.setattr(slow_answers, "monotonic", lambda: now[0])
    monkeypatch.setattr(slow_answers, "KEPT_FOR", 300)
    monkeypatch.setattr(slow_answers, "_kept", {})

    async def waits(self):
        now[0] += 5

    monkeypatch.setattr(ConsoleService, "refresh_index", waits)
    shop.call_api("GET", path)
    assert not slow_answers._kept


def test_all_apps_has_one_nobody_opened_a_project_for_yet(shop):  # noqa: F811
    """An app from before projects, or installed outside of one, is placed in a project when it is listed."""
    async def wiki():
        async with session_scope() as session:
            session.add_all([
                TenantResource(
                    tenant_id=await team_id("acme"), provider="docker", resource_type="app",
                    external_id="wiki", display_name="wiki",
                ),
                Deployment(
                    tenant_id=await team_id("acme"), project="wiki", builder="import", status="ready",
                    domain="wiki.example",
                ),
            ])

    asyncio.run(wiki())
    opened("wiki", (HOUR, "ada", "/", ""))
    seen = shop.call_api("GET", ALL).json()
    assert seen["pageviews"] == 1
    assert {
        "name": "wiki", "address": "wiki.example", "requests": 3, "visitors": 1, "pageviews": 1, "counted": True,
    } in [app for project in seen["projects"] for app in project["apps"]]


# ── What Cloudflare counted ────────────────────────────────────────────────

CLOUDFLARE = "/apps/shop/analytics/cloudflare"


def at(*hostnames) -> None:
    async def add():
        async with session_scope() as session:
            for hostname in hostnames:
                session.add(Domain(
                    tenant_id=await team_id("acme"), project="shop", hostname=hostname, status="verified", token="t",
                ))

    asyncio.run(add())


@pytest.fixture
def counted(monkeypatch):
    """What was asked of Cloudflare, and its answer."""
    asked = []

    async def answer(self, zone_id, *, days):
        asked.append((zone_id, days))
        if zone_id == "silent":
            raise ProviderAPIError(service="Cloudflare", message="No.", status_code=502)
        return {
            "since": "2026-12-17", "until": "2026-12-23",
            "points": [
                {"date": "2026-12-22", "requests": 60, "bytes": 1, "cached_requests": 20, "threats": 0, "uniques": 9},
                {"date": "2026-12-23", "requests": 40, "bytes": 1, "cached_requests": 10, "threats": 2, "uniques": 6},
            ],
            "totals": {"requests": 100, "bytes": 2, "cached_requests": 30, "threats": 2, "uniques": 15},
        }

    monkeypatch.setattr(CloudflareClient, "get_zone_analytics", answer)
    return asked


def test_cloudflare_counts_each_of_the_apps_domains_once(shop, cloudflare, counted):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    cloudflare.add_zone("z2", "theirs.example")
    asyncio.run(_own("acme", zone="z1"))
    asyncio.run(_own("other", zone="z2"))
    at("shop.example", "www.shop.example", "kept-elsewhere.example", "app.theirs.example")
    seen = shop.call_api("GET", CLOUDFLARE)
    assert seen.status_code == 200, seen.text
    assert seen.json() == {"note": "", "domains": [{
        "domain": "shop.example", "since": "2026-12-17", "requests": 100, "cached": 30, "bytes": 2, "threats": 2,
        "visitorsADay": 8,
        "days": [
            {"date": "2026-12-22", "requests": 60, "cached": 20}, {"date": "2026-12-23", "requests": 40, "cached": 10},
        ],
    }]}
    assert shop.call("GET", "/analytics/cloudflare").json() == seen.json()
    shop.call_api("GET", f"{CLOUDFLARE}?period=24h")
    assert counted == [("z1", 7), ("z1", 7), ("z1", 2)]


def test_cloudflare_without_a_domain_there_or_an_answer(shop, cloudflare, counted):  # noqa: F811
    assert shop.call_api("GET", CLOUDFLARE).json() == {"note": "", "domains": []}
    cloudflare.add_zone("silent", "shop.example")
    asyncio.run(_own("acme", zone="silent"))
    at("shop.example")
    assert shop.call_api("GET", CLOUDFLARE).json() == {"note": "Cloudflare doesn't answer right now.", "domains": []}
    assert shop.call("GET", "/analytics/cloudflare").json()["note"] == "Cloudflare doesn't answer right now."
    assert shop.call_api("GET", CLOUDFLARE, who=shop.people.other).status_code == 404
