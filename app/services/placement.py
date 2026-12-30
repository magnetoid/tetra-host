"""Shared checks for the paths that create a service (git deploy, template install, database).

They raise ``DockerEngineError`` so each creation path surfaces them like its other errors:
the environment a new service goes into must belong to the tenant (404), and the stack name
must be free on the host across all tenants (409, ADR 0019).

Whether a name is free is asked twice. ``ensure_stack_name_free`` asks the database, which knows
what the panel started. ``ensure_nothing_there`` asks Docker, which also knows the rest. Docker can
take seconds, so ask it between the two, with nothing written: SQLite lets only one write at a time.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import Deployment, Environment
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services import kept_data
from app.services.app_volumes import AppVolumes
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.stack_names import (
    LONGEST_NAME,
    another_waits,
    is_cleared_away,
    is_reserved,
    name_holder,
    stack_owner,
    taken,
)

logger = logging.getLogger(__name__)

OF_THE_PANEL = "The panel uses names like this itself. Choose another name."


async def placement_environment(
    session: AsyncSession, tenant_id: str | None, environment_id: str | None
) -> Environment | None:
    if not environment_id:
        return None
    try:
        return await WorkspaceService(session).require_environment(tenant_id, environment_id)
    except WorkspaceError as exc:
        raise DockerEngineError(message=exc.message, code=exc.status_code) from exc


async def ensure_stack_name_free(
    session: AsyncSession, tenant_id: str | None, project: str, *, verb: str
) -> None:
    if is_reserved(project):
        raise DockerEngineError(message="A name can't end in _domains. Choose another name.", code=422)
    if is_cleared_away(project):
        raise DockerEngineError(message=OF_THE_PANEL, code=422)
    if len(project) > LONGEST_NAME:
        raise DockerEngineError(
            message=f"A name can have at most {LONGEST_NAME} characters. Choose a shorter one.", code=422
        )
    if await stack_owner(session, project) == (tenant_id or ""):
        raise DockerEngineError(message=f"App '{project}' is already {verb}.", code=409)
    if reason := await why_taken(session, tenant_id, project):
        raise DockerEngineError(message=reason, code=409)


async def refuse_another_teams(session: AsyncSession, tenant_id: str | None, project: str) -> None:
    """A name that a team only speaks of, as for a push hook, may be free or its own."""
    holder = await name_holder(session, project)
    if holder == (tenant_id or ""):
        return
    if holder is not None or await another_waits(session, tenant_id, project):
        raise DockerEngineError(message=taken(project), code=409)


async def why_taken(
    session: AsyncSession, tenant_id: str | None, project: str, *,
    but_import: tuple[str, str] | None = None,
) -> str:
    """Why nothing new can have the name, "" when it can. Another team only learns that it is
    taken: tenants must not learn about each other."""
    if await name_holder(session, project, but_import=but_import) is None:
        return taken(project) if await another_waits(session, tenant_id, project) else ""
    if await kept_data.owner(session, project) == (tenant_id or ""):
        return (
            f"The data of a removed app is kept under '{project}'. "
            "Delete that data first, or choose another name."
        )
    return taken(project)


async def ensure_nothing_there(
    engine: DockerEngine, tenant_id: str | None, project: str, *, volumes_of: str = ""
) -> None:
    """Refuse a name under which the server has something that isn't the team's. A new app would
    replace its containers and get its files."""
    if await strangers_there(engine, tenant_id, project, volumes_of=volumes_of):
        raise DockerEngineError(message=taken(project), code=409)


async def strangers_there(
    engine: DockerEngine, tenant_id: str | None, project: str, *, volumes_of: str = ""
) -> bool:
    """Whether the server has something under the name that the team's own app didn't leave there: a
    stack started by hand, or one the panel lost sight of. ``volumes_of`` is the app that a preview
    belongs to. Not for an app that was live: its images may be older than the record."""
    try:
        if project not in await engine.names_in_use():
            return False
        images, volumes = await engine.left_under(project)
    except DockerEngineError as exc:
        logger.warning("whether the name '%s' is free on the server isn't known: %s", project, exc)
        raise DockerEngineError(
            message="The server didn't answer. Try again in a minute.", code=503
        ) from exc
    if await _left_by(tenant_id, project, images, volumes, volumes_of or project):
        return False
    logger.warning(
        "'%s' isn't touched: the server has %d image(s) and %d volume(s) under it that aren't on record",
        project, len(images), len(volumes),
    )
    return True


async def _left_by(
    tenant_id: str | None, project: str, images: set[str], volumes: set[str], volumes_of: str
) -> bool:
    """Whether the team's own deployments made all of it. They keep the image they were started
    from, also after the app was removed."""
    async with session_scope() as session:
        built = set(await session.scalars(
            select(Deployment.image).where(
                Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
                Deployment.image != "",
            )
        ))
        own = {v.docker_name(project) for v in await AppVolumes(session).all(tenant_id, volumes_of)}
    return images <= built and volumes <= own
