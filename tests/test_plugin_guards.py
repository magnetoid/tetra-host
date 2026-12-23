"""Off means off: every way to reach a plugin that is switched off, and what stays."""

import asyncio
import re

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.main import app
from app.models import Domain, PluginSwitch, Tenant, UptimeMonitor
from app.modules.dns.service import DnsService
from app.modules.mail.service import MailService
from app.plugins import registry
from tests.plugin_people import PASSWORD, seed_people

API = "/api/v1"

# (the operations, the plugin, at which level it is asked for). "platform" is for the work of
# platform admins, which doesn't depend on what their own team switched off.
PLUGIN_ROUTES = [
    (r"\w+ /dns(/|$)", "domains", "team"),
    (r"\w+ /domains(/|$)", "domains", "team"),
    (r"\w+ /console/projects/\{slug\}/domains$", "domains", "team"),
    (r"GET /console/projects/\{slug\}/(analytics|cards/visitors)$", "analytics", "team"),
    (r"GET /console/analytics$", "analytics", "team"),
    (r"GET /console/projects/\{slug\}/(cards/errors|errors/\{issue_id\}/explain)$", "errors", "team"),
    (r"\w+ /console/projects/\{slug\}/(cards/uptime|uptime(/.*)?)$", "uptime", "team"),
    (r"\w+ /console/projects/\{slug\}/cron-jobs(/.*)?$", "cron", "team"),
    (r"\w+ /console/projects/\{slug\}/(cards/storage|storage(/.*)?)$", "storage", "team"),
    (r"GET /console/projects/\{slug\}/security$", "security", "team"),
    (r"\w+ /console/projects/\{slug\}/ai-access(/.*)?$", "ai", "team"),
    (r"\w+ /console/ai-apps(/|$)", "mcp", "team"),
    (r"\w+ /mail(/|$)", "mail", "team"),
    (r"\w+ /databases(/|$)", "databases", "team"),
    (r"GET /apps/\{project\}/analytics$", "analytics", "team"),
    (r"GET /apps/\{project\}/errors(/|$)", "errors", "team"),
    (r"\w+ /account/monitors(/|$)", "uptime", "team"),
    (r"\w+ /jobs(/|$)", "cron", "team"),
    (r"GET /apps/catalog$", "templates", "team"),
    (r"POST /apps/install$", "templates", "team"),
    (r"\w+ /storage/", "storage", "team"),
    (r"\w+ /ai/(models|keys|status|usage)(/|$)", "ai", "team"),
    (r"\w+ /cloudflare/", "addons", "team"),
    (r"GET /usage$", "usage", "team"),
    (r"GET /billing/(credits|charges)$", "usage", "team"),
    (r"GET /billing/quote/", "usage", "team"),
    (r"\w+ /plans(/|$)", "usage", "platform"),
    (r"GET /billing/credits/overview$", "usage", "platform"),
    (r"POST /billing/credits$", "usage", "platform"),
    (r"\w+ /billing/pricing(/|$)", "usage", "platform"),
    (r"\w+ /importers/", "importers", "platform"),
]

CORE_ROUTES = [
    r"\w+ /(auth|account/(2fa|tokens|notifications|password|photo))(/|$)",
    r"PATCH /account$",
    r"GET /(dashboard|status|meta/capabilities)$",
    r"\w+ /plugins(/|$)",
    r"GET /(admin|admin/overview)$",
    r"\w+ /admin/plugins(/|$)",
    r"GET /apps$",
    r"DELETE /apps/\{project\}$",
    r"GET /apps/\{project\}/(compute|logs|volumes)$",
    r"POST /apps/\{project\}/(start|stop|restart)$",
    r"\w+ /(deploys|deploy-hooks|previews)(/|$)",
    r"\w+ /console/projects(?!/\{slug\}/(domains|analytics|cards/(?!logs)\w+|errors/.*|uptime.*|cron-jobs.*|storage.*|security|ai-access.*)$)(/|$)",
    r"\w+ /console/(activity|team)$",
    r"\w+ /(team|teams|sso)(/|$)",
    r"\w+ /(tenants|tenant-admins|tenant-resources)(/|$)",
    r"GET /platform/apps$",
    r"\w+ /infra/servers(/|$)",
    r"GET /audit(/export\.csv)?$",
    # Called by visitors' browsers, running apps and GitHub, not by people in the panel.
    r"GET /edge/ask$",
    r"POST /ai/chat$",
    r"POST /webhooks/github/",
]


def operations() -> list[str]:
    """Read from the OpenAPI document: newer FastAPI versions nest included routers."""
    return [
        f"{method.upper()} {path.removeprefix(API)}"
        for path, item in app.openapi()["paths"].items()
        if path.startswith(API)
        for method in item
    ]


def plugin_operations() -> list[tuple[str, str, str]]:
    return [
        (operation, key, level)
        for operation in operations()
        for pattern, key, level in PLUGIN_ROUTES
        if re.match(pattern, operation)
    ]


async def _add_for_acme(model, **fields) -> None:
    async with session_scope() as session:
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.slug == "acme"))
        session.add(model(tenant_id=tenant_id, **fields))


async def _switch_off(keys: list[str], slug: str | None) -> None:
    async with session_scope() as session:
        tenant_id = ""
        if slug:
            tenant_id = await session.scalar(select(Tenant.id).where(Tenant.slug == slug))
        session.add_all(
            PluginSwitch(plugin_key=key, tenant_id=tenant_id, enabled=False) for key in keys
        )


def switch_off(*keys: str, team: str | None = None) -> None:
    """Straight into the table. Without ``team``: for the whole platform."""
    asyncio.run(_switch_off(list(keys), team))


def everything() -> list[str]:
    return [meta.key for meta in registry.switchable()]


@pytest.fixture
def people(client):
    return seed_people(client)


def test_every_api_route_is_sorted():
    """A new route must be put under a plugin or the core on purpose."""
    patterns = [pattern for pattern, _, _ in PLUGIN_ROUTES] + CORE_ROUTES
    wrong = {
        operation: hits
        for operation in operations()
        if len(hits := [p for p in patterns if re.match(p, operation)]) != 1
    }
    assert wrong == {}, "put each of these in PLUGIN_ROUTES or CORE_ROUTES, not in both"


def test_every_pattern_still_matches_something():
    patterns = [pattern for pattern, _, _ in PLUGIN_ROUTES] + CORE_ROUTES
    assert [p for p in patterns if not any(re.match(p, o) for o in operations())] == []


def test_a_plugin_that_is_off_answers_404_on_all_its_routes(client, people):
    switch_off(*everything())
    wrong = {}
    for operation, key, _ in plugin_operations():
        method, path = operation.split(" ", 1)
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        answer = client.request(
            method, API + re.sub(r"\{\w+\}", "x", path), headers=people.platform, json=body
        )
        got = answer.json()
        if (answer.status_code, got.get("code"), got.get("plugin")) != (404, "plugin_disabled", key):
            wrong[operation] = (answer.status_code, got)
    assert wrong == {}


def test_a_team_switch_leaves_platform_work_alone(client, people):
    slug = client.get(f"{API}/meta/capabilities", headers=people.platform).json()["team"]["slug"]
    switch_off(*everything(), team=slug)
    assert client.get(f"{API}/plans", headers=people.platform).status_code == 200
    assert client.get(f"{API}/importers/runs", headers=people.platform).status_code == 200
    assert client.get(f"{API}/usage", headers=people.platform).status_code == 404


def test_core_works_with_every_plugin_off(client, people):
    switch_off(*everything())
    for path in ("/auth/me", "/dashboard", "/apps", "/deploys", "/teams", "/team", "/account/tokens"):
        answer = client.get(API + path, headers=people.owner)
        assert answer.status_code == 200, (path, answer.text)


def test_visitors_are_not_affected(client, people):
    asyncio.run(
        _add_for_acme(Domain, project="shop", hostname="shop.example", status="verified")
    )
    switch_off(*everything())
    assert client.get(f"{API}/edge/ask", params={"domain": "shop.example"}).status_code == 200
    chat = client.post(f"{API}/ai/chat", headers=people.owner, json={"model": "x", "messages": []})
    assert chat.json().get("code") != "plugin_disabled"


def test_sign_in_is_checked_first(client, people):
    switch_off("mail")
    assert client.get(f"{API}/mail").status_code == 401


def test_the_other_team_keeps_its_plugin(client, people):
    switch_off("mail", team="acme")
    assert client.get(f"{API}/mail", headers=people.other).status_code == 200


def test_the_reason_says_who_can_switch_it_on(client, people):
    switch_off("mail", team="acme")
    answer = client.get(f"{API}/mail", headers=people.member)
    assert (answer.status_code, answer.json()["detail"]) == (
        404, "Mail is switched off. An owner or admin can switch it on in Settings, Plugins.",
    )
    assert answer.json()["request_id"]
    switch_off("mail")
    answer = client.get(f"{API}/mail", headers=people.member)
    assert (answer.status_code, answer.json()["detail"]) == (404, "Mail isn't available here.")


def test_graphql_dns_and_mail(client, people):
    switch_off("mail", "domains", team="acme")
    for field, key, query in (
        ("mail", "mail", "{ mail { domains { domainName } } }"),
        ("dns", "domains", "{ dns { selectedZone } }"),
    ):
        body = client.post("/graphql", headers=people.owner, json={"query": query}).json()
        assert body["data"] is None, field
        assert body["errors"][0]["extensions"] == {"code": "plugin_disabled", "plugin": key}
        assert not client.post("/graphql", headers=people.other, json={"query": query}).json().get(
            "errors"
        )


@pytest.fixture
def no_provider_calls(monkeypatch):
    """Being asked at all is the failure, not what the provider would answer."""

    def called(*_args, **_kwargs):
        raise AssertionError("asked a provider whose plugin is off")

    monkeypatch.setattr(MailService, "__init__", called)
    monkeypatch.setattr(DnsService, "load_for_tenant", called)


def test_mixed_pages_leave_out_what_is_off(client, people, no_provider_calls):
    asyncio.run(_add_for_acme(UptimeMonitor, url="https://shop.example", status="up"))
    switch_off("mail", "domains", "uptime", team="acme")
    dashboard = client.get(f"{API}/dashboard", headers=people.owner)
    assert dashboard.status_code == 200, dashboard.text
    assert [p["name"] for p in dashboard.json()["providers"]] == ["Tetra Engine"]
    metrics = dashboard.json()["metrics"]
    assert (metrics["mail_domains"], metrics["mailboxes"], metrics["dns_zones"]) == (0, 0, 0)
    assert (metrics["monitors_total"], metrics["monitors_up"]) == (0, 0)

    query = "{ dashboard { providers { name } metrics { mailDomains dnsZones } } }"
    body = client.post("/graphql", headers=people.owner, json={"query": query}).json()
    assert body["data"]["dashboard"] == {
        "providers": [{"name": "Tetra Engine"}], "metrics": {"mailDomains": 0, "dnsZones": 0},
    }


def test_the_domains_list_works_without_mail(client, people, no_provider_calls):
    switch_off("mail", team="acme")
    answer = client.get(f"{API}/domains/overview", headers=people.owner)
    assert answer.status_code == 200, answer.text
    assert [p["name"] for p in answer.json()["providers"]] == ["Cloudflare"]


def open_old_panel(client) -> str:
    """Sign in to the old server-rendered panel as Acme's owner; answers its first page."""
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/auth/login").text)[1]
    answer = client.post(
        "/auth/login",
        data={
            "email": "owner@acme.example", "password": PASSWORD, "csrf_token": token,
            "next_url": "/dashboard",
        },
    )
    assert answer.status_code == 200, answer.text
    return answer.text


def test_the_old_pages_and_their_links(client, people):
    page = open_old_panel(client)
    assert 'href="/mail"' in page and 'href="/dns"' in page
    switch_off("mail", "domains", team="acme")
    page = client.get("/dashboard").text
    assert 'href="/mail"' not in page and 'href="/dns"' not in page
    assert "Mailcow mailbox count" not in page and "Cloudflare zone inventory" not in page
    for path in ("/mail", "/dns"):
        answer = client.get(path)
        assert (answer.status_code, answer.json()["code"]) == (404, "plugin_disabled")


def test_the_old_pages_still_ask_for_a_sign_in_first(client):
    switch_off("mail")
    answer = client.get("/mail", follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, "/auth/login?next=/mail")
