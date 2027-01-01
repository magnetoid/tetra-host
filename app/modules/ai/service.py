"""The page "LLM models"."""

from decimal import Decimal

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, AiSource
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.ai import THE_ROW
from app.models.billing import MICRO_USD_PER_USD
from app.modules.ai import accounts, gateway
from app.modules.ai.asking import Stopped, most_it_costs, read_chat, sent
from app.modules.ai.keys import base_address, can_make
from app.modules.ai.models import MILLION, Model, NoModels, all_models, models_on, switch_model
from app.modules.ai.schemas import (
    AiAccountOut,
    AiAccountSwitch,
    LlmModel,
    LlmModels,
    ModelSwitch,
    SourceOut,
    Tried,
)
from app.modules.ai.source import SourceKey, save_key, source_key
from app.services.audit import record
from app.services.refusals import Refused

NO_KEY = "Add the key first."
LONGEST_TRY = 4_000
TRY_TOKENS = 500
TRIES_A_MINUTE = 10
DEAREST_TRY = 250_000  # A quarter of a dollar, in millionths.


class CantSwitch(Refused):
    """A model that can't be switched on."""


class LlmModelsService:
    def __init__(self, request: Request, session: AsyncSession, person: AdminUser) -> None:
        self.http_client = request.app.state.http_client
        self.cache = request.app.state.cache
        self.limiter = request.app.state.rate_limiter
        self.session = session
        self.person = person

    async def show(self) -> LlmModels:
        manages = self.person.role == ROLE_PLATFORM_ADMIN
        key = await source_key(self.session)
        on = await models_on(self.session)
        ours = {"usable": await can_make(self.session, self.person.tenant_id), "address": base_address()}
        if key is None or not (manages or (on and key.value)):
            return LlmModels(**ours, manages=manages, source=_shown(key) if manages else None, models=[])
        try:
            there = await all_models(self.http_client, self.cache)
        except NoModels as exc:
            return LlmModels(
                **ours, manages=manages, source=_shown(key) if manages else None, models=[], problem=exc.message
            )
        if not manages:
            return LlmModels(
                **ours, manages=False, source=None, models=[_view(m, on=True) for id, m in there.items() if id in on]
            )
        gone = [_gone(id) for id in sorted(on - there.keys())]
        return LlmModels(
            **ours, manages=True, source=_shown(key), models=[*gone, *(_view(m, on=id in on) for id, m in there.items())]
        )

    async def set_key(self, typed: str) -> SourceOut:
        await save_key(self.session, self.http_client, typed)
        record(self.session, self.person, "ai.source", "panel", "set")
        key = await source_key(self.session)
        assert key is not None
        return _shown(key)

    async def remove_key(self) -> None:
        """Which models are on is kept, for the next key."""
        row = await self.session.get(AiSource, THE_ROW)
        if row is None:
            raise Refused("There is no key that was entered here.", 409)
        await self.session.delete(row)
        record(self.session, self.person, "ai.source", "panel", "removed")

    async def switch(self, wanted: ModelSwitch) -> ModelSwitch:
        if wanted.on:
            if await source_key(self.session) is None:
                raise CantSwitch(NO_KEY, 409)
            model = (await all_models(self.http_client, self.cache)).get(wanted.id)
            if model is None:
                raise CantSwitch("There is no model like that.", 404)
            if not model.fixed_price:
                raise CantSwitch("This model has no fixed price, so a limit couldn't hold.", 422)
        if await switch_model(self.session, wanted.id, on=wanted.on):
            record(self.session, self.person, "ai.model", wanted.id, "on" if wanted.on else "off")
        return wanted

    async def accounts(self) -> list[AiAccountOut]:
        return [
            AiAccountOut(account=t.slug, name=t.name, on=on, always=t.is_platform_scope)
            for t, on in await accounts.accounts(self.session)
        ]

    async def let_in(self, wanted: AiAccountSwitch) -> AiAccountOut:
        account, changed = await accounts.let_in(self.session, wanted.account, on=wanted.on)
        if changed:
            record(self.session, self.person, "ai.account", account.slug, "on" if wanted.on else "off", account=account.id)
        return AiAccountOut(account=account.slug, name=account.name, on=wanted.on, always=account.is_platform_scope)

    async def try_it(self, model_id: str, text: str) -> Tried:
        """One question on the page. It has no key and so no limit, but it is short, and counted for the account."""
        key = await source_key(self.session)
        team = self.person.tenant_id or ""
        if key is None or not await can_make(self.session, team):
            raise Refused("Your account can't use AI models.", 403)
        if not text.strip() or len(text) > LONGEST_TRY:
            raise Refused(f"Write something, up to {LONGEST_TRY:,} letters.", 422)
        there = await all_models(self.http_client, self.cache) if model_id in await models_on(self.session) else {}
        model = there.get(model_id)
        if model is None or not model.fixed_price:
            raise Refused("There is no model like that, or it isn't switched on.", 404)
        turn = await self.limiter.check(f"ai-try:{self.person.id}", TRIES_A_MINUTE, 60)
        if not turn.allowed:
            raise Refused("That was a lot of tries. Wait a minute.", 429)
        await self.session.commit()  # Nothing was written. The connection isn't needed while the model thinks.
        try:
            question = read_chat({"messages": [{"role": "user", "content": text}], "max_tokens": TRY_TOKENS}, model)
            most = most_it_costs(question, model, question.answer)
            if most > DEAREST_TRY:
                raise Refused("This model is too dear to try here. Ask it with a key.", 422)
            answering = gateway.Answering(self.http_client, gateway.Asked(
                team=team, key=None, held=most, model=model, path="chat/completions", secret=key.value, size=question.size,
                body=sent(question, model, question.answer, stream=False), tell_usage=False,
            ))
            answer = await answering.whole()
        except Stopped as exc:
            raise Refused(exc.message, exc.status) from exc
        said = answer["choices"][0]["message"].get("content") if answer["choices"] else ""
        return Tried(text=str(said or ""), cost=answering.charged / MICRO_USD_PER_USD)


def _shown(key: SourceKey | None) -> SourceOut | None:
    return key and SourceOut(ends_in=key.value[-4:], from_server=key.from_server, readable=bool(key.value))


def _million(price: Decimal | None) -> float | None:
    return None if price is None else float(round(price * MILLION, 6))


def _view(model: Model, *, on: bool) -> LlmModel:
    return LlmModel(
        id=model.id, name=model.name, maker=model.maker, kind=model.kind, about=model.about, context=model.context,
        takes=list(model.takes), can=list(model.can), leaves=model.leaves,
        price_in=_million(model.price_in), price_out=_million(model.price_out),
        fixed_price=model.fixed_price, rises=model.rises, on=on, gone=False,
    )


def _gone(id: str) -> LlmModel:
    return LlmModel(
        id=id, name=id, maker=id.partition("/")[0], kind="chat", about="", context=0, takes=[], can=[], leaves=None,
        price_in=None, price_out=None, fixed_price=False, rises=False, on=True, gone=True,
    )
