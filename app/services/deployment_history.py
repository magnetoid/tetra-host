"""Putting the history of an app that is gone out of sight."""

import re
from uuid import uuid4

from sqlalchemy import delete, insert, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AnalyticsDay,
    AnalyticsSite,
    AnalyticsSum,
    AppEnvVar,
    AppRequests,
    AppSettings,
    AppVolume,
    DeployHook,
    Deployment,
    Domain,
    ImportRun,
    PageView,
    RemovedTraffic,
    UsageDay,
    UsageHour,
)
from app.models.deployment import STATUS_BUILDING, STATUS_QUEUED
from app.models.import_run import IMPORT_ENDED, IMPORT_LIVE
from app.services.code_hosts import app_gone
from app.services.deploy_keys import drop_keys_without_an_app, repositories_of
from app.times import utc_now


async def is_being_deployed(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    """From the moment a deployment waits until it has ended. A rollback is one too."""
    return await session.scalar(
        select(Deployment.id)
        .where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
            Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)), Deployment.removed_at.is_(None),
        )
        .limit(1)
    ) is not None


async def forget_app(session: AsyncSession, tenant_id: str | None, project: str) -> None:
    """The app was removed, or a new one takes over its name: what came before isn't its history.
    The rows are kept, only no longer shown. Its build settings go."""
    await session.execute(
        update(Deployment)
        .where(
            Deployment.tenant_id == (tenant_id or ""),
            Deployment.project == project,
            Deployment.removed_at.is_(None),
        )
        .values(removed_at=utc_now(), updated_at=Deployment.updated_at)
    )
    await _delete_all(session, AppSettings, tenant_id, project)
    await app_gone(session, tenant_id, project)


async def remove_app_data(session: AsyncSession, tenant_id: str | None, project: str) -> None:
    """The app was removed. Besides its history, its variables, push hooks, volumes'
    names, domains and visitor counts go, or the next app of this name would get the old secrets, visitors and
    numbers, and be deployed from the old repository. Domains with a route need ``DomainsService.remove_app`` before this.

    An import that brought the app is over: going back would stop whatever has the name by then."""
    read_from = await repositories_of(session, tenant_id or "", project)
    await forget_app(session, tenant_id, project)
    await _delete_all(session, AppEnvVar, tenant_id, project)
    await _delete_all(session, DeployHook, tenant_id, project)
    await _delete_all(session, AppVolume, tenant_id, project)
    await _delete_all(session, Domain, tenant_id, project)
    await _end_import(session, tenant_id, project)
    sites = select(AnalyticsSite.id).where(
        AnalyticsSite.tenant_id == (tenant_id or ""), AnalyticsSite.project == project
    )
    # The team has used it all the same.
    sent = select(AppRequests.site_id, AppRequests.hour, literal(tenant_id or ""), AppRequests.bytes)
    await session.execute(
        insert(RemovedTraffic).from_select(
            ["site_id", "hour", "tenant_id", "bytes"], sent.where(AppRequests.site_id.in_(sites))
        )
    )
    await session.execute(delete(PageView).where(PageView.site_id.in_(sites)))
    for table in (AppRequests, AnalyticsDay, AnalyticsSum):
        await session.execute(delete(table).where(table.site_id.in_(sites)))
    await _delete_all(session, AnalyticsSite, tenant_id, project)
    # What was measured stays the team's too, under a name that no app can have. Another one each
    # time: the next app of this name may be removed today as well.
    gone = f"{project} {uuid4().hex[:8]}"
    for used in (UsageHour, UsageDay):
        await session.execute(
            update(used).where(used.tenant_id == (tenant_id or ""), used.stack == project).values(stack=gone)
        )
    # Last, when nothing of this app counts as using them any more.
    await drop_keys_without_an_app(session, tenant_id or "", read_from)


async def _end_import(session: AsyncSession, tenant_id: str | None, project: str) -> None:
    said = (
        f"[{utc_now():%Y-%m-%d %H:%M:%S}] ENDED: the app was removed. Coolify's containers are "
        "stopped; to use them again, start them in Coolify\n"
    )
    await session.execute(
        update(ImportRun)
        .where(
            ImportRun.tenant_id == (tenant_id or ""), ImportRun.project == project,
            ImportRun.state == IMPORT_LIVE,
        )
        .values(state=IMPORT_ENDED, log=ImportRun.log + said)
    )


async def drop_other_hooks(
    session: AsyncSession, tenant_id: str | None, project: str, git_url: str
) -> None:
    """A new app is deployed from ``git_url``. Push hooks for other repositories are left from an
    app that had this name before; one for the same repository was made ahead."""
    for hook in await session.scalars(
        select(DeployHook).where(
            DeployHook.tenant_id == (tenant_id or ""), DeployHook.project == project
        )
    ):
        if _repository(hook.git_url) != _repository(git_url):
            await session.delete(hook)


def _repository(git_url: str) -> str:
    """"acme/shop", however the address is written."""
    return "/".join(re.split(r"[/:]", git_url.rstrip("/").removesuffix(".git"))[-2:]).lower()


async def _delete_all(session: AsyncSession, model, tenant_id: str | None, project: str) -> None:
    await session.execute(
        delete(model).where(model.tenant_id == (tenant_id or ""), model.project == project)
    )
