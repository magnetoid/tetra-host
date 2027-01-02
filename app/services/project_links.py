"""Cron jobs, uptime checks, buckets, AI keys, DNS zones and mail domains that belong to a project.

All were the team's alone before projects had them, and those keep no project: the console offers
them to the team's projects.
"""

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ProjectAccess, ScheduledJob, TenantResource, UptimeMonitor, WorkspaceProject
from app.services.refusals import Refused


class ProjectNotFound(Refused):
    """No project of the team has that address."""

    def __init__(self) -> None:
        super().__init__("Project not found.", 404)


async def project_id_of(session: AsyncSession, tenant_id: str, slug: str) -> str:
    found = await session.scalar(
        select(WorkspaceProject.id).where(
            WorkspaceProject.tenant_id == tenant_id, WorkspaceProject.slug == slug
        )
    )
    if found is None:
        raise ProjectNotFound
    return str(found)


async def project_slugs(session: AsyncSession, tenant_id: str) -> dict[str, str]:
    """The team's project ids and their addresses."""
    rows = await session.execute(
        select(WorkspaceProject.id, WorkspaceProject.slug).where(WorkspaceProject.tenant_id == tenant_id)
    )
    return {str(pid): slug for pid, slug in rows.all()}


async def place_of(session: AsyncSession, tenant_id: str, project_id: str | None) -> str:
    """What an event about something of a project has as its target, so that the project's page shows it."""
    slug = (await project_slugs(session, tenant_id)).get(project_id or "")
    return f"{tenant_id}/{slug}" if slug else tenant_id


async def unlink_gone_projects(session: AsyncSession) -> None:
    """What was put into a project in the moment it was deleted. A bucket's project is read before its
    provider is asked, which takes seconds."""
    for model in (ScheduledJob, UptimeMonitor, TenantResource):
        gone = (await session.scalars(
            select(model.project_id)
            .where(model.project_id.is_not(None), model.project_id.not_in(select(WorkspaceProject.id)))
            .distinct()
        )).all()
        for project_id in gone:  # Asked first: a listing mustn't write when there is nothing to do.
            await unlink_project(session, project_id)


async def unlink_project(session: AsyncSession, project_id: str) -> None:
    """A project is going: its jobs, checks, buckets, keys and mail keep working, in no project.
    What people were given of it goes with it."""
    await session.execute(delete(ProjectAccess).where(ProjectAccess.project_id == project_id))
    for model in (ScheduledJob, UptimeMonitor, TenantResource):
        await session.execute(
            update(model).where(model.project_id == project_id).values(project_id=None)
        )
