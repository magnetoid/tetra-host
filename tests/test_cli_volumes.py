"""`tetra apps volumes`, and what an AI app may do with volumes."""

import json

import httpx
import pytest

from tests.test_cli import make_client
from tetra_cli import panel
from tetra_cli.cli import main
from tetra_cli.mcp import MCPServer
from tetra_cli.tools import TOOLS

SEEN = {
    "project": "blog", "can_change": True,
    "mounts": [{"service": "app", "type": "volume", "name": "blog_uploads", "destination": "/app/uploads", "read_only": False}],
    "volumes": [
        {"name": "old", "path": "/old", "attached": False, "in_use": False, "holds_files": True},
        {"name": "uploads", "path": "/app/uploads", "attached": True, "in_use": True, "holds_files": True},
        {"name": "data", "path": "/data", "attached": True, "in_use": False, "holds_files": False},
        {"name": "slow", "path": "/slow", "attached": True, "in_use": None, "holds_files": None},
    ],
}


@pytest.fixture
def sent(monkeypatch):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else dict(request.url.params) or None
        asked.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json=SEEN)
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"name": "uploads", "path": "/app/uploads", "attached": True})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return asked


AT = "/api/v1/apps/blog/volumes"


def test_the_list_says_what_the_next_deploy_changes(sent, capsys):
    assert main(["apps", "volumes", "blog"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "blog_uploads" in lines[0]
    for name, says in {
        "old": "Not used by the app", "uploads": "in use", "data": "from the next deploy", "slow": "unknown",
    }.items():
        assert any(line.startswith(name) and says in line for line in lines[1:]), name
    assert sent == [("GET", AT, None)]


@pytest.mark.parametrize("words, method, path, body", [
    (["add", "uploads", "/app/uploads"], "POST", AT, {"name": "uploads", "path": "/app/uploads"}),
    (["move", "uploads", "/data"], "PATCH", f"{AT}/uploads", {"path": "/data"}),
    (["detach", "uploads"], "PATCH", f"{AT}/uploads", {"attached": False}),
    (["attach", "uploads"], "PATCH", f"{AT}/uploads", {"attached": True}),
    (["delete", "uploads", "--yes"], "DELETE", f"{AT}/uploads", {"confirm": "uploads"}),
])
def test_each_change_goes_to_its_address(sent, capsys, words, method, path, body):
    assert main(["apps", "volumes", "blog", *words]) == 0
    assert sent == [(method, path, body)]
    out = capsys.readouterr().out
    assert ("The change applies at the next deploy. Run: tetra deploys redeploy blog" in out) == (method != "DELETE")


@pytest.mark.parametrize("typed, deleted", [("uploads", True), ("upload", False), ("", False)])
def test_deleting_asks_for_the_name(sent, monkeypatch, typed, deleted):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: typed)
    assert (main(["apps", "volumes", "blog", "delete", "uploads"]) == 0) is deleted
    assert len(sent) == deleted


@pytest.mark.parametrize("words", [["add", "uploads"], ["move", "uploads"], ["detach"], ["detach", "uploads", "/x"]])
def test_a_command_with_a_word_too_few_or_too_many_sends_nothing(sent, words):
    assert main(["apps", "volumes", "blog", *words]) == 1
    assert sent == []


def _ask(sent, **arguments):
    server = MCPServer(panel.client(), allow_writes=True)
    answer = server.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "add_app_volume", "arguments": arguments},
    })
    return answer["result"]


def test_an_ai_app_may_add_a_volume_and_nothing_else(sent):
    named = [tool["name"] for tool in TOOLS if "volume" in tool["name"]]
    assert named == ["app_volumes", "add_app_volume"]
    wanted = {"project": "blog", "name": "uploads", "path": "/app/uploads"}
    assert _ask(sent, **wanted).get("isError") and sent == []
    assert not _ask(sent, **wanted, confirm=True).get("isError")
    assert sent == [("POST", AT, {"name": "uploads", "path": "/app/uploads"})]
