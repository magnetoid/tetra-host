"""`tetra security` and what AI apps are told about attacks."""

import json
from types import SimpleNamespace

import httpx
import pytest

from tests.test_cli import make_client
from tetra_cli.cli import main
from tetra_cli.mcp import MCPServer

TARGET = {"project": "shop", "projectName": "Shop", "app": "shop", "host": "shop.example", "account": "", "attacks": 3}
ATTACK = {
    "id": 1, "address": "198.51.100.9", "country": "NL", "tried": "Looking for holes", "target": TARGET, "requests": 9,
    "beganAt": "2027-01-02T10:00:00Z", "at": "2027-01-02T10:05:00Z",
}
ANSWERS = {
    "GET /api/v1/console/security": {"team": [], "projects": [
        {"slug": "shop", "name": "Shop", "checks": [{"title": "Plain passwords"}]},
    ]},
    "GET /api/v1/console/security/attacks/summary": {
        "watch": {"state": "watching", "seenAt": None}, "period": "7d", "attacks": 3, "addresses": 1, "apps": 1,
        "targets": [TARGET], "tried": [{"label": "Looking for holes", "attacks": 3}],
    },
    "GET /api/v1/console/security/attacks": {"attacks": [ATTACK], "total": 1, "page": 1, "pages": 1, "tried": []},
    "GET /api/v1/console/security/attacks/from/2001:db8::7": {
        "address": "2001:db8::7", "country": "", "total": 1, "firstAt": ATTACK["beganAt"], "lastAt": ATTACK["at"],
        "attacks": [{**ATTACK, "asked": [{"method": "GET", "path": "/.env", "status": "404"}]}],
    },
    "PUT /api/v1/admin/security": {"state": "starting", "problem": ""},
}


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ANSWERS[f"{request.method} {request.url.path}"])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return SimpleNamespace(seen=seen, handler=handler)


def test_everything_in_short(asked, capsys):
    assert main(["security"]) == 0
    out = capsys.readouterr().out
    assert "Watching only. Nobody is blocked." in out and "3 attacks from 1 addresses on 1 apps" in out
    assert "Shop: Plain passwords" in out


def test_the_list_and_one_address(asked, capsys):
    assert main(["security", "attacks", "--project", "shop", "--period", "30d"]) == 0
    assert dict(asked.seen[-1].url.params) == {"period": "30d", "project": "shop", "page": "1"}
    assert "198.51.100.9" in capsys.readouterr().out
    assert main(["security", "from", "2001:db8::7"]) == 0
    assert "GET /.env 404" in capsys.readouterr().out


def test_switching(asked, capsys):
    assert main(["security", "watch", "on"]) == 0
    assert json.loads(asked.seen[-1].content) == {"wanted": True}
    assert "CrowdSec is starting." in capsys.readouterr().out


def test_without_the_plugin_what_to_put_right_is_still_said(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        if "attacks" in request.url.path:
            return httpx.Response(404, json={"detail": "plugin_disabled"})
        return httpx.Response(200, json=ANSWERS["GET /api/v1/console/security"])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["security"]) == 0
    assert "Shop: Plain passwords" in capsys.readouterr().out
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "security_overview", "arguments": {}}}
    answer = MCPServer(make_client(handler)).handle_message(call)["result"]
    assert answer.get("isError") is not True and "Plain passwords" in answer["content"][0]["text"]


@pytest.mark.parametrize(("name", "arguments"), [
    ("security_overview", {}), ("security_attacks", {"project": "shop", "page": 2}),
])
def test_ai_apps_only_read(asked, name, arguments):
    server = MCPServer(make_client(asked.handler))
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    assert server.handle_message(call)["result"].get("isError") is not True
    assert {request.method for request in asked.seen} == {"GET"}
