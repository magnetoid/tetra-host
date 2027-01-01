"""Which of Cloudflare's accounts the panel uses."""

import asyncio

import httpx
import pytest

from app.config import get_settings
from app.db import session_scope
from app.models import (
    Domain,
    Environment,
    ImportRun,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.services.cloudflare import CloudflareClient
from app.services.http import ProviderAPIError
from app.services.mailcow import MailcowClient, MailcowDomain
from tests.plugin_people import seed_people, team_id
from tests.test_audit_sign_in import events

API = "/api/v1/admin/cloudflare/accounts"
ZONES = [
    ("z-1", "one.test", "acc-a", "Agency"), ("z-2", "two.test", "acc-a", "Agency"),
    ("z-3", "shop.test", "acc-b", "Client B"), ("z-4", "blog.test", "acc-b", "Client B"),
    ("z-5", "post.test", "acc-b", "Client B"), ("z-6", "free.test", "acc-b", "Client B"),
]


@pytest.fixture
def panel(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudflare_api_token", "test")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/dns_records"):
            return httpx.Response(200, json={"success": True, "result": []})
        assert request.url.path == "/client/v4/zones"
        return httpx.Response(200, json={"success": True, "result_info": {"total_pages": 1}, "result": [
            {"id": id, "name": name, "status": "active", "account": {"id": account, "name": label}}
            for id, name, account, label in ZONES
        ]})

    client.app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    asyncio.run(client.app.state.cache.delete("cloudflare:zones"))
    return seed_people(client)


def shown(client) -> set[str]:
    cf = CloudflareClient.from_settings(http_client=client.app.state.http_client, cache=client.app.state.cache)
    return {zone.name for zone in asyncio.run(cf.list_zones())}


def switch(client, who, account: str, on: bool):
    return client.put(f"{API}/{account}", headers=who, json={"on": on})


def test_every_account_is_used_until_one_is_switched_off(client, panel):
    assert client.get(API, headers=panel.platform).json() == {"configured": True, "accounts": [
        {"id": "acc-a", "name": "Agency", "domains": 2, "in_use": 0, "on": True},
        {"id": "acc-b", "name": "Client B", "domains": 4, "in_use": 0, "on": True},
    ]}
    assert len(shown(client)) == 6

    answer = switch(client, panel.platform, "acc-b", False)
    assert [a["on"] for a in answer.json()["accounts"]] == [True, False]
    assert shown(client) == {"one.test", "two.test"}
    zones = client.get("/api/v1/dns", headers=panel.platform).json()["zones"]
    assert {zone["name"] for zone in zones} == {"one.test", "two.test"}

    switch(client, panel.platform, "acc-b", True)
    assert len(shown(client)) == 6


def test_domains_in_use_stay(client, panel):
    async def use() -> None:
        async with session_scope() as session:
            team = await team_id("other")
            session.add(TenantResource(
                tenant_id=team, provider="cloudflare", resource_type="dns_zone", external_id="z-3", display_name="shop.test",
            ))
            session.add(TenantResource(
                tenant_id=team, provider="mailcow", resource_type="mail_domain", external_id="in.post.test", display_name="",
            ))
            session.add(Domain(tenant_id=team, project="blog", hostname="www.blog.test"))
            session.add(Domain(tenant_id=team, project="blog", hostname="notfree.test"))

    asyncio.run(use())
    answer = switch(client, panel.platform, "acc-b", False).json()
    assert answer["accounts"][1] == {"id": "acc-b", "name": "Client B", "domains": 4, "in_use": 3, "on": False}
    assert shown(client) == {"one.test", "two.test", "shop.test", "blog.test", "post.test"}


def _mail(monkeypatch, answer) -> None:
    async def list_domains(self, refresh=False):
        if isinstance(answer, Exception):
            raise answer
        return [MailcowDomain(domain_name=name) for name in answer]

    monkeypatch.setattr(MailcowClient, "list_domains", list_domains)


def test_mail_from_before_the_panel_is_in_use(client, panel, monkeypatch):
    _mail(monkeypatch, ["Shop.test"])
    assert switch(client, panel.platform, "acc-b", False).json()["accounts"][1]["in_use"] == 1
    assert shown(client) == {"one.test", "two.test", "shop.test"}


def test_nothing_is_left_out_while_the_mail_server_is_silent(client, panel, monkeypatch):
    _mail(monkeypatch, ProviderAPIError("mailcow", "Mailcow doesn't answer"))
    assert switch(client, panel.platform, "acc-b", False).json()["accounts"][1]["in_use"] is None
    assert len(shown(client)) == 6


def test_every_address_of_an_app_counts(client, panel, monkeypatch):
    async def use() -> None:
        async with session_scope() as session:
            team = await team_id("other")
            project = WorkspaceProject(tenant_id=team, name="Moved", slug="moved")
            session.add(project)
            await session.flush()
            env = Environment(tenant_id=team, project_id=project.id, name="Production", slug="production", kind="production")
            session.add(env)
            await session.flush()
            session.add(WorkspaceApp(
                tenant_id=team, environment_id=env.id, external_id="moved", kind="app", driver="engine", name="moved", domain="Shop.test",
            ))
            session.add(ImportRun(tenant_id=team, source_ref="x", project="moved", state="live", summary={
                "coolify": {"fqdn": "https://shop.test,https://www.blog.test"}, "routes": [{"hosts": ["post.test"]}],
            }))
            session.add(ImportRun(tenant_id=team, source_ref="y", project="planned", summary={
                "coolify": {"fqdn": "https://notyet.free.test"},
            }))

    asyncio.run(use())
    switch(client, panel.platform, "acc-b", False)
    assert shown(client) == {"one.test", "two.test", "shop.test", "blog.test", "post.test"}
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.free.test")
    assert len(shown(client)) == 6


def test_a_change_that_cant_be_recorded_isnt_made(client, panel, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("no event")

    monkeypatch.setattr("app.modules.dns.accounts.record", broken)
    with pytest.raises(RuntimeError):
        switch(client, panel.platform, "acc-b", False)
    assert client.get(API, headers=panel.platform).json()["accounts"][1]["on"] is True


def test_only_platform_admins_choose(client, panel):
    for who in (panel.owner, panel.admin, panel.member):
        assert client.get(API, headers=who).status_code == 403
        assert switch(client, who, "acc-b", False).status_code == 403
    assert switch(client, panel.platform, "nobodys", False).status_code == 404
    assert len(shown(client)) == 6


def test_a_change_is_recorded_once(client, panel):
    for _ in range(2):
        assert switch(client, panel.platform, "acc-b", False).status_code == 200
    switch(client, panel.platform, "acc-b", True)
    assert [event[2:] for event in events("dns.account")] == [("Client B", "off"), ("Client B", "on")]


def test_without_a_token_there_is_nothing_to_choose(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudflare_api_token", "")
    people = seed_people(client)
    assert client.get(API, headers=people.platform).json() == {"configured": False, "accounts": []}
