"""Tetra MCP server: JSON-RPC handshake, curated tools, human-gated writes."""

import io
import json

import httpx
import pytest

from tetra_cli.client import TetraClient
from tetra_cli.mcp import PROTOCOL_VERSION, MCPServer, serve_stdio
from tetra_cli.tools import TOOLS


def make_client(handler) -> TetraClient:
    return TetraClient("http://panel.test", "tok", transport=httpx.MockTransport(handler))


def _noop_client() -> TetraClient:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no HTTP call expected")

    return make_client(handler)


def _rpc(method: str, params: dict | None = None, id_: int | None = 1) -> dict:
    message: dict = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if id_ is not None:
        message["id"] = id_
    return message


# ── Handshake ──────────────────────────────────────────────────────────────


def test_initialize_handshake():
    server = MCPServer(_noop_client())
    response = server.handle_message(
        _rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                            "clientInfo": {"name": "test", "version": "0"}})
    )
    assert response["id"] == 1
    result = response["result"]
    assert result["protocolVersion"] == PROTOCOL_VERSION
    assert result["serverInfo"]["name"] == "tetra-mcp"
    assert "tools" in result["capabilities"]


def test_initialized_notification_gets_no_response():
    server = MCPServer(_noop_client())
    assert server.handle_message(_rpc("notifications/initialized", id_=None)) is None


def test_unknown_method_returns_method_not_found():
    server = MCPServer(_noop_client())
    response = server.handle_message(_rpc("bogus/method"))
    assert response["error"]["code"] == -32601


def test_ping_pongs():
    server = MCPServer(_noop_client())
    assert server.handle_message(_rpc("ping"))["result"] == {}


# ── Tool listing (write tools hidden unless enabled) ───────────────────────


def test_tools_list_read_only_by_default():
    server = MCPServer(_noop_client())
    tools = server.handle_message(_rpc("tools/list"))["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert "list_apps" in names and "list_previews" in names and "get_deployment" in names
    assert not names & {"deploy_git", "redeploy_app", "rollback_deployment", "teardown_preview", "set_env_var"}
    for tool in tools:  # every tool is fully typed
        assert tool["description"] and tool["inputSchema"]["type"] == "object"


def test_tools_list_includes_writes_when_enabled():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert {"deploy_git", "redeploy_app", "rollback_deployment", "teardown_preview", "set_env_var"} <= names


# ── Read tools ─────────────────────────────────────────────────────────────


def test_call_list_apps_returns_inventory():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/apps"
        assert request.headers["Authorization"] == "Bearer tok"
        return httpx.Response(200, json=[{"project": "blog", "status": "running"}])

    server = MCPServer(make_client(handler))
    response = server.handle_message(_rpc("tools/call", {"name": "list_apps", "arguments": {}}))
    result = response["result"]
    assert result["isError"] is False
    assert "blog" in result["content"][0]["text"]


def test_list_deployments_leaves_the_build_logs_out():
    """Twenty of them can be a megabyte, more than an AI app takes in."""
    row = {"id": "dep-1", "project": "blog", "status": "error", "error": "npm failed", "ref": "main",
           "log": "Step 4: RUN npm run build", "steps": [{"name": "Build", "seconds": 4.2}]}
    server = MCPServer(make_client(lambda request: httpx.Response(200, json=[row])))
    response = server.handle_message(_rpc("tools/call", {"name": "list_deployments", "arguments": {}}))
    assert json.loads(response["result"]["content"][0]["text"]) == [
        {"id": "dep-1", "project": "blog", "status": "error", "error": "npm failed", "ref": "main"}
    ]


def test_two_factor_status_is_read_only_and_enable_disable_absent():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "two_factor_status" in names
    # Enabling/disabling 2FA is human-only — never an MCP tool, even with writes on.
    assert not names & {"two_factor_enable", "two_factor_disable", "enable_2fa"}


def test_notification_channels_read_only_no_write_tools():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "list_notification_channels" in names
    assert not names & {"create_notification_channel", "delete_notification_channel", "test_notification"}


def test_call_list_notification_channels():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/account/notifications"
        return httpx.Response(200, json=[{"id": "n1", "name": "slack", "url": "https://hooks.example/T0/s3cret", "enabled": True}])

    server = MCPServer(make_client(handler))
    response = server.handle_message(
        _rpc("tools/call", {"name": "list_notification_channels", "arguments": {}})
    )
    assert response["result"]["isError"] is False
    said = response["result"]["content"][0]["text"]
    # Whoever knows the whole address can write to the channel.
    assert "slack" in said and "hooks.example" in said and "s3cret" not in said


def test_uptime_monitors_read_only():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "list_uptime_monitors" in names
    assert not names & {"create_uptime_monitor", "delete_uptime_monitor", "check_uptime_monitor"}


def test_call_list_uptime_monitors():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/account/monitors"
        return httpx.Response(200, json=[{"id": "m1", "name": "site", "status": "up"}])

    server = MCPServer(make_client(handler))
    response = server.handle_message(_rpc("tools/call", {"name": "list_uptime_monitors", "arguments": {}}))
    assert response["result"]["isError"] is False
    assert "site" in response["result"]["content"][0]["text"]


def test_call_two_factor_status_returns_state():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/account/2fa"
        return httpx.Response(200, json={"enabled": True, "backup_codes_remaining": 7})

    server = MCPServer(make_client(handler))
    response = server.handle_message(_rpc("tools/call", {"name": "two_factor_status", "arguments": {}}))
    assert response["result"]["isError"] is False
    assert "enabled" in response["result"]["content"][0]["text"]


def test_call_get_deployment_passes_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/deploys/dep-9"
        return httpx.Response(200, json={"id": "dep-9", "status": "ready", "log": "✓ built"})

    server = MCPServer(make_client(handler))
    response = server.handle_message(
        _rpc("tools/call", {"name": "get_deployment", "arguments": {"deployment_id": "dep-9"}})
    )
    assert "ready" in response["result"]["content"][0]["text"]


def test_provider_error_surfaces_as_tool_error_not_crash():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"detail": "Quota exceeded"})

    server = MCPServer(make_client(handler))
    response = server.handle_message(_rpc("tools/call", {"name": "list_apps", "arguments": {}}))
    result = response["result"]
    assert result["isError"] is True
    assert "Quota exceeded" in result["content"][0]["text"]


def test_call_unknown_tool_is_an_error_result():
    server = MCPServer(_noop_client())
    response = server.handle_message(_rpc("tools/call", {"name": "nope", "arguments": {}}))
    assert response["result"]["isError"] is True


# ── Write gating (ADR: writes are human-gated) ─────────────────────────────


def test_write_tool_rejected_when_writes_disabled():
    server = MCPServer(_noop_client())  # read-only server
    response = server.handle_message(
        _rpc("tools/call", {"name": "deploy_git",
                            "arguments": {"git_url": "https://github.com/x/y", "name": "blog",
                                          "confirm": True}})
    )
    result = response["result"]
    assert result["isError"] is True
    assert "allow-writes" in result["content"][0]["text"]


def test_write_tool_requires_explicit_confirm():
    server = MCPServer(_noop_client(), allow_writes=True)
    response = server.handle_message(
        _rpc("tools/call", {"name": "deploy_git",
                            "arguments": {"git_url": "https://github.com/x/y", "name": "blog"}})
    )
    result = response["result"]
    assert result["isError"] is True
    assert "confirm" in result["content"][0]["text"]


def test_confirmed_write_deploys():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/deploys/git"
        body = json.loads(request.content)
        assert body["git_url"] == "https://github.com/x/y" and body["name"] == "blog"
        return httpx.Response(200, json={"deployment_id": "dep-1", "status": "queued"})

    server = MCPServer(make_client(handler), allow_writes=True)
    response = server.handle_message(
        _rpc("tools/call", {"name": "deploy_git",
                            "arguments": {"git_url": "https://github.com/x/y", "name": "blog",
                                          "confirm": True}})
    )
    result = response["result"]
    assert result["isError"] is False and "dep-1" in result["content"][0]["text"]


# ── stdio loop ─────────────────────────────────────────────────────────────


def test_serve_stdio_round_trip():
    lines = "\n".join([
        json.dumps(_rpc("initialize", {"protocolVersion": PROTOCOL_VERSION})),
        json.dumps(_rpc("notifications/initialized", id_=None)),
        json.dumps(_rpc("tools/list", id_=2)),
    ])
    stdout = io.StringIO()
    serve_stdio(_noop_client(), stdin=io.StringIO(lines + "\n"), stdout=stdout)
    responses = [json.loads(line) for line in stdout.getvalue().strip().split("\n")]
    assert len(responses) == 2  # the notification produces no output
    assert responses[0]["result"]["serverInfo"]["name"] == "tetra-mcp"
    assert any(t["name"] == "list_apps" for t in responses[1]["result"]["tools"])


def test_serve_stdio_skips_malformed_lines():
    lines = "not-json\n" + json.dumps(_rpc("ping", id_=3)) + "\n"
    stdout = io.StringIO()
    serve_stdio(_noop_client(), stdin=io.StringIO(lines), stdout=stdout)
    [response] = [json.loads(line) for line in stdout.getvalue().strip().split("\n")]
    assert response["id"] == 3 and response["result"] == {}


def test_explain_deployment_is_a_read_tool():
    server = MCPServer(_noop_client())
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "explain_deployment" in names  # available without --allow-writes


def test_call_explain_deployment_hits_endpoint():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/deploys/dep-9/explain"
        return httpx.Response(200, json={"summary": "No Dockerfile", "category": "build-config",
                                         "source": "heuristic"})

    server = MCPServer(make_client(handler))
    response = server.handle_message(
        _rpc("tools/call", {"name": "explain_deployment", "arguments": {"deployment_id": "dep-9"}})
    )
    assert response["result"]["isError"] is False
    assert "No Dockerfile" in response["result"]["content"][0]["text"]


def test_explain_error_is_a_read_tool():
    server = MCPServer(_noop_client())
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "explain_error" in names  # available without --allow-writes


def test_api_tokens_list_only_never_create_or_revoke():
    # list is a read tool; create (secret reveal) + revoke stay human-only, even with writes on.
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert "list_api_tokens" in names
    assert not any("token" in n and n != "list_api_tokens" for n in names)


def test_call_explain_error_hits_endpoint():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/apps/app-7/errors/42/explain"
        return httpx.Response(200, json={"issue_id": "42", "title": "TypeError",
                                         "summary": "type error", "category": "type-error",
                                         "source": "heuristic"})

    server = MCPServer(make_client(handler))
    response = server.handle_message(
        _rpc("tools/call",
             {"name": "explain_error", "arguments": {"project": "app-7", "issue_id": "42"}})
    )
    assert response["result"]["isError"] is False
    assert "type error" in response["result"]["content"][0]["text"]


# ── Mail tools (Phase 2) ────────────────────────────────────────────────────


def test_mail_tools_read_write_split():
    server = MCPServer(_noop_client(), allow_writes=True)
    tools = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert {"mail_overview", "list_mail_aliases", "get_mail_dkim"} <= tools
    assert {"create_mail_domain", "delete_mail_domain", "create_mail_alias", "delete_mail_alias"} <= tools
    # Mailbox creation is deliberately absent: passwords must not transit MCP.
    assert not any("mailbox" in name for name in tools)


def test_create_mail_domain_write_gated():
    server = MCPServer(_noop_client())  # read-only
    response = server.handle_message(
        _rpc("tools/call", {"name": "create_mail_domain",
                            "arguments": {"domain": "acme.test", "confirm": True}})
    )
    assert response["result"]["isError"] is True


def test_confirmed_create_mail_domain_calls_endpoint():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/mail/domains"
        assert json.loads(request.content)["domain"] == "acme.test"
        return httpx.Response(200, json={"domain": "acme.test", "dns_records": []})

    server = MCPServer(make_client(handler), allow_writes=True)
    response = server.handle_message(
        _rpc("tools/call", {"name": "create_mail_domain",
                            "arguments": {"domain": "acme.test", "confirm": True}})
    )
    assert response["result"].get("isError") is not True


def test_get_mail_dkim_is_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/mail/domains/acme.test/dkim"
        return httpx.Response(200, json={"domain": "acme.test", "dkim_name": "n", "dkim_txt": "t"})

    server = MCPServer(make_client(handler))  # read-only server can still call it
    response = server.handle_message(
        _rpc("tools/call", {"name": "get_mail_dkim", "arguments": {"domain": "acme.test"}})
    )
    assert response["result"].get("isError") is not True


def test_bad_typed_argument_is_tool_error_not_crash():
    server = MCPServer(_noop_client(), allow_writes=True)
    response = server.handle_message(
        _rpc("tools/call", {"name": "delete_mail_alias",
                            "arguments": {"alias_id": "six", "confirm": True}})
    )
    result = response["result"]
    assert result["isError"] is True
    assert "Invalid argument" in result["content"][0]["text"]
    # The server must still answer subsequent calls (loop survives).
    assert server.handle_message(_rpc("ping"))["result"] == {}


def test_workspace_tools_are_read_only():
    names = {t["name"] for t in MCPServer(_noop_client(), allow_writes=True).handle_message(
        _rpc("tools/list"))["result"]["tools"]}
    assert {"list_teams", "get_team", "list_team_projects", "list_environments",
            "list_team_apps"} <= names
    # Hierarchy writes and the platform-wide list stay off the agent surface (ADR 0012).
    assert not names & {"create_project", "move_app", "delete_project", "list_platform_apps"}
    read_only = {t["name"] for t in MCPServer(_noop_client()).handle_message(
        _rpc("tools/list"))["result"]["tools"]}
    assert "list_team_apps" in read_only


def test_call_list_team_apps_passes_filters():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/teams/alpha/apps"
        assert dict(request.url.params) == {"project": "shop"}
        return httpx.Response(200, json=[{"name": "shop"}])

    response = MCPServer(make_client(handler)).handle_message(
        _rpc("tools/call", {"name": "list_team_apps", "arguments": {"team": "alpha", "project": "shop"}})
    )
    assert response["result"]["isError"] is False


def test_restart_and_cancel_are_gated_writes_and_volumes_is_a_read():
    read_only = {
        t["name"] for t in MCPServer(_noop_client()).handle_message(_rpc("tools/list"))
        ["result"]["tools"]
    }
    assert "app_volumes" in read_only
    assert not read_only & {"restart_app", "cancel_deployment"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/deploys/dep-7/cancel"
        return httpx.Response(200, json={"deployment_id": "dep-7", "status": "cancelled"})

    server = MCPServer(make_client(handler), allow_writes=True)
    unconfirmed = server.handle_message(
        _rpc("tools/call", {"name": "cancel_deployment", "arguments": {"deployment_id": "dep-7"}})
    )["result"]
    assert unconfirmed["isError"] is True
    confirmed = server.handle_message(
        _rpc("tools/call", {"name": "cancel_deployment",
                            "arguments": {"deployment_id": "dep-7", "confirm": True}})
    )["result"]
    assert confirmed["isError"] is False and "cancelled" in confirmed["content"][0]["text"]


def test_database_tools_hide_passwords_restore_and_delete():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert {"list_databases", "database_backups", "create_database", "backup_database",
            "link_database"} <= names
    # Credentials and data-destroying operations stay human-only.
    assert not {n for n in names if "connection" in n or "restore" in n or "delete_database" in n}
    read_only = {t["name"] for t in MCPServer(_noop_client()).handle_message(
        _rpc("tools/list"))["result"]["tools"]}
    assert "list_databases" in read_only and "create_database" not in read_only
    assert "back_up_now" in names - read_only and "list_backups" in read_only


def test_create_database_requires_confirm():
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(201, json={"id": "db-1", "name": "blog-db"})

    server = MCPServer(make_client(handler), allow_writes=True)
    args = {"name": "blog-db", "engine": "postgres"}
    refused = server.handle_message(
        _rpc("tools/call", {"name": "create_database", "arguments": args})
    )
    assert refused["result"]["isError"] is True and calls == []
    done = server.handle_message(
        _rpc("tools/call", {"name": "create_database", "arguments": {**args, "confirm": True}})
    )
    assert done["result"]["isError"] is False
    assert calls == [{"name": "blog-db", "engine": "postgres"}]


def test_create_database_passes_environment_id():
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(201, json={"id": "db-1", "name": "blog-db"})

    server = MCPServer(make_client(handler), allow_writes=True)
    args = {"name": "blog-db", "engine": "postgres", "environment_id": "env-1", "confirm": True}
    done = server.handle_message(_rpc("tools/call", {"name": "create_database", "arguments": args}))
    assert done["result"]["isError"] is False
    assert calls == [{"name": "blog-db", "engine": "postgres", "environment_id": "env-1"}]


def test_domains_overview_is_a_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/v1/domains/overview"
        return httpx.Response(200, json={"providers": [], "domains": []})

    server = MCPServer(make_client(handler))  # read-only is enough
    response = server.handle_message(
        _rpc("tools/call", {"name": "domains_overview", "arguments": {}})
    )
    assert response["result"].get("isError") is not True


def test_measured_usage_is_a_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/v1/console/usage"
        return httpx.Response(200, json={"period": request.url.params["period"]})

    server = MCPServer(make_client(handler))
    for arguments, period in (({}, "7d"), ({"period": "30d"}, "30d")):
        response = server.handle_message(_rpc("tools/call", {"name": "measured_usage", "arguments": arguments}))
        assert period in response["result"]["content"][0]["text"]


def test_list_env_references_is_a_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/v1/deploys/blog/references"
        return httpx.Response(200, json=[{"service": "blog-db", "fields": ["url"]}])

    server = MCPServer(make_client(handler))  # read-only is enough
    response = server.handle_message(
        _rpc("tools/call", {"name": "list_env_references", "arguments": {"project": "blog"}})
    )
    assert response["result"].get("isError") is not True
    assert "blog-db" in response["result"]["content"][0]["text"]


WAITS = {"waiting": True, "applies": "abc123", "unreadable": []}


def test_an_ai_app_learns_how_to_apply_variables_without_newer_code():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/api/v1/deploys/blog/env/waiting"
            return httpx.Response(200, json=WAITS)
        return httpx.Response(200, json=[])

    ask = _rpc("tools/call", {"name": "variables_waiting", "arguments": {"project": "blog"}})
    answer = MCPServer(make_client(handler)).handle_message(ask)["result"]  # read-only is enough
    assert not answer.get("isError") and json.loads(answer["content"][0]["text"]) == WAITS

    arguments = {"project": "blog", "key": "LOG", "value": "debug", "confirm": True}
    saved = MCPServer(make_client(handler), allow_writes=True).handle_message(
        _rpc("tools/call", {"name": "set_env_var", "arguments": arguments})
    )["result"]
    assert json.loads(saved["content"][0]["text"]) == {
        "project": "blog", "key": "LOG", "saved": True, "applies": "on the next deploy, not on a restart",
        "redeploy_app_with_commit": "abc123",
    }


def test_mcp_lists_plugins_but_cannot_switch_them():
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/api/v1/plugins")
        return httpx.Response(200, json=[{"key": "mail", "label": "Mail", "enabled": False}])

    server = MCPServer(make_client(handler), allow_writes=True)
    tools = server.handle_message(_rpc("tools/list"))["result"]["tools"]
    about_plugins = [tool for tool in tools if "plugin" in tool["name"]]
    assert [tool["name"] for tool in about_plugins] == ["list_plugins", "plugin_settings"]
    assert not any("confirm" in tool["inputSchema"]["properties"] for tool in about_plugins)
    assert "dashboard or the CLI" in about_plugins[0]["description"]
    answer = server.handle_message(_rpc("tools/call", {"name": "list_plugins", "arguments": {}}))
    assert '"mail"' in answer["result"]["content"][0]["text"]


def test_mail_domain_and_records_are_read_tools():
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append((request.method, request.url.path))
        return httpx.Response(200, json={"domain": "acme.test", "records": [{"type": "MX", "state": "ok"}]})

    server = MCPServer(make_client(handler))  # read-only
    tools = {t["name"]: t for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert {"mail_domain", "mail_records"} <= set(tools)
    for name in ("mail_domain", "mail_records"):
        response = server.handle_message(_rpc("tools/call", {"name": name, "arguments": {"domain": "acme.test"}}))
        assert response["result"].get("isError") is not True
    assert paths == [("GET", "/api/v1/mail/domains/acme.test")] * 2
    # Adding the missing records is a DNS write, and DNS writes are not on MCP (ADR 0012).
    writable = MCPServer(make_client(handler), allow_writes=True)
    everything = {t["name"] for t in writable.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert {n for n in everything if "records" in n} == {"mail_records", "dns_records"}
    assert {"mail_records", "dns_records"} <= set(tools)


def test_app_logs_can_be_narrowed_down():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        return httpx.Response(200, json={"logs": "hi"})

    server = MCPServer(make_client(handler), allow_writes=False)
    for more in ({}, {"lines": 20, "period": "15m", "times": True}):
        server.handle_message(_rpc("tools/call", {"name": "app_logs", "arguments": {"project": "blog", **more}}))
    assert asked == [{}, {"lines": "20", "period": "15m", "times": "true"}]


# ── What an argument can't do ──────────────────────────────────────────────


def _filled(tool: dict, text: str) -> dict:
    """Arguments for a tool, with ``text`` wherever text goes."""
    given = {}
    for name, about in tool["inputSchema"]["properties"].items():
        kind = about.get("type")
        given[name] = (
            True if name == "confirm" else about["enum"][0] if "enum" in about
            else 1 if kind == "integer" else False if kind == "boolean" else text
        )
    return given


def _addresses(tool: dict, arguments: dict) -> list[tuple[str, str]]:
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path))
        return httpx.Response(200, json={})

    MCPServer(make_client(handler), allow_writes=True).handle_message(
        _rpc("tools/call", {"name": tool["name"], "arguments": arguments})
    )
    return asked


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool["name"])
def test_no_argument_leads_a_tool_to_another_address(tool):
    """`GET /databases/{id}/backups` with the id `x/connection?y=` would read the password."""
    texts = [
        name for name, about in tool["inputSchema"]["properties"].items()
        if about.get("type") == "string" and "enum" not in about
    ]
    for name in texts:
        plain = _addresses(tool, _filled(tool, "x"))
        for text in ("x/connection?y=", "x?y=", "x#", "x%2Fconnection", "..", ".", "x\n", ["x/y"]):
            sent = _addresses(tool, {**_filled(tool, "x"), name: text})
            assert sent in ([], plain), (name, text)


def test_a_refused_argument_is_named():
    server = MCPServer(_noop_client())
    answer = server.handle_message(_rpc(
        "tools/call",
        {"name": "database_backups", "arguments": {"database_id": "x/connection?y="}},
    ))["result"]
    assert answer["isError"] is True
    assert "database_id" in answer["content"][0]["text"]


def test_arguments_that_are_not_an_object_are_a_tool_error():
    server = MCPServer(_noop_client())
    for params in ({"name": "list_apps", "arguments": ["x"]}, ["x"], "x"):
        answer = server.handle_message(_rpc("tools/call", params))
        assert answer["result"]["isError"] is True


def test_only_a_version_the_server_knows_is_agreed_on():
    server = MCPServer(_noop_client())

    def agreed(version):
        return server.handle_message(
            _rpc("initialize", {"protocolVersion": version})
        )["result"]["protocolVersion"]

    assert agreed("2025-06-18") == "2025-06-18"
    assert agreed("2025-11-25") == "2025-11-25"
    assert agreed("2199-01-01") == PROTOCOL_VERSION
    assert agreed(None) == PROTOCOL_VERSION


def test_tools_say_whether_they_only_look():
    server = MCPServer(_noop_client(), allow_writes=True)
    listed = server.handle_message(_rpc("tools/list"))["result"]["tools"]
    hints = {tool["name"]: tool["annotations"]["readOnlyHint"] for tool in listed}
    assert hints == {tool["name"]: not tool["write"] for tool in TOOLS}


def test_setting_a_variable_does_not_show_the_others():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"key": "DB", "value": "s3cret"}, {"key": "LOG", "value": "debug"}])

    server = MCPServer(make_client(handler), allow_writes=True)
    arguments = {"project": "blog", "key": "LOG", "value": "debug", "confirm": True}
    result = server.handle_message(_rpc("tools/call", {"name": "set_env_var", "arguments": arguments}))["result"]
    assert not result["isError"]
    assert "LOG" in result["content"][0]["text"] and "s3cret" not in result["content"][0]["text"]


@pytest.mark.parametrize("nothing", ["", None])
def test_an_id_that_is_needed_cannot_be_empty(nothing):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url)

    server = MCPServer(make_client(handler), allow_writes=True)
    call = {"name": "delete_mail_domain", "arguments": {"domain": nothing, "confirm": True}}
    result = server.handle_message(_rpc("tools/call", call))["result"]
    assert result["isError"] and "domain" in result["content"][0]["text"]


@pytest.mark.parametrize(("arguments", "path", "period"), [
    ({}, "/api/v1/console/analytics", "7d"),
    ({"period": "30d"}, "/api/v1/console/analytics", "30d"),
    ({"project": "shop"}, "/api/v1/apps/shop/analytics", "7d"),
])
def test_analytics_of_all_apps_or_of_one(arguments, path, period):
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.url.path, request.url.params.get("period")) == (path, period)
        return httpx.Response(200, json={"visitors": 9})

    server = MCPServer(make_client(handler))
    answer = server.handle_message(_rpc("tools/call", {"name": "analytics", "arguments": arguments}))["result"]
    assert not answer.get("isError") and "9" in answer["content"][0]["text"]


def test_analytics_by_country_gives_only_that_part():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/console/analytics/report"
        assert dict(request.url.params) == {"period": "7d", "app": "shop"}
        parts = {"countries": [{"label": "RS", "count": 4}], "pages": [{"label": "/secret", "count": 1}]}
        return httpx.Response(200, json={
            "period": "7d", "counted": True, "online": 0, "totals": {}, "change": {}, "days": [], **parts,
        })

    server = MCPServer(make_client(handler))

    def ask(**arguments):
        return server.handle_message(_rpc("tools/call", {"name": "analytics", "arguments": arguments}))["result"]

    text = ask(project="shop", by="country")["content"][0]["text"]
    assert "RS" in text and "/secret" not in text
    wrong = ask(project="shop", by="address")
    assert wrong["isError"] and "by" in wrong["content"][0]["text"]


def test_project_security_is_a_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/api/v1/console/projects/shop/security")
        return httpx.Response(200, json={"checks": []})

    server = MCPServer(make_client(handler))
    done = server.handle_message(_rpc("tools/call", {"name": "project_security", "arguments": {"project": "shop"}}))
    assert done["result"].get("isError") is not True


def test_get_project_service_only_looks():
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/api/v1/console/projects/shop/apps/wiki")
        assert request.url.params["env"] == "staging"
        return httpx.Response(200, json={"parts": []})

    server = MCPServer(make_client(handler))
    arguments = {"project": "shop", "app": "wiki", "environment": "staging"}
    call = _rpc("tools/call", {"name": "get_project_service", "arguments": arguments})
    assert server.handle_message(call)["result"].get("isError") is not True
    bad = _rpc("tools/call", {"name": "get_project_service", "arguments": {**arguments, "app": "../x"}})
    assert server.handle_message(bad)["result"]["isError"] is True


def test_project_mail_is_a_read_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/api/v1/console/projects/shop/mail")
        return httpx.Response(200, json={"domains": [], "unlinked": [], "canSetUp": []})

    server = MCPServer(make_client(handler))
    done = server.handle_message(_rpc("tools/call", {"name": "project_mail", "arguments": {"project": "shop"}}))
    assert done["result"].get("isError") is not True


@pytest.mark.parametrize(
    ("tool", "arguments", "asked"),
    [
        ("dns_records", {"zone": "z1"}, "/dns?zone=z1"),
        ("project_dns", {"project": "shop", "domain": "a.example"}, "/console/projects/shop/dns?domain=a.example"),
        ("project_storage", {"project": "shop"}, "/console/projects/shop/storage"),
    ],
)
def test_dns_and_storage_are_read_tools(tool, arguments, asked):
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.raw_path.decode()) == ("GET", f"/api/v1{asked}")
        return httpx.Response(200, json={})

    done = MCPServer(make_client(handler)).handle_message(_rpc("tools/call", {"name": tool, "arguments": arguments}))
    assert done["result"].get("isError") is not True


def test_project_map_only_looks():
    asked = []

    def answer(request):
        asked.append((request.method, request.url.path, request.url.params["env"]))
        if request.url.path.endswith("/map"):
            return httpx.Response(200, json={"problems": [], "data": [], "dataNote": "", "arrows": [], "places": []})
        return httpx.Response(200, json={"services": [{"id": "s1"}], "name": "Shop"})

    done = MCPServer(make_client(answer)).handle_message(
        _rpc("tools/call", {"name": "project_map", "arguments": {"project": "shop", "environment": "staging"}})
    )
    assert json.loads(done["result"]["content"][0]["text"]) == {
        "services": [{"id": "s1"}], "problems": [], "data": [], "dataNote": "", "arrows": [],
    }
    assert asked == [
        ("GET", "/api/v1/console/projects/shop", "staging"), ("GET", "/api/v1/console/projects/shop/map", "staging"),
    ]


def test_the_panels_email_setup_is_no_tool():
    server = MCPServer(_noop_client(), allow_writes=True)
    names = {t["name"] for t in server.handle_message(_rpc("tools/list"))["result"]["tools"]}
    assert not [name for name in names if "panel_mail" in name or "admin_mail" in name or "smtp" in name]


# ── Deploy keys ────────────────────────────────────────────────────────────


def _key_calls(allow_writes: bool):
    calls: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        return httpx.Response(200, json={"readable": True, "key": {"waiting": {"public_key": "ssh-ed25519 AAAA"}}})

    return MCPServer(make_client(handler), allow_writes=allow_writes), calls


def test_ai_apps_check_a_repository_and_make_a_key_but_dont_remove_or_accept():
    names = {tool["name"] for tool in TOOLS}
    assert {"check_repository", "make_deploy_key"} <= names
    assert not {name for name in names if "host" in name or ("key" in name and ("remove" in name or "delete" in name))}
    address = "git@github.com:acme/shop.git"

    server, calls = _key_calls(allow_writes=False)
    read = server.handle_message(_rpc("tools/call", {"name": "check_repository", "arguments": {"repository": address}}))
    assert not read["result"].get("isError") and calls == [("POST", "/api/v1/repositories/check", {"repository": address})]
    refused = server.handle_message(
        _rpc("tools/call", {"name": "make_deploy_key", "arguments": {"repository": address, "confirm": True}})
    )
    assert refused["result"]["isError"] and len(calls) == 1

    server, calls = _key_calls(allow_writes=True)
    unconfirmed = server.handle_message(
        _rpc("tools/call", {"name": "make_deploy_key", "arguments": {"repository": address}})
    )
    assert unconfirmed["result"]["isError"] and calls == []
    made = server.handle_message(
        _rpc("tools/call", {"name": "make_deploy_key", "arguments": {"repository": address, "confirm": True}})
    )
    assert not made["result"].get("isError") and calls == [("POST", "/api/v1/repositories/key", {"repository": address})]


def test_ai_apps_only_look_at_the_github_connection():
    about_github = {tool["name"]: tool["write"] for tool in TOOLS if "github" in tool["name"]}
    assert about_github == {"github_accounts": False}
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path))
        return httpx.Response(200, json={"ready": True, "connections": []})

    server = MCPServer(make_client(handler))
    assert not server.handle_message(_rpc("tools/call", {"name": "github_accounts"}))["result"].get("isError")
    assert asked == [("GET", "/api/v1/github")]
