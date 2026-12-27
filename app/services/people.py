"""Who gets the panel's messages about an account."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN


async def owners_of(session: AsyncSession, tenant_id: str) -> list[AdminUser]:
    """The people of a team with the owner's role who can sign in."""
    return list(
        await session.scalars(
            select(AdminUser)
            .where(AdminUser.tenant_id == tenant_id, AdminUser.role == ROLE_OWNER, AdminUser.is_active.is_(True))
            .order_by(AdminUser.email)
        )
    )


async def platform_admins(session: AsyncSession) -> list[AdminUser]:
    return list(
        await session.scalars(
            select(AdminUser)
            .where(AdminUser.role == ROLE_PLATFORM_ADMIN, AdminUser.is_active.is_(True))
            .order_by(AdminUser.email)
        )
    )
