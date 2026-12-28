"""`/api/v1/console/projects/{slug}/ai-access`: a project's AI keys with a monthly spending limit."""

import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import TenantResource
from app.models.audit import AuditEvent
from app.services.http import ProviderAPIError
from app.services.openrouter import OpenRouterClient
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401

CHAT = {"label": "Chat", "limit": 20}


def test_a_key_is_made_and_shown_once(shop, providers):  # noqa: F811
    made = shop.call("POST", "/ai-access", CHAT)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["secret"] == "sk-or-v1-secret-1"
    assert body["baseUrl"] == "https://openrouter.ai/api/v1"
    assert body["key"] == {
        "hash": "h1", "label": "Chat", "limit": 20.0, "used": 0.0, "disabled": False, "known": True,
    }
    listed = shop.call("GET", "/ai-access").json()
    assert listed["configured"] is True and listed["unlinked"] == []
    assert listed["keys"] == [body["key"]]
    assert "secret" not in str(listed)

    async def activity():
        async with session_scope() as session:
            return [(e.action, e.details) for e in await session.scalars(select(AuditEvent))]

    logged = asyncio.run(activity())
    assert ("ai.create", "Chat, $20 a month") in logged and "sk-or" not in str(logged)


def test_a_key_needs_a_name_and_a_limit(shop, providers):  # noqa: F811
    bad = shop.call("POST", "/ai-access", {"label": " ", "limit": 20})
    assert bad.status_code == 422 and bad.json()["detail"] == "Give the key a name."
    bad = shop.call("POST", "/ai-access", {"label": "Chat", "limit": 0})
    assert bad.status_code == 422 and bad.json()["detail"] == "Set a monthly limit above $0."
    assert providers.keys == {}


def test_the_limit_is_changed_paused_and_the_key_revoked(shop, providers):  # noqa: F811
    shop.call("POST", "/ai-access", CHAT)
    providers.keys["h1"]["usage_monthly"] = 7.5
    changed = shop.call("PATCH", "/ai-access/h1", {"limit": 50})
    assert changed.status_code == 200, changed.text
    assert changed.json()["limit"] == 50.0 and changed.json()["used"] == 7.5
    below = shop.call("PATCH", "/ai-access/h1", {"limit": 5})
    assert below.status_code == 422
    assert below.json()["detail"] == "This key has used $7.50 this month, so the limit can't be lower."
    assert shop.call("PATCH", "/ai-access/h1", {"disabled": True}).json()["disabled"] is True
    assert shop.call("DELETE", "/ai-access/h1").status_code == 204
    assert providers.keys == {} and shop.call("GET", "/ai-access").json()["keys"] == []


def test_a_key_of_no_project_is_offered_and_moved_here(shop, providers):  # noqa: F811
    shop.call_api("POST", "/ai/keys", {"label": "Old", "limit": 5})
    listed = shop.call("GET", "/ai-access").json()
    assert listed["keys"] == [] and [k["label"] for k in listed["unlinked"]] == ["Old"]
    assert shop.call("POST", "/ai-access/h1/move").status_code == 200
    listed = shop.call("GET", "/ai-access").json()
    assert [k["label"] for k in listed["keys"]] == ["Old"] and listed["unlinked"] == []


def test_a_member_can_look_but_not_change(shop, providers):  # noqa: F811
    member = shop.people.member
    shop.call("POST", "/ai-access", CHAT)
    assert shop.call("GET", "/ai-access", who=member).status_code == 200
    assert shop.call("POST", "/ai-access", CHAT, who=member).status_code == 403
    assert shop.call("PATCH", "/ai-access/h1", {"limit": 1}, who=member).status_code == 403
    assert shop.call("DELETE", "/ai-access/h1", who=member).status_code == 403
    assert "h1" in providers.keys


def test_another_teams_key_is_not_found(shop, providers):  # noqa: F811
    async def theirs():
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=await team_id("other"), provider="openrouter", resource_type="ai_key",
                external_id="hTHEIRS", display_name="Theirs",
            ))

    asyncio.run(theirs())
    assert shop.call("GET", "/ai-access").json()["unlinked"] == []
    for method, path in [
        ("PATCH", "/ai-access/hTHEIRS"), ("DELETE", "/ai-access/hTHEIRS"),
        ("POST", "/ai-access/hTHEIRS/move"),
    ]:
        assert shop.call(method, path, {"limit": 1}).status_code == 404, (method, path)


def test_without_openrouter_it_says_so_and_makes_nothing(shop, providers, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "openrouter_provisioning_key", "")
    assert shop.call("GET", "/ai-access").json()["configured"] is False
    refused = shop.call("POST", "/ai-access", CHAT)
    assert refused.status_code == 503
    assert refused.json()["detail"] == "AI access isn't set up on this platform yet."


def test_a_refusal_from_openrouter_records_nothing_and_a_silent_one_shows_the_key(shop, providers):  # noqa: F811
    shop.call("POST", "/ai-access", CHAT)
    providers.down = True
    refused = shop.call("POST", "/ai-access", {"label": "More", "limit": 5})
    assert refused.status_code == 502 and refused.json()["detail"] == "The provider is not answering."
    keys = shop.call("GET", "/ai-access").json()["keys"]
    assert keys == [{"hash": "h1", "label": "Chat", "limit": None, "used": 0.0, "disabled": False,
                     "known": False}]


def test_an_answer_of_openrouter_that_cant_be_read_is_a_failure(shop, providers, monkeypatch):  # noqa: F811
    shop.call("POST", "/ai-access", CHAT)

    async def unreadable(self, key_hash):
        raise ProviderAPIError(service="OpenRouter", message="OpenRouter returned invalid JSON.", status_code=200)

    monkeypatch.setattr(OpenRouterClient, "get_key", unreadable)

    assert shop.call("PATCH", "/ai-access/h1", {"limit": 9}).status_code == 502


def test_openrouter_is_asked_about_every_key_at_once(shop, providers, monkeypatch):  # noqa: F811
    import asyncio as aio

    for n in range(3):
        shop.call("POST", "/ai-access", {"label": f"Key {n}", "limit": 5})
    asking = {"now": 0, "most": 0}

    async def slow(self, key_hash):
        asking["now"] += 1
        asking["most"] = max(asking["most"], asking["now"])
        await aio.sleep(0.01)
        asking["now"] -= 1
        return dict(providers.keys[key_hash])

    monkeypatch.setattr(OpenRouterClient, "get_key", slow)
    assert len(shop.call("GET", "/ai-access").json()["keys"]) == 3
    assert asking["most"] == 3


def test_a_key_made_without_a_reset_gets_one_with_a_new_limit(shop, providers):  # noqa: F811
    """Those made before the reset was sent right would stop for good at their limit."""
    shop.call("POST", "/ai-access", CHAT)
    providers.keys["h1"]["limit_reset"] = None
    assert shop.call("PATCH", "/ai-access/h1", {"limit": 50}).status_code == 200
    assert providers.keys["h1"]["limit_reset"] == "monthly"
    # A team can have chosen another one through the API.
    providers.keys["h1"]["limit_reset"] = "weekly"
    assert shop.call("PATCH", "/ai-access/h1", {"limit": 60}).status_code == 200
    assert providers.keys["h1"]["limit_reset"] == "weekly"


def test_a_key_already_gone_at_openrouter_can_be_revoked(shop, providers):  # noqa: F811
    shop.call("POST", "/ai-access", CHAT)
    providers.keys.clear()
    assert shop.call("DELETE", "/ai-access/h1").status_code == 204
    assert shop.call("GET", "/ai-access").json()["keys"] == []
