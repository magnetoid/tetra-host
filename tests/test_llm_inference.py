"""``/ai/v1``: models that are on answer at our own address, and no key spends more than its limit."""

import asyncio
import json
import logging
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import AiKey, AiUsageEvent, Tenant, WorkspaceProject
from app.modules.ai import charging
from app.modules.ai.asking import longest_for, read_chat
from app.modules.ai.models import CHAT as CHAT_KIND
from app.modules.ai.models import _read
from tests.ai_source import KEY, model, source_fixture  # noqa: F401
from tests.plugin_people import set_plugin, team_id
from tests.test_audit_sign_in import events
from tests.two import at_once

CHAT, ADMIN = "/ai/v1/chat/completions", "/api/v1/admin/ai"
HELLO = [{"role": "user", "content": "Hello"}]
USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.00002, "is_byok": False}


def plain(text="Hi there", **more) -> httpx.Response:
    return httpx.Response(200, json={
        "id": "gen-123", "provider": "SomeCloud", "model": "acme/wise-1", "object": "chat.completion", "created": 1,
        "choices": [{"index": 0, "native_finish_reason": "end", "finish_reason": "stop",
                     "message": {"role": "assistant", "content": text, "refusal": None}}],
        "usage": USAGE, **more,
    })


def events_of(*chunks, done=True) -> bytes:
    lines = [": OPENROUTER PROCESSING\n\n"] + [f"data: {json.dumps(c)}\n\n" for c in chunks]
    return "".join(lines + (["data: [DONE]\n\n"] if done else [])).encode()


def piece(text, **more) -> dict:
    return {"id": "gen-1", "provider": "SomeCloud", "model": "acme/wise-1", "object": "chat.completion.chunk", "created": 1,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}], **more}


async def a_project() -> None:
    async with session_scope() as session:
        session.add(WorkspaceProject(tenant_id=await team_id("acme"), slug="shop", name="Shop"))


@pytest.fixture
def ai(source, monkeypatch):
    client, people = source.client, source.people
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    def call(method, path, body=None, who="platform"):
        return client.request(method, path, headers=getattr(people, who), json=body)

    assert call("PUT", f"{ADMIN}/source", {"key": KEY}).status_code == 200
    for id in ("acme/wise-1", "acme/embed"):
        assert call("PUT", f"{ADMIN}/models", {"id": id, "on": True}).status_code == 200
    assert call("PUT", f"{ADMIN}/accounts", {"account": "acme", "on": True}).status_code == 200
    asyncio.run(a_project())
    base = "/api/v1/console/projects/shop/ai-access"

    def make(limit=1, label="Chat"):
        made = call("POST", base, {"label": label, "limit": limit}, "owner")
        assert made.status_code == 201, made.text
        return made.json()

    async def answer(body):
        ai.sent.append(body)
        return ai.reply(body) if callable(ai.reply) else ai.reply

    source.answer = answer
    ai = SimpleNamespace(**vars(source), call=call, make=make, base=base, sent=[], reply=plain())
    ai.source = source
    ai.made = make()

    def ask(body=None, secret=None, path=CHAT, **more):
        body = {"model": "acme/wise-1", "messages": HELLO, **more} if body is None else body
        return client.post(path, headers={"Authorization": f"Bearer {secret or ai.made['secret']}"}, json=body)

    ai.ask = ask
    return ai


def kept(made) -> AiKey:
    async def read():
        async with session_scope() as session:
            return await session.get(AiKey, made["key"]["hash"])
    return asyncio.run(read())


def charged() -> list[AiUsageEvent]:
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(AiUsageEvent)))
    return asyncio.run(read())


def spend(made, micro: int) -> None:
    async def write():
        async with session_scope() as session:
            await session.execute(
                update(AiKey).where(AiKey.id == made["key"]["hash"])
                .values(used_micro_usd=micro, month=charging.this_month())
            )
    asyncio.run(write())


# The key

def test_a_key_is_ours_and_shown_once(ai):
    assert ai.made["secret"].startswith("tai_") and ai.made["baseUrl"] == "http://127.0.0.1:8088/ai/v1"
    listed = ai.call("GET", ai.base, who="owner")
    assert ai.made["secret"] not in listed.text and "openrouter" not in listed.text.lower()
    assert listed.json()["keys"] == [ai.made["key"]] and listed.json()["configured"] is True
    row = kept(ai.made)
    assert ai.made["secret"] not in (row.secret_hash, row.ends_in) and row.limit_micro_usd == 1_000_000
    assert not any(ai.made["secret"] in "".join(e) for e in events())


def test_a_key_is_changed_paused_and_revoked_like_any_other(ai):
    at = f"{ai.base}/{ai.made['key']['hash']}"
    spend(ai.made, 500_000)
    assert ai.call("PATCH", at, {"limit": 0.4}, "owner").status_code == 422
    assert ai.call("PATCH", at, {"limit": 2}, "owner").json()["limit"] == 2
    assert ai.call("PATCH", at, {"disabled": True}, "owner").json()["disabled"] is True
    assert ai.ask().status_code == 403
    assert ai.call("PATCH", at, {"disabled": False}, "owner").json()["used"] == 0.5
    assert ai.call("DELETE", at, who="owner").status_code == 204
    assert ai.ask().status_code == 401 and kept(ai.made) is None
    assert ai.sent == []


def test_the_teams_own_list_has_it_and_another_team_cant_reach_it(ai):
    hash_ = ai.made["key"]["hash"]
    rows = ai.call("GET", "/api/v1/ai/keys", who="owner").json()
    assert [(r["hash"], r["label"], r["limit"], r["project"]) for r in rows] == [(hash_, "Chat", 1.0, "shop")]
    for method, body in (("PATCH", {"limit": 5}), ("DELETE", None)):
        assert ai.call(method, f"/api/v1/ai/keys/{hash_}", body, "other").status_code == 404
    assert ai.call("PATCH", f"/api/v1/ai/keys/{hash_}", {"limit": 3}, "owner").json()["limit"] == 3
    assert ai.call("DELETE", f"/api/v1/ai/keys/{hash_}", who="owner").status_code == 200


def test_the_teams_most_for_one_key_holds(ai):
    set_plugin("acme", "ai", most="5")
    assert ai.call("POST", ai.base, {"label": "Dear", "limit": 6}, "owner").status_code == 422


@pytest.mark.parametrize("limit", [0, -1, 1e12, 0.0000001])
def test_a_limit_is_an_amount_that_makes_sense(ai, limit):
    assert ai.call("POST", ai.base, {"label": "Odd", "limit": limit}, "owner").status_code == 422


# Who may use it

def test_only_accounts_that_a_platform_admin_let_in(ai):
    accounts = ai.call("GET", f"{ADMIN}/accounts").json()
    by = {a["account"]: (a["on"], a["always"]) for a in accounts}
    assert by["acme"] == (True, False) and by["other"] == (False, False)
    assert any(on and always for on, always in by.values())
    assert ai.call("GET", "/api/v1/console/llm-models", who="owner").json()["usable"] is True
    assert ai.call("GET", "/api/v1/console/llm-models", who="other").json()["usable"] is False
    assert ai.call("PUT", f"{ADMIN}/accounts", {"account": "acme", "on": False}).status_code == 200
    assert ai.ask().status_code == 403 and ai.sent == []
    assert ai.call("GET", ai.base, who="owner").json()["configured"] is False
    assert len(events("ai.account")) == 2
    assert ai.call("PUT", f"{ADMIN}/accounts", {"account": "nobody", "on": True}).status_code == 404
    assert ai.call("PUT", f"{ADMIN}/accounts", {"account": "other", "on": True}, "owner").status_code == 403


def test_a_suspended_account_gets_no_answers(ai):
    async def suspend():
        async with session_scope() as session:
            await session.execute(update(Tenant).where(Tenant.slug == "acme").values(status="suspended"))
    asyncio.run(suspend())
    assert ai.ask().status_code == 403 and ai.sent == []


@pytest.mark.parametrize("secret", ["tai_wrong", KEY, "x"])
def test_an_unknown_key_gets_nothing(ai, secret):
    answer = ai.ask(secret=secret)
    assert answer.status_code == 401 and answer.json()["error"]["code"] == "invalid_api_key"
    assert ai.client.post(CHAT, json={}).status_code == 401 and ai.sent == []


def test_a_plugin_that_is_off_answers_nothing(ai):
    assert ai.call("PUT", "/api/v1/admin/plugins/ai", {"enabled": False}).status_code == 200
    assert ai.ask().status_code == 403 and ai.sent == []


# Asking

def test_models_that_are_on_are_listed(ai):
    answer = ai.client.get("/ai/v1/models", headers={"Authorization": f"Bearer {ai.made['secret']}"})
    assert [m["id"] for m in answer.json()["data"]] == ["acme/embed", "acme/wise-1"]
    assert "openrouter" not in answer.text.lower()


def test_an_answer_is_passed_on_and_charged(ai):
    answer = ai.ask(temperature=0.2, max_tokens=50, user="ann@shop.example", trace={"a": 1})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["choices"][0]["message"]["content"] == "Hi there" and body["model"] == "acme/wise-1"
    assert body["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    assert body["id"] != "gen-123" and not {"provider", "cost"} & body.keys() and "native" not in answer.text
    [sent] = ai.sent
    assert (sent["temperature"], sent["max_tokens"]) == (0.2, 50) and not {"user", "trace"} & sent.keys()
    assert sent["provider"]["max_price"] == {"prompt": 1.0, "completion": 2.0}
    [event] = charged()
    assert (event.cost_micro_usd, event.billed_micro_usd, event.prompt_tokens, event.model) == (20, 20, 10, "acme/wise-1")
    assert event.key_id == ai.made["key"]["hash"] and event.took_ms is not None
    row = kept(ai.made)
    assert (row.used_micro_usd, row.held_micro_usd) == (20, 0) and row.last_used_at is not None
    assert ai.call("GET", ai.base, who="owner").json()["keys"][0]["used"] == 0.00002


def test_the_source_sees_its_own_key_and_nothing_about_us(ai):
    ai.ask()
    path, request = ai.source.asked[-1]
    assert path == "/chat/completions" and request.headers["authorization"] == f"Bearer {KEY}"
    assert not {"http-referer", "x-title", "x-forwarded-for", "cookie"} & set(request.headers.keys())


@pytest.mark.parametrize(("more", "says"), [
    ({"models": ["acme/other"]}, "models"), ({"provider": {"sort": "price"}}, "provider"),
    ({"plugins": [{"id": "web"}]}, "plugins"), ({"web_search_options": {}}, "web_search_options"),
    ({"route": "fallback"}, "route"), ({"n": 2}, "n"), ({"max_tokens": 0}, "max_tokens"), ({"max_tokens": True}, "max_tokens"),
    ({"tools": [{"type": "openrouter:web_search"}]}, "tools"), ({"messages": []}, "messages"), ({"messages": "x"}, "messages"),
    ({"messages": [{"role": "user", "content": [{"type": "file", "file": {}}]}]}, "messages"),
    ({"modalities": ["audio"]}, "modalities"),
])
def test_what_would_cost_more_or_go_elsewhere_is_refused(ai, more, says):
    answer = ai.ask(**more)
    assert answer.status_code == 400 and says in answer.json()["error"]["message"], answer.text
    assert ai.sent == [] and kept(ai.made).held_micro_usd == 0


@pytest.mark.parametrize("id", ["acme/small", "acme/wise-1:online", "openrouter/auto", "", None, 5])
def test_a_model_that_is_off_isnt_there(ai, id):
    answer = ai.ask(model=id)
    assert answer.status_code in (400, 404) and ai.sent == []


@pytest.mark.parametrize("body", ["text", [1], 5])
def test_something_else_than_a_question(ai, body):
    assert ai.ask(body).status_code == 400


def test_a_body_that_isnt_json_or_is_too_big(ai):
    headers = {"Authorization": f"Bearer {ai.made['secret']}"}
    assert ai.client.post(CHAT, headers=headers, content=b"{").status_code == 400
    assert ai.client.post(CHAT, headers=headers, content=b" " * (10 * 1024 * 1024 + 1)).status_code == 413


# The limit

def test_a_request_that_could_pass_the_limit_isnt_sent(ai):
    spend(ai.made, 999_990)
    answer = ai.ask(max_tokens=4000)
    assert answer.status_code == 402 and answer.json()["error"]["code"] == "insufficient_quota"
    assert ai.sent == [] and kept(ai.made).held_micro_usd == 0


def test_the_answer_is_as_long_as_the_limit_affords(ai):
    spend(ai.made, 1_000_000 - 1_000)
    assert ai.ask().status_code == 200
    assert 100 <= ai.sent[0]["max_tokens"] < 500
    ai.ask()
    assert ai.ask(max_tokens=10).status_code == 200


def test_a_new_month_starts_from_nothing(ai):
    async def last_month():
        async with session_scope() as session:
            await session.execute(update(AiKey).values(used_micro_usd=1_000_000, month="2020-01"))
    asyncio.run(last_month())
    assert ai.call("GET", ai.base, who="owner").json()["keys"][0]["used"] == 0
    assert ai.ask().status_code == 200 and kept(ai.made).used_micro_usd == 20


def test_two_at_once_cant_pass_the_limit_together(ai):
    key = ai.made["key"]["hash"]

    async def both():
        return await at_once(*[lambda session: charging.hold_in(session, key, 600_000)] * 2)

    results = asyncio.run(both())
    assert results.count(True) == 1, results
    assert kept(ai.made).held_micro_usd == 600_000


def test_what_another_process_left_held_is_let_go(ai, monkeypatch):
    async def hold():
        async with session_scope() as session:
            return await charging.hold_in(session, ai.made["key"]["hash"], 1_000_000)
    assert asyncio.run(hold()) is True
    assert ai.ask(max_tokens=10).status_code == 402
    monkeypatch.setattr(charging, "PROCESS", "the next one")
    assert ai.ask().status_code == 200 and kept(ai.made).held_micro_usd == 0


def test_a_cost_that_isnt_said_is_worked_out(ai):
    ai.reply = plain(usage={"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000})
    ai.ask()
    assert charged()[0].cost_micro_usd == 3000


# When it goes wrong

@pytest.mark.parametrize(("status", "ours"), [
    (400, 400), (401, 503), (402, 503), (404, 503), (408, 504), (429, 429), (500, 502), (503, 502),
])
def test_a_refusal_is_ours_and_costs_nothing(ai, status, ours, caplog):
    ai.reply = httpx.Response(status, json={"error": {"code": status, "message": "OpenRouter says Hello no", "metadata": {"raw": "x"}}})
    with caplog.at_level(logging.DEBUG, logger="app"):
        answer = ai.ask()
    assert answer.status_code == ours and "openrouter" not in answer.text.lower()
    assert answer.json()["error"]["message"] and charged() == [] and kept(ai.made).held_micro_usd == 0
    assert "Hello" not in caplog.text and KEY not in caplog.text and ai.made["secret"] not in caplog.text


def test_an_error_in_an_answer_is_an_error(ai):
    ai.reply = httpx.Response(200, json={"error": {"code": 502, "message": "Provider returned error"}})
    assert ai.ask().status_code == 502 and kept(ai.made).held_micro_usd == 0


def test_a_source_that_is_away(ai):
    def gone(_):
        raise httpx.ConnectError("no route to openrouter.ai")
    ai.reply = gone
    answer = ai.ask()
    assert answer.status_code == 502 and "openrouter" not in answer.text.lower() and charged() == []
    assert kept(ai.made).held_micro_usd == 0


# In pieces

def read(answer) -> list:
    return [line[6:] for line in answer.text.splitlines() if line.startswith("data: ")]


def test_a_stream_is_passed_on_in_pieces(ai):
    last = piece("", usage=USAGE)
    ai.reply = httpx.Response(200, content=events_of(piece("Hi "), piece("there"), last))
    answer = ai.ask(stream=True, stream_options={"include_usage": True})
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/event-stream")
    said = read(answer)
    assert said[-1] == "[DONE]"
    parts = [json.loads(s) for s in said[:-1]]
    assert "".join(c["delta"].get("content") or "" for p in parts for c in p["choices"]) == "Hi there"
    assert parts[-1]["choices"] == [] and parts[-1]["usage"]["total_tokens"] == 15
    assert len({p["id"] for p in parts}) == 1
    assert "openrouter" not in answer.text.lower() and "SomeCloud" not in answer.text and "cost" not in answer.text
    assert charged()[0].cost_micro_usd == 20 and kept(ai.made).held_micro_usd == 0


def test_use_is_told_only_when_asked_for(ai):
    ai.reply = httpx.Response(200, content=events_of(piece("Hi", usage=USAGE)))
    assert "usage" not in ai.ask(stream=True).text


def test_a_stream_that_breaks_says_so_and_is_charged(ai):
    broken = {"id": "x", "error": {"code": 502, "message": "OpenRouter: provider disconnected"},
              "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}]}
    ai.reply = httpx.Response(200, content=events_of(piece("x" * 4000), broken))
    answer = ai.ask(stream=True)
    assert json.loads(read(answer)[-1])["error"]["message"] and "openrouter" not in answer.text.lower()
    assert charged()[0].cost_micro_usd >= 2000 and kept(ai.made).held_micro_usd == 0


def test_a_stream_that_is_refused_has_the_right_status(ai):
    ai.reply = httpx.Response(429, json={"error": {"code": 429, "message": "slow down"}})
    assert ai.ask(stream=True).status_code == 429 and kept(ai.made).held_micro_usd == 0


def test_who_hangs_up_is_charged_for_the_whole_answer(ai):
    from app.modules.ai import gateway

    async def go():
        finish = asyncio.Event()

        async def slowly():
            yield events_of(piece("Hi"), done=False)
            await finish.wait()
            yield events_of(piece(" there", usage=USAGE))

        def answer(_):
            return httpx.Response(200, content=slowly())

        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            async with session_scope() as session:
                assert await charging.hold_in(session, ai.made["key"]["hash"], 1000)
            asked = gateway.Asked(
                team=await team_id("acme"), key=ai.made["key"]["hash"], held=1000, model=MODEL, path="chat/completions",
                body={"stream": True}, secret=KEY, size=10, tell_usage=False,
            )
            answering = gateway.Answering(http, asked)
            pieces = answering.pieces()
            await anext(pieces)
            await pieces.aclose()
            finish.set()
            await answering.work

    asyncio.run(go())
    assert charged()[0].cost_micro_usd == 20 and kept(ai.made).held_micro_usd == 0


MODEL = SimpleNamespace(id="acme/wise-1", price_in=Decimal("0.000001"), price_out=Decimal("0.000002"))


# Embeddings, and trying one

def test_embeddings(ai):
    ai.reply = httpx.Response(200, json={
        "object": "list", "model": "x", "data": [{"object": "embedding", "index": 0, "embedding": [0.1]}],
        "usage": {"prompt_tokens": 100, "total_tokens": 100}, "provider": "SomeCloud",
    })
    answer = ai.ask({"model": "acme/embed", "input": ["one", "two"], "user": "x"}, path="/ai/v1/embeddings")
    assert answer.status_code == 200, answer.text
    assert answer.json()["data"][0]["embedding"] == [0.1] and "SomeCloud" not in answer.text
    assert ai.sent[0]["input"] == ["one", "two"] and "user" not in ai.sent[0]
    assert charged()[0].cost_micro_usd == 100
    assert ai.ask({"model": "acme/embed", "input": []}, path="/ai/v1/embeddings").status_code == 400
    assert ai.ask({"model": "acme/wise-1", "input": "x"}, path="/ai/v1/embeddings").status_code == 400
    assert ai.ask(model="acme/embed").status_code == 400


def test_a_model_can_be_tried_on_its_page(ai):
    path = "/api/v1/console/llm-models/try"
    answer = ai.call("POST", path, {"id": "acme/wise-1", "text": "Hello"}, "owner")
    assert answer.json() == {"text": "Hi there", "cost": 0.00002} and ai.sent[0]["max_tokens"] <= 500
    assert charged()[0].key_id is None
    assert ai.call("POST", path, {"id": "acme/wise-1", "text": "Hello"}, "member").status_code == 403
    assert ai.call("POST", path, {"id": "acme/wise-1", "text": "Hello"}, "other").status_code == 403
    assert ai.call("POST", path, {"id": "acme/small", "text": "Hello"}, "owner").status_code == 404
    assert ai.call("POST", path, {"id": "acme/wise-1", "text": " "}, "owner").status_code == 422
    codes = [ai.call("POST", path, {"id": "acme/wise-1", "text": "Hello"}, "owner").status_code for _ in range(12)]
    assert 429 in codes


def test_too_many_in_a_minute(ai, monkeypatch):
    from app.modules.ai import gateway_api
    monkeypatch.setattr(gateway_api, "A_MINUTE", 2)
    answers = [ai.ask(max_tokens=5) for _ in range(3)]
    assert [a.status_code for a in answers] == [200, 200, 429] and int(answers[-1].headers["retry-after"]) >= 1


def test_one_that_cant_be_told_to_stop_is_held_for_its_longest_answer():
    wise = _read(model("acme/long", "Acme: Long", supported_parameters=[]), CHAT_KIND)
    question = read_chat({"messages": HELLO, "max_tokens": 5}, wise)
    assert question.answer == 4096 and longest_for(question, wise, 5000) is None


def test_pictures_are_counted_and_not_their_bytes():
    wise = _read(model("acme/wise-1", "Acme: Wise 1"), CHAT_KIND)
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 500_000}}
    question = read_chat({"messages": [{"role": "user", "content": [picture, {"type": "text", "text": "What?"}]}]}, wise)
    assert 10_000 < question.size < 10_200
