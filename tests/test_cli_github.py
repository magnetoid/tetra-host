"""`tetra github`."""

import json

import httpx
import pytest

from tests.test_cli import make_client
from tetra_cli.cli import main

ONE = {
    "id": "c1", "account": "acme", "connectedBy": "a@x.test", "githubLogin": "ada", "connectedAt": "2027-01-02T10:00:00Z",
    "suspended": True, "repositories": 1, "leftOut": 2, "apps": ["shop", "blog"],
}


@pytest.fixture
def panel(monkeypatch):
    answer, asked = {"ready": True, "connections": [ONE]}, []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path.removeprefix("/api/v1")))
        return httpx.Response(204) if request.method == "DELETE" else httpx.Response(200, json=answer)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return answer, asked


def test_show_tells_what_is_connected(panel, capsys):
    assert main(["github", "show"]) == 0
    out = capsys.readouterr().out
    for text in ("acme", "1 repository", "paused at GitHub", "2027-01-02 by a@x.test as ada", "2 repositories that ada", "shop, blog"):
        assert text in out


@pytest.mark.parametrize(("change", "text"), [({"ready": False}, "isn't set up"), ({"connections": []}, "not connected")])
def test_show_says_what_is_missing(panel, capsys, change, text):
    panel[0].update(change)
    assert main(["github", "show"]) == 0 and text in capsys.readouterr().out


def test_disconnect_wants_a_yes(panel, capsys):
    _, asked = panel
    assert main(["github", "disconnect", "ACME"]) == 1
    assert "shop, blog" in capsys.readouterr().err and asked == [("GET", "/github")]
    assert main(["github", "disconnect", "ACME", "--yes"]) == 0
    assert asked[-1] == ("DELETE", "/github/connections/c1")
    assert main(["github", "disconnect", "other", "--yes"]) == 1
    assert len(asked) == 4


REPOSITORY = {
    "id": 7, "name": "acme/shop", "private": True, "defaultBranch": "main", "pushedAt": None, "fresh": True, "apps": ["shop"],
}
OTHER = {**REPOSITORY, "id": 8, "name": "acme/shop-old", "private": False, "fresh": False, "apps": []}
LINKED = {
    "ready": True, "linked": True, "repository": "acme/shop", "problem": "", "note": "", "pushes": True,
    "previews": False, "canLink": None, "oldWebhooks": [],
}


@pytest.fixture
def answers(monkeypatch):
    """What the panel answers by method and path, and what it was asked."""
    found = {"GET /github/repositories": {"repositories": [OTHER, REPOSITORY], "total": 60, "page": 1, "pages": 2}}
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        call = f"{request.method} {request.url.path.removeprefix('/api/v1')}"
        asked.append((call, dict(request.url.params), json.loads(request.content or b"null")))
        return httpx.Response(200, json=found[call])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return found, asked


def test_repositories_lists_what_an_app_can_be_made_from(answers, capsys):
    _, asked = answers
    assert main(["github", "repositories", "my", "shop", "--page", "2"]) == 0
    assert asked == [("GET /github/repositories", {"search": "my shop", "page": "2"}, None)]
    out = capsys.readouterr().out
    for text in ("acme/shop", "private", "main", "apps: shop", "connect GitHub again", "page 1 of 2"):
        assert text in out


def test_deploy_makes_an_app_from_the_repository_with_exactly_that_name(answers, capsys):
    found, asked = answers
    found["POST /github/apps"] = {"slug": "shop", "app": "shop-web", "deploymentId": "d1"}
    assert main(["github", "deploy", "Acme/Shop", "--project", "shop", "--branch", "dev", "--no-pushes", "--previews"]) == 0
    assert asked[-1] == ("POST /github/apps", {}, {
        "repositoryId": 7, "name": "shop", "project": "shop", "environment": "production", "branch": "dev",
        "pushes": False, "previews": True,
    })
    assert "shop-web" in capsys.readouterr().out


def test_deploy_says_when_the_repository_isnt_connected(answers, capsys):
    assert main(["github", "deploy", "acme/sho"]) == 1
    assert "isn't among" in capsys.readouterr().err
    # Every page was looked at, and nothing was made.
    assert [(call, params["page"]) for call, params, _ in answers[1]] == [("GET /github/repositories", "1"), ("GET /github/repositories", "2")]


def test_app_shows_and_changes_what_a_push_does(answers, capsys):
    found, asked = answers
    call = "/console/projects/shop/github"
    found[f"GET {call}"] = found[f"PUT {call}"] = LINKED
    assert main(["github", "app", "shop"]) == 0
    assert "acme/shop" in capsys.readouterr().out and len(asked) == 1
    # What isn't named stays as it is.
    assert main(["github", "app", "shop", "--app", "shop-web", "--env", "staging", "--previews", "on"]) == 0
    assert asked[-1] == (f"PUT {call}", {"env": "staging", "app": "shop-web"}, {"pushes": True, "previews": True})


def test_app_moves_over_only_when_told_to(answers, capsys):
    found, asked = answers
    call = "/console/projects/shop/github"
    found[f"GET {call}"] = {**LINKED, "linked": False, "pushes": False, "canLink": {"fresh": True}}
    found[f"PUT {call}"] = {**LINKED, "oldWebhooks": ["https://panel.example/hook"]}
    assert main(["github", "app", "shop", "--previews", "on"]) == 1
    assert "--link" in capsys.readouterr().err and len(asked) == 1
    assert main(["github", "app", "shop", "--link"]) == 0
    assert asked[-1][2] == {"pushes": True, "previews": False}
    assert "https://panel.example/hook" in capsys.readouterr().out


def test_app_unlinks_only_with_a_yes(answers, capsys):
    found, asked = answers
    call = "/console/projects/shop/github"
    found[f"DELETE {call}"] = {**LINKED, "linked": False}
    assert main(["github", "app", "shop", "--unlink"]) == 1 and asked == []
    assert main(["github", "app", "shop", "--unlink", "--yes"]) == 0
    assert asked[-1][0] == f"DELETE {call}"
