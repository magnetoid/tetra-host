"""Where the models come from, as tests see it: nothing leaves the machine."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from tests.plugin_people import seed_people

KEY = "sk-or-v1-a-real-looking-key-7f3a"


def model(id: str, name: str, *, prompt="0.000001", completion="0.000002", **more) -> dict:
    found = {
        "id": id, "name": name, "description": f"{name} is a model. Ask for it on [OpenRouter](https://openrouter.ai).",
        "context_length": 128000, "expiration_date": None,
        "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
        "pricing": {"prompt": prompt, "completion": completion},
        "top_provider": {"max_completion_tokens": 4096}, "supported_parameters": ["tools", "max_tokens", "temperature"],
    }
    return {**found, **more}


MODELS = [
    model("acme/wise-1", "Acme: Wise 1"),
    model("acme/small", "Acme: Small", prompt="0", completion="0"),
    model("acme/steps", "Acme: Steps", pricing={
        "prompt": "0.000001", "completion": "0.000002",
        "overrides": [{"min_prompt_tokens": 1000, "prompt": "0.000003", "completion": "0.000004"}],
    }),
    model("acme/varies", "Acme: Varies", prompt="-1", completion="-1"),
    model("openrouter/auto", "Auto Router"),
    model("acme/painter", "Acme: Painter", architecture={"input_modalities": ["text"], "output_modalities": ["text", "image"]}),
]
EMBEDDINGS = [model(
    "acme/embed", "Acme: Embed", completion="0",
    architecture={"input_modalities": ["text"], "output_modalities": ["embeddings"]}, supported_parameters=[],
)]


@pytest.fixture(name="source")
def source_fixture(client, monkeypatch):
    """``state.asked`` is what reached the source, ``state.answer`` what it says to a question for a model."""
    state = SimpleNamespace(client=client, asked=[], down=False, key=KEY, about_key={}, models=list(MODELS), answer=None)

    async def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        state.asked.append((path, request))
        if state.down:
            return httpx.Response(400, json={"error": {"code": 400, "message": "OpenRouter is down"}})
        if path == "/models" and state.models is None:
            return httpx.Response(400, json={"error": {"code": 400, "message": "OpenRouter is down"}})
        if path == "/models":
            return httpx.Response(200, json={"data": state.models})
        if path == "/embeddings/models":
            return httpx.Response(200, json={"data": EMBEDDINGS})
        if request.headers.get("authorization") != f"Bearer {state.key}":
            return httpx.Response(401, json={"error": {"code": 401, "message": "No auth"}})
        if path == "/key":
            return httpx.Response(200, json={"data": {"label": "panel", "limit": None, **state.about_key}})
        return await state.answer(json.loads(request.content))

    client.app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    for key in ("ai:models", "ai:models:last"):
        asyncio.run(client.app.state.cache.delete(key))
    state.people = seed_people(client)
    return state
