"""The addresses of an app that were proven to belong to its team: the only ones with a route."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Domain
from app.models.domain import DOMAIN_VERIFIED


async def verified_hostnames(
    session: AsyncSession, tenant_id: str | None, project: str
) -> list[str]:
    """The oldest first."""
    rows = await session.scalars(
        select(Domain.hostname)
        .where(
            Domain.tenant_id == (tenant_id or ""), Domain.project == project,
            Domain.status == DOMAIN_VERIFIED,
        )
        .order_by(Domain.created_at)
    )
    return list(rows)
