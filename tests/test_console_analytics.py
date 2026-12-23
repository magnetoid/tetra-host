"""An app's visitors in the console: the Analytics tab, the Overview card and the page of all apps."""

import asyncio
from datetime import UTC, datetime

import pytest

from app.db import session_scope
from app.models import AnalyticsSite, Deployment, PageView, TenantResource, WorkspaceApp
from app.modules.analytics import service
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import API, never_live, shop  # noqa: F401

ALL = "/console/analytics"
NOW = datetime(2026, 12, 23, 14, 30, tzinfo=UTC)
MINUTE, HOUR, DAY = 60, 3600, 86_400


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(service, "time", lambda: NOW.timestamp())


def opened(app, *views, team="acme") -> str:
    """Pages that were opened: (seconds ago, visitor, path, came from)."""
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
    site = opened("shop", *VIEWS)
    body = shop.call("GET", "/analytics").json()
    assert body.pop("snippet") == (
        f'<script defer src="http://127.0.0.1:8088/static/count.js" data-app="{site}"></script>'
    )
    days = body.pop("days")
    assert [d["date"] for d in days] == [f"2026-12-{n}" for n in range(17, 24)]
    assert [(d["pageviews"], d["visits"]) for d in days[-3:]] == [(0, 0), (1, 1), (4, 2)]
    assert body == {
        "note": "", "period": "7d", "app": "shop",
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


def test_the_line_for_the_site_stays_the_same(shop):  # noqa: F811
    first, again = (shop.call("GET", "/analytics").json() for _ in range(2))
    assert first["snippet"] == again["snippet"] and "data-app=" in first["snippet"]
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
        "period": "7d", "visitors": 3, "pageviews": 6,
        "projects": [
            {"slug": "new", "name": "New", "visitors": 0, "pageviews": 0, "days": [0] * 7, "apps": [
                {"name": "new", "address": "", "visitors": 0, "pageviews": 0, "counted": False},
            ]},
            {"slug": "shop", "name": "Shop", "visitors": 3, "pageviews": 6, "days": [0, 0, 0, 0, 0, 1, 3], "apps": [
                {"name": "blog", "address": "blog.apps.example", "visitors": 1, "pageviews": 1, "counted": True},
                {"name": "shop", "address": "shop.apps.example", "visitors": 2, "pageviews": 5, "counted": True},
            ]},
        ],
    }
    day = shop.call_api("GET", f"{ALL}?period=24h").json()
    assert (day["period"], day["pageviews"], len(day["projects"][1]["days"])) == ("24h", 5, 24)


def test_all_apps_shows_only_the_own_team(shop):  # noqa: F811
    opened("shop", *VIEWS)
    # Another team's app of the same name.
    opened("shop", (HOUR, "eve", "/secret", ""), team="other")
    seen = shop.call_api("GET", ALL, who=shop.people.other).json()
    assert (seen["projects"], seen["visitors"], seen["pageviews"]) == ([], 0, 0)
    assert shop.call_api("GET", ALL).json()["pageviews"] == 5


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
        "name": "wiki", "address": "wiki.example", "visitors": 1, "pageviews": 1, "counted": True,
    } in [app for project in seen["projects"] for app in project["apps"]]
