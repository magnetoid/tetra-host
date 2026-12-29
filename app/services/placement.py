"""Shared checks for the paths that create a service (git deploy, template install, database).

They raise ``DockerEngineError`` so each creation path surfaces them like its other errors:
the environment a new service goes into must belong to the tenant (404), and the stack name
must be free on the host across all tenants (409, ADR 0019).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Environment, WorkspaceApp
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services import kept_data
from app.services.docker_engine import DockerEngineError
from app.services.stack_names import LONGEST_NAME, is_reserved, name_holder, stack_owner, taken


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
    if len(project) > LONGEST_NAME:
        raise DockerEngineError(
            message=f"A name can have at most {LONGEST_NAME} characters. Choose a shorter one.", code=422
        )
    if await stack_owner(session, project) == (tenant_id or ""):
        raise DockerEngineError(message=f"App '{project}' is already {verb}.", code=409)
    if reason := await why_taken(session, tenant_id, project):
        raise DockerEngineError(message=reason, code=409)


async def why_taken(session: AsyncSession, tenant_id: str | None, project: str) -> str:
    """Why nothing new can have the name, "" when it can. Another team only learns that it is
    taken: tenants must not learn about each other."""
    if await name_holder(session, project) is None:
        # One whose first deployment failed holds no name on the server, but it is still in its
        # project, with its history, addresses and backups. Two teams must not have the same.
        others = select(WorkspaceApp.id).where(
            WorkspaceApp.external_id == project, WorkspaceApp.tenant_id != (tenant_id or "")
        )
        return "" if await session.scalar(others.limit(1)) is None else taken(project)
    if await kept_data.owner(session, project) == (tenant_id or ""):
        return (
            f"The data of a removed app is kept under '{project}'. "
            "Delete that data first, or choose another name."
        )
    return taken(project)
