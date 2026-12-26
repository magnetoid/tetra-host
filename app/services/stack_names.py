"""Engine stack names are global on the host.

A compose project name (and the hostname derived from it) is shared by every tenant on the box,
so a new workload must not reuse a name any tenant already runs: git deploys and template
installs (``TenantResource`` docker/app), managed databases and preview stacks. Nor one whose
app is gone while its data is still there, because Docker would hand that data over.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ManagedDatabase, PreviewEnv, TenantResource
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.services import kept_data

# It is the first part of the app's address, and DNS allows no more.
LONGEST_NAME = 63

# Ends the name of the stack that carries an app's own addresses. No app can be called that.
_ROUTES = "_domains"


def routes_stack(project: str) -> str:
    return f"{project}{_ROUTES}"


def is_reserved(project: str) -> bool:
    return project.endswith(_ROUTES)


def taken(project: str) -> str:
    return f"The name '{project}' is taken. Choose another name."


async def stack_owner(session: AsyncSession, project: str) -> str | None:
    """The tenant id that already runs stack ``project`` (``""`` for platform scope), or
    ``None`` when the name is free."""
    owner = await session.scalar(
        select(TenantResource.tenant_id).where(
            TenantResource.provider == PROVIDER_DOCKER,
            TenantResource.resource_type == RESOURCE_TYPE_APP,
            TenantResource.external_id == project,
        ).limit(1)
    )
    if owner is not None:
        return str(owner)
    for column, tenant_column in (
        (ManagedDatabase.project, ManagedDatabase.tenant_id),
        (PreviewEnv.preview_project, PreviewEnv.tenant_id),
    ):
        owner = await session.scalar(select(tenant_column).where(column == project).limit(1))
        if owner is not None:
            return str(owner)
    return None


async def stack_owners(session: AsyncSession) -> dict[str, str]:
    """Every stack that belongs to a team, and the team's id."""
    found: dict[str, str] = {}
    for query in (
        select(PreviewEnv.preview_project, PreviewEnv.tenant_id),
        select(ManagedDatabase.project, ManagedDatabase.tenant_id),
        select(TenantResource.external_id, TenantResource.tenant_id).where(
            TenantResource.provider == PROVIDER_DOCKER,
            TenantResource.resource_type == RESOURCE_TYPE_APP,
        ),
    ):
        found |= {stack: team for stack, team in await session.execute(query) if stack and team}
    return found


async def name_holder(session: AsyncSession, project: str) -> str | None:
    """Whose the name is: who runs a stack under it, else who has data under it. ``None`` when
    a new stack may have it."""
    owner = await stack_owner(session, project)
    return owner if owner is not None else await kept_data.owner(session, project)
