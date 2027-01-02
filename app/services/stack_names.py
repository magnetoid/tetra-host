"""Engine stack names are global on the host.

A compose project name (and the hostname derived from it) is shared by every tenant on the box,
so a new workload must not reuse a name any tenant already runs: git deploys and template
installs (``TenantResource`` docker/app), managed databases and preview stacks. Nor one whose
app is gone while its data is still there, because Docker would hand that data over.
"""

from __future__ import annotations

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Deployment,
    ImportRun,
    ManagedDatabase,
    PreviewEnv,
    TenantResource,
    WorkspaceApp,
)
from app.models.deployment import BUILDER_TEMPLATE, STATUS_ERROR, STATUS_READY
from app.models.import_run import (
    IMPORT_CUTTING_OVER,
    IMPORT_ROLLING_BACK,
    IMPORT_STAGED,
    IMPORT_STAGING,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.services import kept_data

# It is the first part of the app's address, and DNS allows no more.
LONGEST_NAME = 63

# Ends the name of the stack that carries an app's own addresses. No app can be called that.
_ROUTES = "_domains"
# Ends the name of the trial copy of an app that is imported.
_TRIAL = "-staging"


# Containers and images of the panel's own, which it clears away by how their name begins, and a new
# version that is tried beside the one that runs.
_HELPERS = ("tetra-fill-", "tetra-size-", "tetra-import-", "tetra-backup-", "tetra-crowdsec")
STARTING = "_next-"


def routes_stack(project: str) -> str:
    return f"{project}{_ROUTES}"


def trial_stack(project: str) -> str:
    return f"{project}{_TRIAL}"


def is_reserved(project: str) -> bool:
    return project.endswith(_ROUTES)


def is_cleared_away(project: str) -> bool:
    """The panel would remove an app of such a name as one of its own helpers. An app that has one
    from before keeps it."""
    return project.startswith(_HELPERS) or STARTING in project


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


async def _importer(
    session: AsyncSession, project: str, but: tuple[str, str] | None
) -> str | None:
    """Whose import has a stack of this name, or is about to: its app gets a record only once it is
    live. One that has come to an end holds nothing, and what is left of it is on the server."""
    holds = and_(
        ImportRun.project == project, ImportRun.state.in_((IMPORT_CUTTING_OVER, IMPORT_ROLLING_BACK))
    )
    if project.endswith(_TRIAL):
        holds = or_(holds, and_(
            ImportRun.project == project.removesuffix(_TRIAL),
            ImportRun.state.in_((IMPORT_STAGING, IMPORT_STAGED, IMPORT_CUTTING_OVER)),
        ))
    query = select(ImportRun.tenant_id).where(holds)
    if but is not None:
        team, source = but
        query = query.where(or_(ImportRun.tenant_id != team, ImportRun.source_ref != source))
    return await session.scalar(query.limit(1))


async def name_holder(
    session: AsyncSession, project: str, *, but_import: tuple[str, str] | None = None
) -> str | None:
    """Whose the name is: who runs a stack under it, who has data under it, or who imports an app
    under it. ``None`` when a new stack may have it. ``but_import`` is the team and the source of
    the import that asks: its own runs aren't in its way."""
    owner = await stack_owner(session, project)
    if owner is None:
        owner = await kept_data.owner(session, project)
    return owner if owner is not None else await _importer(session, project, but_import)


async def another_waits(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    """Whether another team has an app of this name that never went live. It holds nothing on the
    server, but it is still in its project, with its history, addresses and backups, and can be
    deployed again. Of several teams with one, from before this was asked, the first may. An app from the
    marketplace that couldn't be installed and is in no project is only a log: nobody could remove it."""
    placed = exists().where(
        WorkspaceApp.tenant_id == Deployment.tenant_id, WorkspaceApp.external_id == Deployment.project
    )
    went_live = func.count(case((Deployment.status == STATUS_READY, 1)))
    rows = await session.execute(
        select(Deployment.tenant_id, func.min(Deployment.created_at), went_live)
        .where(
            Deployment.project == project, Deployment.removed_at.is_(None),
            or_(Deployment.builder != BUILDER_TEMPLATE, Deployment.status != STATUS_ERROR, placed),
        )
        .group_by(Deployment.tenant_id)
    )
    since = {team: first for team, first, ready in rows if not ready}
    mine = since.pop(tenant_id or "", None)
    return any(mine is None or first < mine for first in since.values())
