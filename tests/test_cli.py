import csv
import io
import json
import os

import httpx
import pytest

from tetra_cli import cli
from tetra_cli import panel as cli_panel
from tetra_cli.cli import build_parser, main
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.config import save_config, saved_key


def make_client(handler, token: str = "tok") -> TetraClient:
    return TetraClient("http://panel.test", token, transport=httpx.MockTransport(handler))


# ── client ────────────────────────────────────────────────────────────────


def test_client_login_sends_credentials_and_keeps_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"token": "abc123", "admin": {"email": "a@b.c"}})

    client = make_client(handler, token="")
    token = client.login("a@b.c", "secretpass")
    assert token == "abc123"
    assert client.token == "abc123"
    assert seen["path"] == "/api/v1/auth/login"
    assert seen["body"] == {"email": "a@b.c", "password": "secretpass"}


def test_client_login_forwards_2fa_code():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"token": "t", "admin": {}})

    make_client(handler, token="").login("a@b.c", "secretpass", code="123456")
    assert seen["body"] == {"email": "a@b.c", "password": "secretpass", "code": "123456"}


def test_client_notification_methods_build_requests():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[(request.method, request.url.path)] = request.content and json.loads(request.content)
        return httpx.Response(200, json={"id": "n1", "secret": "whsec_x", "ok": True, "status": "ok"})

    client = make_client(handler)
    client.list_notifications()
    client.create_notification("slack", "https://hooks.example/x", events="deploy.failed")
    client.test_notification("n1")
    client.delete_notification("n1")
    assert ("GET", "/api/v1/account/notifications") in seen
    assert seen[("POST", "/api/v1/account/notifications")] == {
        "name": "slack", "url": "https://hooks.example/x", "events": "deploy.failed"
    }
    assert ("POST", "/api/v1/account/notifications/n1/test") in seen
    assert ("DELETE", "/api/v1/account/notifications/n1") in seen


def test_client_monitor_methods_build_requests():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[(request.method, request.url.path)] = request.content and json.loads(request.content)
        return httpx.Response(200, json={"id": "m1", "status": "up"})

    client = make_client(handler)
    client.list_monitors()
    client.create_monitor("site", "https://example.com")
    client.check_monitor("m1")
    client.delete_monitor("m1")
    assert ("GET", "/api/v1/account/monitors") in seen
    assert seen[("POST", "/api/v1/account/monitors")] == {"name": "site", "url": "https://example.com"}
    assert ("POST", "/api/v1/account/monitors/m1/check") in seen
    assert ("DELETE", "/api/v1/account/monitors/m1") in seen


def test_client_two_factor_methods_build_requests():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[(request.method, request.url.path)] = request.content and json.loads(request.content)
        return httpx.Response(200, json={"enabled": True, "backup_codes": ["a", "b"], "secret": "S"})

    client = make_client(handler)
    client.two_factor_status()
    client.two_factor_setup()
    client.two_factor_enable("000111")
    client.two_factor_disable("hunter2000")
    assert ("GET", "/api/v1/account/2fa") in seen
    assert ("POST", "/api/v1/account/2fa/setup") in seen
    assert seen[("POST", "/api/v1/account/2fa/enable")] == {"code": "000111"}
    assert seen[("POST", "/api/v1/account/2fa/disable")] == {"password": "hunter2000"}


def test_client_dns_add_builds_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/dns/zones/z1/records"
        assert json.loads(request.content) == {
            "type": "A", "name": "app", "content": "1.2.3.4", "ttl": 1, "proxied": False,
        }
        return httpx.Response(200, json={"message": "DNS record created."})

    make_client(handler).dns_add("z1", "A", "app", "1.2.3.4")


def test_client_dns_update_uses_put_with_priority():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert request.url.path == "/api/v1/dns/zones/z1/records/r1"
        body = json.loads(request.content)
        assert body["type"] == "MX" and body["priority"] == 5
        return httpx.Response(200, json={"message": "DNS record updated."})

    make_client(handler).dns_update("z1", "r1", "MX", "mail", "mx.example.com", priority=5)


def test_client_zone_set_uses_patch():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PATCH"
        assert request.url.path == "/api/v1/dns/zones/z1/settings"
        assert json.loads(request.content) == {"setting": "ssl", "value": "full"}
        return httpx.Response(200, json={"message": "ssl updated."})

    make_client(handler).zone_set("z1", "ssl", "full")


def test_client_zone_analytics_passes_days():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/dns/zones/z1/analytics"
        assert request.url.params.get("days") == "30"
        return httpx.Response(200, json={"zone_id": "z1", "points": [], "totals": {"requests": 0}})

    result = make_client(handler).zone_analytics("z1", days=30)
    assert result["zone_id"] == "z1"


def test_client_dns_export_gets_bind():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/dns/zones/z1/export"
        return httpx.Response(200, json={"zone_id": "z1", "bind": "www 1 IN A 1.2.3.4\n", "record_count": 1})

    result = make_client(handler).dns_export("z1")
    assert result["record_count"] == 1


def test_client_dns_import_posts_bind_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/dns/zones/z1/import"
        assert json.loads(request.content) == {"bind": "www 1 IN A 1.2.3.4\n"}
        return httpx.Response(200, json={"message": "Imported 1 records."})

    result = make_client(handler).dns_import("z1", "www 1 IN A 1.2.3.4\n")
    assert result["message"] == "Imported 1 records."


def test_client_apps_install_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/apps/install"
        assert json.loads(request.content) == {"slug": "wordpress-with-mariadb", "name": "blog"}
        return httpx.Response(200, json={"message": "App installed.", "project": "blog", "domain": ""})

    result = make_client(handler).apps_install("wordpress-with-mariadb", name="blog")
    assert result["project"] == "blog"


def test_client_apps_catalog_passes_search():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/apps/catalog"
        assert request.url.params.get("search") == "wordpress"
        return httpx.Response(200, json=[{"slug": "wordpress-with-mysql", "name": "WordPress"}])

    result = make_client(handler).apps_catalog(search="wordpress")
    assert result[0]["slug"] == "wordpress-with-mysql"


def test_client_deploy_git_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/deploys/git"
        assert json.loads(request.content) == {
            "git_url": "https://github.com/x/y", "ref": "main", "name": "demo", "port": 8080,
        }
        return httpx.Response(200, json={"ok": True, "deployment_id": "dep-1", "status": "queued"})

    result = make_client(handler).deploy_git("https://github.com/x/y", name="demo", port=8080)
    assert result["deployment_id"] == "dep-1"


def test_client_rollback_deploy_posts():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/deploys/dep-1/rollback"
        return httpx.Response(200, json={"ok": True, "deployment_id": "dep-2", "status": "queued"})

    result = make_client(handler).rollback_deploy("dep-1")
    assert result["deployment_id"] == "dep-2"


def test_client_raises_on_error_with_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "Your team doesn't have this zone."})

    with pytest.raises(TetraError) as exc:
        make_client(handler).dns_rm("z1", "r1")
    assert exc.value.status == 403
    assert "doesn't have this zone" in str(exc.value)


def test_client_stream_deploy_logs_parses_sse():
    # Native deploy stream: `log` events carry a raw line string, status/done carry dicts.
    sse = (
        'event: status\ndata: {"status": "building"}\n\n'
        'event: log\ndata: "cloning repo"\n\n'
        'event: log\ndata: "built image"\n\n'
        'event: done\ndata: {"status": "ready"}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/deploys/dep-9/logs/stream"
        return httpx.Response(200, text=sse)

    events = list(make_client(handler).stream_deploy_logs("dep-9"))
    assert [e for e, _ in events] == ["status", "log", "log", "done"]
    assert events[1][1] == "cloning repo"
    assert events[3][1]["status"] == "ready"


def test_client_deploy_env_set_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/deploys/blog/env"
        body = json.loads(request.content)
        assert body == {"key": "API_KEY", "value": "sk-x", "is_secret": True, "is_build_time": False}
        return httpx.Response(200, json=[])

    make_client(handler).deploy_env_set("blog", "API_KEY", "sk-x", is_secret=True)


def test_client_deploy_env_rm_deletes():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "DELETE"
        assert request.url.path == "/api/v1/deploys/blog/env/API_KEY"
        return httpx.Response(200, json={"ok": True})

    make_client(handler).deploy_env_rm("blog", "API_KEY")


def test_client_create_deploy_hook_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/deploy-hooks"
        body = json.loads(request.content)
        assert body == {"project": "blog", "git_url": "https://github.com/x/y", "ref": "main",
                        "port": 3000, "previews": True}
        return httpx.Response(200, json={"id": "h1", "url": "u", "secret": "s", "project": "blog", "ref": "main"})

    result = make_client(handler).create_deploy_hook("blog", "https://github.com/x/y")
    assert result["secret"] == "s"


def test_client_domain_add_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/domains"
        assert json.loads(request.content) == {"project": "blog", "hostname": "www.example.com"}
        return httpx.Response(200, json={"id": "d1", "hostname": "www.example.com", "status": "pending"})

    result = make_client(handler).domain_add("blog", "www.example.com")
    assert result["status"] == "pending"


def test_client_domain_verify_posts():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/domains/d1/verify"
        return httpx.Response(200, json={"id": "d1", "status": "verified"})

    assert make_client(handler).domain_verify("d1")["status"] == "verified"


def test_client_apps_compute_gets():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/apps/blog/compute"
        return httpx.Response(200, json={"project": "blog", "samples": [], "cpu_percent": 0, "mem_used_mb": 0})

    result = make_client(handler).apps_compute("blog")
    assert result["project"] == "blog"


# ── CLI ───────────────────────────────────────────────────────────────────


def test_parser_dispatches_subcommands():
    parser = build_parser()
    args = parser.parse_args(["analytics", "shop", "--period", "30d"])
    assert args.project == "shop" and args.period == "30d"
    args = parser.parse_args(["dns", "add", "z1", "A", "app", "1.2.3.4", "--proxied"])
    assert args.func is not None and args.proxied is True
    args = parser.parse_args(["dns", "export", "z1", "-o", "zone.txt"])
    assert args.zone == "z1" and args.output == "zone.txt"
    args = parser.parse_args(["dns", "import", "z1", "zone.txt"])
    assert args.zone == "z1" and args.file == "zone.txt"
    args = parser.parse_args(["cf", "analytics", "z1", "--days", "14"])
    assert args.zone == "z1" and args.days == 14
    args = parser.parse_args(["apps", "install", "wordpress-with-mariadb", "--name", "blog"])
    assert args.slug == "wordpress-with-mariadb" and args.name == "blog"
    args = parser.parse_args(["apps", "catalog", "--search", "wp"])
    assert args.search == "wp"


def test_main_deploys_git_streams_sse_then_reports_domain(monkeypatch, capsys):
    sse = (
        'event: status\ndata: {"status": "building"}\n\n'
        'event: log\ndata: "cloning repo"\n\n'
        'event: done\ndata: {"status": "ready"}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/deploys/git":
            return httpx.Response(200, json={"deployment_id": "dep-42"})
        if path == "/api/v1/deploys/dep-42/logs/stream":
            return httpx.Response(200, text=sse)
        if path == "/api/v1/deploys/dep-42":
            return httpx.Response(200, json={"status": "ready", "domain": "demo.apps.test"})
        return httpx.Response(404)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["deploys", "git", "https://github.com/x/y", "--name", "demo"])
    out = capsys.readouterr().out
    assert code == 0
    assert "cloning repo" in out
    assert "deployed" in out and "demo.apps.test" in out


_BUILDING = {"status": "building", "error": "", "domain": ""}


def _git_deploy(monkeypatch, streams: list, states: list[dict]) -> int:
    """`tetra deploys git` with what each look at the log and at the deployment answers."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if path == "/deploys/git":
            return httpx.Response(200, json={"deployment_id": "dep-42"})
        if path == "/deploys/dep-42/logs/stream":
            events = streams.pop(0)
            if isinstance(events, Exception):
                raise events
            return httpx.Response(200, text="".join(
                f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events
            ))
        return httpx.Response(200, json=states.pop(0))

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("time.sleep", lambda _: None)
    return main(["deploys", "git", "https://github.com/x/y", "--name", "demo"])


def test_deploys_git_goes_on_when_the_log_ends_before_the_build(monkeypatch, capsys):
    """The panel ends a log after 15 minutes, and a connection can break. A new log starts over."""
    code = _git_deploy(monkeypatch, [
        [("log", "cloning"), ("done", {"status": "building", "timeout": True})],
        httpx.ReadTimeout("quiet"),
        [("log", "cloning"), ("log", "built"), ("done", {"status": "ready"})],
    ], [_BUILDING, {**_BUILDING, "status": "queued"}, {**_BUILDING, "status": "ready", "domain": "demo.test"}])
    shown = capsys.readouterr()
    assert code == 0 and shown.err == ""
    assert shown.out.count("cloning") == 1 and shown.out.count("built") == 1
    assert "https://demo.test" in shown.out


def test_deploys_git_always_says_why_it_failed(monkeypatch, capsys):
    ended = [("done", {"status": "error"})]
    assert _git_deploy(monkeypatch, [ended], [{**_BUILDING, "status": "error"}]) == 1
    assert "build failed" in capsys.readouterr().err


def test_a_quiet_build_log_outlasts_the_usual_time_to_answer():
    waits = {}

    def handler(request: httpx.Request) -> httpx.Response:
        waits[request.url.path.rsplit("/")[-1]] = request.extensions["timeout"]["read"]
        return httpx.Response(200, json={})

    client = make_client(handler)
    list(client.stream_deploy_logs("dep-42"))
    client.deploy_status("dep-42")
    # The panel says something every 15 seconds.
    assert waits == {"stream": 300, "dep-42": 30}


def test_main_requires_login(monkeypatch, tmp_path):
    monkeypatch.setenv("TETRA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("TETRA_TOKEN", raising=False)
    code = main(["dashboard"])
    assert code == 1  # not logged in


# ── Plans client ──────────────────────────────────────────────────────────


def test_client_plans_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/plans"
        assert request.url.params.get("include_archived") in (None, "false", "False")
        return httpx.Response(200, json=[
            {"id": 1, "key": "starter", "name": "Starter", "price_cents": 900, "currency": "USD",
             "max_apps": 1, "max_domains": 3, "is_archived": False},
        ])

    result = make_client(handler).plans()
    assert isinstance(result, list)
    assert result[0]["key"] == "starter"


def test_client_plans_include_archived_passes_param():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/plans"
        assert request.url.params.get("include_archived") in ("true", "True", "1")
        return httpx.Response(200, json=[])

    make_client(handler).plans(include_archived=True)


def test_client_plan_create_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/plans"
        body = json.loads(request.content)
        assert body["key"] == "pro" and body["name"] == "Pro" and body["price_cents"] == 2900
        return httpx.Response(201, json={"id": 2, "key": "pro", "name": "Pro"})

    result = make_client(handler).plan_create(
        key="pro", name="Pro", price_cents=2900, currency="USD",
        max_apps=5, max_domains=10,
    )
    assert result["key"] == "pro"


def test_client_plan_update_uses_patch():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PATCH"
        assert request.url.path == "/api/v1/plans/3"
        body = json.loads(request.content)
        assert body == {"name": "Pro Plus", "price_cents": 3900}
        return httpx.Response(200, json={"id": 3, "name": "Pro Plus"})

    result = make_client(handler).plan_update(3, name="Pro Plus", price_cents=3900)
    assert result["name"] == "Pro Plus"


def test_client_plan_archive_posts_to_archive():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/plans/7/archive"
        return httpx.Response(200, json={"id": 7, "is_archived": True})

    result = make_client(handler).plan_archive(7)
    assert result["is_archived"] is True


# ── Tenants client ────────────────────────────────────────────────────────


def test_client_tenants_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/tenants"
        return httpx.Response(200, json=[
            {"id": 1, "name": "Acme", "slug": "acme", "is_active": True,
             "status": "active", "plan_key": "starter"},
        ])

    result = make_client(handler).tenants()
    assert isinstance(result, list)
    assert result[0]["slug"] == "acme"


def test_client_tenant_action_approve_posts():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/tenants/acme/approve"
        return httpx.Response(200, json={"id": 1, "slug": "acme", "status": "active"})

    result = make_client(handler).tenant_action("acme", "approve")
    assert result["status"] == "active"


def test_client_tenant_action_suspend_posts():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/tenants/acme/suspend"
        return httpx.Response(200, json={"id": 1, "slug": "acme", "status": "suspended"})

    result = make_client(handler).tenant_action("acme", "suspend")
    assert result["status"] == "suspended"


# ── Usage client + CLI ────────────────────────────────────────────────────


def test_client_usage_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/usage"
        return httpx.Response(200, json={
            "plan_key": "starter",
            "apps_used": 1, "apps_limit": 3,
            "cpu_millicores_used": 500, "cpu_millicores_limit": 8000,
            "mem_mb_used": 512, "mem_mb_limit": 4096,
            "disk_mb_used": 1024, "disk_mb_limit": 20480,
            "domains_used": 2, "domains_limit": 5,
            "enforced": ["apps"],
        })

    result = make_client(handler).usage()
    assert result["apps_used"] == 1
    assert result["apps_limit"] == 3
    assert result["enforced"] == ["apps"]


MEASURED = {
    "period": "24h", "dates": [],
    "memory": {"average": 2 * 1024**3, "most": 3 * 1024**3, "by": []}, "cpu": {"average": 750, "by": []},
    "disk": {"now": 512 * 1024**2, "missing": 1, "by": []}, "traffic": {"total": None, "by": []},
    "ai": {"total": 4_100_000, "by": []},
    "projects": [{
        "slug": "shop", "name": "Shop", "memory": 0, "cpu": 0, "disk": 0, "traffic": None,
        "services": [
            {"name": "web", "ref": "shop", "kind": "app", "environment": "Production", "memory": 1536 * 1024**2,
             "memoryMost": 0, "cpu": 700, "disk": 512 * 1024**2, "traffic": None},
            {"name": "db", "ref": "shop-db", "kind": "database", "environment": "Staging", "memory": 0,
             "memoryMost": 0, "cpu": 0, "disk": None, "traffic": None},
        ],
    }],
    "removed": {"memory": 512 * 1024**2, "cpu": 50, "traffic": 7},
}


def test_main_usage_renders_table(monkeypatch, capsys):
    asked = _mail_cli(monkeypatch, {"GET /api/v1/console/usage": MEASURED, "GET /api/v1/usage": {
        "plan_key": "pro",
        "apps_used": 2, "apps_limit": 10,
        "domains_used": 1, "domains_limit": 5,
        "mailboxes_used": None, "mailboxes_limit": 25,
        "enforced": ["apps"],
    }})
    assert main(["usage", "--period", "24h"]) == 0
    out = capsys.readouterr().out
    assert asked[0][:2] == ("GET /api/v1/console/usage", "period=24h")
    assert "memory 2.0 GB (3.0 GB at most)" in out and "processor 0.75 CPU" in out
    # What isn't known isn't 0.
    assert "traffic unknown" in out and "disk 512.0 MB (1 not measured yet)" in out and "AI $4.10" in out
    lines = [line.split() for line in out.splitlines()]
    assert ["Shop", "web", "1.5", "GB", "0.70", "512.0", "MB", "-"] in lines
    assert ["Shop", "db", "(Staging)", "0", "B", "0.00", "-", "-"] in lines
    assert ["(removed", "since)", "512.0", "MB", "0.05", "-", "7", "B"] in lines
    assert "pro" in out and "2/10" in out and "advisory" in out
    assert "unknown/25" in out


def test_main_usage_on_a_panel_that_doesnt_measure(monkeypatch, capsys):
    """An older one, or Usage was switched off since: the plan still shows."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/usage":
            return httpx.Response(200, json={"plan_key": "pro", "apps_used": 2, "apps_limit": 10})
        return httpx.Response(404, json={"detail": "Not Found"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "2/10" in out and "measure" in out


def test_main_usage_takes_only_a_name_for_an_account(monkeypatch, capsys):
    asked = _mail_cli(monkeypatch, {})
    assert main(["usage", "--account", ""]) != 0
    assert asked == []
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path)
        return httpx.Response(404, json={"detail": "Account not found."})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["usage", "--account", "../accounts/acme"]) != 0
    assert paths == [b"/api/v1/admin/usage/..%2Faccounts%2Facme?period=7d"]


def test_main_usage_of_an_account(monkeypatch, capsys):
    asked = _mail_cli(monkeypatch, {"GET /api/v1/admin/usage/harbor": MEASURED})
    assert main(["usage", "--account", "harbor"]) == 0
    assert [a[:2] for a in asked] == [("GET /api/v1/admin/usage/harbor", "period=7d")]
    assert "Shop" in capsys.readouterr().out


def test_main_usage_shows_mail(monkeypatch, capsys):
    _mail_cli(monkeypatch, {"GET /api/v1/console/usage": MEASURED, "GET /api/v1/usage": {
        "plan_key": "pro", "apps_used": 0, "apps_limit": 10,
        "mailboxes_used": 3, "mailboxes_limit": 25,
        "mail_storage_mb_used": 1536, "mail_storage_mb_limit": 25600,
    }})
    assert main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "mailboxes" in out and "3/25" in out
    assert "1536/25600 MB" in out


def test_main_plans_take_mail_limits(monkeypatch, capsys):
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "p1", "key": "mailer", "name": "Mailer"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["plans", "create", "mailer", "Mailer", "--price-cents", "0", "--max-apps", "1",
                 "--max-domains", "1", "--cpu-millicores", "500", "--mem-mb", "512", "--disk-mb", "1024",
                 "--max-mailboxes", "5", "--mail-storage-mb", "5120"]) == 0
    assert main(["plans", "edit", "p1", "--max-mailboxes", "7"]) == 0
    assert (sent[0]["max_mailboxes"], sent[0]["mail_storage_mb"]) == (5, 5120)
    assert sent[1] == {"max_mailboxes": 7}


# ── Databases client ──────────────────────────────────────────────────────


# ── Admin overview (super-admin command center) ───────────────────────────


def test_client_admin_overview_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/admin/overview"
        return httpx.Response(200, json={
            "tenant_status": {"active": 3, "pending": 1, "suspended": 0, "rejected": 0, "total": 4},
            "totals": {"tenants": 4, "admins": 5, "apps": 2, "databases": 1, "plans": 3},
            "committed_resources": {"cpu_millicores": 1500, "mem_mb": 1536, "disk_mb": 6144},
            "pending_tenants": [{"slug": "newco", "name": "New Co", "plan_key": ""}],
            "recent_events": [
                {"actor_email": "admin@x", "action": "tenant.approve", "target": "acme",
                 "details": "", "created_at": "2026-06-30T10:00:00+00:00"},
            ],
        })

    result = make_client(handler).admin_overview()
    assert result["tenant_status"]["total"] == 4
    assert result["pending_tenants"][0]["slug"] == "newco"


def test_parser_admin_overview_dispatches():
    args = build_parser().parse_args(["admin", "overview"])
    assert args.command == "admin" and args.admin_cmd == "overview"
    assert args.func is not None


def test_client_app_analytics_passes_period():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/apps/app-1/analytics"
        assert request.url.params.get("period") == "30d"
        return httpx.Response(200, json={"configured": True, "ready": True, "summary": {"visitors": 9}})

    result = make_client(handler).app_analytics("app-1", period="30d")
    assert result["summary"]["visitors"] == 9


def test_main_analytics_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/cloudflare"):
            return httpx.Response(200, json={"note": "", "domains": [{
                "domain": "shop.example", "since": "2026-12-17", "requests": 900, "cached": 300, "bytes": 1,
                "threats": 4, "visitorsADay": 55, "days": [],
            }]})
        return httpx.Response(200, json={
            "configured": True, "ready": True, "period": "7d", "counted": True,
            "summary": {"requests": 210, "robots": 30, "failed": 1, "visitors": 12, "pageviews": 34, "bounce_rate": 40, "avg_seconds": 51},
            "top_pages": [{"label": "/", "count": 20}],
            "top_referrers": [{"label": "google.com", "count": 5}],
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["analytics", "app-1", "--period", "7d"])
    out = capsys.readouterr().out
    assert code == 0
    assert "requests=210" in out and "visitors=12" in out and "google.com" in out
    assert "shop.example" in out and "900" in out and "Nothing counted" not in out


def _report(**changed):
    parts = dict.fromkeys(("pages", "sources", "devices", "robots", "failedAddresses"), [])
    return {
        "period": "30d", "counted": True, "online": 0, "countries": [{"label": "RS", "count": 7}, {"label": "", "count": 1}],
        "totals": {"visitors": 8, "pageviews": 20, "requests": 90, "failed": 0},
        "change": {"visitors": 8, "pageviews": -3, "requests": None, "failed": None}, **parts, **changed,
    }


def test_main_analytics_by_country_says_what_changed(monkeypatch, capsys):
    asked = []

    def handler(request):
        asked.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=_report())

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["analytics", "--by", "country", "--period", "30d"]) == 0
    assert asked == [("/api/v1/console/analytics/report", {"period": "30d"})]
    out = capsys.readouterr().out
    assert "visitors=8 (+8%)  pageviews=20 (-3%)  requests=90  failed=0" in out
    assert "RS" in out and "Unknown" in out and "DB-IP" in out


def test_main_analytics_of_an_app_as_csv(monkeypatch, capsys):
    def handler(request):
        assert (request.url.path, dict(request.url.params)) == (
            "/api/v1/console/analytics/report.csv", {"period": "12m", "app": "shop"}
        )
        return httpx.Response(200, text="part,name,count\n")

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["analytics", "shop", "--csv", "--period", "12m"]) == 0
    assert capsys.readouterr().out == "part,name,count\n"


def test_main_analytics_without_an_app_lists_all(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/console/analytics"
        assert request.url.params.get("period") == "30d"
        return httpx.Response(200, json={
            "period": "30d", "requests": 99, "visitors": 12, "pageviews": 34,
            "projects": [{"slug": "shop", "name": "Shop", "visitors": 12, "pageviews": 34, "days": [], "apps": [
                {"name": "web", "address": "shop.example", "requests": 99, "visitors": 12, "pageviews": 34, "counted": True},
                {"name": "blog", "address": "", "requests": 0, "visitors": 0, "pageviews": 0, "counted": False},
            ]}],
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["analytics", "--period", "30d"]) == 0
    out = capsys.readouterr().out
    assert "visitors=12" in out and "shop.example" in out
    assert "blog" in out and "not counted yet" in out


def test_client_app_errors_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/apps/app-1/errors"
        return httpx.Response(200, json={"configured": True, "ready": True, "issues": []})

    result = make_client(handler).app_errors("app-1")
    assert result["ready"] is True


def test_main_errors_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "configured": True, "ready": True, "project_slug": "web",
            "dsn": "https://abc@gt.test/1",
            "issues": [{"level": "error", "count": 7, "title": "TypeError: boom"}],
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["errors", "app-1"])
    out = capsys.readouterr().out
    assert code == 0
    assert "TypeError: boom" in out and "gt.test" in out


def test_main_admin_overview_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/admin/overview"
        return httpx.Response(200, json={
            "tenant_status": {"active": 3, "pending": 1, "suspended": 0, "rejected": 0, "total": 4},
            "totals": {"tenants": 4, "admins": 5, "apps": 2, "databases": 1, "plans": 3},
            "committed_resources": {"cpu_millicores": 1500, "mem_mb": 1536, "disk_mb": 6144},
            "pending_tenants": [{"slug": "newco", "name": "New Co", "plan_key": ""}],
            "recent_events": [
                {"actor_email": "admin@x", "action": "tenant.approve", "target": "acme",
                 "details": "", "created_at": "2026-06-30T10:00:00+00:00"},
            ],
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["admin", "overview"])
    out = capsys.readouterr().out
    assert code == 0
    assert "total=4" in out
    assert "newco" in out          # pending queue rendered
    assert "tenant.approve" in out  # recent activity rendered


def test_client_infra_provision_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/infra/servers"
        assert json.loads(request.content) == {
            "name": "worker-1", "server_type": "cx23", "image": "", "location": "",
            "role": "docker", "mail_hostname": "",
        }
        return httpx.Response(200, json={"server": {"id": 42}, "action_status": "success"})

    result = make_client(handler).infra_provision("worker-1", server_type="cx23")
    assert result["server"]["id"] == 42


def test_client_account_update_patches_profile():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PATCH" and request.url.path == "/api/v1/account"
        assert json.loads(request.content) == {"full_name": "New Name", "email": "new@x.test"}
        return httpx.Response(200, json={"full_name": "New Name", "email": "new@x.test"})

    result = make_client(handler).account_update("New Name", "new@x.test")
    assert result["email"] == "new@x.test"


def _account_calls(monkeypatch, typed="my-password"):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        me = {"full_name": "Ada", "email": "ada@x.test", "role": "owner", "last_login_at": "2026-12-20T10:00:00"}
        if request.method != "GET":
            calls.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json=me)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": typed)
    return calls


def test_main_account_update_asks_the_password_only_for_another_email(monkeypatch, capsys):
    calls = _account_calls(monkeypatch)
    assert main(["account", "update", "--name", "Ada L"]) == 0
    assert calls.pop()[2] == {"full_name": "Ada L", "email": "ada@x.test"}
    assert main(["account", "update", "--email", "new@x.test"]) == 0
    assert calls.pop()[2] == {"full_name": "Ada", "email": "new@x.test", "current_password": "my-password"}
    assert "my-password" not in capsys.readouterr().out


@pytest.mark.parametrize(("saved", "after"), [("tok", "a-new-token"), ("a key of its own", "a key of its own")])
def test_main_account_password_says_what_ends_and_stays_signed_in(monkeypatch, tmp_path, capsys, saved, after):
    """A computer without a key holds a sign-in, which a new password ends."""
    monkeypatch.setenv("TETRA_CONFIG_DIR", str(tmp_path))
    save_config("http://panel.test", saved)
    client = make_client(lambda request: httpx.Response(200, json={"ok": True, "token": "a-new-token"}))
    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: client)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "a-long-password")
    assert main(["account", "password"]) == 0
    out = capsys.readouterr().out
    assert "signed out on every other device" in out and "API keys keep working" in out
    assert "a-new-token" not in out
    assert saved_key()[1] == after


def test_main_account_photo(monkeypatch, tmp_path, capsys):
    calls = _account_calls(monkeypatch)
    picture = tmp_path / "me.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\nrest")
    assert main(["account", "photo", str(picture)]) == 0
    assert calls.pop() == ("PUT", "/api/v1/account/photo", {"photo": "data:image/png;base64,iVBORw0KGgpyZXN0"})
    assert main(["account", "photo", "--remove"]) == 0
    assert calls.pop()[2] == {"photo": ""}
    (tmp_path / "me.gif").write_bytes(b"GIF89a")
    assert main(["account", "photo", str(tmp_path / "me.gif")]) == 1
    assert main(["account", "photo", str(tmp_path / "none.png")]) == 1
    assert main(["account", "photo"]) == 1
    assert calls == []


def test_main_team_activity_of_one_project(monkeypatch, capsys):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        return httpx.Response(200, json={"events": [], "more": False})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["team", "activity", "--project", "shop"]) == 0
    assert asked == [{"limit": "50", "project": "shop"}]


def test_client_account_password_posts_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/account/password"
        assert json.loads(request.content) == {"current_password": "old", "new_password": "brandnewsecret1"}
        return httpx.Response(200, json={"ok": True})

    assert make_client(handler).account_password("old", "brandnewsecret1")["ok"] is True


def test_client_infra_provision_mail_role_posts_hostname():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {
            "name": "mail-1", "server_type": "", "image": "", "location": "",
            "role": "mail", "mail_hostname": "mail.cloud-industry.com",
        }
        return httpx.Response(200, json={"server": {"id": 43}, "action_status": "success"})

    result = make_client(handler).infra_provision(
        "mail-1", role="mail", mail_hostname="mail.cloud-industry.com"
    )
    assert result["server"]["id"] == 43


def test_client_previews_list_and_delete():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/api/v1/previews"
            assert request.url.params.get("project") == "blog"
            return httpx.Response(200, json=[
                {"id": "pv-1", "project": "blog", "branch": "dev",
                 "preview_project": "blog-git-dev", "domain": "blog-git-dev.apps.test"},
            ])
        assert request.method == "DELETE"
        assert request.url.path == "/api/v1/previews/pv-1"
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler)
    [preview] = client.previews(project="blog")
    assert preview["branch"] == "dev"
    assert client.delete_preview("pv-1") == {"ok": True}


def test_client_create_deploy_hook_sends_previews_flag():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["previews"] is False
        return httpx.Response(200, json={"id": "h1", "url": "u", "secret": "s"})

    make_client(handler).create_deploy_hook("blog", "https://github.com/x/y", previews=False)


def test_main_previews_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[
            {"id": "pv-abc123", "project": "blog", "branch": "feat/login",
             "preview_project": "blog-git-feat-login",
             "domain": "blog-git-feat-login.apps.test"},
        ])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["previews", "list"])
    out = capsys.readouterr().out
    assert code == 0
    assert "blog" in out and "feat/login" in out and "blog-git-feat-login.apps.test" in out


def test_main_deploys_list_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/deploys"
        return httpx.Response(200, json=[
            {"id": "dep-12345678", "project": "blog", "ref": "main", "status": "ready",
             "domain": "blog.apps.test"},
        ])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["deploys", "list"])
    out = capsys.readouterr().out
    assert code == 0
    assert "blog" in out and "ready" in out and "blog.apps.test" in out


def test_client_explain_deployment_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/deploys/dep-9/explain"
        return httpx.Response(200, json={
            "deployment_id": "dep-9", "status": "error", "summary": "No Dockerfile",
            "category": "build-config", "likely_causes": ["no Dockerfile"],
            "suggested_fixes": ["add a Dockerfile"], "confidence": "high", "source": "heuristic",
        })

    result = make_client(handler).explain_deployment("dep-9")
    assert result["category"] == "build-config"


def test_main_ai_explain_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "deployment_id": "dep-1", "status": "error", "summary": "Dependency conflict",
            "category": "dependencies", "likely_causes": ["ERESOLVE"],
            "suggested_fixes": ["commit a lockfile"], "confidence": "high", "source": "ai",
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["ai", "explain", "dep-1"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Dependency conflict" in out and "commit a lockfile" in out and "ERESOLVE" in out


def test_client_explain_error_issues_get():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/apps/app-7/errors/42/explain"
        return httpx.Response(200, json={
            "issue_id": "42", "title": "TypeError: x is not a function", "culprit": "a.js",
            "summary": "type error", "category": "type-error", "likely_causes": ["wrong type"],
            "suggested_fixes": ["validate inputs"], "confidence": "high", "source": "heuristic",
        })

    result = make_client(handler).explain_error("app-7", "42")
    assert result["category"] == "type-error"


def test_main_ai_explain_error_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "issue_id": "42", "title": "TypeError: boom", "culprit": "svc/pay.js",
            "summary": "a value was used as the wrong type", "category": "type-error",
            "likely_causes": ["called a non-function"], "suggested_fixes": ["check the type"],
            "confidence": "medium", "source": "ai",
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["ai", "explain-error", "app-7", "42"])
    out = capsys.readouterr().out
    assert code == 0
    assert "TypeError: boom" in out and "check the type" in out and "svc/pay.js" in out


def test_client_create_token_posts_name_and_expiry():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/account/tokens"
        assert request.method == "POST"
        assert json.loads(request.content) == {"name": "ci", "expires_in_days": 30}
        return httpx.Response(201, json={"id": "t1", "name": "ci", "prefix": "tetra_ab", "token": "tetra_secret"})

    result = make_client(handler).create_token("ci", expires_in_days=30)
    assert result["token"] == "tetra_secret"


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_audit_csv_holds_no_formulas(monkeypatch, capsys, start):
    event = {"created_at": "2026-12-01", "actor_email": "a@b.example", "action": "team.rename",
             "target": "acme", "details": f"{start}1+1", "team": f"{start}SUM(A1)"}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"events": [event], "total": 1})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["audit", "--csv"]) == 0
    row = list(csv.reader(io.StringIO(capsys.readouterr().out, newline="")))[1]
    assert row[-3:-1] == [f"'{start}1+1", f"'{start}SUM(A1)"]


def test_main_audit_csv_outputs_csv(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"events": [
            {"created_at": "2026-07-19T00:00:00", "actor_email": "a@b.c",
             "action": "tenant.approve", "target": "t1", "details": ""},
        ], "total": 1})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["audit", "--csv"])
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines()[0] == "created_at,actor_email,action,target,details,team,through"
    assert "tenant.approve" in out


def test_audit_of_one_account(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert dict(request.url.params) == {"limit": "50", "offset": "0", "account": "acme"}
        return httpx.Response(200, json={"events": [], "total": 0})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["audit", "--account", "acme"]) == 0


def test_audit_shows_the_team(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"events": [
            {"created_at": "2026-07-19T00:00:00", "actor_email": "a@b.c",
             "action": "domain.add", "target": "www.b.c", "details": "", "team": "Acme"},
        ], "total": 1})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["audit"]) == 0
    assert "a@b.c (Acme)" in capsys.readouterr().out
    assert main(["audit", "--csv"]) == 0
    assert capsys.readouterr().out.splitlines()[1].endswith(",Acme,")


def test_client_create_token_read_only_flag():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"name": "ci", "read_only": True}
        return httpx.Response(201, json={"id": "t1", "name": "ci", "scope": "read", "token": "tetra_x"})

    result = make_client(handler).create_token("ci", read_only=True)
    assert result["scope"] == "read"


def test_main_tokens_create_reveals_secret_once(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"id": "t1", "name": "ci", "prefix": "tetra_ab", "token": "tetra_topsecret"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["tokens", "create", "ci"])
    out = capsys.readouterr().out
    assert code == 0
    assert "tetra_topsecret" in out and "shown only once" in out


def test_main_tokens_list_and_revoke(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "tok-123456789", "name": "laptop",
                                              "prefix": "tetra_ab", "last_used_at": "", "expires_at": ""}])
        return httpx.Response(200, json={"ok": True})  # DELETE

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["tokens", "list"]) == 0
    assert "laptop" in capsys.readouterr().out
    assert main(["tokens", "revoke", "tok-123456789"]) == 0
    assert "revoked" in capsys.readouterr().out


# ── Mail (Phase 2) ──────────────────────────────────────────────────────────


def test_create_mail_domain_posts_contract_shape():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/mail/domains"
        body = json.loads(request.content)
        assert body == {"domain": "acme.test", "description": "Acme", "quota_mb": 10240}
        return httpx.Response(
            200,
            json={
                "domain": "acme.test", "dkim_name": "dkim._domainkey.acme.test",
                "dkim_txt": "v=DKIM1;p=X", "relay_assigned": True,
                "dns_zone": "acme.test", "dns_records": [],
            },
        )

    body = make_client(handler).create_mail_domain("acme.test", description="Acme")
    assert body["relay_assigned"] is True


def test_delete_mail_domain_and_mailbox_paths():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"ok": True, "message": "gone"})

    client = make_client(handler)
    client.delete_mail_domain("acme.test")
    client.delete_mailbox("info@acme.test")
    assert ("DELETE", "/api/v1/mail/domains/acme.test") in seen
    assert ("DELETE", "/api/v1/mail/mailboxes/info@acme.test") in seen


def test_create_mailbox_sends_password_in_body_only():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/mail/mailboxes"
        body = json.loads(request.content)
        assert body["local_part"] == "info" and body["password"] == "s3cret-pw"
        return httpx.Response(200, json={"ok": True, "message": "created"})

    make_client(handler).create_mailbox("info", "acme.test", password="s3cret-pw")


def test_mail_alias_and_dkim_paths():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/dkim"):
            return httpx.Response(200, json={"domain": "acme.test", "dkim_name": "n", "dkim_txt": "t"})
        return httpx.Response(200, json=[])

    client = make_client(handler)
    client.mail_aliases()
    client.create_mail_alias("sales@acme.test", "info@acme.test")
    client.delete_mail_alias(6)
    client.mail_dkim("acme.test")
    assert ("GET", "/api/v1/mail/aliases") in seen
    assert ("POST", "/api/v1/mail/aliases") in seen
    assert ("DELETE", "/api/v1/mail/aliases/6") in seen
    assert ("GET", "/api/v1/mail/domains/acme.test/dkim") in seen


def test_create_mail_relayhost_path():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/api/v1/mail/relayhosts"
        body = json.loads(request.content)
        assert body["hostname"] == "smtp.postmarkapp.com:587"
        return httpx.Response(200, json={"ok": True, "relayhost_id": 3})

    body = make_client(handler).create_mail_relayhost("smtp.postmarkapp.com:587", "u", "p")
    assert body["relayhost_id"] == 3


def test_mail_aliases_refresh_param():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("refresh") == "1"
        return httpx.Response(200, json=[])

    make_client(handler).mail_aliases(refresh=True)


def test_list_mail_relayhosts_path():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/v1/mail/relayhosts"
        return httpx.Response(200, json=[{"id": 3, "hostname": "h", "username": "u"}])

    assert make_client(handler).list_mail_relayhosts()[0]["id"] == 3


def test_client_team_invite_builds_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v1/team/invites"
        assert json.loads(request.content) == {"email": "mate@x.test", "role": "admin"}
        return httpx.Response(200, json={"token": "raw", "accept_url": "/auth/accept-invite?token=raw"})

    result = make_client(handler).team_invite("mate@x.test", role="admin")
    assert result["accept_url"].endswith("raw")


def test_client_team_role_and_remove_paths():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.method] = request.url.path
        if request.method == "POST":
            assert json.loads(request.content) == {"role": "member"}
        return httpx.Response(200, json={"email": "mate@x.test", "role": "member", "is_active": False})

    client = make_client(handler)
    client.team_role("m-1", "member")
    client.team_remove("m-1")
    assert seen["POST"] == "/api/v1/team/members/m-1/role"
    assert seen["DELETE"] == "/api/v1/team/members/m-1"


def test_the_cli_makes_an_owner():
    args = cli.build_parser().parse_args(["team", "role", "m-1", "owner"])
    assert args.role == "owner"


ACCOUNT = {
    "slug": "harbor", "name": "Harbor Cafe", "status": "active", "plan_key": "small", "is_platform": False,
    "owners": [{"name": "Ana", "email": "ana@harbor.example"}], "people": 2, "projects": 1,
    "last_sign_in": "2026-12-24T14:05:00Z",
}
OWNER_LINK = {
    "email": "ana@harbor.example", "accept_url": "/auth/accept-invite?token=raw", "expires_at": "2027-01-08T10:00:00Z",
}


def _accounts_answer(monkeypatch, answer, asked):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        asked.append((request.method, request.url.path, body))
        return httpx.Response(200, json=answer)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))


def test_accounts_list(monkeypatch, capsys):
    asked = []
    nobody = {**ACCOUNT, "slug": "blue", "name": "Blue", "owners": [], "plan_key": "", "last_sign_in": None}
    _accounts_answer(monkeypatch, [ACCOUNT, nobody], asked)
    assert main(["accounts", "list"]) == 0
    assert asked == [("GET", "/api/v1/admin/accounts", None)]
    out = capsys.readouterr().out
    for text in ("harbor", "Harbor Cafe", "ana@harbor.example", "small", "active", "2026-12-24 14:05", "no owner yet", "never"):
        assert text in out


def test_accounts_show(monkeypatch, capsys):
    asked = []
    person = {"id": "p-1", "name": "Ana", "email": "ana@harbor.example", "role": "owner", "second_step": True, "last_sign_in": None}
    _accounts_answer(monkeypatch, {
        **ACCOUNT, "plan_name": "Small",
        "team": [person, {**person, "name": "Max", "role": "member", "second_step": False}],
        "invites": [{"id": "i-1", "email": "eva@harbor.example", "role": "owner", "expires_at": "2027-01-08T10:00:00Z"}],
        "use": {"apps": 1, "apps_limit": 5, "domains": 2, "domains_limit": None, "mailboxes": None, "mailboxes_limit": 20},
        "project_list": [{"slug": "shop", "name": "Shop", "address": "shop.harbor.example", "state": "live", "deployments": [], "problems": [
            {"service": "worker", "kind": "app", "ref": "worker", "main": False, "what": "Build failed",
             "at": "2026-12-29T14:05:00Z", "deployment": "d1", "still": None}]}],
    }, asked)
    assert main(["accounts", "show", "harbor"]) == 0
    assert asked == [("GET", "/api/v1/admin/accounts/harbor", None)]
    out = capsys.readouterr().out
    for text in (
        "second step on", "second step off", "apps 1 of 5", "domains 2", "mailboxes unknown",
        "eva@harbor.example", "until 2027-01-08", "Shop", "shop.harbor.example", "live",
        "Shop, worker: Build failed 29 Dec, 14:05",
    ):
        assert text in out
    assert "domains 2 of" not in out


def test_a_new_account_and_a_new_owner_link(monkeypatch, capsys):
    asked = []
    _accounts_answer(monkeypatch, {"account": ACCOUNT, "link": OWNER_LINK}, asked)
    assert main(["accounts", "new", "Harbor Cafe", "--owner", "ana@harbor.example", "--plan", "small"]) == 0
    once = "It works once, for 14 days, and isn't shown again."
    out = capsys.readouterr().out
    assert "http://panel.test/auth/accept-invite?token=raw" in out and once in out
    _accounts_answer(monkeypatch, OWNER_LINK, asked)
    assert main(["accounts", "owner-link", "harbor", "ana@harbor.example"]) == 0
    out = capsys.readouterr().out
    assert "http://panel.test/auth/accept-invite?token=raw" in out and once in out
    assert asked == [
        ("POST", "/api/v1/admin/accounts",
         {"name": "Harbor Cafe", "owner_email": "ana@harbor.example", "plan_key": "small"}),
        ("POST", "/api/v1/admin/accounts/harbor/owner-link", {"email": "ana@harbor.example"}),
    ]


@pytest.mark.parametrize("command", [
    ["team", "invite", "mate@x.test"], ["accounts", "owner-link", "harbor", "ana@harbor.example"],
])
@pytest.mark.parametrize(("panel", "link", "hint"), [
    ("https://panel.example", "https://panel.example/auth/accept-invite?token=raw", False),
    # The console answers somewhere else than the panel does on its own computer.
    ("http://127.0.0.1:8088", "  /auth/accept-invite?token=raw", True),
])
def test_an_invitation_is_a_link_that_can_be_sent(monkeypatch, capsys, command, panel, link, hint):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"token": "raw", **OWNER_LINK}))
    monkeypatch.setattr(
        "tetra_cli.panel.client", lambda require_auth=True: TetraClient(panel, "tok", transport=transport)
    )
    assert main(command) == 0
    out = capsys.readouterr().out
    assert link in out
    assert ("Put your console's address in front of it." in out) is hint
    assert "on its way" not in out


@pytest.mark.parametrize("command", [
    ["team", "invite", "ana@harbor.example"], ["accounts", "owner-link", "harbor", "ana@harbor.example"],
])
def test_an_invitation_that_was_mailed_says_so(monkeypatch, capsys, command):
    _accounts_answer(monkeypatch, {"token": "raw", **OWNER_LINK, "emailed": True}, [])
    assert main(command) == 0
    out = capsys.readouterr().out
    assert "An invitation is on its way to ana@harbor.example." in out
    assert "/auth/accept-invite?token=raw" in out


def test_a_link_to_a_wrong_address_is_cancelled(monkeypatch, capsys):
    asked = []
    link = {"id": "i-1", "email": "eva@harbor.example", "role": "owner", "expires_at": "2027-01-08T10:00:00Z"}
    _accounts_answer(monkeypatch, {**ACCOUNT, "invites": [link]}, asked)
    assert main(["accounts", "cancel-link", "harbor", "Eva@harbor.example"]) == 0
    assert "eva@harbor.example" in capsys.readouterr().out
    assert asked == [
        ("GET", "/api/v1/admin/accounts/harbor", None),
        ("DELETE", "/api/v1/admin/accounts/harbor/invites/i-1", None),
    ]
    assert main(["accounts", "cancel-link", "harbor", "ana@harbor.example"]) == 1
    assert "no link" in capsys.readouterr().err
    assert len(asked) == 3


def test_client_sso_set_and_get_paths():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.method] = request.url.path
        if request.method == "PUT":
            assert json.loads(request.content)["issuer"] == "https://idp.test"
        return httpx.Response(200, json={"configured": True, "enabled": True, "has_secret": True})

    client = make_client(handler)
    client.sso_set({"issuer": "https://idp.test", "client_id": "c", "enabled": True})
    client.sso_get()
    assert seen["PUT"] == "/api/v1/sso"
    assert seen["GET"] == "/api/v1/sso"


# ── import (Coolify → engine) ─────────────────────────────────────────────


def test_main_import_coolify_posts_plan(monkeypatch, capsys):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "id": "run-1", "project": "mtio", "state": "planned", "source": "coolify",
            "source_ref": "abc", "error": "", "log": "",
            "summary": {"services": ["web", "db"], "stage_exclude": ["mailer"],
                        "ports": [{"service": "web", "host_port": 9140, "container_port": 80}],
                        "volumes": [{"source": "abc_db", "target": "mtio_db"}], "warnings": []},
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    code = main(["import", "coolify", "abc123", "--project", "mtio", "--stage-exclude", "mailer, x"])
    out = capsys.readouterr().out
    assert code == 0
    assert seen["path"] == "/api/v1/importers/coolify"
    assert seen["body"] == {"app_uuid": "abc123", "project": "mtio", "stage_exclude": ["mailer", "x"]}
    assert "port 9140 -> web:80" in out
    assert "tetra import stage run-1" in out


def test_main_import_cutover_needs_yes(monkeypatch, capsys):
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request.url.path)
        return httpx.Response(200, json={"id": "run-1"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["import", "cutover", "run-1"]) == 1
    assert called == []
    assert main(["import", "cutover", "run-1", "--yes"]) == 0
    assert called == ["/api/v1/importers/runs/run-1/cutover"]


def test_main_import_stage_follow_streams_log(monkeypatch, capsys):
    states = iter(["staging", "staged"])
    logs = iter(["copying volumes\n", "copying volumes\nstaged ok\n"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "run-1", "state": "staging"})
        return httpx.Response(200, json={
            "id": "run-1", "project": "mtio", "state": next(states), "log": next(logs),
            "source": "coolify", "source_ref": "abc", "error": "", "summary": {},
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert main(["import", "stage", "run-1", "--follow"]) == 0
    out = capsys.readouterr().out
    assert out.count("copying volumes") == 1
    assert "staged ok" in out


# ── workspace hierarchy ───────────────────────────────────────────────────


def test_client_workspace_methods_build_requests():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params),
                     request.content and json.loads(request.content)))
        return httpx.Response(200, json={})

    client = make_client(handler)
    client.create_team_project("alpha", "Shop", slug="shop")
    client.create_environment("alpha", "shop", "Staging")
    client.team_apps("alpha", project="shop", environment="staging")
    client.team_apps("alpha")
    client.move_app("alpha", "a1", "e1")
    client.platform_apps()
    assert seen == [
        ("POST", "/api/v1/teams/alpha/projects", {}, {"name": "Shop", "slug": "shop"}),
        ("POST", "/api/v1/teams/alpha/projects/shop/environments", {},
         {"name": "Staging", "kind": "staging"}),
        ("GET", "/api/v1/teams/alpha/apps", {"project": "shop", "environment": "staging"}, b""),
        ("GET", "/api/v1/teams/alpha/apps", {}, b""),
        ("POST", "/api/v1/teams/alpha/apps/a1/move", {}, {"environment_id": "e1"}),
        ("GET", "/api/v1/platform/apps", {}, b""),
    ]


def _workspace_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/v1/teams":
        return httpx.Response(200, json=[{"id": "t1", "slug": "alpha", "name": "Alpha"}])
    if request.url.path == "/api/v1/teams/alpha/apps":
        return httpx.Response(200, json=[{
            "id": "app-123456789", "name": "shop", "driver": "engine", "domain": "shop.test",
            "team": {"slug": "alpha"}, "project": {"slug": "shop"},
            "environment": {"slug": "production"},
        }])
    raise AssertionError(f"unexpected {request.url.path}")


def test_main_workspace_apps_defaults_to_only_team(monkeypatch, capsys):
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_workspace_handler))
    assert main(["workspace", "apps"]) == 0
    out = capsys.readouterr().out
    assert "shop/production" in out and "engine" in out and "shop.test" in out


def test_main_project_delete_needs_yes(monkeypatch, capsys):
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_workspace_handler))
    assert main(["project", "delete", "shop"]) == 1
    assert "--yes" in capsys.readouterr().out


def test_client_restart_volumes_and_cancel_hit_their_endpoints():
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/volumes"):
            return httpx.Response(200, json={"project": "blog", "mounts": []})
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={"ok": True, "deployment_id": "dep-1",
                                             "status": "cancelled"})
        return httpx.Response(200, json={"ok": True, "message": "App restarted."})

    client = make_client(handler)
    client.apps_restart("blog")
    assert client.apps_volumes("blog")["mounts"] == []
    assert client.cancel_deploy("dep-1")["status"] == "cancelled"
    assert seen == [
        ("POST", "/api/v1/apps/blog/restart"),
        ("GET", "/api/v1/apps/blog/volumes"),
        ("POST", "/api/v1/deploys/dep-1/cancel"),
    ]


def test_parser_has_restart_volumes_and_cancel():
    parser = build_parser()
    assert parser.parse_args(["apps", "restart", "blog"]).project == "blog"
    assert parser.parse_args(["apps", "volumes", "blog"]).project == "blog"
    assert parser.parse_args(["deploys", "cancel", "dep-1"]).deployment_id == "dep-1"


_DB = {"id": "db-1", "name": "blog-db", "engine": "postgres", "engine_label": "PostgreSQL",
       "version": "17", "status": "running(1)", "host": "blog-db", "port": 5432,
       "supports_backup": True, "backup_cron": "0 3 * * *", "backup_keep": 7,
       "created_at": "2026-11-13T03:00:00Z"}
_BACKUP = {"id": "bk-12345678", "status": "ok", "trigger": "manual", "size_bytes": 2048,
           "error": "", "restore_status": "", "restore_error": "", "restored_at": None,
           "created_at": "2026-11-13T03:00:00Z", "finished_at": "2026-11-13T03:00:05Z"}


def _db_handler(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path,
                     json.loads(request.content) if request.content else None))
        path = request.url.path
        if path == "/api/v1/databases" and request.method == "GET":
            return httpx.Response(200, json=[_DB])
        if path == "/api/v1/databases" and request.method == "POST":
            return httpx.Response(201, json=_DB)
        if path.endswith("/backups") and request.method == "GET":
            return httpx.Response(200, json=[_BACKUP])
        if path.endswith("/backups") or path.endswith("/restore"):
            return httpx.Response(202, json=_BACKUP)
        if path.endswith("/connection"):
            return httpx.Response(200, json={"url": "postgresql://u:p@blog-db:5432/blog_db"})
        if request.method == "PATCH":
            return httpx.Response(200, json={**_DB, "backup_cron": ""})
        return httpx.Response(200, json={"ok": True, "message": "done"})

    return handler


def test_main_db_commands_resolve_names(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_db_handler(seen)))
    assert main(["db", "create", "blog-db", "--engine", "postgres"]) == 0
    assert main(["db", "list"]) == 0
    assert main(["db", "connection", "blog-db"]) == 0
    assert main(["db", "link", "blog-db", "blog"]) == 0
    assert main(["db", "restart", "blog-db"]) == 0
    assert main(["db", "backup", "blog-db"]) == 0
    assert main(["db", "restore", "blog-db", "bk-1234", "--yes"]) == 0
    assert main(["db", "schedule", "blog-db", "--off"]) == 0
    out = capsys.readouterr().out
    assert "postgresql://u:p@blog-db:5432/blog_db" in out and "blog-db" in out
    writes = [(m, p, b) for m, p, b in seen if m != "GET"]
    assert writes == [
        ("POST", "/api/v1/databases", {"name": "blog-db", "engine": "postgres"}),
        ("POST", "/api/v1/databases/db-1/link", {"project": "blog", "key": "DATABASE_URL"}),
        ("POST", "/api/v1/databases/db-1/restart", None),
        ("POST", "/api/v1/databases/db-1/backups", None),
        ("POST", "/api/v1/databases/db-1/backups/bk-12345678/restore", None),
        ("PATCH", "/api/v1/databases/db-1", {"backup_cron": ""}),
    ]


def test_main_db_destructive_commands_need_yes(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_db_handler(seen)))
    assert main(["db", "rm", "blog-db"]) == 1
    assert main(["db", "restore", "blog-db", "bk-1"]) == 1
    assert seen == []
    assert main(["db", "show", "nope"]) == 1


def _placement_handler(seen: list[dict]):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/teams":
            return httpx.Response(200, json=[{"slug": "alpha", "name": "Alpha", "id": "t1"}])
        if path == "/api/v1/teams/alpha/projects/shop/environments":
            return httpx.Response(200, json=[
                {"id": "env-prod", "slug": "production", "name": "Production", "kind": "production", "apps": 0},
                {"id": "env-stg", "slug": "staging", "name": "Staging", "kind": "staging", "apps": 0},
            ])
        if path == "/api/v1/databases" and request.method == "POST":
            seen.append(json.loads(request.content))
            return httpx.Response(201, json={
                "id": "db-1", "name": "shop-db", "engine_label": "PostgreSQL", "version": "17",
                "host": "shop-db", "port": 5432,
            })
        raise AssertionError(f"unexpected {request.method} {path}")

    return handler


def test_main_db_create_resolves_project_and_env(monkeypatch, capsys):
    seen: list[dict] = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_placement_handler(seen)))
    assert main(["db", "create", "shop-db", "--project", "shop", "--env", "staging"]) == 0
    assert seen[-1]["environment_id"] == "env-stg"
    # --project alone means its production environment.
    assert main(["db", "create", "shop-db", "--project", "shop"]) == 0
    assert seen[-1]["environment_id"] == "env-prod"
    # No placement flags: the body carries no environment.
    assert main(["db", "create", "shop-db"]) == 0
    assert "environment_id" not in seen[-1]


def test_main_placement_flag_errors(monkeypatch, capsys):
    seen: list[dict] = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_placement_handler(seen)))
    assert main(["db", "create", "shop-db", "--env", "staging"]) != 0
    assert main(["db", "create", "shop-db", "--project", "shop", "--env", "qa"]) != 0
    assert seen == []
    assert "no environment 'qa'" in capsys.readouterr().err


def test_client_install_and_deploy_send_environment_id():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "deployment_id": "d1", "message": "ok"})

    client = make_client(handler)
    client.apps_install("ghost", name="blog", environment_id="env-1")
    client.deploy_git("https://github.com/x/y", name="api", environment_id="env-1")
    assert [b["environment_id"] for b in bodies] == ["env-1", "env-1"]


def test_main_domains_overview_renders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/domains/overview"
        return httpx.Response(200, json={
            "providers": [{"name": "Cloudflare", "status": "connected", "detail": ""},
                          {"name": "Mailcow", "status": "degraded", "detail": "down"}],
            "domains": [{"name": "acme.test", "zone": {"id": "z", "status": "active", "paused": False},
                         "mail": [{"domain_name": "acme.test", "mailboxes": 3, "aliases": 0, "active": True}],
                         "hostnames": [{"id": "d1", "hostname": "www.acme.test", "status": "verified",
                                        "stack": "web", "service": None}]}],
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["domains", "overview"]) == 0
    out = capsys.readouterr().out
    assert "Mailcow: down" in out
    assert "acme.test" in out and "3 mailboxes" in out and "www.acme.test" in out


def test_main_services_lists_like_workspace_apps(monkeypatch, capsys):
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_workspace_handler))
    assert main(["services"]) == 0
    assert "shop/production" in capsys.readouterr().out


def test_templates_commands_parse_like_their_apps_aliases():
    from tetra_cli.commands.apps import cmd_apps_catalog, cmd_apps_install

    parser = build_parser()
    listed = parser.parse_args(["templates", "list", "--search", "wp"])
    assert listed.func is cmd_apps_catalog and listed.search == "wp"
    installed = parser.parse_args(["templates", "install", "ghost", "--project", "site"])
    assert installed.func is cmd_apps_install and installed.project == "site"


def test_an_app_is_installed_into_a_new_project(monkeypatch, capsys):
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "message": "App installed.", "project": "ghost", "placed_in": "my-blog"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["apps", "install", "ghost", "--new-project", "My Blog"]) == 0
    assert bodies == [{"slug": "ghost", "new_project": "My Blog"}]
    assert main(["apps", "install", "ghost", "--new-project", "My Blog", "--project", "site"]) != 0
    assert len(bodies) == 1


def test_client_deploy_references_gets_targets():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/v1/deploys/blog/references"
        return httpx.Response(200, json=[{"service": "blog-db", "fields": ["url"]}])

    assert make_client(handler).deploy_references("blog")[0]["service"] == "blog-db"


def test_main_env_refs_prints_placeholders(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[{"service": "blog-db", "kind": "database", "engine": "postgres",
                   "fields": ["url", "host"]}],
        )

    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(handler))
    assert main(["deploys", "env", "refs", "blog"]) == 0
    out = capsys.readouterr().out
    assert "${{blog-db.url}}" in out and "${{blog-db.host}}" in out


@pytest.mark.parametrize(("answer", "said"), [
    ({"waiting": False, "applies": "", "unreadable": []}, ""),
    ({"waiting": None, "applies": "abc123", "unreadable": []}, ""),
    ({"waiting": True, "applies": "abc123", "unreadable": []},
     "Changes wait. The app gets them with its next deployment, not with a restart.\n"
     "Apply them without newer code: tetra deploys redeploy blog --commit abc123\n"),
    ({"waiting": True, "applies": "", "unreadable": []},
     "Changes wait. The app gets them with its next deployment, not with a restart.\n"
     "Deploy its newest code: tetra deploys redeploy blog\n"),
    ({"waiting": None, "applies": "", "unreadable": ["KEY", "URL"]},
     "Enter again: KEY, URL. The panel can't read or fill them in, and a deployment would fail.\n"),
    (None, ""),  # a panel from before this
])
def test_env_list_says_whether_changes_wait(monkeypatch, capsys, answer, said):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/env/waiting"):
            return httpx.Response(200, json=answer) if answer else httpx.Response(405, json={"detail": "Method Not Allowed"})
        return httpx.Response(200, json=[{"key": "KEY", "value": "v"}])

    monkeypatch.setattr(cli_panel, "client", lambda: make_client(handler))
    assert main(["deploys", "env", "list", "blog"]) == 0
    assert capsys.readouterr().out == "KEY=v\n" + said


def test_main_env_list_shows_references(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[{"key": "DATABASE_URL", "value": "${{blog-db.url}}", "is_secret": False,
                   "references": ["blog-db.url"]}],
        )

    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(handler))
    assert main(["deploys", "env", "list", "blog"]) == 0
    assert "→ blog-db.url" in capsys.readouterr().out


def test_main_import_finalize_needs_yes(monkeypatch, capsys):
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request.url.path)
        return httpx.Response(200, json={"id": "run-1"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["import", "finalize", "run-1"]) == 1
    assert "rollback is no longer possible" in capsys.readouterr().out
    assert called == []
    assert main(["import", "finalize", "run-1", "--yes"]) == 0
    assert called == ["/api/v1/importers/runs/run-1/finalize"]


def test_main_import_finalize_follow_waits_and_reports_failure(monkeypatch, capsys):
    states = iter(["finalizing", "finalizing", "live"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "run-1", "state": "finalizing"})
        return httpx.Response(200, json={"id": "run-1", "state": next(states), "log": ""})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("time.sleep", lambda _: None)
    # It keeps polling through "finalizing"; ending back on "live" means finalize failed.
    assert main(["import", "finalize", "run-1", "--yes", "--follow"]) == 1
    assert next(states, "drained") == "drained"


# ── plugins ───────────────────────────────────────────────────────────────


def _plugin(key: str, label: str, **fields) -> dict:
    return {"key": key, "label": label, "requires": [], "pauses": "", "enabled": True,
            "locked": False, **fields}


PLUGINS = [
    _plugin("mail", "Mail", requires=["domains"]),
    _plugin("domains", "Domains"),
    _plugin("cron", "Cron jobs", pauses="Scheduled jobs stop running until you switch it on again."),
    _plugin("ai", "AI models", enabled=False, locked=True),
    _plugin("storage", "File storage", enabled=False),
]


@pytest.fixture
def plugin_calls(monkeypatch):
    """The panel with the plugins above. Answers the requests it got."""
    calls: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        calls.append((request.method, path, json.loads(request.content or "null")))
        return httpx.Response(200, json=PLUGINS)

    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(handler))
    return calls


def test_plugins_list_shows_state(plugin_calls, capsys):
    assert main(["plugins", "list"]) == 0
    lines = [line.split("  ") for line in capsys.readouterr().out.splitlines()]
    cells = [[cell.strip() for cell in line if cell.strip()] for line in lines]
    assert cells[0] == ["KEY", "NAME", "STATE", "NEEDS"]
    assert ["mail", "Mail", "on", "domains"] in cells
    assert ["storage", "File storage", "off"] in cells
    assert ["ai", "AI models", "off (server settings)"] in cells
    assert plugin_calls == [("GET", "/plugins", None)]


def test_plugins_off_explains_before_it_acts(plugin_calls, capsys):
    assert main(["plugins", "off", "domains"]) == 1
    out = capsys.readouterr().out
    assert "Also switches off: Mail" in out and "--yes" in out
    assert main(["plugins", "off", "cron"]) == 1
    assert "Scheduled jobs stop running" in capsys.readouterr().out
    assert {method for method, _, _ in plugin_calls} == {"GET"}


def test_plugins_off_sends_the_dependents(plugin_calls, capsys):
    assert main(["plugins", "off", "domains", "--yes"]) == 0
    assert plugin_calls[-1] == ("PUT", "/plugins/domains", {"enabled": False, "with": ["mail"]})
    assert "Domains is off" in capsys.readouterr().out


def test_plugins_settings_are_shown_and_changed(monkeypatch, capsys):
    calls: list[tuple] = []
    keep = {"key": "keep_days", "label": "Keep numbers for", "choices": [{"value": "30"}, {"value": "90"}]}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if path == "/plugins":
            return httpx.Response(200, json=[
                _plugin("analytics", "Analytics", settings=[keep]), _plugin("errors", "Errors", settings=[]),
            ])
        body = json.loads(request.content or "null")
        calls.append((request.method, path, body))
        return httpx.Response(200, json=body or ({"keep_days": "90"} if "analytics" in path else {}))

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["plugins", "settings", "analytics"]) == 0
    out = capsys.readouterr().out
    assert "keep_days" in out and "90" in out and "30 | 90" in out
    assert main(["plugins", "settings", "analytics", "keep_days=30"]) == 0
    assert calls[-1] == ("PATCH", "/plugins/analytics/settings", {"keep_days": "30"})
    assert main(["plugins", "settings", "errors"]) == 0
    assert "Errors has nothing to set." in capsys.readouterr().out
    before = len(calls)
    assert main(["plugins", "settings", "analytics", "keep_days"]) != 0
    assert main(["plugins", "settings", "nope"]) != 0
    assert len(calls) == before


def test_plugins_on(plugin_calls, capsys):
    assert main(["plugins", "on", "storage"]) == 0
    assert plugin_calls[-1] == ("PUT", "/plugins/storage", {"enabled": True, "with": []})
    assert "File storage is on" in capsys.readouterr().out


def test_plugins_platform_uses_the_admin_address(plugin_calls):
    assert main(["plugins", "list", "--platform"]) == 0
    assert main(["plugins", "off", "cron", "--platform", "--yes"]) == 0
    assert main(["plugins", "on", "cron", "--platform"]) == 0
    assert {path for _, path, _ in plugin_calls} == {"/admin/plugins", "/admin/plugins/cron"}


def test_an_unknown_plugin_is_named(plugin_calls, capsys):
    assert main(["plugins", "off", "nope", "--yes"]) == 1
    assert "nope" in capsys.readouterr().err
    assert {method for method, _, _ in plugin_calls} == {"GET"}


def test_a_switched_off_plugin_gives_its_reason(monkeypatch, capsys):
    reason = "Cron jobs is switched off. A platform admin can switch it on."

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"code": "plugin_disabled", "plugin": "cron", "detail": reason})

    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(handler))
    assert main(["jobs", "list"]) == 1
    assert reason in capsys.readouterr().err


# ── Deploying an app again, and its settings ───────────────────────────────


def test_deploys_redeploy_settings_and_list(monkeypatch, capsys):
    calls: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.raw_path.decode().removeprefix("/api/v1"), body))
        if request.url.path.endswith("/settings"):
            return httpx.Response(200, json={"branch": "live", "folder": "", "health_seconds": 60})
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "dep-1", "project": "blog", "ref": "main", "status": "ready"}])
        return httpx.Response(200, json={"deployment_id": "dep-12345"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["deploys", "redeploy", "blog", "--commit", "abc"]) == 0
    assert main(["deploys", "settings", "blog"]) == 0
    assert main(["deploys", "settings", "blog", "--branch", "live", "--folder", "", "--health-seconds", "30"]) == 0
    assert main(["deploys", "list", "--app", "blog", "--limit", "5"]) == 0
    assert calls == [
        ("POST", "/deploys/blog/redeploy", {"commit": "abc"}),
        ("GET", "/deploys/blog/settings", None),
        ("PATCH", "/deploys/blog/settings", {"branch": "live", "folder": "", "health_seconds": 30}),
        ("GET", "/deploys?limit=5&project=blog", None),
    ]
    out = capsys.readouterr().out
    assert "live" in out and "used from the next deployment" in out


# ── Own domains ────────────────────────────────────────────────────────────

_ADDRESSES = [
    {"id": "aaaaaaaa-1", "project": "blog", "hostname": "www.acme.example", "status": "verified",
     "state": "connecting", "reason": "The certificate is being made. This can take a few minutes."},
    {"id": "bbbbbbbb-2", "project": "blog", "hostname": "acme.example", "status": "verified",
     "state": "live", "reason": ""},
]


@pytest.fixture
def domain_calls(monkeypatch):
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        calls.append((request.method, path))
        if path == "/domains":
            return httpx.Response(200, json=_ADDRESSES)
        if path == "/domains/routing":
            return httpx.Response(200, json={"works": False, "reason": ""})
        if path == "/domains/aaaaaaaa-1/verify":
            return httpx.Response(200, json={**_ADDRESSES[0], "state": "live", "reason": ""})
        if path == "/domains/bbbbbbbb-2/verify":
            return httpx.Response(409, json={"detail": "TXT record not found."})
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return calls


def test_domains_list_shows_the_true_state(domain_calls, capsys):
    assert main(["domains", "list"]) == 0
    out = capsys.readouterr().out
    assert "www.acme.example" in out and "connecting" in out and "live" in out
    assert "The certificate is being made. This can take a few minutes." in out
    assert "Visitors can't reach apps on this server right now." in out


def test_domains_check_by_hostname(domain_calls, capsys):
    assert main(["domains", "check", "www.acme.example"]) == 0
    assert ("POST", "/domains/aaaaaaaa-1/verify") in domain_calls
    assert "live" in capsys.readouterr().out
    assert main(["domains", "check", "acme.example"]) == 1
    assert "TXT record not found." in capsys.readouterr().err
    assert main(["domains", "check", "nobody.example"]) == 1
    assert "nobody.example" in capsys.readouterr().err


def test_domains_rm_takes_the_short_id_that_the_list_shows(domain_calls):
    assert main(["domains", "rm", "aaaaaaaa"]) == 0
    assert domain_calls[-1] == ("DELETE", "/domains/aaaaaaaa-1")


def _services_handler(seen: list[tuple[str, str, dict, dict]], *, refuse_move: bool = False):
    """A team with project shop (a database "orders" and an app "web") and project blog."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        seen.append((request.method, path, dict(request.url.params), body))
        if path == "/api/v1/teams":
            return httpx.Response(200, json=[{"id": "t1", "slug": "alpha", "name": "Alpha"}])
        if path == "/api/v1/teams/alpha/apps":
            return httpx.Response(200, json=[
                {"id": "svc-db", "name": "alpha-orders", "kind": "database", "external_id": "alpha-orders",
                 "database_id": "db-1"},
                {"id": "svc-web", "name": "web", "kind": "app", "external_id": "web", "database_id": None},
            ])
        if path == "/api/v1/databases/db-1":
            return httpx.Response(200, json={"id": "db-1", "name": "orders"})
        if path.startswith("/api/v1/teams/alpha/projects/") and path.endswith("/environments"):
            project = path.split("/")[-2]
            return httpx.Response(200, json=[
                {"id": f"env-{project}-prod", "slug": "production"},
                {"id": f"env-{project}-stg", "slug": "staging"},
            ])
        if path.endswith("/move"):
            if refuse_move:
                return httpx.Response(409, json={
                    "detail": "Change these variables first: they only work inside one environment.",
                    "variables": ["web DATABASE_URL"],
                })
            return httpx.Response(200, json={"id": "svc-db", "name": "orders"})
        if request.method == "DELETE" and path.startswith("/api/v1/console/projects/"):
            return httpx.Response(204)
        if path == "/api/v1/databases/schedule":
            return httpx.Response(200, json={"time": body.get("time", "03:00"), "days": body.get("days", 7),
                                             "databases": [{"name": "orders"}]})
        raise AssertionError(f"unexpected {request.method} {path}")

    return handler


def test_main_project_move_finds_the_service_and_the_place(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_services_handler(seen)))
    assert main(["project", "move", "shop", "orders", "--to", "blog/staging"]) == 0
    method, path, params, body = seen[-1]
    assert (method, path) == ("POST", "/api/v1/console/projects/shop/services/svc-db/move")
    assert params == {"env": "production"} and body == {"environment": "env-blog-stg"}
    assert "orders moved to blog/staging" in capsys.readouterr().out


def test_main_project_move_names_the_variables_in_the_way(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_services_handler(seen, refuse_move=True)))
    assert main(["project", "move", "shop", "web", "--to", "blog"]) != 0
    assert seen[-1][3] == {"environment": "env-blog-prod"}
    assert "web DATABASE_URL" in capsys.readouterr().err


def test_main_project_rm_service_needs_yes_and_keeps_data_unless_asked(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_services_handler(seen)))
    for service, data, said, unsaid in (
        ("web", [], "Any data it has stays on the server", "backups"),
        ("web", ["--data"], "removes the app, its data and its backups on the server", "stays"),
        ("orders", [], "removes the database, its data and its backups", "stays"),
        ("orders", ["--data"], "removes the database, its data and its backups", "stays"),
    ):
        assert main(["project", "rm-service", "shop", service, *data]) == 1
        out = capsys.readouterr().out
        assert "--yes" in out and said in out and unsaid not in out
    assert "DELETE" not in {method for method, *_ in seen}
    assert main(["project", "rm-service", "shop", "web", "--yes"]) == 0
    assert seen[-1][:3] == ("DELETE", "/api/v1/console/projects/shop/services/svc-web",
                            {"confirm": "web", "env": "production"})
    assert main(["project", "rm-service", "shop", "orders", "--data", "--yes"]) == 0
    assert seen[-1][2] == {"confirm": "orders", "env": "production", "data": "true"}


def test_main_db_schedule_for_an_environment(monkeypatch, capsys):
    seen: list = []
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_services_handler(seen)))
    assert main(["db", "schedule", "shop/staging", "--time", "04:30", "--days", "21"]) == 0
    method, path, params, body = seen[-1]
    assert (method, path, params, body) == (
        "PATCH", "/api/v1/databases/schedule", {"environment_id": "env-shop-stg"}, {"time": "04:30", "days": 21},
    )
    assert "04:30" in capsys.readouterr().out
    # One of the two is enough; the other stays as it is.
    assert main(["db", "schedule", "shop/staging", "--days", "30"]) == 0
    assert seen[-1][3] == {"days": 30}


# ── Mail in the new console's terms (stage 4b) ────────────────────────────


MAIL_DETAIL = {
    "domain": "acme.example", "active": True,
    "mailboxes": [{"username": "ann@acme.example", "name": "Ann", "domain": "acme.example", "quota_bytes": 1073741824,
                   "quota_used_bytes": 1020054732, "percent_used": 95, "messages": 3, "active": True}],
    "aliases": [{"id": 3, "address": "sales@acme.example", "goto": "ann@acme.example", "domain": "acme.example", "active": True}],
    "records": [
        {"type": "MX", "name": "acme.example", "wanted": "mail.platform.example", "found": ["mail.platform.example"], "state": "ok", "unknown": False},
        {"type": "TXT", "name": "_dmarc.acme.example", "wanted": "v=DMARC1; p=quarantine", "found": [], "state": "missing", "unknown": False},
    ],
    "usage": {"mailboxes_used": 1, "mailboxes_limit": 25, "storage_mb_used": 1024, "storage_mb_limit": 25600, "unlimited": False},
    "webmail_url": "https://webmail.platform.example",
    "client_settings": {"imap_host": "mail.platform.example", "imap_port": 993, "smtp_host": "mail.platform.example", "smtp_ports": [465, 587]},
}


def _mail_cli(monkeypatch, answers: dict):
    """Runs the CLI against answers by "METHOD /path"; returns the requests it made."""
    sent: list[tuple[str, str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        key = f"{request.method} {request.url.path}"
        sent.append((key, str(request.url.query, "utf-8") if isinstance(request.url.query, bytes) else str(request.url.query), body))
        return httpx.Response(200, json=answers.get(key, {"ok": True, "message": "Done."}))

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return sent


def test_main_mail_show_prints_mailboxes_records_and_usage(monkeypatch, capsys):
    _mail_cli(monkeypatch, {"GET /api/v1/mail/domains/acme.example": MAIL_DETAIL})
    assert main(["mail", "show", "acme.example"]) == 0
    out = capsys.readouterr().out
    assert "ann@acme.example" in out and "95%" in out
    assert "sales@acme.example → ann@acme.example" in out
    assert "MX acme.example" in out and "ok" in out
    assert "TXT _dmarc.acme.example" in out and "missing" in out
    assert "1 of 25 mailboxes" in out and "https://webmail.platform.example" in out
    assert "mail.platform.example:993" in out


def test_main_mail_records_and_fix(monkeypatch, capsys):
    sent = _mail_cli(monkeypatch, {
        "GET /api/v1/mail/domains/acme.example": MAIL_DETAIL,
        "POST /api/v1/mail/domains/acme.example/records": {"dns_zone": "acme.example", "dns_records": [
            {"name": "_dmarc.acme.example", "record_type": "TXT", "status": "created", "detail": ""}]},
    })
    assert main(["mail", "records", "acme.example"]) == 0
    assert "v=DMARC1; p=quarantine" in capsys.readouterr().out
    assert main(["mail", "records", "acme.example", "--fix"]) == 0
    assert ("POST /api/v1/mail/domains/acme.example/records", "", None) in sent
    assert "created" in capsys.readouterr().out


def test_main_mail_usage(monkeypatch, capsys):
    _mail_cli(monkeypatch, {"GET /api/v1/mail/usage": MAIL_DETAIL["usage"]})
    assert main(["mail", "usage"]) == 0
    assert "1 of 25 mailboxes, 1 of 25 GB given to mailboxes" in capsys.readouterr().out


def test_main_mailbox_made_password_printed_once_and_not_saved(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("TETRA_CONFIG_DIR", str(tmp_path))
    made = "abcd-efgh-jkmn-pqrs-tuvw"
    sent = _mail_cli(monkeypatch, {
        "POST /api/v1/mail/mailboxes": {"message": "Done.", "username": "bob@acme.example", "password": made},
        "PATCH /api/v1/mail/mailboxes/bob@acme.example": {"message": "Done.", "username": "bob@acme.example", "password": made + "2"},
    })
    monkeypatch.setattr("getpass.getpass", lambda prompt="": (_ for _ in ()).throw(AssertionError("no prompt")))
    assert main(["mail", "mailbox", "add", "bob", "acme.example", "--make-password"]) == 0
    assert main(["mail", "mailbox", "edit", "bob@acme.example", "--new-password"]) == 0
    out = capsys.readouterr().out
    assert out.count(made) == 2 and out.count(made + "2") == 1  # each printed once
    assert "isn't shown again" in out
    assert sent[0][2]["password"] == "" and sent[1][2] == {"password": ""}
    assert all(made not in p.read_text() for p in tmp_path.rglob("*") if p.is_file())


def test_main_held_for_one_domain(monkeypatch, capsys):
    sent = _mail_cli(monkeypatch, {"GET /api/v1/mail/quarantine": []})
    assert main(["mail", "quarantine", "--domain", "acme.example"]) == 0
    assert sent[0][:2] == ("GET /api/v1/mail/quarantine", "domain=acme.example")


def _team_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/v1/console/activity":
        before = request.url.params.get("before", "")
        return httpx.Response(200, json={"more": not before, "events": [{
            "id": "e1", "actor": "ada@alpha.test", "action": "domain.add", "target": "shop.test",
            "details": "", "at": "2026-12-20T10:00:00Z",
        }]})
    if request.url.path == "/api/v1/console/team" and request.method == "PATCH":
        return httpx.Response(200, json={"name": json.loads(request.content)["name"], "slug": "alpha"})
    raise AssertionError(f"unexpected {request.method} {request.url}")


def test_main_team_activity_lists_events_and_says_how_to_page(monkeypatch, capsys):
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_team_handler))
    assert main(["team", "activity", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "ada@alpha.test" in out and "domain.add" in out and "shop.test" in out
    assert "--before 2026-12-20T10:00:00Z" in out
    assert main(["team", "activity", "--before", "2026-12-20T10:00:00Z"]) == 0
    assert "--before" not in capsys.readouterr().out


def test_main_team_rename(monkeypatch, capsys):
    monkeypatch.setattr("tetra_cli.panel.client",
                        lambda require_auth=True: make_client(_team_handler))
    assert main(["team", "rename", "Alpha Studio"]) == 0
    assert "Alpha Studio" in capsys.readouterr().out


def test_monitors_and_jobs_belong_to_projects(monkeypatch, capsys):
    seen = []
    monitors = [
        {"id": "m1aaaaaaaa", "name": "site", "url": "https://a.test", "status": "up", "project": "shop"},
        {"id": "m2bbbbbbbb", "name": "old", "url": "https://b.test", "status": "down", "project": ""},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.url.path.endswith("/move"):
            return httpx.Response(200, json={"id": "m2bbbbbbbb", "name": "old"})
        if request.method == "GET":
            return httpx.Response(200, json=monitors)
        return httpx.Response(200, json={"id": "x1", "name": "nightly", "cron": "0 3 * * *"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))

    assert main(["monitors", "list", "--project", "-"]) == 0
    out = capsys.readouterr().out
    assert "old" in out and "site" not in out
    assert main(["monitors", "list"]) == 0
    assert "project shop" in capsys.readouterr().out

    assert main(["monitors", "create", "site", "https://a.test", "--project", "shop"]) == 0
    assert seen[-1] == ("POST", "/api/v1/account/monitors", {"name": "site", "url": "https://a.test", "project": "shop"})
    assert main(["monitors", "move", "m2bbbbbbbb", "--project", "shop"]) == 0
    assert seen[-1][:2] == ("POST", "/api/v1/console/projects/shop/uptime/m2bbbbbbbb/move")
    assert "monitor 'old' is now in shop" in capsys.readouterr().out

    assert main(["jobs", "create", "nightly", "0 3 * * *", "https://a.test/n", "--project", "shop"]) == 0
    assert seen[-1][2] == {"name": "nightly", "cron": "0 3 * * *", "url": "https://a.test/n", "method": "GET", "project": "shop"}
    assert main(["jobs", "move", "j1", "--project", "shop"]) == 0
    assert seen[-1][:2] == ("POST", "/api/v1/console/projects/shop/cron-jobs/j1/move")


def test_cloudflare_zones_show_plan_and_services(monkeypatch, capsys):
    answer = {"configured": True, "can_buy": False, "zones": [
        {"id": "z1", "name": "shop.example", "plan": "Pro Plan", "price": 20, "currency": "USD",
         "frequency": "monthly", "services": ["argo"]},
        {"id": "z2", "name": "blog.example", "plan": "", "price": 0, "currency": "", "frequency": "",
         "services": []},
    ]}

    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/api/v1/cloudflare/zones")
        return httpx.Response(200, json=answer)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["cloudflare", "zones"]) == 0
    out = capsys.readouterr().out
    assert "shop.example" in out and "Pro Plan, 20 USD monthly" in out and "argo" in out
    assert "blog.example" in out and "free plan" in out
    assert "plans can't be bought here" in out


def test_buckets_and_ai_keys_belong_to_projects(monkeypatch, capsys):
    seen = []
    buckets = [
        {"name": "acme-assets", "display_name": "Assets", "endpoint": "https://r2.test", "project": "shop"},
        {"name": "acme-old", "display_name": "Old", "endpoint": "https://r2.test", "project": ""},
    ]
    keys = [
        {"hash": "h1", "label": "Chat", "limit": 20, "usage": 6.4, "disabled": False, "project": "shop"},
        {"hash": "h2", "label": "Old key", "limit": None, "usage": 0, "disabled": False, "project": ""},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        path = request.url.path
        if path.endswith("/move"):
            name = "Old" if "/storage/" in path else "Old key"
            return httpx.Response(200, json={"name": "acme-old", "label": name, "hash": "h2"})
        if request.method == "GET":
            return httpx.Response(200, json=buckets if "storage" in path else keys)
        if "storage" in path:
            return httpx.Response(200, json={"name": "acme-new", "endpoint": "https://r2.test"})
        return httpx.Response(200, json={"key": "sk-x", "hash": "h3", "label": "New"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))

    assert main(["storage", "list", "--project", "-"]) == 0
    out = capsys.readouterr().out
    assert "acme-old" in out and "acme-assets" not in out
    assert main(["storage", "list"]) == 0
    assert "project shop" in capsys.readouterr().out
    assert main(["storage", "create", "new", "--project", "shop"]) == 0
    assert seen[-1] == ("POST", "/api/v1/storage/buckets", {"name": "new", "project": "shop"})
    assert main(["storage", "move", "acme-old", "--project", "shop"]) == 0
    assert seen[-1][:2] == ("POST", "/api/v1/console/projects/shop/storage/acme-old/move")
    assert "bucket 'Old' is now in shop" in capsys.readouterr().out

    assert main(["ai", "keys", "--project", "shop"]) == 0
    out = capsys.readouterr().out
    assert "Chat" in out and "Old key" not in out and "project shop" in out
    assert main(["ai", "provision", "New", "--limit", "5", "--project", "shop"]) == 0
    assert seen[-1] == ("POST", "/api/v1/ai/keys", {"label": "New", "limit": 5.0, "limit_reset": "monthly", "project": "shop"})
    assert main(["ai", "move", "h2", "--project", "shop"]) == 0
    assert seen[-1][:2] == ("POST", "/api/v1/console/projects/shop/ai-access/h2/move")
    assert "key 'Old key' is now in shop" in capsys.readouterr().out


def test_client_apps_logs_asks_only_for_what_was_given():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json={"logs": "hi"})

    make_client(handler).apps_logs("blog")
    make_client(handler).apps_logs("blog", lines=50, period="1h", times=True)
    path = "/api/v1/apps/blog/logs"
    assert asked == [(path, {}), (path, {"lines": "50", "period": "1h", "times": "true"})]


# ── AI apps ────────────────────────────────────────────────────────────────

_AI_APPS = {
    "address": "https://panel.test/mcp",
    "keys": [
        {"id": "k1", "name": "Claude", "changes": False, "prefix": "", "host": "claude.ai",
         "createdAt": "2026-12-01T10:00:00Z", "lastUsedAt": None, "expiresAt": "2027-03-01T10:00:00Z"},
        {"id": "k2", "name": "Claude Code", "changes": True, "prefix": "tetra_b2",
         "host": None, "createdAt": "2026-12-01T10:00:00Z", "lastUsedAt": "2026-12-20T10:00:00Z",
         "expiresAt": "2027-03-01T10:00:00Z"},
    ],
}


def _ai_apps(monkeypatch) -> list[tuple]:
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        asked.append((request.method, request.url.path.removeprefix("/api/v1"), body))
        if request.method == "POST":
            made = {**_AI_APPS["keys"][0], "address": _AI_APPS["address"], "secret": "tetra_once"}
            return httpx.Response(201, json=made)
        if request.method == "DELETE":
            return httpx.Response(200, json={"ok": True, "disconnected": 2})
        return httpx.Response(200, json=_AI_APPS)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return asked


def test_main_mcp_keys_lists_ai_apps(monkeypatch, capsys):
    _ai_apps(monkeypatch)
    assert main(["mcp", "keys"]) == 0
    out = capsys.readouterr().out
    assert "https://panel.test/mcp" in out
    assert "only looks" in out and "may change" in out and "never used" in out
    assert "claude.ai, never used" in out and "None" not in out


def test_main_mcp_connect_shows_the_key_once(monkeypatch, capsys):
    asked = _ai_apps(monkeypatch)
    assert main(["mcp", "connect", "Claude"]) == 0
    assert asked == [("POST", "/console/ai-apps", {"name": "Claude", "changes": False, "days": 90})]
    out = capsys.readouterr().out
    assert "tetra_once" in out and "https://panel.test/mcp" in out
    assert main(["mcp", "connect", "Claude", "--allow-changes", "--days", "30"]) == 0
    assert asked[-1][2] == {"name": "Claude", "changes": True, "days": 30}


def test_main_mcp_disconnect_finds_the_ai_app_by_name(monkeypatch, capsys):
    asked = _ai_apps(monkeypatch)
    assert main(["mcp", "disconnect", "claude code"]) == 0
    assert asked[-1][:2] == ("DELETE", "/console/ai-apps/k2")
    assert main(["mcp", "disconnect", "Cursor"]) == 1
    assert "Cursor" in capsys.readouterr().err
    assert len(asked) == 3
    assert main(["mcp", "disconnect", "Claude"]) == 0
    assert asked[-1][:2] == ("DELETE", "/console/ai-apps/k1")


def test_main_team_disconnect_ai(monkeypatch, capsys):
    asked = _ai_apps(monkeypatch)
    assert main(["team", "disconnect-ai", "m1"]) == 0
    assert asked == [("DELETE", "/team/members/m1/ai-apps", None)]
    assert "2" in capsys.readouterr().out


def test_main_team_activity_names_the_ai_app(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        event = {"at": "2026-12-20T10:00:00Z", "actor": "a@b.test", "action": "app.restart",
                 "target": "x", "details": "", "through": "Claude Code"}
        return httpx.Response(200, json={"events": [event], "more": False})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["team", "activity"]) == 0
    assert "through Claude Code" in capsys.readouterr().out


def test_project_security_names_what_to_put_right(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/console/projects/shop/security"
        return httpx.Response(200, json={"checks": [
            {"id": "variables", "title": "Plain passwords", "text": "Save them again.", "state": "fix",
             "found": [{"name": "SMTP_PASSWORD", "detail": "in shop", "path": "/x"}]},
            {"id": "network", "title": "Own network", "text": "Good.", "state": "ok", "found": []},
        ]})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "security", "shop"]) == 0
    out = capsys.readouterr().out
    assert "- SMTP_PASSWORD in shop" in out
    assert out.index("Plain passwords") < out.index("Own network")


def test_project_show_lists_every_kind_of_service(monkeypatch, capsys):
    service = {"id": "1", "ref": "shop", "origin": None, "everRan": True}
    answers = {
        "": {"name": "Shop", "environment": {"kind": "production", "name": "Production"}, "services": [
            {**service, "kind": "database", "name": "data", "detail": "Postgres 17", "state": "stopped", "address": None},
            {**service, "kind": "app", "name": "shop", "detail": "App from Git", "state": "running",
             "address": "shop.example"},
        ]},
        "/dns": {"domains": [{"name": "shop.example", "kept": "elsewhere", "byHand": False}]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        part = request.url.path.removeprefix("/api/v1/console/projects/shop")
        if part == "/mail":
            return httpx.Response(503, json={"detail": "The mail server doesn't answer."})
        if part == "/storage":
            return httpx.Response(404, json={"detail": "plugin_disabled"})
        return httpx.Response(200, json=answers[part])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "show", "shop"]) == 0
    out = capsys.readouterr().out
    assert "shop  live  App from Git, shop.example" in out
    assert "data  stopped  Postgres 17" in out
    assert "shop.example  kept elsewhere" in out
    assert "can't be read right now" in out
    assert "File storage" not in out
    assert out.index("Apps") < out.index("Databases") < out.index("Mail") < out.index("DNS")


def _one_service(monkeypatch, **more) -> None:
    app = {"id": "1", "kind": "app", "name": "wiki", "ref": "wiki", "detail": "App from a template",
           "state": "running", "address": "wiki.example", "deploying": False, "liveSince": "2026-12-24T09:00:00Z"}
    detail = {"service": app, "partsNote": "", "live": {
        "message": "Dark mode", "commit": "4cc08e1fa", "branch": "main", "author": "Ada Lind",
        "liveAt": "2026-12-24T09:00:00Z"}, "parts": [
            {"name": "db", "image": "postgres:17", "state": "stopped"},
            {"name": "web", "image": "wiki:2", "state": "running"}], **more}
    database = {"id": "2", "kind": "database", "name": "data", "ref": "d1", "detail": "Postgres 17", "state": "running"}
    answers = {
        "/console/projects/shop": {"services": [app, database]},
        "/console/projects/shop/apps/wiki": detail,
        "/databases/d1": {
            "id": "d1", "name": "data", "engine_label": "PostgreSQL", "version": "17", "status": "running",
            "host": "data", "port": 5432, "backup_cron": "", "backup_keep": 7},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/api/v1/databases") or request.url.params["env"] == "staging"
        return httpx.Response(200, json=answers[request.url.path.removeprefix("/api/v1")])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))


def test_project_service_says_how_an_app_is_doing(monkeypatch, capsys):
    _one_service(monkeypatch)
    assert main(["project", "service", "shop", "wiki", "--env", "staging"]) == 0
    out = capsys.readouterr().out
    for line in ("App from a template", "wiki.example", "Dark mode (4cc08e1, main), since 2026-12-24 09:00 UTC, by Ada Lind",
                 "db  stopped  postgres:17", "web  running  wiki:2"):
        assert line in out


def test_project_service_says_what_it_cant_tell(monkeypatch, capsys):
    _one_service(monkeypatch, live=None, parts=[], partsNote="The server couldn't be asked for the parts just now.")
    assert main(["project", "service", "shop", "wiki", "--env", "staging"]) == 0
    out = capsys.readouterr().out
    assert "nothing yet" in out and "couldn't be asked for the parts" in out


def test_project_service_of_a_database_and_of_nothing(monkeypatch, capsys):
    _one_service(monkeypatch)
    assert main(["project", "service", "shop", "data", "--env", "staging"]) == 0
    assert "PostgreSQL 17" in capsys.readouterr().out
    assert main(["project", "service", "shop", "nope", "--env", "staging"]) == 1
    assert "No service 'nope' in shop/staging." in capsys.readouterr().err


def test_project_show_outside_production_has_no_mail(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/console/projects/shop"
        assert request.url.params["env"] == "staging"
        return httpx.Response(200, json={
            "name": "Shop", "environment": {"kind": "staging", "name": "Staging"}, "services": []})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "show", "shop", "--env", "staging"]) == 0
    assert "No apps or databases here yet." in capsys.readouterr().out


def _with_kept_data(monkeypatch) -> list[tuple[str, dict]]:
    deleted: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            deleted.append((request.url.path.removeprefix("/api/v1/console/projects/shop"), dict(request.url.params)))
            return httpx.Response(204)
        return httpx.Response(200, json={
            "name": "Shop", "environment": {"kind": "staging", "name": "Staging"}, "services": [],
            "keptData": [{"id": "k1", "name": "wiki", "removedAt": "2026-12-20T10:00:00Z"}]})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return deleted


def test_project_show_lists_kept_data(monkeypatch, capsys):
    _with_kept_data(monkeypatch)
    assert main(["project", "show", "shop", "--env", "staging"]) == 0
    out = capsys.readouterr().out
    assert "Removed, data kept" in out and "wiki  removed 2026-12-20" in out


def test_project_delete_data(monkeypatch, capsys):
    deleted = _with_kept_data(monkeypatch)
    assert main(["project", "delete-data", "shop", "wiki"]) == 1
    assert "can't be undone" in capsys.readouterr().out and deleted == []
    assert main(["project", "delete-data", "shop", "notes", "--yes"]) == 1
    assert "No data of a removed app called notes" in capsys.readouterr().err and deleted == []
    assert main(["project", "delete-data", "shop", "wiki", "--yes"]) == 0
    assert deleted == [("/kept-data/k1", {"confirm": "wiki"})]


def test_project_mail_lists_brings_in_and_takes_out(monkeypatch, capsys):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path.removeprefix('/api/v1/console/projects/shop')}")
        if request.method == "DELETE":
            return httpx.Response(204)
        domain = {"name": "shop.example", "active": True, "mailboxes": 2, "aliases": 1, "keptHere": True}
        return httpx.Response(200, json={"domains": [domain], "unlinked": [], "canSetUp": ["new.example"]})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "mail", "shop"]) == 0
    out = capsys.readouterr().out
    assert "shop.example  2 mailboxes, 1 aliases" in out
    assert "tetra mail domain add new.example --project shop" in out
    assert main(["project", "mail", "shop", "--add", "free.example"]) == 0
    assert main(["project", "mail", "shop", "--remove", "shop.example"]) == 0
    assert calls == ["GET /mail", "POST /mail/free.example/move", "DELETE /mail/shop.example"]


def test_project_dns_says_where_it_is_kept(monkeypatch, capsys):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.raw_path.decode().removeprefix('/api/v1/console/projects/shop')}")
        if request.method != "GET":
            return httpx.Response(204)
        return httpx.Response(200, json={
            "domains": [{"name": "shop.example", "kept": "cloudflare", "byHand": False}], "unlinked": ["spare.example"],
            "open": {"name": "shop.example", "kept": "cloudflare", "active": False,
                     "nameServers": ["ada.ns.example"], "nameServersNow": None},
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "dns", "shop", "--domain", "shop.example"]) == 0
    out = capsys.readouterr().out
    assert "at Cloudflare, managed here" in out and "now: no answer" in out
    assert "bought: ada.ns.example" in out and "In no project: spare.example" in out
    assert main(["project", "dns", "shop", "--add", "spare.example"]) == 0
    assert main(["project", "dns", "shop", "--remove", "spare.example"]) == 0
    assert calls == ["GET /dns?domain=shop.example", "POST /dns/spare.example/move", "DELETE /dns/spare.example"]


def test_project_storage_lists_buckets(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/console/projects/shop/storage"
        bucket = {"name": "acme-photos", "label": "photos", "endpoint": "https://r2.example"}
        return httpx.Response(200, json={"buckets": [bucket], "unlinked": [], "configured": True})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["project", "storage", "shop"]) == 0
    assert "photos  acme-photos  https://r2.example" in capsys.readouterr().out


# ── A team's plan ─────────────────────────────────────────────────────────


def _team_plan(monkeypatch, *args: str, status: int = 200, body: dict | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(status, json=body or {"slug": "acme", "plan_key": "pro"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda *a, **k: make_client(handler))
    return cli.main(["tenants", "plan", "acme", *args]), asked


def test_tenants_plan_changes_it(monkeypatch, capsys):
    code, asked = _team_plan(monkeypatch, "pro")
    assert code == 0
    assert asked == [
        ("PUT", "/api/v1/tenants/acme/plan", {"plan_key": "pro", "even_if_over": False})
    ]
    assert "acme is on the plan pro" in capsys.readouterr().out


def test_tenants_plan_says_how_to_go_over(monkeypatch, capsys):
    code, _ = _team_plan(
        monkeypatch, "small", status=409, body={"detail": "Acme has more than Small allows."}
    )
    said = "".join(capsys.readouterr())
    assert code == 1
    assert "Acme has more than Small allows. To change it anyway, add --even-if-over." in said

    _, asked = _team_plan(monkeypatch, "small", "--even-if-over")
    assert asked[0][2]["even_if_over"] is True


def _backups_panel(monkeypatch, sent):
    last = {
        "id": "b1234567-x", "app": "shop", "item": "files:u", "label": "Files", "status": "ok", "error": "",
        "note": "", "size_bytes": 2048, "here": True, "away": False, "away_status": "error",
        "away_error": "No answer.", "suspicious": False, "restore_error": "",
        "created_at": "2026-12-24T03:00:00Z",
    }
    plan = {"time": "03:00", "days_here": 3, "days_away": 30, "paused_apps": ["blog"]}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if request.method != "GET":
            sent.append((request.method, path, json.loads(request.content)))
        if path == "/teams":
            return httpx.Response(200, json={"teams": [{"id": "t1", "slug": "acme", "name": "Acme"}]})
        if path.endswith("/environments"):
            return httpx.Response(200, json=[{"id": "env-1", "slug": "production"}])
        if path == "/backups/history":
            return httpx.Response(200, json=[last])
        if path == "/backups/plan":
            return httpx.Response(200, json=json.loads(request.content))
        if path == "/backups" and request.method == "POST":
            return httpx.Response(202, json=[last, last])
        if path == "/backups":
            assert request.url.params["environment_id"] == "env-1"
            items = [{"key": "files:u", "kind": "files", "label": "Files", "last": last},
                     {"key": "database:db", "kind": "postgres", "label": "PostgreSQL", "last": None}]
            return httpx.Response(200, json={
                "plan": plan, "apps": [{"app": "shop", "name": "shop", "paused": False, "items": items}]})
        return httpx.Response(202, json=last)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("tetra_cli.panel.default_team", lambda client, team: "t1")


def test_backup_list_now_and_schedule(monkeypatch, capsys):
    sent = []
    _backups_panel(monkeypatch, sent)
    assert main(["backup", "list", "shop"]) == 0
    out = capsys.readouterr().out
    assert "b1234567" in out and "failed, trying again" in out and "not backed up yet" in out
    assert main(["backup", "now", "shop", "--days", "90"]) == 0
    assert main(["backup", "schedule", "shop"]) == 0
    assert "every day at 03:00 UTC" in capsys.readouterr().out
    assert main(["backup", "schedule", "shop", "--time", "04:00", "--pause", "shop", "--no-pause", "blog"]) == 0
    assert sent == [
        ("POST", "/backups", {"days_away": 90}),
        ("PUT", "/backups/plan",
         {"time": "04:00", "days_here": 3, "days_away": 30, "paused_apps": ["shop"]}),
    ]


def test_backup_restore_needs_the_name_of_the_app(monkeypatch, capsys):
    sent = []
    _backups_panel(monkeypatch, sent)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    # --yes skips the question, not the name.
    assert main(["backup", "restore", "shop", "b12", "--yes"]) == 1
    assert "--app shop" in capsys.readouterr().err
    assert main(["backup", "restore", "shop", "b12", "--app", "shp", "--yes"]) == 1
    assert main(["backup", "restore", "shop", "b12", "--app", "shop"]) == 1
    assert main(["backup", "restore", "shop", "zzz", "--app", "shop", "--yes"]) == 1
    assert sent == []
    assert main(["backup", "restore", "shop", "b12", "--app", "shop", "--yes"]) == 0
    assert sent == [("POST", "/backups/b1234567-x/restore", {"confirm": "shop"})]


def test_backup_status_for_platform_admins(monkeypatch, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/admin/backups"
        return httpx.Response(200, json={
            "recovery_key_confirmed_at": None, "panel": [], "free_bytes": 1024**3,
            "storage": {"connected": False, "bucket": "", "protected": False, "problem": ""},
            "teams": [{"team": "Acme", "last_at": None, "failed": 2, "late": 0, "here_bytes": 10, "away_bytes": 0}],
            "mail": {"found": True, "problem": "", "every_hours": 6, "backups": [{
                "status": "ok", "created_at": "2026-12-24T09:00:00Z", "away": False, "away_status": "", "error": "",
            }]},
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["backup", "status"]) == 0
    out = capsys.readouterr().out
    assert "not confirmed yet" in out and "nothing is kept off the server" in out and "Acme" in out
    assert "The mail      ok, 2026-12-24 09:00 UTC, off the server: no, every 6 hours" in out


def _mail_backups(monkeypatch, *, password=""):
    held = {"id": "b1234567-x", "created_at": "2026-12-24T09:00:00Z", "messages": 1204, "bytes": 5 * 1024**2,
            "here": True, "away": False}
    came = {"id": "r1", "folder": "Restored 20 Dec", "status": "ok", "error": "", "messages": None,
            "backup_at": "2026-12-20T09:00:00Z"}
    return _mail_cli(monkeypatch, {
        "GET /api/v1/mail/mailboxes/ann@acme.example/backups": {
            "ready": True, "has_storage": False, "last_at": held["created_at"], "backups": [held],
            "restores": [came, {**came, "id": "r2", "backup_at": None}]},
        "GET /api/v1/mail/mailboxes/new@acme.example/backups": {
            "ready": True, "has_storage": False, "last_at": None, "backups": [], "restores": []},
        "GET /api/v1/mail/domains/acme.example/backups": {
            "ready": True, "has_storage": False, "last_at": held["created_at"],
            "deleted": [{"address": "gone@acme.example", "last_at": "2026-12-23T21:00:00Z"}]},
        "POST /api/v1/mail/mailboxes/ann@acme.example/restore": {
            "restore": {**came, "folder": "", "status": "waiting"}, "password": password,
            "note": "Its size is 1 GB now instead of 5 GB, as your plan has no more left."},
    })


def test_mail_backups_of_a_mailbox_and_of_deleted_ones(monkeypatch, capsys):
    _mail_backups(monkeypatch)
    assert main(["mail", "backups", "ann@acme.example"]) == 0
    out = capsys.readouterr().out
    assert "b1234567" in out and "1204" in out and "5.0 MB" in out
    assert "Restored 20 Dec" in out and "not known" in out
    assert "backup deleted" in out and "never" not in out
    assert main(["mail", "backups", "new@acme.example"]) == 0
    assert "isn't backed up yet" in capsys.readouterr().out
    assert main(["mail", "backups", "--deleted", "acme.example"]) == 0
    assert "gone@acme.example" in capsys.readouterr().out
    assert main(["mail", "backups"]) == 1


def test_mail_restore_asks_and_prints_a_new_password_once(monkeypatch, capsys):
    made = "abcd-efgh-jkmn-pqrs-tuvw"
    sent = _mail_backups(monkeypatch, password=made)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert main(["mail", "restore", "ann@acme.example", "--from", "b12"]) == 1
    assert main(["mail", "restore", "ann@acme.example", "--from", "zzz", "--yes"]) == 1
    assert not [call for call in sent if call[0].startswith("POST")]
    capsys.readouterr()
    assert main(["mail", "restore", "ann@acme.example", "--from", "b12", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "a new folder" in out and '""' not in out and out.count(made) == 1
    assert "1 GB now instead of 5 GB" in out
    assert sent[-1][2] == {"backup_id": "b1234567-x"}


def test_backup_mail_for_platform_admins(monkeypatch, capsys):
    last = {"status": "ok", "created_at": "2026-12-24T09:00:00Z", "away": True, "away_status": "ok", "error": ""}
    state = {"found": True, "problem": "", "every_hours": 24, "backups": [last]}
    sent = _mail_cli(monkeypatch, {
        "GET /api/v1/admin/backups": {"mail": state},
        "PUT /api/v1/admin/backups/mail": state,
        "POST /api/v1/admin/backups/mail": {**last, "status": "waiting"},
    })
    assert main(["backup", "mail"]) == 0
    assert "off the server: yes, once a day" in capsys.readouterr().out
    assert main(["backup", "mail", "--every", "24", "--now"]) == 0
    out = capsys.readouterr().out
    assert "saved: ok, 2026-12-24 09:00 UTC, off the server: yes, once a day" in out and "started" in out
    assert [call[0].split()[0] for call in sent] == ["GET", "PUT", "POST"]
    assert sent[1][2] == {"every_hours": 24}
    failed = {**last, "status": "error", "created_at": "2026-12-25T09:00:00Z", "error": "The disk is full."}
    state["backups"] = [failed, last]
    assert main(["backup", "mail"]) == 0
    assert "The disk is full., the last good one 2026-12-24 09:00 UTC" in capsys.readouterr().out
    state["found"] = False
    assert main(["backup", "mail", "--every", "24"]) == 0
    out = capsys.readouterr().out
    assert "Mailcow isn't on this server" in out and "the last good one 2026-12-24 09:00 UTC" in out


# ── signing in lasts ──────────────────────────────────────────────────────


@pytest.fixture
def panel(monkeypatch, tmp_path):
    """A panel that remembers what it was asked, and the settings folder of this computer."""
    monkeypatch.setenv("TETRA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("TETRA_API_URL", raising=False)
    monkeypatch.delenv("TETRA_TOKEN", raising=False)
    monkeypatch.setattr("socket.gethostname", lambda: "olive-laptop.local")

    class Panel:
        asked: list[tuple[str, str, str, dict]] = []
        keys = 0
        refuse_keys = 0
        refuse_revoke = 0
        folder = tmp_path

        def __call__(self, request: httpx.Request) -> httpx.Response:
            path = request.url.path.removeprefix("/api/v1")
            body = json.loads(request.content) if request.content else {}
            self.asked.append(
                (request.method, path, request.headers.get("authorization", ""), body)
            )
            if path == "/auth/login":
                return httpx.Response(200, json={"token": "short", "admin": {}})
            if path == "/account/tokens":
                if self.refuse_keys:
                    return httpx.Response(self.refuse_keys, json={"detail": "Not now."})
                self.keys += 1
                return httpx.Response(
                    201,
                    json={
                        "id": f"key-{self.keys}", "token": f"tetra_long{self.keys}",
                        "expires_at": "2027-03-24T10:00:00Z",
                    },
                )
            if path.startswith("/account/tokens/"):
                if self.refuse_revoke:
                    return httpx.Response(self.refuse_revoke, json={"detail": "Token not found."})
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(200, json={"email": "olive@acme.example"})

        def saved(self) -> dict:
            return json.loads((tmp_path / "config.json").read_text())

    here = Panel()
    here.asked = []
    real = TetraClient
    monkeypatch.setattr(
        "tetra_cli.panel.TetraClient",
        lambda url, token="": real(url, token, transport=httpx.MockTransport(here)),
    )
    return here


LOGIN = ["login", "--url", "http://panel.test", "--email", "olive@acme.example", "--password", "secretpass"]


def test_login_keeps_a_key_of_90_days(panel, capsys):
    assert main(LOGIN) == 0
    made = [a for a in panel.asked if a[1] == "/account/tokens"]
    assert made == [
        ("POST", "/account/tokens", "Bearer short", {"name": "tetra on olive-laptop", "expires_in_days": 90})
    ]
    assert panel.saved() == {"url": "http://panel.test", "token": "tetra_long1", "token_id": "key-1"}
    said = capsys.readouterr().out
    assert "24 March 2027" in said
    assert "tetra_long1" not in said and "secretpass" not in said
    assert (panel.folder / "config.json").stat().st_mode & 0o077 == 0


def _ended(panel) -> list[tuple[str, str]]:
    return [a[1:3] for a in panel.asked if a[0] == "DELETE"]


OLD_KEY = ("/account/tokens/key-1", "Bearer tetra_long1")


def test_a_new_login_ends_this_computers_old_key_with_that_key_itself(panel):
    """The new sign-in may be another person's, who can't end it."""
    main(LOGIN)
    assert main(LOGIN) == 0
    assert _ended(panel) == [OLD_KEY]
    assert panel.saved()["token"] == "tetra_long2"


def test_the_old_key_ends_even_when_the_new_login_gets_none(panel):
    main(LOGIN)
    panel.refuse_keys = 403
    assert main(LOGIN) == 0
    assert _ended(panel) == [OLD_KEY]


def test_an_old_key_that_is_already_gone_doesnt_stop_a_login(panel, capsys):
    main(LOGIN)
    panel.refuse_revoke = 401
    assert main(LOGIN) == 0
    assert "still works" not in capsys.readouterr().err


def test_a_login_says_when_the_old_key_could_not_be_ended(panel, capsys):
    main(LOGIN)
    panel.refuse_revoke = 503
    assert main(LOGIN) == 0
    err = capsys.readouterr().err
    assert "still works" in err and "API keys" in err and "tetra_" not in err
    assert panel.saved()["token"] == "tetra_long2"


def test_the_old_key_of_another_panel_ends_there(panel, monkeypatch):
    main(LOGIN)
    asked = []
    known = cli_panel.TetraClient
    monkeypatch.setattr(
        "tetra_cli.panel.TetraClient", lambda url, token="": asked.append((url, token)) or known(url, token)
    )
    main(["login", "--url", "https://other.test", *LOGIN[3:]])
    assert asked[-1] == (LOGIN[2].rstrip("/"), "tetra_long1")
    assert _ended(panel) == [OLD_KEY]


def test_login_works_for_12_hours_when_no_key_can_be_made(panel, capsys):
    panel.refuse_keys = 403
    assert main(LOGIN) == 0
    assert panel.saved() == {"url": "http://panel.test", "token": "short"}
    assert "a few hours" in capsys.readouterr().out


def test_logout_ends_the_key_and_forgets_it(panel, capsys):
    main(LOGIN)
    assert main(["logout"]) == 0
    assert panel.asked[-1][:3] == ("DELETE", "/account/tokens/key-1", "Bearer tetra_long1")
    assert panel.saved() == {"url": "http://panel.test", "token": ""}
    assert main(["whoami"]) == 1
    assert "tetra login" in capsys.readouterr().err


def test_logout_ends_the_saved_key_not_the_one_in_the_environment(panel, monkeypatch):
    main(LOGIN)
    monkeypatch.setenv("TETRA_TOKEN", "tetra_of_ci")
    main(["logout"])
    assert panel.asked[-1][:3] == ("DELETE", "/account/tokens/key-1", "Bearer tetra_long1")


def test_logout_says_when_the_key_could_not_be_ended(panel, capsys):
    main(LOGIN)
    panel.refuse_revoke = 503
    assert main(["logout"]) == 1
    assert "API keys" in capsys.readouterr().err
    assert panel.saved()["token"] == ""


def test_a_login_that_ran_out_says_what_to_do(monkeypatch, capsys):
    refused = lambda request: httpx.Response(401, json={"detail": "Invalid session token."})  # noqa: E731
    monkeypatch.setattr("tetra_cli.panel.client", lambda *a, **k: make_client(refused))
    assert main(["whoami"]) == 1
    said = capsys.readouterr().err
    assert "Your sign-in has run out or was ended. Run `tetra login`." in said


def test_a_wrong_password_isnt_called_a_sign_in_that_ran_out(monkeypatch, capsys):
    refused = lambda request: httpx.Response(401, json={"detail": "Wrong email or password."})  # noqa: E731
    monkeypatch.setattr("tetra_cli.panel.client", lambda *a, **k: make_client(refused))
    main(["whoami"])
    assert "Wrong email or password." in capsys.readouterr().err


def test_the_key_of_a_login_works_on_the_real_panel(panel, client, monkeypatch):
    def through(request: httpx.Request) -> httpx.Response:
        answer = client.request(
            request.method, request.url.path, content=request.content, headers=dict(request.headers)
        )
        return httpx.Response(answer.status_code, content=answer.content)

    real = TetraClient
    monkeypatch.setattr(
        "tetra_cli.panel.TetraClient",
        lambda url, token="": real(url, token, transport=httpx.MockTransport(through)),
    )
    login = ["login", "--url", "http://testserver", "--email", os.environ["ADMIN_BOOTSTRAP_EMAIL"],
             "--password", os.environ["ADMIN_BOOTSTRAP_PASSWORD"]]
    assert main(login) == 0
    old = panel.saved()["token"]
    assert main(login) == 0
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    key = panel.saved()["token"]
    assert key.startswith("tetra_") and main(["whoami"]) == 0
    assert main(["logout"]) == 0
    again = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {key}"})
    assert again.status_code == 401


def test_logout_without_a_network_still_signs_out_here(panel, capsys, monkeypatch):
    main(LOGIN)

    def nobody(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr("tetra_cli.panel.TetraClient", lambda url, token="": make_client(nobody, token))
    assert main(["logout"]) == 1
    assert "still works" in capsys.readouterr().err
    assert panel.saved()["token"] == ""


def test_a_panel_that_cant_be_reached_is_said_in_a_line(monkeypatch, capsys):
    def nobody(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr("tetra_cli.panel.client", lambda *a, **k: make_client(nobody))
    assert main(["whoami"]) == 1
    assert "the panel can't be reached" in capsys.readouterr().err


def test_project_map_prints_cards_and_arrows(monkeypatch, capsys):
    def service(n: int, name: str, kind: str, **more) -> dict:
        return {"id": f"s{n}", "name": name, "kind": kind, "detail": "", "state": "running", "everRan": True,
                "deploying": False, "crashing": False, **more}

    def answer(request):
        assert request.url.params["env"] == "staging"
        if request.url.path == "/api/v1/console/projects/shop/map":
            return httpx.Response(200, json={
                "problems": [{"service": "s1", "what": "Build failed", "deployment": "d1"}],
                "data": [{"service": "s1", "names": ["uploads"]}], "dataNote": "",
                "arrows": [{"source": "s1", "target": "s2", "variables": ["DATABASE_URL"]}],
                "places": [{"card": "service:s1", "x": 1, "y": 2}],
            })
        assert request.url.path == "/api/v1/console/projects/shop"
        return httpx.Response(200, json={"services": [
            service(1, "website", "app"), service(2, "main-db", "database", detail="Postgres 17"),
            service(3, "worker", "app", crashing=True, state="stopped"),
        ]})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(answer))
    assert main(["project", "map", "shop", "--env", "staging"]) == 0
    assert capsys.readouterr().out == (
        "website  app, live\n"
        "    problem: Build failed\n"
        "    data: uploads\n"
        "    uses main-db (DATABASE_URL)\n"
        "main-db  Postgres 17, running\n"
        "worker  app, keeps crashing\n"
    )


# ── ids as the lists show them ────────────────────────────────────────────

_ID = "ca7a7494-0b1e-4c55-9d5e-3f1d6b2a8c01"
_ROW = {"id": _ID, "name": "nightly", "email": "a@x.test", "project": "shop", "hostname": "a.test"}
_OTHER = {**_ROW, "id": "0f3c21aa-7d42-4b0a-8f1e-5a9c0e7b6d02"}
_ID_LISTS = {
    "/jobs": [_OTHER, _ROW],
    "/team": {"members": [_OTHER, _ROW], "invites": [_OTHER, _ROW]},
    "/account/tokens": [_OTHER, _ROW],
    "/account/notifications": [_OTHER, _ROW],
    "/account/monitors": [_OTHER, _ROW],
    "/deploys": [_OTHER, _ROW],
    "/deploy-hooks": [_OTHER, _ROW],
    "/previews": [_OTHER, _ROW],
    "/importers/runs": [_OTHER, _ROW],
    "/domains": [_OTHER, _ROW],
    "/dns": {"zones": [], "records": [{**_ROW, "id": _ID.replace("-", ""), "type": "A"}]},
    "/teams": [{"id": "t1", "slug": "acme", "name": "Acme"}],
    "/teams/acme/apps": [
        {**row, "project": {"slug": "shop"}, "environment": {"slug": "production"}} for row in (_OTHER, _ROW)
    ],
}


def _id_panel(monkeypatch, lists=_ID_LISTS) -> list[tuple[str, str]]:
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if request.method == "GET" and path in lists:
            return httpx.Response(200, json=lists[path])
        asked.append((request.method, path))
        row = _ID_LISTS["/teams/acme/apps"][1] if path.startswith("/teams") else _ROW
        return httpx.Response(200, json={**row, "ok": True, "deployment_id": "d-1"})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return asked


@pytest.mark.parametrize(("listing", "command", "call"), [
    ("jobs list", "jobs rm ID", "DELETE /jobs/ID"),
    ("jobs list", "jobs move ID --project shop", "POST /console/projects/shop/cron-jobs/ID/move"),
    ("team list", "team revoke ID", "DELETE /team/invites/ID"),
    ("team list", "team role ID member", "POST /team/members/ID/role"),
    ("team list", "team remove ID", "DELETE /team/members/ID"),
    ("team list", "team disconnect-ai ID", "DELETE /team/members/ID/ai-apps"),
    ("tokens list", "tokens revoke ID", "DELETE /account/tokens/ID"),
    ("notifications list", "notifications rm ID", "DELETE /account/notifications/ID"),
    ("notifications list", "notifications test ID", "POST /account/notifications/ID/test"),
    ("monitors list", "monitors rm ID", "DELETE /account/monitors/ID"),
    ("monitors list", "monitors check ID", "POST /account/monitors/ID/check"),
    ("monitors list", "monitors move ID --project shop", "POST /console/projects/shop/uptime/ID/move"),
    ("deploys list", "deploys rollback ID", "POST /deploys/ID/rollback"),
    ("deploys list", "deploys cancel ID", "POST /deploys/ID/cancel"),
    ("deploys list", "ai explain ID", "GET /deploys/ID/explain"),
    ("deploys hook list", "deploys hook rm ID", "DELETE /deploy-hooks/ID"),
    ("previews list", "previews rm ID", "DELETE /previews/ID"),
    ("import list", "import show ID", "GET /importers/runs/ID"),
    ("import list", "import stage ID", "POST /importers/runs/ID/stage"),
    ("import list", "import cutover ID --yes", "POST /importers/runs/ID/cutover"),
    ("services", "workspace move ID e1", "POST /teams/acme/apps/ID/move"),
    ("dns records z1", "dns rm z1 ID", "DELETE /dns/zones/z1/records/ID"),
])
def test_an_id_works_as_its_list_shows_it(monkeypatch, capsys, listing, command, call):
    asked = _id_panel(monkeypatch)
    assert main(listing.split()) == 0
    shown = next(word for word in capsys.readouterr().out.split() if word.startswith("ca7a7494"))
    main([shown if word == "ID" else word for word in command.split()])
    whole = _ID.replace("-", "") if listing == "dns records z1" else _ID
    assert asked == [tuple(call.replace("ID", whole).split(" "))]


def test_the_start_of_two_ids_is_refused(monkeypatch, capsys):
    rows = [_ROW, {**_ROW, "id": _ID[:-1] + "2"}]
    asked = _id_panel(monkeypatch, {"/jobs": rows, "/domains": rows})
    for command in (["jobs", "rm", _ID[:8]], ["domains", "rm", _ID[:8]]):
        assert main(command) == 1
        assert "more than one" in capsys.readouterr().err
    assert asked == []
    assert main(["jobs", "rm", _ID]) == 0
    assert asked == [("DELETE", f"/jobs/{_ID}")]


def test_the_start_of_two_backup_ids_is_refused(monkeypatch, capsys):
    rows = [{**_BACKUP, "id": _ID}, {**_BACKUP, "id": _ID[:-1] + "2"}]
    asked = _id_panel(monkeypatch, {"/databases": [_DB], "/databases/db-1/backups": rows})
    assert main(["db", "restore", "blog-db", _ID[:8], "--yes"]) == 1
    assert "more than one" in capsys.readouterr().err
    assert asked == []


def test_the_start_of_no_id_is_refused(monkeypatch, capsys):
    asked = _id_panel(monkeypatch)
    assert main(["jobs", "rm", "ffffffff"]) == 1
    assert "no job ffffffff" in capsys.readouterr().err
    assert asked == []


# ── DNS ───────────────────────────────────────────────────────────────────


def _dns_panel(monkeypatch, *, records=(), status="connected", detail="1 DNS zones") -> list:
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            asked.append((request.method, request.url.path.removeprefix("/api/v1"), json.loads(request.content)))
            return httpx.Response(200, json={"message": "saved"})
        return httpx.Response(200, json={
            "providers": [{"name": "Cloudflare", "status": status, "detail": detail}],
            "selected_zone": "z1", "zones": [], "records": list(records),
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return asked


@pytest.mark.parametrize("command", [["dns", "zones"], ["dns", "records", "z1"]])
def test_dns_says_when_cloudflare_cannot_be_asked(monkeypatch, capsys, command):
    _dns_panel(monkeypatch, status="degraded", detail="Cloudflare: Invalid API token")
    assert main(command) == 1
    shown = capsys.readouterr()
    assert "Invalid API token" in shown.err and "(none)" not in shown.out
    _dns_panel(monkeypatch, status="not_configured", detail="Token missing")
    assert main(command) == 0
    shown = capsys.readouterr()
    assert "Cloudflare: Token missing" in shown.err and "(none)" not in shown.out


_PROXIED = {"id": "r1", "type": "A", "name": "app.acme.test", "content": "192.0.2.1", "ttl": 300,
            "proxied": True, "priority": None, "use": None}
_MX = {**_PROXIED, "id": "r2", "type": "MX", "name": "acme.test", "content": "mx1.test", "proxied": None, "priority": 5}
_SRV = {**_MX, "id": "r3", "type": "SRV", "name": "_sip._tcp.acme.test", "content": "5 5060 sip.test"}


def _seen(record: dict) -> dict:
    return {k: v for k, v in record.items() if k not in {"id", "use"}}


@pytest.mark.parametrize(("command", "sent"), [
    ("r1 A app 192.0.2.9", {"ttl": 300, "proxied": True}),
    ("r1 A app 192.0.2.9 --no-proxied --ttl 60", {"ttl": 60, "proxied": False}),
    ("r1 TXT app hello", {"ttl": 300, "proxied": False}),
    ("r1 MX app mx1.test", {"ttl": 300, "proxied": False, "priority": 10}),
    ("r2 MX acme.test mx2.test", {"ttl": 300, "proxied": False, "priority": 5}),
    ("r2 MX acme.test mx2.test --priority 20", {"ttl": 300, "proxied": False, "priority": 20}),
])
def test_dns_edit_keeps_what_was_not_given(monkeypatch, command, sent):
    asked = _dns_panel(monkeypatch, records=[_PROXIED, _MX])
    assert main(["dns", "edit", "z1", *command.split()]) == 0
    record, kind, name, content = command.split()[:4]
    was = _seen(_PROXIED if record == "r1" else _MX)
    assert asked == [("PUT", f"/dns/zones/z1/records/{record}",
                      {"type": kind, "name": name, "content": content, **sent, "was": was})]


def test_dns_edit_takes_the_priority_written_in_an_srv_record(monkeypatch):
    asked = _dns_panel(monkeypatch, records=[_SRV])
    assert main(["dns", "edit", "z1", "r3", "SRV", "_sip._tcp", "5 5061 sip.test"]) == 0
    assert asked.pop()[2]["priority"] == 5
    assert main(["dns", "edit", "z1", "r3", "SRV", "_sip._tcp", "20 5 5061 sip.test"]) == 0
    assert "priority" not in asked.pop()[2]


def test_dns_edit_refuses_a_record_that_is_not_there(monkeypatch, capsys):
    asked = _dns_panel(monkeypatch, records=[_MX])
    assert main(["dns", "edit", "z1", "r1", "A", "app", "192.0.2.9"]) == 1
    assert "no record r1" in capsys.readouterr().err
    _dns_panel(monkeypatch, status="degraded", detail="Cloudflare is down")
    assert main(["dns", "edit", "z1", "r1", "A", "app", "192.0.2.9"]) == 1
    assert "Cloudflare is down" in capsys.readouterr().err
    assert asked == []


@pytest.mark.parametrize(("command", "priority"), [
    ("MX acme.test mx1.test --priority 5", 5), ("MX acme.test mx1.test", 10), ("A app 192.0.2.1", None),
])
def test_dns_add_sends_a_priority(monkeypatch, command, priority):
    asked = _dns_panel(monkeypatch)
    assert main(["dns", "add", "z1", *command.split()]) == 0
    assert asked[0][2].get("priority") == priority


# ── answers that aren't what was asked for ────────────────────────────────


def test_login_at_an_address_that_moved_says_the_right_one(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TETRA_CONFIG_DIR", str(tmp_path))
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(308, headers={"Location": "https://panel.test/api/v1/auth/login"})

    monkeypatch.setattr(
        "tetra_cli.panel.TetraClient", lambda url, token="": TetraClient(url, token, transport=httpx.MockTransport(handler))
    )
    assert main(["login", "--url", "http://panel.test", "--email", "a@b.c", "--password", "secretpass"]) == 1
    said = capsys.readouterr().err
    assert "https://panel.test " in said and "--url" in said and "/api/v1" not in said
    # Never followed: it could lead to another host, and the password would go along.
    assert asked == ["http://panel.test/api/v1/auth/login"]


@pytest.mark.parametrize("location", ["", "/login"])
def test_a_redirect_to_nowhere_in_particular_is_refused_too(location):
    client = make_client(lambda request: httpx.Response(302, headers={"Location": location} if location else {}))
    with pytest.raises(TetraError, match="(?i)address"):
        client.me()


def test_what_is_wrong_with_a_request_is_said_in_words():
    wrong = [
        {"type": "missing", "loc": ["body", "cpu_millicores"], "msg": "Field required", "input": {}},
        {"type": "less_than_equal", "loc": ["query", "limit"], "msg": "Input should be less than or equal to 1000"},
    ]
    client = make_client(lambda request: httpx.Response(422, json={"detail": wrong}))
    with pytest.raises(TetraError) as caught:
        client.me()
    assert str(caught.value) == (
        "cpu_millicores: Field required; limit: Input should be less than or equal to 1000"
    )


@pytest.mark.parametrize("missing", ["--cpu-millicores", "--mem-mb", "--disk-mb"])
def test_plans_create_asks_for_all_it_needs(missing, capsys):
    given = ["plans", "create", "k1", "n", "--price-cents", "0", "--max-apps", "1", "--max-domains", "1"]
    for option in ("--cpu-millicores", "--mem-mb", "--disk-mb"):
        if option != missing:
            given += [option, "1"]
    with pytest.raises(SystemExit):
        build_parser().parse_args(given)
    assert missing in capsys.readouterr().err
    assert build_parser().parse_args(["plans", "edit", "p1", "--name", "n"]).mem_mb is None


MAIL_SETUP = {
    "host": "smtp.host.test", "port": 587, "security": "starttls", "username": "no-reply@host.test",
    "has_password": True, "password_readable": True, "from_address": "no-reply@host.test", "from_name": "Panel",
    "reply_to": "", "enabled": True, "console_url": "https://console.test", "ready": True,
}


def test_panel_mail_show(monkeypatch, capsys):
    asked = []
    _accounts_answer(monkeypatch, MAIL_SETUP, asked)
    assert main(["panel-mail", "show"]) == 0
    assert asked == [("GET", "/api/v1/admin/mail", None)]
    out = capsys.readouterr().out
    for text in ("smtp.host.test", "587", "starttls", "no-reply@host.test", "a password is kept", "Sending is on"):
        assert text in out, text


def test_panel_mail_show_says_what_is_missing(monkeypatch, capsys):
    _accounts_answer(monkeypatch, {**MAIL_SETUP, "password_readable": False, "console_url": "", "ready": False}, [])
    assert main(["panel-mail", "show"]) == 0
    out = capsys.readouterr().out
    assert "The password can't be read any more. Type it again" in out
    assert "CONSOLE_URL" in out and "Sending is on" not in out


def test_panel_mail_set_asks_for_the_password_on_the_terminal(monkeypatch, capsys):
    asked = []
    _accounts_answer(monkeypatch, MAIL_SETUP, asked)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "typed-s3cret")
    assert main(["panel-mail", "set", "--host", "smtp2.host.test", "--port", "465", "--security", "tls",
                 "--password", "--on"]) == 0
    assert asked[0] == ("GET", "/api/v1/admin/mail", None)
    method, path, body = asked[1]
    assert (method, path) == ("PUT", "/api/v1/admin/mail")
    assert body == {
        "host": "smtp2.host.test", "port": 465, "security": "tls", "username": "no-reply@host.test",
        "password": "typed-s3cret", "from_address": "no-reply@host.test", "from_name": "Panel", "reply_to": "",
        "enabled": True,
    }
    assert "typed-s3cret" not in capsys.readouterr().out


def test_panel_mail_set_keeps_the_password_when_it_isnt_asked_for(monkeypatch):
    asked = []
    _accounts_answer(monkeypatch, MAIL_SETUP, asked)
    assert main(["panel-mail", "set", "--off"]) == 0
    assert asked[1][2]["password"] == "" and asked[1][2]["enabled"] is False


def test_the_smtp_password_is_never_an_argument():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["panel-mail", "set", "--password", "typed-s3cret"])


def test_panel_mail_test(monkeypatch, capsys):
    asked = []
    _accounts_answer(monkeypatch, {"sent": False, "answer": "535 authentication failed"}, asked)
    assert main(["panel-mail", "test"]) == 1
    assert asked == [("POST", "/api/v1/admin/mail/test", None)]
    assert "535 authentication failed" in capsys.readouterr().err
    _accounts_answer(monkeypatch, {"sent": True, "answer": "Sent"}, [])
    assert main(["panel-mail", "test"]) == 0


def test_panel_mail_log(monkeypatch, capsys):
    asked = []
    message = {
        "id": "m1", "created_at": "2026-12-27T10:00:00Z", "to_address": "ann@example.com", "kind": "invite",
        "status": "failed", "tries": 4, "last_error": "550 no such user",
    }
    _accounts_answer(monkeypatch, {"messages": [message]}, asked)
    assert main(["panel-mail", "log"]) == 0
    assert asked == [("GET", "/api/v1/admin/mail/messages", None)]
    out = capsys.readouterr().out
    for text in ("ann@example.com", "invite", "failed", "550 no such user", "2026-12-27 10:00"):
        assert text in out, text


def test_a_wrong_password_at_login_says_how_to_get_a_new_one(monkeypatch, capsys):
    refused = httpx.MockTransport(lambda request: httpx.Response(401, json={"detail": "Invalid credentials."}))
    real = TetraClient
    monkeypatch.setattr("tetra_cli.panel.TetraClient", lambda url, token="": real(url, token, transport=refused))
    assert main(LOGIN) != 0
    said = capsys.readouterr().err
    assert "Invalid credentials." in said and "Forgot your password" in said


# ── Deploy keys of private repositories ────────────────────────────────────

_KEY = {
    "repository": "github.com/acme/shop", "address": "git@github.com:acme/shop.git",
    "add_url": "https://github.com/acme/shop/settings/keys/new", "in_use": None,
    "waiting": {"public_key": "ssh-ed25519 AAAA tetra github.com/acme/shop", "fingerprint": "SHA256:new",
                "made_at": "2026-12-27T10:00:00Z", "checked_at": None},
    "host_fingerprint": "", "offered_host_fingerprint": "",
}


def _keys_panel(monkeypatch, check=None, key=None):
    calls: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.raw_path.decode().removeprefix("/api/v1"), body))
        if request.url.path.endswith("/check"):
            return httpx.Response(200, json=check)
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(201 if request.method == "POST" else 200, json=key or _KEY)

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    return calls


def test_key_make_prints_the_public_half_and_where_it_goes(monkeypatch, capsys):
    calls = _keys_panel(monkeypatch)
    assert main(["deploys", "key", "make", "https://github.com/acme/shop"]) == 0
    assert calls == [("POST", "/repositories/key", {"repository": "https://github.com/acme/shop"})]
    out = capsys.readouterr().out
    assert "\nssh-ed25519 AAAA tetra github.com/acme/shop\n" in out
    assert "https://github.com/acme/shop/settings/keys/new" in out
    assert "Leave write access off" in out and "tetra deploys key check https://github.com/acme/shop" in out


def test_key_show(monkeypatch, capsys):
    in_use = {**_KEY["waiting"], "fingerprint": "SHA256:old", "checked_at": "2026-12-20T10:00:00Z"}
    calls = _keys_panel(monkeypatch, key={**_KEY, "in_use": in_use})
    assert main(["deploys", "key", "show", "git@github.com:acme/shop.git"]) == 0
    assert calls == [("GET", "/repositories/key?repository=git%40github.com%3Aacme%2Fshop.git", None)]
    out = capsys.readouterr().out
    assert "SHA256:old" in out and "SHA256:new" in out and "waits" in out


def test_key_show_without_a_key(monkeypatch, capsys):
    _keys_panel(monkeypatch, key={**_KEY, "waiting": None})
    assert main(["deploys", "key", "show", "github.com/acme/shop"]) == 0
    assert "no key" in capsys.readouterr().out


def test_key_check(monkeypatch, capsys):
    _keys_panel(monkeypatch, check={"readable": True, "reason": "", "message": "The panel can read it.", "key": _KEY})
    assert main(["deploys", "key", "check", "github.com/acme/shop"]) == 0
    assert "The panel can read it." in capsys.readouterr().out


def test_key_check_warns_when_only_the_old_key_works(monkeypatch, capsys):
    message = "The panel can read it with the old key. The Git host doesn't know the new one yet."
    _keys_panel(monkeypatch, check={"readable": True, "reason": "old_key", "message": message, "key": _KEY})
    assert main(["deploys", "key", "check", "github.com/acme/shop"]) == 0
    out = capsys.readouterr().out
    assert f"! {message}" in out and "✓" not in out and "Keep the old one at the Git host" in out


def test_key_check_warns_when_only_anybody_can_read_it(monkeypatch, capsys):
    message = "The panel can read it, as anybody can. The Git host doesn't know the new key yet."
    _keys_panel(monkeypatch, check={"readable": True, "reason": "public", "message": message, "key": _KEY})
    assert main(["deploys", "key", "check", "github.com/acme/shop"]) == 0
    out = capsys.readouterr().out
    assert f"! {message}" in out and "✓" not in out and "Keep the old one" not in out


def test_key_make_promises_nothing_about_the_old_key(monkeypatch, capsys):
    """It may be the one that can't be read any more."""
    _keys_panel(monkeypatch, key={**_KEY, "in_use": _KEY["waiting"]})
    assert main(["deploys", "key", "make", "github.com/acme/shop"]) == 0
    assert "It takes the old one's place when a check passes with it." in capsys.readouterr().out


def test_key_check_of_a_key_that_is_lost_leads_to_a_new_one(monkeypatch, capsys):
    key = {**_KEY, "in_use": _KEY["waiting"], "waiting": None}
    _keys_panel(monkeypatch, check={
        "readable": False, "reason": "key_lost", "message": "The key can't be read any more. Make a new one.", "key": key,
    })
    assert main(["deploys", "key", "check", "github.com/acme/shop"]) == 1
    assert "tetra deploys key make github.com/acme/shop" in capsys.readouterr().err


def test_key_check_exits_1_when_it_cant_be_read(monkeypatch, capsys):
    calls = _keys_panel(monkeypatch, check={
        "readable": False, "reason": "no_access", "message": "This repository doesn't know the panel's key.",
        "key": _KEY,
    })
    assert main(["deploys", "key", "check", "github.com/acme/shop"]) == 1
    assert calls == [("POST", "/repositories/check", {"repository": "github.com/acme/shop"})]
    shown = capsys.readouterr()
    assert "This repository doesn't know the panel's key." in shown.out + shown.err


def test_key_check_shows_both_fingerprints_when_the_host_changed(monkeypatch, capsys):
    key = {**_KEY, "host_fingerprint": "SHA256:was", "offered_host_fingerprint": "SHA256:now"}
    _keys_panel(monkeypatch, check={"readable": False, "reason": "host_changed", "message": "The Git host isn't the one it was.", "key": key})
    assert main(["deploys", "key", "check", "git@git.example.com:a/b"]) == 1
    shown = capsys.readouterr()
    text = shown.out + shown.err
    assert "SHA256:was" in text and "SHA256:now" in text
    assert "tetra deploys key accept-host git@git.example.com:a/b SHA256:now" in text


def test_key_rm_needs_yes(monkeypatch, capsys):
    calls = _keys_panel(monkeypatch)
    assert main(["deploys", "key", "rm", "github.com/acme/shop"]) == 1
    assert calls == []
    assert main(["deploys", "key", "rm", "github.com/acme/shop", "--yes"]) == 0
    assert calls == [("DELETE", "/repositories/key?repository=github.com%2Facme%2Fshop", None)]


def test_key_accept_host(monkeypatch, capsys):
    calls = _keys_panel(monkeypatch)
    assert main(["deploys", "key", "accept-host", "git@git.example.com:a/b", "SHA256:now"]) == 0
    assert calls == [("POST", "/repositories/host", {"repository": "git@git.example.com:a/b", "fingerprint": "SHA256:now"})]


@pytest.mark.parametrize(("error", "key", "command"), [
    ("This repository is private, or its address is wrong.", {}, "make"),
    # Making another one would throw away the one that was pasted.
    ("This repository is private, or its address is wrong.", _KEY, "check"),
    ("The Git host isn't the one it was. Check its fingerprint before you go on.", {}, "check"),
])
def test_a_failed_deploy_of_a_private_repository_leads_to_the_key(monkeypatch, capsys, error, key, command):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/repositories/key"):
            return httpx.Response(200, json=key)
        if request.method == "POST":
            return httpx.Response(200, json={"deployment_id": "dep-1"})
        if request.url.path.endswith("/logs/stream"):
            return httpx.Response(200, text='event: done\ndata: {"status": "error"}\n\n')
        return httpx.Response(200, json={
            "id": "dep-1", "status": "error", "log": "", "error": error,
        })

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    assert main(["deploys", "git", "github.com/acme/shop", "--name", "shop"]) == 1
    err = capsys.readouterr().err
    assert f"tetra deploys key {command} github.com/acme/shop" in err and err.count("tetra deploys key") == 1


def test_ai_models_are_listed_switched_and_given_a_key(monkeypatch, capsys):
    asked = []
    models = [
        {"id": "acme/wise-1", "name": "Wise 1", "maker": "Acme", "on": True, "gone": False, "fixed_price": True,
         "rises": False, "price_in": 1.0, "price_out": 2.5},
        {"id": "acme/varies", "name": "Varies", "maker": "Acme", "on": False, "gone": False, "fixed_price": False,
         "rises": False, "price_in": None, "price_out": None},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path, json.loads(request.content or b"null")))
        if request.method == "GET":
            return httpx.Response(200, json={"manages": True, "source": {"ends_in": "7f3a"}, "models": models})
        if request.url.path.endswith("/source"):
            return httpx.Response(200, json={"ends_in": "7f3a", "from_server": False, "readable": True})
        return httpx.Response(200, json=json.loads(request.content))

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["ai", "models"]) == 0
    out = capsys.readouterr().out
    assert "acme/wise-1" in out and "$1 in, $2.5 out" in out and "no fixed price" in out
    assert main(["ai", "models", "--on"]) == 0
    assert "acme/varies" not in capsys.readouterr().out
    assert main(["ai", "off", "acme/wise-1"]) == 0
    assert asked[-1] == ("PUT", "/api/v1/admin/ai/models", {"id": "acme/wise-1", "on": False})
    monkeypatch.setattr("getpass.getpass", lambda _: "sk-secret-7f3a")
    capsys.readouterr()
    assert main(["ai", "source", "set"]) == 0
    assert asked[-1] == ("PUT", "/api/v1/admin/ai/source", {"key": "sk-secret-7f3a"})
    assert "sk-secret" not in capsys.readouterr().out


def test_ai_accounts_are_listed_and_let_in(monkeypatch, capsys):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[{"account": "acme", "name": "Acme", "on": False, "always": False}])
        asked.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"account": "acme", "name": "Acme", "on": True, "always": False})

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))
    assert main(["ai", "accounts"]) == 0 and "Acme" in capsys.readouterr().out
    assert main(["ai", "accounts", "on", "acme"]) == 0 and "Acme may use AI models" in capsys.readouterr().out
    assert asked == [("/api/v1/admin/ai/accounts", {"account": "acme", "on": True})]
