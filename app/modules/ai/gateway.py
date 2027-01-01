"""Passes a question on to the source, and its answer back without a word about who that is.

The source is read by a task of its own. It goes on to the end when the app hangs up, since the answer is paid for, and
charges what it cost. Neither questions nor answers are kept or logged."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from time import monotonic, time
from typing import Any
from uuid import uuid4

import httpx

from app.modules.ai.asking import Stopped
from app.modules.ai.charging import micro, settle
from app.modules.ai.models import Model
from app.services.openrouter import OPENROUTER_API

logger = logging.getLogger(__name__)

LONGEST_SECONDS = 900
_TIMEOUT = httpx.Timeout(300, connect=10, pool=10)
# Roughly, for an answer that ended with an error before it said what it cost.
_LETTERS_OF_A_TOKEN = 4
_LARGEST_COUNT = 2**31 - 1  # What a column holds.
_TOLD = ("role", "content", "refusal", "reasoning", "reasoning_details", "tool_calls")
_AWAY = Stopped(502, "The model can't be reached now. Try again in a minute.", "model_unavailable")

# The answers under way, so that none is forgotten when its app hangs up.
under_way: dict[asyncio.Task[None], str] = {}


@dataclass(frozen=True)
class Asked:
    """``key`` is None for a try on the page. ``held`` is the most it can cost, in millionths of a dollar, and ``size`` the
    question's tokens at most."""

    team: str
    key: str | None
    held: int
    model: Model
    path: str
    body: dict[str, Any]
    secret: str
    size: int
    tell_usage: bool


class Answering:
    """Starts at once. Read it with ``whole`` or, for a stream, ``pieces``."""

    def __init__(self, http_client: httpx.AsyncClient, asked: Asked) -> None:
        self.http_client = http_client
        self.asked = asked
        self.id = f"chatcmpl-{uuid4().hex}"
        self.made_at = int(time())
        self.usage: dict[str, Any] = {}
        self.letters = 0
        self.maybe_paid = False
        # Whether it ended without a word about its end, so that it may have cost anything up to the most.
        self.lost = False
        self.charged = 0
        # What is ready for the app: pieces, or the whole answer, or why there is none. None is the end.
        self.ready: asyncio.Queue[dict[str, Any] | Stopped | None] = asyncio.Queue()
        self.work = asyncio.create_task(self._run())
        under_way[self.work] = asked.key or asked.team
        self.work.add_done_callback(lambda task: under_way.pop(task, None))

    async def whole(self) -> dict[str, Any]:
        answer = await self.ready.get()
        await self._end()
        if isinstance(answer, Stopped):
            raise answer
        assert answer is not None
        return answer

    async def _end(self) -> None:
        """Until it is charged, so that who asks again at once finds the limit as it is."""
        while await self.ready.get() is not None:
            pass

    async def pieces(self) -> AsyncIterator[bytes]:
        """As server-sent events. The first is empty and comes when the source has agreed to answer; until then a
        ``Stopped`` is raised, and after it an error is one of the pieces."""
        first = await self.ready.get()
        if isinstance(first, Stopped):
            await self._end()
            raise first
        yield b": ok\n\n"
        while (piece := await self.ready.get()) is not None:
            if isinstance(piece, Stopped):
                await self._end()
                yield _event(piece.body())
                return
            yield _event(piece) if piece else b": wait\n\n"
        yield b"data: [DONE]\n\n"

    # The task

    async def _run(self) -> None:
        began = monotonic()
        try:
            async with asyncio.timeout(LONGEST_SECONDS):
                await (self._stream() if self.asked.body.get("stream") else self._whole())
        except Stopped as exc:
            self.ready.put_nowait(exc)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            self.ready.put_nowait(_AWAY)
        except (httpx.HTTPError, TimeoutError) as exc:
            self.maybe_paid = self.lost = True
            logger.warning("An AI model broke off: %s", type(exc).__name__)
            self.ready.put_nowait(_AWAY)
        except Exception as exc:
            # Without its text, which may have the question in it.
            logger.error("An answer of an AI model couldn't be read: %s", type(exc).__name__)
            self.ready.put_nowait(_AWAY)
        finally:
            await self._charge(round((monotonic() - began) * 1000))
            self.ready.put_nowait(None)

    async def _charge(self, took_ms: int) -> None:
        asked = self.asked
        event = None
        if self.maybe_paid:
            tokens_in, tokens_out = (_count(self.usage, n) for n in ("prompt_tokens", "completion_tokens"))
            if not self.usage:
                tokens_in, tokens_out = asked.size // _LETTERS_OF_A_TOKEN, self.letters // _LETTERS_OF_A_TOKEN
            cost = _cost(self.usage)
            if cost is not None:
                self.charged = micro(cost)
            elif self.lost:
                self.charged = asked.held
            else:
                self.charged = micro(
                    Decimal(tokens_in * (asked.model.price_in or 0) + tokens_out * (asked.model.price_out or 0))
                )
            event = dict(
                tenant_id=asked.team, model=asked.model.id[:120], prompt_tokens=tokens_in, completion_tokens=tokens_out,
                cost_micro_usd=self.charged, billed_micro_usd=self.charged, request_id=self.id, key_id=asked.key, took_ms=took_ms,
            )
        await settle(asked.key, asked.held, event)

    def _request(self) -> dict[str, Any]:
        return {
            "method": "POST", "url": f"{OPENROUTER_API}/{self.asked.path}", "json": self.asked.body,
            "headers": {"Authorization": f"Bearer {self.asked.secret}"}, "timeout": _TIMEOUT, "follow_redirects": False,
        }

    async def _whole(self) -> None:
        answer = await self.http_client.request(**self._request())
        said = _read(answer.content)
        if answer.status_code == 200 and not said:
            self.maybe_paid = self.lost = True
        if answer.status_code != 200 or not said or (said.get("error") and not said.get("choices")):
            raise self._refusal(said, answer.status_code)
        self._note(said)
        if self.asked.path == "embeddings":
            self.ready.put_nowait({
                "object": "list", "model": self.asked.model.id, "usage": self._told_usage(chat=False),
                "data": [{k: d.get(k) for k in ("object", "index", "embedding")} for d in _dicts(said.get("data"))],
            })
            return
        choices = []
        for choice in _dicts(said.get("choices")):
            if choice.get("error") or choice.get("finish_reason") == "error":
                raise self._refusal(choice, 502)
            message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
            self.letters += len(str(message.get("content") or ""))
            choices.append({
                "index": choice.get("index", 0), "finish_reason": choice.get("finish_reason"),
                "logprobs": choice.get("logprobs"),
                "message": {"role": "assistant", "content": None, **{k: message[k] for k in _TOLD if k in message}},
            })
        self.ready.put_nowait(self._form("chat.completion", choices) | {"usage": self._told_usage()})

    async def _stream(self) -> None:
        async with self.http_client.stream(**self._request()) as answer:
            if answer.status_code != 200:
                raise self._refusal(_read(await answer.aread()), answer.status_code)
            if "json" in answer.headers.get("content-type", ""):
                raise self._refusal(_read(await answer.aread()), 502)
            self.ready.put_nowait({})
            ended = False
            # It may have cost something from here on, and says how much only at the end.
            self.maybe_paid = self.lost = True
            async for line in _lines(answer):
                if line.startswith(":"):
                    self.ready.put_nowait({})
                if not line.startswith("data:"):
                    continue
                text = line[5:].strip()
                if text == "[DONE]":
                    break
                said = _read(text)
                self._note(said)
                if said.get("error"):
                    self.lost = False
                    raise self._refusal(said, 502)
                choices = []
                for choice in _dicts(said.get("choices")):
                    delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
                    told = {k: delta[k] for k in _TOLD if delta.get(k) is not None}
                    self.letters += len(json.dumps({k: v for k, v in told.items() if k != "role" and v}))
                    finish = None if ended else choice.get("finish_reason")
                    if ended and not any(told.get(k) for k in _TOLD if k != "role"):
                        continue  # The one that says what it cost.
                    choices.append({
                        "index": choice.get("index", 0), "delta": told, "finish_reason": finish,
                        "logprobs": choice.get("logprobs"),
                    })
                    ended = ended or finish is not None
                if choices:
                    self.ready.put_nowait(self._form("chat.completion.chunk", choices))
        if self.asked.tell_usage:
            self.ready.put_nowait(self._form("chat.completion.chunk", []) | {"usage": self._told_usage()})

    def _form(self, object_: str, choices: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "id": self.id, "object": object_, "created": self.made_at, "model": self.asked.model.id, "choices": choices,
        }

    def _note(self, said: dict[str, Any]) -> None:
        """An answer has come, so it is paid for."""
        if isinstance(said.get("usage"), dict):
            self.usage = said["usage"]
        if said.get("choices") or said.get("data") or self.usage:
            self.maybe_paid = True

    def _told_usage(self, *, chat: bool = True) -> dict[str, Any]:
        names = ("prompt_tokens", "completion_tokens", "total_tokens") if chat else ("prompt_tokens", "total_tokens")
        told: dict[str, Any] = {name: _count(self.usage, name) for name in names}
        for group, name in (("prompt_tokens_details", "cached_tokens"), ("completion_tokens_details", "reasoning_tokens")):
            details = self.usage.get(group)
            if isinstance(details, dict) and _count(details, name):
                told[group] = {name: _count(details, name)}
        return told

    def _refusal(self, said: dict[str, Any], status: int) -> Stopped:
        """In our words: the source's may say who it is, or repeat the question."""
        error = said.get("error") if isinstance(said.get("error"), dict) else {}
        if status == 200 or status == 502:
            status = error.get("code") if isinstance(error.get("code"), int) else 502
        logger.warning("An AI model refused a request: %s", status)
        if status in (400, 413, 422):
            return Stopped(400, "The model doesn't take this request. Check its length and its settings.", "invalid_request")
        if status == 403:
            return Stopped(403, "The model doesn't answer this question.", "refused")
        if status == 429:
            return Stopped(429, "The model has too much to do now. Try again in a moment.", "rate_limit_exceeded", wait=5)
        if status in (401, 402):
            logger.error("The key for AI models isn't accepted, or has no money left: %s", status)
            return Stopped(503, "AI models aren't available now.", "model_unavailable")
        if status == 404:
            return Stopped(503, "This model isn't available now. Try again later, or another one.", "model_unavailable")
        if status in (408, 504):
            return Stopped(504, "The model took too long. Try again.", "timeout")
        return _AWAY


async def _lines(answer: httpx.Response) -> AsyncIterator[str]:
    """``aiter_lines`` of httpx also ends a line at characters that are text in JSON, such as U+2028."""
    rest = b""
    async for part in answer.aiter_bytes():
        *whole, rest = (rest + part).split(b"\n")
        for line in whole:
            yield line.rstrip(b"\r").decode("utf-8", "replace")
    if rest:
        yield rest.decode("utf-8", "replace")


def _event(data: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _read(text: bytes | str) -> dict[str, Any]:
    try:
        said = json.loads(text)
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def _count(usage: dict[str, Any], name: str) -> int:
    value = usage.get(name)
    return min(value, _LARGEST_COUNT) if isinstance(value, int) and value > 0 else 0


def _cost(usage: dict[str, Any]) -> Decimal | None:
    if usage.get("cost") is None:
        return None
    try:
        cost = Decimal(str(usage["cost"]))
    except InvalidOperation:
        return None
    return cost if cost.is_finite() and cost >= 0 else None
