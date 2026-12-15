"""Putting the history of an app that is gone out of sight."""

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppSettings, Deployment
from app.models.deployment import utc_now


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
    await session.execute(
        delete(AppSettings).where(
            AppSettings.tenant_id == (tenant_id or ""), AppSettings.project == project
        )
    )
