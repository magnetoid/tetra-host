"""Which of Cloudflare's accounts the panel uses. Its one token may see several."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import TTLCache
from app.config import get_settings
from app.db import session_scope
from app.models import Domain, ImportRun, TenantResource, UnusedCloudflareAccount, WorkspaceApp
from app.models.import_run import (
    IMPORT_CUTTING_OVER,
    IMPORT_FINALIZED,
    IMPORT_FINALIZING,
    IMPORT_LIVE,
    IMPORT_ROLLING_BACK,
)
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
)
from app.services.http import ProviderAPIError
from app.services.mailcow import MailcowClient

if TYPE_CHECKING:
    from app.services.cloudflare import CloudflareZone

_UNUSED = "cloudflare:unused-accounts"
_KEPT_SECONDS = 30
_IMPORTED = (IMPORT_CUTTING_OVER, IMPORT_LIVE, IMPORT_ROLLING_BACK, IMPORT_FINALIZING, IMPORT_FINALIZED)


async def unused_accounts(session: AsyncSession) -> set[str]:
    return set(await session.scalars(select(UnusedCloudflareAccount.account_id)))


async def forget_unused(cache: TTLCache) -> None:
    """After a change is saved."""
    await cache.delete(_UNUSED)


def _host(address: str) -> str:
    """The name in an address that may be written with https:// in front."""
    address = address.strip()
    return (urlsplit(address if "://" in address else f"//{address}").hostname or "").rstrip(".")


async def _names_in_use(session: AsyncSession) -> set[str]:
    """What the panel itself knows of: addresses of apps and of the panel, and mail domains that were given."""
    settings = get_settings()
    addresses = [settings.apps_base_domain, settings.mail_hostname, settings.console_url]
    addresses += await session.scalars(select(Domain.hostname))
    addresses += await session.scalars(select(WorkspaceApp.domain).where(WorkspaceApp.domain != ""))
    # The app's own row has only the first address of an imported one.
    for summary in await session.scalars(select(ImportRun.summary).where(ImportRun.state.in_(_IMPORTED))):
        addresses += ((summary.get("coolify") or {}).get("fqdn") or "").split(",")
        addresses += [host for route in summary.get("routes") or [] for host in route.get("hosts") or []]
    addresses += await session.scalars(select(TenantResource.external_id).where(
        TenantResource.provider == PROVIDER_MAILCOW, TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN
    ))
    return {host for address in addresses if (host := _host(address))}


async def zones_in_use(
    session: AsyncSession, zones: list[CloudflareZone], mailcow: MailcowClient
) -> set[str] | None:
    """The ids of those that somebody has, or that an app's address or a mail domain is in. None: the mail
    server, which alone knows the domains it had before the panel, doesn't answer."""
    try:
        mail = {domain.domain_name.lower() for domain in await mailcow.list_domains()}
    except ProviderAPIError:
        return None
    given = set(await session.scalars(select(TenantResource.external_id).where(
        TenantResource.provider == PROVIDER_CLOUDFLARE, TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE
    )))
    names = mail | await _names_in_use(session)
    # Each name with everything it is a part of: www.shop.test, shop.test, test.
    within = {name.split(".", n)[-1] for name in names for n in range(name.count(".") + 1)}
    return {zone.id for zone in zones if zone.id in given or zone.name.lower() in within}


class ChosenAccounts:
    """Leaves out the zones of accounts that aren't used. Those in use stay, or they would stop working in
    the panel without anybody having touched them. While that can't be told, all stay."""

    def __init__(self, mailcow: MailcowClient, cache: TTLCache) -> None:
        self.mailcow = mailcow
        self.cache = cache

    async def __call__(self, zones: list[CloudflareZone]) -> list[CloudflareZone]:
        unused = await self.cache.get_or_set(_UNUSED, _KEPT_SECONDS, self._unused)
        if not any(zone.account_id in unused for zone in zones):
            return zones
        async with session_scope() as session:
            used = await zones_in_use(session, zones, self.mailcow)
        if used is None:
            return zones
        return [zone for zone in zones if zone.account_id not in unused or zone.id in used]

    @staticmethod
    async def _unused() -> set[str]:
        async with session_scope() as session:
            return await unused_accounts(session)
