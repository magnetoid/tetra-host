"""Which of Cloudflare's accounts the panel uses. Its one token may see several."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import Domain, TenantResource, UnusedCloudflareAccount
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
)

if TYPE_CHECKING:
    from app.services.cloudflare import CloudflareZone


async def unused_accounts(session: AsyncSession) -> set[str]:
    return set(await session.scalars(select(UnusedCloudflareAccount.account_id)))


async def zones_in_use(session: AsyncSession, zones: list[CloudflareZone]) -> set[str]:
    """The ids of those that somebody has, or that an app's address or a mail domain is in."""
    rows = (await session.execute(
        select(TenantResource.provider, TenantResource.external_id).where(
            TenantResource.resource_type.in_((RESOURCE_TYPE_DNS_ZONE, RESOURCE_TYPE_MAIL_DOMAIN))
        )
    )).all()
    given = {what for provider, what in rows if provider == PROVIDER_CLOUDFLARE}
    names = {what.lower() for provider, what in rows if provider == PROVIDER_MAILCOW}
    names |= set(await session.scalars(select(Domain.hostname)))
    # Each name with everything it is a part of: www.shop.test, shop.test, test.
    within = {name.split(".", n)[-1] for name in names for n in range(name.count(".") + 1)}
    return {zone.id for zone in zones if zone.id in given or zone.name.lower() in within}


async def without_unused(zones: list[CloudflareZone]) -> list[CloudflareZone]:
    """What is in use stays, or it would stop working in the panel without anybody having touched it."""
    async with session_scope() as session:
        unused = await unused_accounts(session)
        if not any(zone.account_id in unused for zone in zones):
            return zones
        used = await zones_in_use(session, zones)
    return [zone for zone in zones if zone.account_id not in unused or zone.id in used]
