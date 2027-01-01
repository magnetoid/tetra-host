"""``/ai/v1``: the models that are on, in the form of OpenAI's API, for apps with a key of their project."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AiKey
from app.modules.ai import charging, gateway
from app.modules.ai.accounts import may_use
from app.modules.ai.asking import (
    Question,
    Stopped,
    longest_for,
    most_it_costs,
    read_chat,
    read_embeddings,
    sent,
    wrong,
)
from app.modules.ai.keys import hash_of
from app.modules.ai.models import Model, NoModels, all_models, models_on
from app.modules.ai.source import source_key
from app.services.plugin_state import PluginStateService

router = APIRouter(prefix="/ai/v1", tags=["ai"])

A_MINUTE = 120
# The panel's other questions need connections too.
MOST_AT_ONCE = 50
MOST_OF_A_KEY = 10
LARGEST_BODY = 10 * 1024 * 1024


@dataclass(frozen=True)
class Caller:
    key: str
    team: str
    on: set[str]
    secret: str


async def _caller(request: Request) -> Caller:
    kind, _, secret = request.headers.get("authorization", "").partition(" ")
    unknown = Stopped(401, "This key isn't known. Use one from your project's AI access.", "invalid_api_key")
    if kind.lower() != "bearer" or not secret.strip():
        raise unknown
    async with session_scope() as session:
        key = await session.scalar(select(AiKey).where(AiKey.secret_hash == hash_of(secret.strip())))
        if key is None:
            raise unknown
        if key.disabled:
            raise Stopped(403, "This key is paused.", "key_paused")
        if not await PluginStateService(session, get_settings()).is_on("ai", key.tenant_id):
            raise Stopped(403, "AI models are switched off for this account.", "not_allowed")
        if not await may_use(session, key.tenant_id):
            raise Stopped(403, "This account can't use AI models.", "not_allowed")
        source = await source_key(session)
        if source is None or not source.value or not get_settings().enable_provider_actions:
            raise Stopped(503, "AI models aren't available now.", "model_unavailable")
        return Caller(key=key.id, team=key.tenant_id, on=await models_on(session), secret=source.value)


async def _models(request: Request, on: set[str]) -> dict[str, Model]:
    try:
        there = await all_models(request.app.state.http_client, request.app.state.cache)
    except NoModels as exc:
        raise Stopped(503, "AI models aren't available now.", "model_unavailable") from exc
    return {id: model for id, model in there.items() if id in on and model.fixed_price}


async def _body(request: Request) -> dict[str, Any]:
    read = bytearray()
    async for part in request.stream():
        read += part
        if len(read) > LARGEST_BODY:
            raise Stopped(413, "The request is larger than 10 MB.", "too_large")
    try:
        data = json.loads(read)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise wrong("The request has to be a JSON object.")
    return data


async def _in_turn(request: Request, who: str) -> None:
    turn = await request.app.state.rate_limiter.check(f"ai:{who}", A_MINUTE, 60)
    if not turn.allowed:
        raise Stopped(429, "Too many requests in a minute.", "rate_limit_exceeded", wait=turn.retry_after_seconds)
    busy = list(gateway.under_way.values())
    if busy.count(who) >= MOST_OF_A_KEY or len(busy) >= MOST_AT_ONCE:
        raise Stopped(429, "Too many requests at once.", "rate_limit_exceeded", wait=5)


async def _hold(caller: Caller, question: Question, model: Model) -> tuple[int, int]:
    """How long the answer may be, and what is held for it."""
    await charging.settle_what_is_owed()
    async with session_scope() as session:
        # Another request may take what was left between the two questions, and then it is asked again.
        for _ in range(3):
            left = await charging.left(session, caller.key)
            answer = longest_for(question, model, left)
            if answer is None:
                break
            amount = most_it_costs(question, model, answer)
            if await charging.hold_in(session, caller.key, amount):
                return answer, amount
    raise Stopped(
        402, f"This could cost more than the ${left / 1_000_000:.2f} that the key has left this month. Ask for a shorter "
             "answer with 'max_tokens', or raise the key's limit.", "insufficient_quota",
    )


async def _ask(request: Request, path: str) -> Response:
    caller = await _caller(request)
    await _in_turn(request, caller.key)
    data = await _body(request)
    model = (await _models(request, caller.on)).get(str(data.get("model") or ""))
    if model is None:
        raise Stopped(404, "There is no model like that, or it isn't switched on.", "model_not_found")
    question = (read_chat if path == "chat/completions" else read_embeddings)(data, model)
    stream = path == "chat/completions" and data.get("stream") is True
    options = data.get("stream_options")
    answer, held = await _hold(caller, question, model)
    answering = gateway.Answering(request.app.state.http_client, gateway.Asked(
        team=caller.team, key=caller.key, held=held, model=model, path=path, secret=caller.secret, size=question.size,
        body=sent(question, model, answer, stream=stream),
        tell_usage=isinstance(options, dict) and options.get("include_usage") is True,
    ))
    if not stream:
        return JSONResponse(await answering.whole())
    pieces = answering.pieces()
    first = await anext(pieces)

    async def all_of_them() -> AsyncIterator[bytes]:
        yield first
        async for piece in pieces:
            yield piece

    return StreamingResponse(
        all_of_them(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


def _stopped(exc: Stopped) -> JSONResponse:
    return JSONResponse(exc.body(), exc.status, headers={"Retry-After": str(exc.wait)} if exc.wait else None)


@router.get("/models")
async def ai_gateway_models(request: Request) -> Response:
    try:
        caller = await _caller(request)
        models = await _models(request, caller.on)
    except Stopped as exc:
        return _stopped(exc)
    return JSONResponse({"object": "list", "data": [
        {"id": m.id, "object": "model", "created": 0, "owned_by": m.id.partition("/")[0], "context_length": m.context}
        for m in models.values()
    ]})


@router.post("/chat/completions")
async def ai_gateway_chat(request: Request) -> Response:
    try:
        return await _ask(request, "chat/completions")
    except Stopped as exc:
        return _stopped(exc)


@router.post("/embeddings")
async def ai_gateway_embeddings(request: Request) -> Response:
    try:
        return await _ask(request, "embeddings")
    except Stopped as exc:
        return _stopped(exc)
