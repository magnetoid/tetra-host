"""The page "LLM models"."""

from decimal import Decimal

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, AiSource
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.ai import THE_ROW
from app.modules.ai.models import MILLION, Model, all_models, models_on, switch_model
from app.modules.ai.schemas import LlmModel, LlmModels, ModelSwitch, SourceOut
from app.modules.ai.source import SourceKey, save_key, source_key
from app.services.audit import record
from app.services.refusals import Refused

NO_KEY = "Add the key first."


class CantSwitch(Refused):
    """A model that can't be switched on."""


class LlmModelsService:
    def __init__(self, request: Request, session: AsyncSession, person: AdminUser) -> None:
        self.http_client = request.app.state.http_client
        self.cache = request.app.state.cache
        self.session = session
        self.person = person

    async def show(self) -> LlmModels:
        manages = self.person.role == ROLE_PLATFORM_ADMIN
        key = await source_key(self.session)
        on = await models_on(self.session)
        if key is None or not (manages or (on and key.value)):
            return LlmModels(manages=manages, source=_shown(key) if manages else None, models=[])
        there = await all_models(self.http_client, self.cache)
        if not manages:
            return LlmModels(
                manages=False, source=None, models=[_view(m, on=True) for id, m in there.items() if id in on]
            )
        gone = [_gone(id) for id in sorted(on - there.keys())]
        return LlmModels(
            manages=True, source=_shown(key), models=[*gone, *(_view(m, on=id in on) for id, m in there.items())]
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
