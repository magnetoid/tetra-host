"""What of a request is passed on to the source, and the most that it can cost.

Only what is known is passed on. What would choose another model or buy something besides the answer is refused, because
the limit of a key couldn't hold then."""

import json
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.modules.ai.charging import micro
from app.modules.ai.models import CHAT, EMBEDDINGS, MILLION, Model

# An answer's length when the request doesn't say, and the shortest that is worth sending.
USUAL_ANSWER = 16_384
SHORTEST_ANSWER = 100
# A picture is counted by its size in points, which isn't known here. Some models count tens of thousands for a large one.
TOKENS_OF_A_PICTURE = 50_000
# What a model is told about tools and the form of an answer besides what the app sent.
TOKENS_OF_RULES = 1_000

# Passed on when the model knows them. "reasoning_effort" goes into "reasoning".
_PASSED_ON = (
    "temperature", "top_p", "top_k", "min_p", "top_a", "frequency_penalty", "presence_penalty",
    "repetition_penalty", "seed", "stop", "logit_bias", "logprobs", "top_logprobs", "response_format",
    "structured_outputs", "tools", "tool_choice", "parallel_tool_calls", "reasoning", "verbosity",
)
_OF_A_MESSAGE = ("role", "content", "name", "tool_calls", "tool_call_id", "refusal", "reasoning", "reasoning_details")
_REFUSED = ("models", "provider", "plugins", "route", "web_search_options", "audio")


class Stopped(Exception):
    """A request that gets no answer, and what the app is told. Its form is that of OpenAI's API."""

    def __init__(self, status: int, message: str, code: str, wait: int | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.message = message
        self.code = code
        self.wait = wait

    def body(self) -> dict[str, Any]:
        kind = "invalid_request_error" if self.status < 500 else "server_error"
        return {"error": {"message": self.message, "type": kind, "param": None, "code": self.code}}


def wrong(message: str) -> Stopped:
    return Stopped(400, message, "invalid_request")


@dataclass(frozen=True)
class Question:
    """``size`` is how many tokens it has at most, and ``fixed`` what it costs however long the answer is."""

    body: dict[str, Any]
    size: int
    fixed: Decimal
    answer: int
    asked_for: bool


def read_chat(data: dict[str, Any], model: Model) -> Question:
    if model.kind != CHAT:
        raise wrong("This model makes embeddings. Ask it at /ai/v1/embeddings.")
    for name in _REFUSED:
        if data.get(name) is not None:
            raise wrong(f"'{name}' can't be used here.")
    if data.get("n") not in (None, 1):
        raise wrong("'n' can only be 1.")
    if data.get("modalities") not in (None, ["text"]):
        raise wrong("'modalities' can only be text.")
    for tool in _list_of_dicts(data.get("tools") or [], "tools"):
        if tool.get("type") != "function":
            raise wrong("'tools' can only be functions.")
    if data.get("tools") and "tools" not in model.settings:
        raise wrong("This model can't use tools.")
    form = data.get("response_format")
    if form not in (None, {"type": "text"}) and not {"response_format", "structured_outputs"} & model.settings:
        raise wrong("This model can't answer in the form that 'response_format' asks for.")
    messages, pictures = _messages(data.get("messages"), model)
    if data.get("reasoning_effort") is not None and data.get("reasoning") is None:
        data = {**data, "reasoning": {"effort": data["reasoning_effort"]}}
    known = {name: data[name] for name in _PASSED_ON if name in model.settings and data.get(name) is not None}
    body = {"messages": messages, **known}
    longest = [_length(data, name) for name in ("max_completion_tokens", "max_tokens") if data.get(name) is not None]
    answer = min(longest[0] if longest else USUAL_ANSWER, model.most_answer)
    if not model.stops:
        answer = model.most_answer
    return Question(
        body=body, size=min(_size(body, pictures), model.context),
        fixed=model.per_request + len(pictures) * model.per_image, answer=answer, asked_for=bool(longest) or not model.stops,
    )


def read_embeddings(data: dict[str, Any], model: Model) -> Question:
    if model.kind != EMBEDDINGS:
        raise wrong("This model doesn't make embeddings. Ask it at /ai/v1/chat/completions.")
    given = data.get("input")
    many = given if isinstance(given, list) and not _numbers(given) else [given]
    if not many or not all((isinstance(one, str) and one) or _numbers(one) for one in many):
        raise wrong("'input' has to be text, or a list of texts.")
    if data.get("provider") is not None:
        raise wrong("'provider' can't be used here.")
    body = {"input": given}
    if data.get("encoding_format") in ("float", "base64"):
        body["encoding_format"] = data["encoding_format"]
    if data.get("dimensions") is not None:
        body["dimensions"] = _length(data, "dimensions")
    size = sum(min(len(one) if _numbers(one) else len(one.encode("utf-8", "replace")) + 16, model.context) for one in many)
    return Question(body=body, size=size, fixed=model.per_request, answer=0, asked_for=True)


def most_it_costs(question: Question, model: Model, answer: int) -> int:
    """In millionths of a dollar."""
    assert model.most_in is not None and model.most_out is not None
    return micro(question.size * model.most_in + answer * model.most_out + question.fixed)


def longest_for(question: Question, model: Model, left: int) -> int | None:
    """How long the answer may be with what is left of the limit, or None when that isn't enough."""
    if most_it_costs(question, model, question.answer) <= left:
        return question.answer
    if question.asked_for or not model.most_out:
        return None
    for_the_answer = Decimal(left) / MILLION - question.size * (model.most_in or 0) - question.fixed
    answer = math.floor(for_the_answer / model.most_out) - 1  # One less, since the cost is rounded up.
    return answer if answer >= SHORTEST_ANSWER else None


def sent(question: Question, model: Model, answer: int, *, stream: bool) -> dict[str, Any]:
    """The body for the source. Who answers may not be dearer than what was held, and has to keep to the length: without
    ``require_parameters`` one that doesn't know it is asked too, and answers as long as it likes."""
    assert model.price_in is not None and model.price_out is not None
    most = {"prompt": float(model.price_in * MILLION)}
    provider: dict[str, Any] = {"max_price": most}
    body = {**question.body, "model": model.id, "provider": provider}
    if model.kind == CHAT:
        most["completion"] = float(model.price_out * MILLION)
        provider["require_parameters"] = True
        body["stream"] = stream
        if model.stops:
            body["max_tokens" if "max_tokens" in model.settings else "max_completion_tokens"] = answer
    return body


def _length(data: dict[str, Any], name: str) -> int:
    value = data[name]
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise wrong(f"'{name}' has to be a whole number above 0.")
    return value


def _numbers(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(n, int) and not isinstance(n, bool) for n in value)


def _list_of_dicts(value: Any, name: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(one, dict) for one in value):
        raise wrong(f"'{name}' has to be a list of objects.")
    return value


def _messages(given: Any, model: Model) -> tuple[list[dict[str, Any]], list[str]]:
    """Made anew from what is known, so that nothing is passed on uncounted, and the pictures' addresses."""
    pictures: list[str] = []
    messages = []
    if not _list_of_dicts(given, "messages"):
        raise wrong("'messages' is empty.")
    for message in given:
        made = {name: message[name] for name in _OF_A_MESSAGE if name in message}
        content = message.get("content")
        if content is not None and not isinstance(content, str):
            made["content"] = [_part(part, pictures) for part in _list_of_dicts(content, "messages")]
        messages.append(made)
    if pictures and "image" not in model.takes:
        raise wrong("This model doesn't take pictures.")
    return messages, pictures


def _part(part: dict[str, Any], pictures: list[str]) -> dict[str, Any]:
    if part.get("type") == "text":
        return {name: part[name] for name in ("type", "text", "cache_control") if name in part}
    if part.get("type") != "image_url":
        raise wrong("'messages' can only have text and pictures.")
    about = part.get("image_url")
    url = about.get("url") if isinstance(about, dict) else None
    if not isinstance(url, str) or not url.startswith(("https://", "http://", "data:image/")):
        raise wrong("A picture in 'messages' has to be an address, or data of an image.")
    pictures.append(url)
    detail = {"detail": about["detail"]} if about.get("detail") in ("auto", "low", "high") else {}
    return {"type": "image_url", "image_url": {"url": url, **detail}}


def _size(body: dict[str, Any], pictures: list[str]) -> int:
    """No text has more tokens than bytes. The pictures in it are counted for themselves."""
    text = len(json.dumps(body, ensure_ascii=False).encode("utf-8", "replace"))
    rules = TOKENS_OF_RULES if {"tools", "response_format"} & body.keys() else 0
    return text - sum(len(url.encode("utf-8", "replace")) for url in pictures) + len(pictures) * TOKENS_OF_A_PICTURE + rules
