from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.modules.console.view import Out

# "off": nobody asked for it. "stopped": it should watch and doesn't answer.
State = Literal["off", "starting", "watching", "stopped"]


class WatchOut(Out):
    state: State
    # When it last answered.
    seen_at: datetime | None


class TargetOut(Out):
    """An app, or an address where none answers any more. ``project`` is then empty. ``account`` is only
    there for platform admins, who see those of every account."""

    project: str
    project_name: str
    app: str
    host: str
    account: str = ""
    attacks: int


class TriedOut(Out):
    label: str
    attacks: int


class PointOut(Out):
    """An hour or a day."""

    date: str
    attacks: int


class ProjectAttacksOut(Out):
    attacks: int
    by: list[int]


class SummaryOut(Out):
    """``whole_server``: of all accounts, for a platform admin. ``by_project`` is always of the own team.
    ``ever``: whether any attack is kept, also one before this time."""

    watch: WatchOut
    period: str
    whole_server: bool
    ever: bool
    attacks: int
    addresses: int
    apps: int
    points: list[PointOut]
    targets: list[TargetOut]
    tried: list[TriedOut]
    by_project: dict[str, ProjectAttacksOut]


class AttackOut(Out):
    id: int
    address: str
    country: str
    tried: str
    target: TargetOut
    requests: int
    began_at: datetime
    at: datetime


class AttacksOut(Out):
    attacks: list[AttackOut]
    total: int
    page: int
    pages: int
    # To choose from: what was tried in this time.
    tried: list[str]


class AskedOut(Out):
    method: str
    path: str
    status: str


class FromAddressAttackOut(AttackOut):
    asked: list[AskedOut]


class FromAddressOut(Out):
    """The last 50 attacks, and how many there were in all."""

    address: str
    country: str
    total: int
    first_at: datetime
    last_at: datetime
    attacks: list[FromAddressAttackOut]


class EngineOut(BaseModel):
    wanted: bool
    state: State
    seen_at: datetime | None
    problem: str
    version: str
    # Without the router there is no log to watch.
    router: bool


class EngineIn(BaseModel):
    wanted: bool
