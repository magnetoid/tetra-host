"""What a request to a model may cost is never less than what was held for it, and everything held is let go."""

import asyncio
import json

import httpx
import pytest

from app.modules.ai import charging, gateway
from app.modules.ai.asking import Stopped, read_chat, sent
from app.modules.ai.models import CHAT, _read
from tests.ai_source import KEY, model, source_fixture  # noqa: F401
from tests.test_llm_inference import ADMIN, HELLO, USAGE, ai, charged, kept, piece, plain  # noqa: F401

LONG = "word " * 20_000
PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 500_000}}


def wise(**more):
    return _read(model("acme/wise-1", "Acme: Wise 1", **more), CHAT)


def said(*parts) -> list:
    return [{"role": "user", "content": list(parts)}]


@pytest.mark.parametrize("more", [
    {"messages": [{"role": "user", "type": "image_url", "content": LONG}]},
    {"messages": HELLO, "tools": [{"type": "function", "function": {"name": "f", "parameters": {"type": "image_url", "d": LONG}}}]},
    {"messages": HELLO, "response_format": {"type": "image_url", "d": LONG}},
])
def test_no_text_is_hidden_from_the_count(more):
    question = read_chat(more, wise(supported_parameters=["tools", "max_tokens", "response_format"]))
    assert question.size >= len(LONG)


def test_only_what_is_known_of_a_message_is_passed_on():
    messages = [{"role": "user", "images": [LONG], "content": [
        {**PICTURE, "more": LONG, "image_url": {**PICTURE["image_url"], "detail": "low", "more": LONG}}, {"type": "text", "text": "What?"},
    ]}]
    question = read_chat({"messages": messages}, wise())
    assert question.body["messages"] == said(
        {"type": "image_url", "image_url": {**PICTURE["image_url"], "detail": "low"}}, {"type": "text", "text": "What?"}
    )
    assert 50_000 <= question.size < 50_300


@pytest.mark.parametrize("url", ["data:text/plain," + LONG, "data:application/pdf;base64,AAAA", "file:///etc/passwd", 5, None])
def test_a_picture_is_a_picture(url):
    with pytest.raises(Stopped):
        read_chat({"messages": said({"type": "image_url", "image_url": {"url": url}})}, wise())


def test_only_places_that_keep_to_the_length_are_asked():
    able = wise(supported_parameters=["max_tokens", "reasoning"])
    question = read_chat({"messages": HELLO, "temperature": 1, "reasoning_effort": "low", "max_tokens": 5}, able)
    body = sent(question, able, 5, stream=False)
    assert body["provider"]["require_parameters"] is True and body["max_tokens"] == 5
    # What the model doesn't know would leave nobody to ask.
    assert "temperature" not in body and "reasoning_effort" not in body and body["reasoning"] == {"effort": "low"}
    endless = wise(supported_parameters=[])
    assert "max_tokens" not in sent(read_chat({"messages": HELLO}, endless), endless, 4096, stream=False)
    with pytest.raises(Stopped):
        read_chat({"messages": HELLO, "tools": [{"type": "function", "function": {"name": "f"}}]}, endless)


def test_an_answer_that_breaks_off_costs_all_that_was_held(ai):  # noqa: F811
    def slow(_):
        raise httpx.ReadTimeout("too slow")
    ai.reply = slow
    assert ai.ask(max_tokens=1000).status_code == 502
    [event] = charged()
    assert event.cost_micro_usd >= 2000 and kept(ai.made).held_micro_usd == 0


def test_an_answer_that_cant_be_read_is_paid_for(ai):  # noqa: F811
    ai.reply = httpx.Response(200, content=b"<html>")
    assert ai.ask(max_tokens=1000).status_code == 502 and charged()[0].cost_micro_usd >= 2000


def test_what_cant_be_charged_now_is_charged_later(ai, monkeypatch):  # noqa: F811
    real, tries = charging.session_scope, []

    def locked():
        tries.append(1)
        raise RuntimeError("database is locked")

    monkeypatch.setattr(charging, "WAITS", (0, 0))
    monkeypatch.setattr(charging, "session_scope", locked)
    assert ai.ask(max_tokens=10).status_code == 200 and len(tries) == 3
    monkeypatch.setattr(charging, "session_scope", real)
    assert kept(ai.made).held_micro_usd > 0
    assert ai.ask(max_tokens=10).status_code == 200
    assert len(charged()) == 2 and (kept(ai.made).used_micro_usd, kept(ai.made).held_micro_usd) == (40, 0)


def test_the_last_list_is_used_when_a_new_one_cant_be_read(ai):  # noqa: F811
    assert ai.ask().status_code == 200
    asyncio.run(ai.client.app.state.cache.delete("ai:models"))
    real = ai.source.models
    ai.source.models = None  # No list.
    assert ai.ask().status_code == 200
    ai.source.models = real


def test_the_page_opens_without_a_list(source):
    source.models = None
    assert source.client.put(f"{ADMIN}/source", headers=source.people.platform, json={"key": KEY}).status_code == 200
    page = source.client.get("/api/v1/console/llm-models", headers=source.people.platform)
    assert page.status_code == 200 and page.json()["source"] and page.json()["models"] == []
    assert "can't be read now" in page.json()["problem"]


def test_an_account_that_isnt_let_in_gets_no_key(ai):  # noqa: F811
    assert ai.call("PUT", f"{ADMIN}/accounts", {"account": "acme", "on": False}).status_code == 200
    asked = len(ai.source.asked)
    answer = ai.call("POST", "/api/v1/ai/keys", {"label": "Chat", "limit": 1}, "owner")
    assert answer.status_code == 403 and "openrouter" not in answer.text.lower() and len(ai.source.asked) == asked


@pytest.mark.parametrize("odd", ["\u2028", "\u2029", "\x85", "\x0b"])
def test_odd_ends_of_lines_are_text(ai, odd):  # noqa: F811
    lines = [f"data: {json.dumps(p, ensure_ascii=False)}\r\n\r\n" for p in (piece(f"a{odd}b"), piece("", usage=USAGE))]
    ai.reply = httpx.Response(200, content="".join([*lines, "data: [DONE]\n\n"]).encode())
    with ai.client.stream("POST", "/ai/v1/chat/completions", headers={"Authorization": f"Bearer {ai.made['secret']}"},
                          json={"model": "acme/wise-1", "messages": HELLO, "stream": True}) as answer:
        text = b"".join(answer.iter_bytes()).decode()
    if odd == "\x0b":
        text = text.replace("\\u000b", odd)
    assert f"a{odd}b" in text and charged()[0].cost_micro_usd == 20


def test_counts_that_are_too_large_to_keep(ai):  # noqa: F811
    ai.reply = plain(usage={**USAGE, "prompt_tokens": 10**12})
    assert ai.ask(max_tokens=10).status_code == 200 and charged()[0].cost_micro_usd == 20
    assert gateway.under_way == {}
