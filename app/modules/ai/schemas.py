from pydantic import BaseModel


class SourceOut(BaseModel):
    """``from_server``: it is in the server's settings and not entered on the page. The key itself is never
    given back. ``readable``: what is kept can still be read."""

    ends_in: str
    from_server: bool
    readable: bool


class LlmModel(BaseModel):
    """Prices are dollars for a million tokens. ``rises``: long questions cost more. ``leaves`` is the day it
    can't be used any more. ``gone``: it is on, but isn't there any more."""

    id: str
    name: str
    maker: str
    kind: str
    about: str
    context: int
    takes: list[str]
    can: list[str]
    leaves: str | None
    price_in: float | None
    price_out: float | None
    fixed_price: bool
    rises: bool
    on: bool
    gone: bool


class LlmModels(BaseModel):
    """``source`` is for who ``manages`` the models. Everybody else gets only those that are on."""

    manages: bool
    source: SourceOut | None
    models: list[LlmModel]


class SourceIn(BaseModel):
    key: str


class ModelSwitch(BaseModel):
    """In the body, because the id of a model has a slash."""

    id: str
    on: bool
