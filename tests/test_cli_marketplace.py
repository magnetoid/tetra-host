"""The marketplace on the command line and for AI apps."""

import json

import httpx
import pytest

from tetra_cli.cli import main
from tetra_cli.client import TetraClient
from tetra_cli.mcp import MCPServer

APPS = [
    {"id": "ghost", "name": "Ghost", "description": "A blog.", "category": "Websites", "tags": ["cms"], "popular": True},
    {"id": "resume", "name": "Résumé", "description": "Makes your CV.", "category": "Business", "tags": [], "popular": False},
    {"id": "wordpress", "name": "WordPress", "description": "Sites.", "category": "Websites", "tags": ["blog"], "popular": True},
]
WORDPRESS = APPS[2] | {
    "documentation": "https://wordpress.example/docs", "source": "Coolify, Apache 2.0",
    "kinds": [
        {"slug": "wordpress-with-mariadb", "label": "With MariaDB", "recommended": True, "memory_mb": 1024,
         "parts": [{"name": "WordPress", "image": "wordpress", "version": ""},
                   {"name": "MariaDB", "image": "mariadb:11", "version": "11"}],
         "ports": [{"server": 22222, "app": 22, "protocol": "tcp"}, {"server": None, "app": 9, "protocol": "udp"}]},
        {"slug": "wordpress-without-database", "label": "With a database of your own", "recommended": False,
         "memory_mb": 512, "parts": [{"name": "WordPress", "image": "wordpress", "version": ""}], "ports": []},
    ],
}

POPULAR = {
    "counted_at": "2027-01-02T05:47:00Z", "hidden": ["x/spam"],
    "today": [{"repo": "a/fast", "name": "fast", "description": "", "stars": 160, "gained": 60, "app": None}],
    "top": [{"repo": "n8n-io/n8n", "name": "n8n", "description": "", "stars": 5000, "gained": None, "app": "n8n"}],
}
asked: list = []


def _answer(request: httpx.Request) -> httpx.Response:
    path = request.url.raw_path.decode()
    if path == "/api/v1/marketplace":
        return httpx.Response(200, json={"categories": ["Websites", "Business"], "apps": APPS})
    if path == "/api/v1/marketplace/popular":
        return httpx.Response(200, json=POPULAR)
    if path == "/api/v1/marketplace/popular/hidden":
        asked.append((request.method, json.loads(request.content)))
        return httpx.Response(200, json={"message": "Hidden for everybody."})
    if path == "/api/v1/marketplace/wordpress":
        return httpx.Response(200, json=WORDPRESS)
    return httpx.Response(404, json={"detail": f"This app isn't in the marketplace. {path}"})


@pytest.fixture
def panel(monkeypatch):
    client = TetraClient("http://panel.test", "tok", transport=httpx.MockTransport(_answer))
    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: client)
    return client


def test_search_finds_as_the_page_does(panel, capsys):
    assert main(["apps", "search", "BLOG"]) == 0
    shown = capsys.readouterr().out
    assert "ghost" in shown and "WordPress" in shown and "Websites" in shown and "Résumé" not in shown
    assert main(["apps", "search", "resume"]) == 0
    assert "Résumé" in capsys.readouterr().out
    assert main(["apps", "search", "press", "word", "--category", "websites"]) == 0
    assert "1 app" in capsys.readouterr().out
    assert main(["apps", "search"]) == 0
    assert "3 apps" in capsys.readouterr().out


def test_an_unknown_category_names_those_that_are_there(panel, capsys):
    assert main(["apps", "search", "--category", "Cms"]) == 1
    assert "Websites, Business" in capsys.readouterr().err


def test_show_says_what_each_kind_is_made_of(panel, capsys):
    assert main(["apps", "show", "wordpress"]) == 0
    shown = capsys.readouterr().out
    for words in ("wordpress-with-mariadb", "recommended", "MariaDB 11", "1.0 GB", "22222", "a free port",
                  "wordpress-without-database", "Coolify, Apache 2.0", "https://wordpress.example/docs"):
        assert words in shown, words


def _call(server: MCPServer, name: str, arguments: dict) -> dict:
    return server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )["result"]


def test_ai_apps_may_look_through_it(panel):
    server = MCPServer(panel)
    found = _call(server, "search_marketplace", {"words": "a blog, please"})
    assert json.loads(found["content"][0]["text"])["apps"] == []
    found = _call(server, "search_marketplace", {"words": "blog", "category": "Websites"})
    assert [a["id"] for a in json.loads(found["content"][0]["text"])["apps"]] == ["ghost", "wordpress"]
    shown = _call(server, "show_marketplace_app", {"app_id": "wordpress"})
    assert json.loads(shown["content"][0]["text"])["kinds"][0]["slug"] == "wordpress-with-mariadb"
    assert _call(server, "show_marketplace_app", {"app_id": "../admin"})["isError"]


def test_popular_shows_both_lists_and_hides(panel, capsys):
    assert main(["apps", "popular"]) == 0
    shown = capsys.readouterr().out
    assert "a/fast" in shown and "+60" in shown and "tetra apps show" not in shown and "x/spam" in shown
    assert main(["apps", "popular", "top"]) == 0
    shown = capsys.readouterr().out
    assert "n8n-io/n8n" in shown and "5000" in shown and "tetra apps show" in shown
    asked.clear()
    assert main(["apps", "popular", "--hide", "a/fast"]) == 0 and "Hidden" in capsys.readouterr().out
    assert main(["apps", "popular", "--unhide", "a/fast"]) == 0
    assert asked == [("PUT", {"repo": "a/fast", "hidden": True}), ("PUT", {"repo": "a/fast", "hidden": False})]


def test_popular_before_the_first_count(panel, capsys, monkeypatch):
    monkeypatch.setitem(POPULAR, "counted_at", None)
    assert main(["apps", "popular"]) == 0 and "within an hour" in capsys.readouterr().out


def test_ai_apps_see_what_is_popular(panel):
    found = _call(MCPServer(panel), "list_popular_apps", {})
    assert json.loads(found["content"][0]["text"])["top"][0]["app"] == "n8n"
