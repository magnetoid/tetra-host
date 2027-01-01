from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, TenantResource
from app.models.audit import through
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
    RESOURCE_TYPE_MAILBOX,
)
from app.services.cloudflare import CloudflareZone
from app.services.mailcow import MailcowAlias, MailcowDomain, MailcowMailbox


async def resource_of(
    session: AsyncSession, tenant_id: str | None, *, provider: str, resource_type: str, external_id: str
) -> TenantResource | None:
    """What the panel has about something that the team was let into: its own, or, since platform staff
    are let into every account's, that of the account that has it. An event about it is that account's."""
    rows = (await session.scalars(
        select(TenantResource).where(
            TenantResource.provider == provider, TenantResource.resource_type == resource_type,
            TenantResource.external_id == external_id,
        )
    )).all()
    own = next((row for row in rows if row.tenant_id == tenant_id), None)
    if own is not None or not await TenantResourceFilter(session, tenant_id).is_platform():
        return own
    return rows[0] if rows else None


class TenantResourceFilter:
    def __init__(self, session: AsyncSession, tenant_id: str | None) -> None:
        self.session = session
        self.tenant_id = tenant_id or ""
        self._platform_scope_cache: bool | None = None

    async def _is_platform_scope(self) -> bool:
        """Return True only if this tenant's row has is_platform_scope=True.

        Deny by default: missing tenant_id, empty string, or a missing/non-
        platform-scope row all return False. An AI app is never let into other teams.
        """
        if through.get():
            return False
        if self._platform_scope_cache is not None:
            return self._platform_scope_cache

        if not self.tenant_id:
            self._platform_scope_cache = False
            return False

        row = await self.session.scalar(
            select(Tenant.is_platform_scope).where(Tenant.id == self.tenant_id)
        )
        result = bool(row)
        self._platform_scope_cache = result
        return result

    async def is_platform(self) -> bool:
        """True when this tenant sees every tenant's resources (platform scope)."""
        return await self._is_platform_scope()

    async def _fall_open(self) -> bool:
        """Fall open ONLY for tenants with is_platform_scope=True."""
        return await self._is_platform_scope()

    async def _mapped_values(self, *, provider: str, resource_type: str) -> set[str]:
        if not self.tenant_id:
            return set()
        rows = await self.session.scalars(
            select(TenantResource.external_id).where(
                TenantResource.tenant_id == self.tenant_id,
                TenantResource.provider == provider,
                TenantResource.resource_type == resource_type,
            )
        )
        return {value for value in rows.all() if value}

    async def is_resource_accessible(self, *, provider: str, resource_type: str, external_id: str) -> bool:
        mapped_ids = await self._mapped_values(provider=provider, resource_type=resource_type)
        return external_id in mapped_ids or await self._fall_open()

    async def filter_mail(
        self,
        domains: list[MailcowDomain],
        mailboxes: list[MailcowMailbox],
    ) -> tuple[list[MailcowDomain], list[MailcowMailbox]]:
        if await self._fall_open():
            return domains, mailboxes

        mapped_domains = await self._mapped_values(provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN)
        mapped_mailboxes = await self._mapped_values(provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAILBOX)

        allowed_domains = {domain.domain_name for domain in domains if domain.domain_name in mapped_domains}
        filtered_domains = [domain for domain in domains if domain.domain_name in allowed_domains]
        filtered_mailboxes = [
            mailbox
            for mailbox in mailboxes
            if mailbox.username in mapped_mailboxes or mailbox.domain in allowed_domains
        ]
        return filtered_domains, filtered_mailboxes

    async def filter_aliases(self, aliases: list[MailcowAlias]) -> list[MailcowAlias]:
        """Aliases are scoped by their domain — an alias is visible iff its domain is
        mapped to the tenant (there is no per-alias TenantResource type)."""
        if await self._fall_open():
            return aliases
        mapped_domains = await self._mapped_values(
            provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN
        )
        return [alias for alias in aliases if alias.domain in mapped_domains]

    async def filter_zones(self, zones: list[CloudflareZone]) -> list[CloudflareZone]:
        """The zones the team may see. Whoever reads their records asks here first."""
        if await self._fall_open():
            return zones
        mapped = await self._mapped_values(
            provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE
        )
        return [zone for zone in zones if zone.id in mapped]
