"""A project as a map: what its details don't say, and where people put the cards."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Deployment, Environment, ManagedDatabase, MapPlace, WorkspaceApp
from app.models.deployment import STATUS_ERROR
from app.models.workspace import ENV_PREVIEW, KIND_APP, KIND_DATABASE
from app.modules.console import view
from app.modules.console.service import ConsoleService
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services.docker_engine import DockerEngineError
from app.services.map_places import forget_places

logger = logging.getLogger(__name__)

MOST_PLACES = 500
SERVICE = "service:"

_FAILED = {
    "code": "Couldn't get the code", "build": "Build failed", "health": "Didn't start",
    "live": "Couldn't go live",
}
# What Docker calls a volume that nobody named.
_UNNAMED = re.compile(r"[0-9a-f]{64}")


async def read_map(console: ConsoleService, slug: str, env_slug: str) -> view.MapOut:
    env = await console.find_environment(slug, env_slug)
    services = await console.visible_services(env)
    data, note = await _data(console, services)
    shown = {f"{SERVICE}{s.id}" for s in services}
    return view.MapOut(
        problems=await _problems(console, services),
        data=data,
        data_note=note,
        # A preview has the variables of its app, whose databases are in another environment.
        arrows=[] if env.kind == ENV_PREVIEW else await _arrows(console, services),
        places=[
            view.PlaceOut(card=p.card, x=p.x, y=p.y)
            for p in await console.session.scalars(
                select(MapPlace).where(MapPlace.environment_id == env.id).order_by(MapPlace.card)
            )
            if not p.card.startswith(SERVICE) or p.card in shown
        ],
    )


async def _problems(console: ConsoleService, services: list[WorkspaceApp]) -> list[view.ProblemOut]:
    """Apps whose newest deployment failed. The version before it may still be live."""
    stacks = [s.external_id for s in services if s.kind == KIND_APP]
    ranked = (
        select(
            Deployment.project, Deployment.id, Deployment.status, Deployment.steps,
            func.row_number()
            .over(partition_by=Deployment.project, order_by=Deployment.created_at.desc())
            .label("place"),
        )
        .where(
            Deployment.tenant_id == console.team, Deployment.project.in_(stacks),
            Deployment.removed_at.is_(None),
        )
        .subquery()
    )
    rows = await console.session.execute(
        select(ranked).where(ranked.c.place == 1, ranked.c.status == STATUS_ERROR)
    )
    failed = {row.project: row for row in rows}
    return [
        view.ProblemOut(service=s.id, what=_what_failed(row.steps), deployment=row.id)
        for s in services
        if s.kind == KIND_APP and (row := failed.get(s.external_id))
    ]


def _what_failed(steps: list[dict] | None) -> str:
    step = next((s["name"] for s in steps or [] if s["state"] == "failed"), "")
    return _FAILED.get(step, "Deployment failed")


async def _data(
    console: ConsoleService, services: list[WorkspaceApp]
) -> tuple[list[view.ServiceDataOut], str]:
    try:
        volumes = await console.deploys.tools.engine.mounted_volumes()
    except DockerEngineError as exc:
        logger.info("console: data for the map not read: %s", exc)
        return [], "The server couldn't be asked about data just now."
    return [
        view.ServiceDataOut(service=s.id, names=[_name(v, s.external_id) for v in found])
        for s in services
        if (found := volumes.get(s.external_id))
    ], ""


def _name(volume: str, stack: str) -> str:
    return "Unnamed data" if _UNNAMED.fullmatch(volume) else volume.removeprefix(f"{stack}_") or volume


async def _arrows(console: ConsoleService, services: list[WorkspaceApp]) -> list[view.ArrowOut]:
    """From each app to the databases whose details its variables take over."""
    stacks = {s.external_id: s.id for s in services if s.kind == KIND_DATABASE}
    if not stacks:
        return []
    databases = {
        name: stacks[stack]
        for name, stack in await console.session.execute(
            select(ManagedDatabase.name, ManagedDatabase.project).where(
                ManagedDatabase.tenant_id == console.team, ManagedDatabase.project.in_(stacks)
            )
        )
    }
    apps = {s.external_id: s.id for s in services if s.kind == KIND_APP}
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for stack, key, references in await console.references_of(list(apps)):
        for reference in references:
            if target := databases.get(reference.service):
                found[apps[stack], target].add(key)
    return [
        view.ArrowOut(source=source, target=target, variables=sorted(keys))
        for (source, target), keys in sorted(found.items())
    ]


Places = dict[str, tuple[int, int]]


async def arrange(
    console: ConsoleService, slug: str, env_slug: str, moved: Places, others: Places
) -> None:
    env = await console.find_environment(slug, env_slug)
    WorkspaceService.ensure_can_write(console.admin)
    await save_places(console.session, env, moved, others)


async def tidy_up(console: ConsoleService, slug: str, env_slug: str) -> None:
    """The map arranges itself again, for everybody."""
    env = await console.find_environment(slug, env_slug)
    WorkspaceService.ensure_can_write(console.admin)
    await forget_places(console.session, [env.id])


async def save_places(
    session: AsyncSession, env: Environment, moved: Places, others: Places | None = None
) -> None:
    """``others`` only get a place if they have none, so two people who arrange at once don't undo
    each other."""
    here = {
        f"{SERVICE}{found}"
        for found in await session.scalars(
            select(WorkspaceApp.id).where(WorkspaceApp.environment_id == env.id)
        )
    }
    saved = set(await session.scalars(select(MapPlace.card).where(MapPlace.environment_id == env.id)))
    if gone := {card for card in saved if card.startswith(SERVICE)} - here:
        await session.execute(
            delete(MapPlace).where(MapPlace.environment_id == env.id, MapPlace.card.in_(gone))
        )

    def rows(places: Places) -> list[dict]:
        return [
            {"id": str(uuid4()), "tenant_id": env.tenant_id, "environment_id": env.id, "card": card, "x": x, "y": y}
            for card, (x, y) in places.items()
            if not card.startswith(SERVICE) or card in here
        ]

    one = ["environment_id", "card"]
    changed, kept = rows(moved), rows({c: at for c, at in (others or {}).items() if c not in moved})
    if len((saved - gone) | {row["card"] for row in changed + kept}) > MOST_PLACES:
        raise WorkspaceError(f"A map can keep the places of at most {MOST_PLACES} cards.", 422)
    insert = (sqlite if session.get_bind().dialect.name == "sqlite" else postgresql).insert(MapPlace)
    # The rows go beside the statement, not inside it: an older SQLite takes 999 values in one.
    if changed:
        at = {"x": insert.excluded.x, "y": insert.excluded.y}
        await session.execute(insert.on_conflict_do_update(index_elements=one, set_=at), changed)
    if kept:
        await session.execute(insert.on_conflict_do_nothing(index_elements=one), kept)
