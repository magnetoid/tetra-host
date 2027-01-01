"""The models there are, and which of them are on."""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import TTLCache
from app.models import AiModelOn
from app.modules.ai.source import SERVICE
from app.services.http import ProviderAPIError, request_json
from app.services.openrouter import OPENROUTER_API
from app.services.refusals import Refused
from app.times import utc_now

CACHE_KEY = "ai:models"
KEPT_SECONDS = 600
# The last list, for when a new one can't be read, and how long that isn't tried again.
LAST_KEY = "ai:models:last"
LAST_SECONDS = 24 * 3600
FAILED_SECONDS = 20
NO_LIST = "The list of models can't be read now. Try again in a minute."
MILLION = 1_000_000

CHAT = "chat"
EMBEDDINGS = "embeddings"
# What a model can do, by what the source calls it.
_CAN = {"tools": "tools", "reasoning": "reasoning", "structured_outputs": "json"}
# Everything that is paid by the token, on the way in and on the way out.
_IN = ("prompt", "input_cache_write", "input_cache_write_1h", "image_token", "audio")
_OUT = ("completion", "internal_reasoning")
_ABOUT_LENGTH = 400


class NoModels(Refused):
    status_code = 502


@dataclass(frozen=True)
class Model:
    """Prices are dollars for a token. ``most_in`` and ``most_out`` are the dearest it can get, such as
    for long questions, and ``None`` when that isn't fixed."""

    id: str
    name: str
    maker: str
    kind: str
    about: str
    context: int
    most_answer: int
    # Whether an answer can be told to stop. If not, it can be as long as ``most_answer``.
    stops: bool
    # The settings that it knows, by the names of the API.
    settings: frozenset[str]
    takes: tuple[str, ...]
    can: tuple[str, ...]
    leaves: str | None
    price_in: Decimal | None
    price_out: Decimal | None
    most_in: Decimal | None
    most_out: Decimal | None
    per_request: Decimal = field(default=Decimal(0))
    per_image: Decimal = field(default=Decimal(0))

    @property
    def fixed_price(self) -> bool:
        return self.most_in is not None and self.most_out is not None

    @property
    def rises(self) -> bool:
        """Whether long questions cost more for each token."""
        return self.fixed_price and (self.most_in, self.most_out) != (self.price_in, self.price_out)


async def all_models(http_client: httpx.AsyncClient, cache: TTLCache) -> dict[str, Model]:
    """Every model that the panel can offer, by its id."""

    async def ask() -> dict[str, Model]:
        found: dict[str, Model] = {}
        for path, kind in (("models", CHAT), ("embeddings/models", EMBEDDINGS)):
            answer = await request_json(
                http_client, service=SERVICE, method="GET", url=f"{OPENROUTER_API}/{path}"
            )
            entries = answer.get("data") if isinstance(answer, dict) else None
            if not isinstance(entries, list):
                raise ProviderAPIError(service=SERVICE, message="The list of models can't be read.")
            for entry in entries:
                if isinstance(entry, dict) and (model := _read(entry, kind)):
                    found[model.id] = model
        there = dict(sorted(found.items()))
        await cache.set(LAST_KEY, there, LAST_SECONDS)
        return there

    try:
        return await cache.ask(CACHE_KEY, KEPT_SECONDS, ask, keep=ProviderAPIError, failed_seconds=FAILED_SECONDS)
    except ProviderAPIError as exc:
        last = await cache.get(LAST_KEY)
        if last is not None:
            return last  # type: ignore[return-value]
        raise NoModels(NO_LIST) from exc


def _read(entry: dict[str, Any], kind: str) -> Model | None:
    """``None`` for what the panel doesn't offer: the source's own models, and those that answer with
    more than text, which costs by other rules."""
    id = str(entry.get("id") or "")
    shape = entry.get("architecture") if isinstance(entry.get("architecture"), dict) else {}
    out = shape.get("output_modalities") or []
    maker_id = id.partition("/")[0]
    if not id or len(id) > 200 or maker_id.startswith("openrouter") or out != (["text"] if kind == CHAT else ["embeddings"]):
        return None
    maker, colon, name = str(entry.get("name") or id).partition(": ")
    if not colon:
        maker, name = maker_id, maker
    prices = entry.get("pricing") if isinstance(entry.get("pricing"), dict) else {}
    steps = [prices, *(o for o in prices.get("overrides") or [] if isinstance(o, dict))]
    top = entry.get("top_provider") if isinstance(entry.get("top_provider"), dict) else {}
    context = _whole(entry.get("context_length")) or _whole(top.get("context_length"))
    price_in = _price(prices, "prompt")
    price_out = _price(prices, "completion") if kind == CHAT else Decimal(0)
    able = frozenset(p for p in entry.get("supported_parameters") or [] if isinstance(p, str))
    # One that searches the web by itself pays for as many searches as it likes.
    searches = bool(_price(prices, "web_search")) and "web_search_options" in able
    fixed = price_in is not None and price_out is not None and context > 0 and not searches
    return Model(
        id=id, name=name, maker=maker, kind=kind, about=_about(str(entry.get("description") or "")),
        context=context, most_answer=_whole(top.get("max_completion_tokens")) or context,
        stops="max_tokens" in able or "max_completion_tokens" in able,
        settings=able,
        takes=tuple(str(m) for m in shape.get("input_modalities") or ["text"]),
        can=tuple(word for theirs, word in _CAN.items() if theirs in able),
        leaves=str(entry["expiration_date"])[:10] if entry.get("expiration_date") else None,
        price_in=price_in, price_out=price_out,
        most_in=_dearest(steps, _IN) if fixed else None,
        most_out=(_dearest(steps, _OUT) if kind == CHAT else Decimal(0)) if fixed else None,
        per_request=_dearest(steps, ("request",)), per_image=_dearest(steps, ("image",)),
    )


def _whole(value: Any) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def _price(prices: dict[str, Any], name: str) -> Decimal | None:
    """``None`` when it isn't fixed, which the source writes as -1."""
    try:
        price = Decimal(str(prices[name]))
    except (KeyError, InvalidOperation):
        return None
    return price if price.is_finite() and price >= 0 else None


def _dearest(steps: list[dict[str, Any]], names: tuple[str, ...]) -> Decimal:
    return max((p for step in steps for name in names if (p := _price(step, name)) is not None), default=Decimal(0))


def _about(text: str) -> str:
    """Its description without links, and without a word about where it comes from."""
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(plain.split()))
    said = " ".join(s for s in sentences if "openrouter" not in s.lower())
    return said if len(said) <= _ABOUT_LENGTH else said[:_ABOUT_LENGTH].rsplit(" ", 1)[0] + "…"


async def models_on(session: AsyncSession) -> set[str]:
    return set(await session.scalars(select(AiModelOn.model_id)))


async def switch_model(session: AsyncSession, model_id: str, *, on: bool) -> bool:
    """Whether it was the other way before."""
    if on:
        dialect = sqlite if session.get_bind().dialect.name == "sqlite" else postgresql
        done = await session.execute(
            dialect.insert(AiModelOn).values(model_id=model_id, created_at=utc_now())
            .on_conflict_do_nothing(index_elements=["model_id"])
        )
    else:
        done = await session.execute(delete(AiModelOn).where(AiModelOn.model_id == model_id))
    return done.rowcount > 0
