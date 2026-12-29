"""What the database knows about deployments and previews."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import PreviewEnv, TenantResource, WorkspaceApp
from app.models.deployment import Deployment, went_live
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.deploys.steps import StepLog
from app.services.deployment_history import is_being_deployed
from app.services.quota import QuotaService


async def was_live(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    return await session.scalar(
        select(Deployment.id)
        .where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
            went_live(),
            Deployment.removed_at.is_(None),
        )
        .limit(1)
    ) is not None


async def live_version(session: AsyncSession, tenant_id: str | None, project: str) -> Deployment | None:
    """The one that visitors got last. It may be an old one that was put back."""
    return await session.scalar(
        select(Deployment)
        .options(defer(Deployment.log))
        .where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project, went_live(),
            Deployment.removed_at.is_(None),
        )
        # Those from before this was kept went live when they ended.
        .order_by(func.coalesce(Deployment.live_at, Deployment.updated_at).desc())
        .limit(1)
    )


async def place_stays(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    return await is_being_deployed(session, tenant_id, project) or await was_live(session, tenant_id, project)


async def _versions(session: AsyncSession, tenant_id: str | None, project: str) -> list[StepLog]:
    """The app's deployments since it has its place in the plan. A failed one from before that says
    nothing of what is on the server now."""
    since = await session.scalar(
        select(TenantResource.created_at).where(
            TenantResource.tenant_id == (tenant_id or ""), TenantResource.provider == PROVIDER_DOCKER,
            TenantResource.resource_type == RESOURCE_TYPE_APP, TenantResource.external_id == project,
        ).limit(1)
    )
    if since is None:
        return []
    found = await session.scalars(
        select(Deployment.steps).where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
            Deployment.removed_at.is_(None), Deployment.created_at >= since,
        )
    )
    return [StepLog.saved(steps or []) for steps in found]


async def was_deployed(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    """Not so for a stack that an admin gave to the team."""
    return bool(await _versions(session, tenant_id, project))


async def started_something(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    """Whether a version of an app that never was live has been started. Its place goes once nothing is
    left of that, so Docker may have kept something."""
    return any(steps.began("live") for steps in await _versions(session, tenant_id, project))


async def give_place_back(
    session: AsyncSession, tenant_id: str | None, project: str, *, cleared: bool = False
) -> None:
    """A deployment has ended without going live. The last one of an app that never was live gives
    the app's place in the plan back, and with it its record and its name. While another one is
    still to come they stay: that one may go live. They also stay when a version was started and
    nobody has ``cleared`` what is left of it: the next deployment does, or the app's removal."""
    quota = QuotaService(session, tenant_id or "")
    await quota.wait_turn()
    if await place_stays(session, tenant_id, project):
        return
    if not cleared and await started_something(session, tenant_id, project):
        return
    # A preview has no place in the plan.
    if await preview_of(session, tenant_id, project) is None:
        await quota.release(project)


async def deployment_of(
    session: AsyncSession, tenant_id: str | None, deployment_id: str
) -> Deployment | None:
    deployment = await session.get(Deployment, deployment_id)
    if (
        deployment is not None
        and deployment.tenant_id == (tenant_id or "")
        and deployment.removed_at is None
    ):
        return deployment
    return None


async def history(session: AsyncSession, tenant_id: str | None, project: str) -> list[Deployment]:
    """Newest first, without the logs."""
    return list(
        await session.scalars(
            select(Deployment)
            .options(defer(Deployment.log))
            .where(
                Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
                Deployment.removed_at.is_(None),
            )
            .order_by(Deployment.created_at.desc())
        )
    )


async def preview_of(session: AsyncSession, tenant_id: str | None, project: str) -> PreviewEnv | None:
    return await session.scalar(
        select(PreviewEnv).where(
            PreviewEnv.tenant_id == (tenant_id or ""), PreviewEnv.preview_project == project
        )
    )


async def previews_of(
    session: AsyncSession, tenant_id: str | None, project: str | None = None
) -> list[PreviewEnv]:
    query = select(PreviewEnv).where(PreviewEnv.tenant_id == (tenant_id or ""))
    if project:
        query = query.where(PreviewEnv.project == project)
    rows = await session.scalars(query.order_by(PreviewEnv.created_at.desc()))
    return list(rows.all())


async def page_of_deployments(
    session: AsyncSession, tenant_id: str | None, *, project: str | None = None,
    environment_id: str | None = None, since: datetime | None = None, limit: int = 20,
    offset: int = 0,
) -> tuple[list[Deployment], int]:
    """Newest first, and how many there are in all. ``project`` is an app's stack name."""
    wanted = [Deployment.tenant_id == (tenant_id or ""), Deployment.removed_at.is_(None)]
    if project is not None:
        wanted.append(Deployment.project == project)
    if environment_id is not None:
        wanted.append(
            Deployment.project.in_(
                select(WorkspaceApp.external_id).where(
                    WorkspaceApp.tenant_id == (tenant_id or ""),
                    WorkspaceApp.environment_id == environment_id,
                )
            )
        )
    if since is not None:
        # SQLite keeps no time zone: what is stored is UTC.
        since = since.replace(tzinfo=since.tzinfo or UTC).astimezone(UTC)
        wanted.append(Deployment.created_at >= since)
    total = await session.scalar(select(func.count()).select_from(Deployment).where(*wanted))
    rows = await session.scalars(
        select(Deployment).where(*wanted).order_by(Deployment.created_at.desc())
        .offset(offset).limit(limit)
    )
    return list(rows), int(total or 0)
