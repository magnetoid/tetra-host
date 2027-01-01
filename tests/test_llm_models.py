"""The page "LLM models": the source's key, the list, and which models are on."""

import asyncio

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AiSource, AuditEvent
from tests.ai_source import KEY, model, source_fixture  # noqa: F401
from tests.test_audit_sign_in import events

PAGE, SOURCE, SWITCH = "/api/v1/console/llm-models", "/api/v1/admin/ai/source", "/api/v1/admin/ai/models"

NOBODY = {"manages": False, "usable": False, "address": "http://127.0.0.1:8088/ai/v1", "problem": "", "source": None, "models": []}


def put(source, path, body, who="platform"):
    return source.client.put(path, headers=getattr(source.people, who), json=body)


def page(source, who="platform") -> dict:
    answer = source.client.get(PAGE, headers=getattr(source.people, who))
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.fixture
def ready(source):
    assert put(source, SOURCE, {"key": KEY}).status_code == 200
    return source


def test_without_a_key_there_is_nothing_to_choose(source):
    assert page(source) == {**NOBODY, "manages": True}
    assert page(source, "owner") == NOBODY
    assert source.asked == []
    assert put(source, SWITCH, {"id": "acme/wise-1", "on": True}).status_code == 409


def test_a_key_is_checked_and_kept_encrypted(source):
    answer = put(source, SOURCE, {"key": f"  {KEY}\n"})
    assert answer.status_code == 200 and KEY not in answer.text
    assert page(source)["source"] == {"ends_in": "7f3a", "from_server": False, "readable": True}

    async def kept():
        async with session_scope() as session:
            row = await session.scalar(select(AiSource))
            return row.key_enc, [e.details for e in await session.scalars(select(AuditEvent))]

    key_enc, details = asyncio.run(kept())
    assert KEY not in key_enc and not any(KEY[-4:] in d for d in details)
    assert [(action, target, said) for _, action, target, said in events("ai.source")] == [("ai.source", "panel", "set")]


@pytest.mark.parametrize(("key", "about", "why"), [
    ("sk-or-wrong", {}, "This key isn't accepted."),
    ("", {}, "Type the key."),
    ("two words", {}, "This doesn't look like a key."),
    (KEY, {"is_management_key": True}, "This is a management key. It can't ask models. Make an ordinary API key."),
    (KEY, {"is_provisioning_key": True}, "This is a management key. It can't ask models. Make an ordinary API key."),
])
def test_a_key_that_wont_work_isnt_kept(source, key, about, why):
    source.about_key = about
    answer = put(source, SOURCE, {"key": key})
    assert (answer.status_code, answer.json()["detail"]) == (422, why)
    assert page(source)["source"] is None


def test_the_servers_own_key_works_until_one_is_entered(source, monkeypatch):
    monkeypatch.setattr(get_settings(), "openrouter_runtime_key", KEY)
    assert page(source)["source"] == {"ends_in": "7f3a", "from_server": True, "readable": True}
    assert page(source)["models"]
    assert source.client.delete(SOURCE, headers=source.people.platform).status_code == 409


def test_a_platform_admin_sees_all_that_can_be_used(ready):
    models = {m["id"]: m for m in page(ready)["models"]}
    # Not the source's own, nor what makes pictures.
    assert list(models) == ["acme/embed", "acme/small", "acme/steps", "acme/varies", "acme/wise-1"]
    wise = models["acme/wise-1"]
    assert (wise["name"], wise["maker"], wise["kind"], wise["on"]) == ("Wise 1", "Acme", "chat", False)
    assert (wise["price_in"], wise["price_out"], wise["context"], wise["takes"], wise["can"]) == (
        1.0, 2.0, 128000, ["text", "image"], ["tools"])
    assert models["acme/varies"]["fixed_price"] is False and models["acme/varies"]["price_in"] is None
    assert models["acme/steps"]["rises"] is True and wise["rises"] is False
    assert models["acme/embed"]["kind"] == "embeddings"


def test_others_see_what_is_on_and_not_where_it_comes_from(ready):
    assert put(ready, SWITCH, {"id": "acme/wise-1", "on": True}).json() == {"id": "acme/wise-1", "on": True}
    for who in ("owner", "admin", "member"):
        answer = ready.client.get(PAGE, headers=getattr(ready.people, who))
        assert "openrouter" not in answer.text.lower()
        body = answer.json()
        assert body["source"] is None and body["manages"] is False
        assert [(m["id"], m["about"]) for m in body["models"]] == [("acme/wise-1", "Acme: Wise 1 is a model.")]


def test_switching_leaves_one_event_for_one_change(ready):
    for on in (True, True, False, False):
        assert put(ready, SWITCH, {"id": "acme/wise-1", "on": on}).status_code == 200
    assert len(events("ai.model")) == 2
    assert page(ready, "owner")["models"] == []


@pytest.mark.parametrize(("id", "status"), [("acme/varies", 422), ("openrouter/auto", 404), ("nobody/none", 404)])
def test_what_cant_be_switched_on(ready, id, status):
    assert put(ready, SWITCH, {"id": id, "on": True}).status_code == status


def test_one_that_is_gone_can_only_be_switched_off(ready):
    put(ready, SWITCH, {"id": "acme/wise-1", "on": True})
    ready.models = [m for m in ready.models if m["id"] != "acme/wise-1"]
    asyncio.run(ready.client.app.state.cache.delete("ai:models"))
    gone = next(m for m in page(ready)["models"] if m["id"] == "acme/wise-1")
    assert gone["gone"] is True and gone["on"] is True
    assert page(ready, "owner")["models"] == []
    assert put(ready, SWITCH, {"id": "acme/wise-1", "on": False}).status_code == 200
    assert "acme/wise-1" not in [m["id"] for m in page(ready)["models"]]


def test_without_an_answer_it_says_so_and_names_nobody(ready):
    put(ready, SWITCH, {"id": "acme/wise-1", "on": True})
    for key in ("ai:models", "ai:models:last"):
        asyncio.run(ready.client.app.state.cache.delete(key))
    ready.down = True
    answer = page(ready, "owner")
    assert answer["problem"] == "The list of models can't be read now. Try again in a minute." and answer["models"] == []
    assert answer["source"] is None


@pytest.mark.parametrize("who", ["owner", "admin", "member"])
def test_only_platform_admins_change_anything(ready, who):
    assert put(ready, SOURCE, {"key": KEY}, who).status_code == 403
    assert put(ready, SWITCH, {"id": "acme/wise-1", "on": True}, who).status_code == 403
    assert ready.client.delete(SOURCE, headers=getattr(ready.people, who)).status_code == 403


def test_a_removed_key_stops_everything_and_keeps_the_choice(ready):
    put(ready, SWITCH, {"id": "acme/wise-1", "on": True})
    assert ready.client.delete(SOURCE, headers=ready.people.platform).status_code == 204
    assert page(ready, "owner")["models"] == []
    put(ready, SOURCE, {"key": KEY})
    assert [m["id"] for m in page(ready, "owner")["models"]] == ["acme/wise-1"]


def test_one_that_searches_by_itself_has_no_fixed_price(ready):
    searching = model("acme/seeker", "Acme: Seeker", supported_parameters=["max_tokens", "web_search_options"])
    searching["pricing"] = {**searching["pricing"], "web_search": "0.01"}
    ready.models = [searching]
    asyncio.run(ready.client.app.state.cache.delete("ai:models"))
    assert {m["id"]: m["fixed_price"] for m in page(ready)["models"]} == {"acme/embed": True, "acme/seeker": False}
