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
    # Whether the person's account may ask them, and where its apps do.
    usable: bool
    address: str
    # Why there is no list now, or empty.
    problem: str = ""
    source: SourceOut | None
    models: list[LlmModel]


class SourceIn(BaseModel):
    key: str


class ModelSwitch(BaseModel):
    """In the body, because the id of a model has a slash."""

    id: str
    on: bool


class AiAccountOut(BaseModel):
    """``always``: the platform's own account, which can't be switched off."""

    account: str
    name: str
    on: bool
    always: bool


class AiAccountSwitch(BaseModel):
    account: str
    on: bool


class Try(BaseModel):
    id: str
    text: str


class Tried(BaseModel):
    """``cost`` is in dollars."""

    text: str
    cost: float
