"""`/api/v1/console/projects/{slug}/cards/errors` and `.../errors/{id}/explain`: an app's crashes."""

import httpx
import pytest

from app.cache import TTLCache
from app.services.glitchtip import GlitchtipClient
from tests.deploy_fakes import GIT, host  # noqa: F401
from tests.test_console_projects import API, never_live, shop, wait  # noqa: F401

OLD = "2020-01-01T00:00:00Z"
NEW = "2999-01-01T00:00:00Z"
ISSUES = [
    {"id": "1", "title": "TypeError: x is undefined", "culprit": "app/cart.js", "count": 9, "lastSeen": NEW},
    {"id": "2", "title": "ConnectionRefusedError", "culprit": "db.py", "count": 3, "lastSeen": NEW},
    {"id": "3", "title": "Old crash", "culprit": "old.py", "count": 1, "lastSeen": OLD},
]


@pytest.fixture
def glitchtip(monkeypatch):
    """A stand-in GlitchTip with one project and its issues. Set ``issues`` to change them."""
    state = {"issues": ISSUES}

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/0/organizations/acme/projects/":
            return httpx.Response(200, json=[{"slug": n, "name": n} for n in ("shop", "api")])
        if path == "/api/0/projects/acme/api/keys/":
            return httpx.Response(200, json=[{"dsn": {"public": "https://key@gt.test/2"}}])
        if path == "/api/0/projects/acme/api/issues/":
            return httpx.Response(200, json=ISSUES[:1])
        if path == "/api/0/projects/acme/shop/keys/":
            return httpx.Response(200, json=[{"dsn": {"public": "https://key@gt.test/1"}}])
        if path == "/api/0/projects/acme/shop/issues/":
            return httpx.Response(200, json=state["issues"])
        raise AssertionError(f"unexpected {request.method} {path}")

    client = GlitchtipClient(
        base_url="https://gt.test", token="t", org="acme",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer)), cache=TTLCache(),
    )
    monkeypatch.setattr(GlitchtipClient, "from_settings", classmethod(lambda cls, **_: client))
    return state


def test_the_card_counts_what_was_seen_since_the_deployment(shop, glitchtip):  # noqa: F811
    card = shop.call("GET", "/cards/errors")
    assert card.status_code == 200, card.text
    assert card.json() == {
        "count": 2, "note": "", "app": "shop", "dsn": "https://key@gt.test/1",
        "issues": [
            {"id": "1", "title": "TypeError: x is undefined", "culprit": "app/cart.js", "count": 9, "lastSeen": NEW},
            {"id": "2", "title": "ConnectionRefusedError", "culprit": "db.py", "count": 3, "lastSeen": NEW},
            {"id": "3", "title": "Old crash", "culprit": "old.py", "count": 1, "lastSeen": OLD},
        ],
    }


def test_the_card_shows_three_at_most(shop, glitchtip):  # noqa: F811
    glitchtip["issues"] = [{**ISSUES[0], "id": str(n)} for n in range(5)]
    card = shop.call("GET", "/cards/errors").json()
    assert (card["count"], [i["id"] for i in card["issues"]]) == (5, ["0", "1", "2"])


def test_the_card_of_one_app(client, shop, glitchtip):  # noqa: F811
    made = shop.call("POST", "/apps", {"name": "api", "repository": GIT}).json()
    wait(client, shop.people.owner, "shop", made["deploymentId"])
    card = shop.call("GET", "/cards/errors", app="api").json()
    assert (card["app"], card["count"], card["dsn"]) == ("api", 1, "https://key@gt.test/2")
    assert shop.call("GET", "/cards/errors", app="shop").json()["count"] == 2
    unknown = shop.call("GET", "/cards/errors", app="nope")
    assert (unknown.status_code, unknown.json()["detail"]) == (404, "App not found.")


def test_an_error_is_explained(shop, glitchtip):  # noqa: F811
    seen = shop.call("GET", "/errors/1/explain")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["title"] == "TypeError: x is undefined" and body["source"] == "heuristic"
    assert body["summary"] and body["suggestedFixes"]
    assert set(body) == {"title", "culprit", "summary", "likelyCauses", "suggestedFixes", "confidence", "source"}


def test_an_unknown_error_is_404(shop, glitchtip):  # noqa: F811
    assert shop.call("GET", "/errors/99/explain").status_code == 404


def test_without_glitchtip_it_says_so(shop):  # noqa: F811
    card = shop.call("GET", "/cards/errors").json()
    assert card == {
        "count": 0, "note": "Crash reports aren't set up on this server.", "app": "shop", "dsn": "", "issues": [],
    }
    assert shop.call("GET", "/errors/1/explain").status_code == 404


def test_a_project_without_an_app_says_so(client, shop, glitchtip):  # noqa: F811
    made = client.post(
        "/api/v1/teams/acme/projects/shop/environments", headers=shop.people.owner, json={"name": "Staging"}
    )
    assert made.status_code == 201, made.text
    card = shop.call("GET", "/cards/errors", env="staging").json()
    assert (card["note"], card["app"]) == ("Add an app first. Crashes are collected per app.", None)


def test_another_team_gets_404(shop, glitchtip):  # noqa: F811
    assert shop.call("GET", "/cards/errors", who=shop.people.other).status_code == 404
    assert shop.call("GET", "/errors/1/explain", who=shop.people.other).status_code == 404


def test_an_app_that_was_never_live_says_so(client, shop, glitchtip):  # noqa: F811
    slug = never_live(client, shop)
    card = client.get(f"{API}/{slug}/cards/errors", headers=shop.people.owner)
    assert card.status_code == 200, card.text
    assert card.json() == {
        "count": 0, "note": "Crashes are collected once the app has been live.", "app": slug, "dsn": "", "issues": [],
    }
