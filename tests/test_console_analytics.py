"""`/api/v1/console/projects/{slug}/analytics` and its Overview card: an app's visitors."""

import httpx
import pytest

from app.cache import TTLCache
from app.services.umami import UmamiClient
from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import API, never_live, shop  # noqa: F401

STATS = {"pageviews": 40, "visitors": 12, "visits": 16, "bounces": 4, "totaltime": 480}
PAGEVIEWS = {
    "pageviews": [{"x": "2026-12-18", "y": 15}, {"x": "2026-12-19", "y": 25}],
    "sessions": [{"x": "2026-12-18", "y": 6}, {"x": "2026-12-19", "y": 10}],
}


@pytest.fixture
def umami(monkeypatch):
    """A stand-in Umami that knows one website. ``asked`` collects the periods that were read."""
    asked: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        if path == "/api/websites":
            return httpx.Response(200, json={"data": [{"id": "w1", "domain": "shop.apps.example"}]})
        if path == "/api/websites/w1/stats":
            span = int(request.url.params["endAt"]) - int(request.url.params["startAt"])
            asked.append(round(span / 86_400_000))
            return httpx.Response(200, json=STATS)
        if path == "/api/websites/w1/pageviews":
            return httpx.Response(200, json=PAGEVIEWS)
        if path == "/api/websites/w1/metrics":
            kind = request.url.params["type"]
            rows = [{"x": "/menu", "y": 30}, {"x": "/", "y": 10}] if kind == "url" else [{"x": "", "y": 7}]
            return httpx.Response(200, json=rows)
        raise AssertionError(f"unexpected {request.method} {path}")

    client = UmamiClient(
        base_url="https://umami.test", username="u", password="p",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer)), cache=TTLCache(),
    )
    monkeypatch.setattr(UmamiClient, "from_settings", classmethod(lambda cls, **_: client))
    return asked


def test_the_card_counts_a_week_of_visitors(shop, umami):  # noqa: F811
    assert shop.call("GET", "/cards/visitors").json() == {"total": 12, "days": [6, 10], "note": ""}
    assert umami == [7]


def test_the_tab_shows_the_period_asked_for(shop, umami):  # noqa: F811
    seen = shop.call("GET", "/analytics", period="30d")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    snippet = body.pop("snippet")
    assert "w1" in snippet and snippet.startswith("<script")
    assert body == {
        "note": "", "period": "30d", "app": "shop",
        "visitors": 12, "pageviews": 40, "visits": 16, "bounceRate": 25, "averageSeconds": 30,
        "days": [
            {"date": "2026-12-18", "pageviews": 15, "visits": 6},
            {"date": "2026-12-19", "pageviews": 25, "visits": 10},
        ],
        "topPages": [{"label": "/menu", "count": 30}, {"label": "/", "count": 10}],
        "topReferrers": [{"label": "(direct)", "count": 7}],
    }
    assert umami == [30]


def test_an_unknown_period_means_a_week(shop, umami):  # noqa: F811
    assert shop.call("GET", "/analytics", period="forever").json()["period"] == "7d"
    assert umami == [7]


def test_without_umami_it_says_so(shop):  # noqa: F811
    note = "Visitor counting isn't set up on this server."
    assert shop.call("GET", "/cards/visitors").json() == {"total": 0, "days": [], "note": note}
    tab = shop.call("GET", "/analytics").json()
    assert (tab["note"], tab["visitors"], tab["days"], tab["snippet"]) == (note, 0, [], "")


def test_a_project_without_an_app_says_so(client, shop, umami):  # noqa: F811
    made = client.post(
        "/api/v1/teams/acme/projects/shop/environments", headers=shop.people.owner, json={"name": "Staging"}
    )
    assert made.status_code == 201, made.text
    seen = shop.call("GET", "/analytics", env="staging").json()
    assert seen["note"] == "Add an app first. Visitors are counted per app."
    assert seen["app"] is None and umami == []
    assert shop.call("GET", "/cards/visitors", env="staging").json()["note"] == seen["note"]


def test_another_team_gets_404(shop, umami):  # noqa: F811
    assert shop.call("GET", "/analytics", who=shop.people.other).status_code == 404
    assert shop.call("GET", "/cards/visitors", who=shop.people.other).status_code == 404



def test_an_app_that_was_never_live_says_so(client, shop, umami):  # noqa: F811
    slug = never_live(client, shop)
    note = "Visitors are counted once the app has been live."
    tab = client.get(f"{API}/{slug}/analytics", headers=shop.people.owner)
    assert tab.status_code == 200, tab.text
    assert (tab.json()["note"], tab.json()["app"], umami) == (note, slug, [])
    card = client.get(f"{API}/{slug}/cards/visitors", headers=shop.people.owner)
    assert card.json() == {"total": 0, "days": [], "note": note}
