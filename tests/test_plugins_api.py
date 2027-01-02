"""The endpoints the panel is built from: what is on for me, and switching it."""

from dataclasses import fields

import pytest

from app.plugins import Contributes, Plugin, PluginMeta, registry
from tests.plugin_people import seed_people

API = "/api/v1"


@pytest.fixture
def people(client):
    return seed_people(client)


def capabilities(client, who) -> dict:
    answer = client.get(f"{API}/meta/capabilities", headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def ids(body: dict) -> set[str]:
    return {item["id"] for items in body["items"].values() for item in items}


def switches(client, who, path: str = "/plugins") -> dict[str, bool]:
    answer = client.get(f"{API}{path}", headers=who)
    assert answer.status_code == 200, answer.text
    return {plugin["key"]: plugin["enabled"] for plugin in answer.json()}


def switch(client, who, key: str, enabled: bool, *together: str, path: str = "/plugins"):
    return client.put(
        f"{API}{path}/{key}", headers=who, json={"enabled": enabled, "with": list(together)}
    )


def test_capabilities_say_who_is_asking_and_what_is_on(client, people):
    body = capabilities(client, people.owner)
    assert body["team"] == {"slug": "acme", "name": "Acme", "status": "active"}
    assert body["person"] == {
        "name": "Acme Owner", "email": "owner@acme.example", "role": "owner", "photo": "",
    }
    assert "uptime" in body["plugins"] and "importers" not in body["plugins"]
    assert [item["id"] for item in body["items"]["menu"]] == [
        "core.projects", "templates.marketplace", "domains.domains", "analytics.analytics",
        "security.security", "core.activity", "usage.usage", "core.settings",
    ]
    assert body["items"]["new_items"][0] == {
        "id": "core.project", "label": "Project from Git", "order": 10,
        "description": "Connect a repository and deploy it", "roles": [], "for_git_apps": False, "kind": "",
        "in_project": "App from Git",
    }


def test_every_place_reaches_the_console(client, people):
    """It asks for each by name, and no page opens when one is missing."""
    places = {field.name for field in fields(Contributes)}
    assert set(capabilities(client, people.owner)["items"]) == places


def test_numbers_on_projects_come_from_the_plugins_that_are_on(client, people):
    def numbers() -> list[str]:
        return [item["id"] for item in capabilities(client, people.owner)["items"]["project_numbers"]]

    assert numbers() == ["analytics.visitors", "usage.memory", "crowdsec.attacks"]
    assert switch(client, people.platform, "analytics", False, path="/admin/plugins").status_code == 200
    assert numbers() == ["usage.memory", "crowdsec.attacks"]


def test_a_database_has_a_page(client, people):
    pages = capabilities(client, people.owner)["items"]["service_pages"]
    assert [(p["id"], p["kind"]) for p in pages] == [("databases.databases", "database")]


def test_a_plugin_is_listed_as_it_is_declared(client, people):
    plugins = client.get(f"{API}/plugins", headers=people.platform).json()
    uptime = next(plugin for plugin in plugins if plugin["key"] == "uptime")
    assert set(uptime) == {
        "key", "version", "label", "description", "requires", "audience", "core", "pauses",
        "contributes", "settings", "enabled", "locked",
    }
    assert uptime["enabled"] is True and uptime["locked"] is False
    assert uptime["pauses"] == "Checks and alerts stop until you switch it on again."
    assert uptime["contributes"]["overview_cards"][0]["id"] == "uptime.uptime"


def test_plugins_are_only_for_platform_admins(client, people):
    for who in (people.owner, people.admin, people.member):
        assert client.get(f"{API}/plugins", headers=who).status_code == 403
        assert switch(client, who, "uptime", False).status_code == 403
        assert "core.plugins" not in ids(capabilities(client, who))
    mine = [i["id"] for i in capabilities(client, people.platform)["items"]["team_settings"]]
    assert "core.plugins" in mine


def test_a_platform_admin_switches_a_plugin_for_their_own_team_only(client, people):
    answer = switch(client, people.platform, "uptime", False)
    assert answer.status_code == 200, answer.text
    assert {p["key"]: p["enabled"] for p in answer.json()} == switches(client, people.platform)
    body = capabilities(client, people.platform)
    assert not [i for i in ids(body) if i.startswith("uptime.")]
    assert "uptime" not in body["plugins"]
    assert "uptime.uptime" in ids(capabilities(client, people.other))


def test_a_refusal_gives_the_reason(client, people, monkeypatch):
    stock, shop = PluginMeta("stock", "Stock", ""), PluginMeta("shop", "Shop", "", requires=("stock",))
    monkeypatch.setattr(registry, "_plugins", [*registry.plugins(), Plugin(stock), Plugin(shop)])
    refused = client.put(f"{API}/plugins/stock", headers=people.platform, json={"enabled": False})
    assert (refused.status_code, refused.json()["detail"]) == (409, "Shop needs Stock.")
    assert switches(client, people.platform)["stock"] is True


def test_domains_and_mail_have_no_switch(client, people):
    assert not {"domains", "mail"} & set(switches(client, people.platform))
    for key in ("domains", "mail"):
        assert client.put(f"{API}/plugins/{key}", headers=people.platform, json={"enabled": False}).status_code == 409
    assert {"domains.domains", "domains.dns", "mail.mail"} <= ids(capabilities(client, people.platform))


def test_a_plugin_off_for_the_platform_is_invisible_to_teams(client, people):
    answer = switch(client, people.platform, "cron", False, path="/admin/plugins")
    assert answer.status_code == 200, answer.text
    assert "cron" not in switches(client, people.platform)
    assert "cron.cron-jobs" not in ids(capabilities(client, people.owner))
    refused = switch(client, people.platform, "cron", True)
    assert (refused.status_code, refused.json()["detail"]) == (404, "Plugin not found.")


def test_platform_endpoints_need_a_platform_admin(client, people):
    assert client.get(f"{API}/admin/plugins", headers=people.owner).status_code == 403
    assert switch(client, people.owner, "uptime", False, path="/admin/plugins").status_code == 403
    assert switches(client, people.platform, "/admin/plugins")["importers"] is True


def test_only_platform_admins_get_admin_items(client, people):
    assert capabilities(client, people.owner)["items"]["admin_sections"] == []
    body = capabilities(client, people.platform)
    assert [i["id"] for i in body["items"]["admin_sections"]] == [
        "core.overview", "core.accounts", "core.admins", "usage.plans", "usage.ai-credits",
        "backups.backups", "crowdsec.security", "panel-mail.email", "core.audit-log", "core.plugins",
    ]
    assert "importers" in body["plugins"]


def test_everyone_gets_their_own_account_sections(client, people):
    for who in (people.member, people.owner, people.platform):
        sections = capabilities(client, who)["items"]["account_sections"]
        assert [i["id"] for i in sections] == ["core.profile", "mcp.ai-apps"]
    team = [i["id"] for i in capabilities(client, people.member)["items"]["team_settings"]]
    assert "core.notifications" in team


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/meta/capabilities"), ("GET", "/plugins"), ("PUT", "/plugins/uptime"),
        ("GET", "/admin/plugins"), ("PUT", "/admin/plugins/uptime"),
    ],
)
def test_all_five_need_a_sign_in(client, method, path):
    body = {"enabled": False} if method == "PUT" else None
    assert client.request(method, f"{API}{path}", json=body).status_code == 401


def test_a_team_that_waits_for_approval_is_told_so(client):
    answer = client.post(
        f"{API}/auth/signup",
        json={"org_name": "Newcomers", "email": "new@newcomers.example", "password": "a-long-password"},
    )
    assert answer.status_code == 200, answer.text
    who = {"Authorization": f"Bearer {answer.json()['token']}"}
    assert capabilities(client, who)["team"] == {
        "slug": "newcomers", "name": "Newcomers", "status": "pending",
    }


def test_only_platform_admins_hear_of_planned_screens(client):
    people = seed_people(client)
    on = client.put("/api/v1/admin/plugins/previews", json={"enabled": True}, headers=people.platform)
    assert on.status_code == 200, on.text

    def told(who) -> bool:
        answer = client.get("/api/v1/meta/capabilities", headers=who)
        assert answer.status_code == 200
        return "previews" in answer.text

    assert told(people.platform)
    assert not any(told(who) for who in (people.owner, people.admin, people.member, people.other))
