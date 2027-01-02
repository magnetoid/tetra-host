"""`tetra github`."""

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
