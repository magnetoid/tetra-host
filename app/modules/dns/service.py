import logging

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser
from app.models.tenant_resource import PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE
from app.services.audit import record
from app.services.cloudflare import CloudflareClient, CloudflareDNSRecord, CloudflareZone
from app.services.http import ProviderAPIError
from app.services.tenant_resources import TenantResourceFilter, resource_of

logger = logging.getLogger(__name__)


class DnsService:
    def __init__(self, request: Request) -> None:
        self.request = request
        self.client = CloudflareClient.from_settings(
            http_client=request.app.state.http_client,
            cache=request.app.state.cache,
        )

    async def _ensure_zone_access(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        zone_id: str,
    ) -> None:
        allowed = await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_CLOUDFLARE,
            resource_type=RESOURCE_TYPE_DNS_ZONE,
            external_id=zone_id,
        )
        if not allowed:
            raise ProviderAPIError(
                service="Cloudflare",
                message="Your team doesn't have this zone.",
                status_code=403,
            )

    async def teams_zone(
        self, session: AsyncSession, tenant_id: str | None, domain: str
    ) -> CloudflareZone | None:
        """The team's Cloudflare zone that is the domain or holds it, the closest one.

        Only zones the team can access are candidates: a foreign team's zone must be
        indistinguishable from one that doesn't exist, so nothing can be learned of it.
        Raises ``ProviderAPIError`` when Cloudflare can't be asked."""
        if not self.client.is_configured():
            return None
        tenant_filter = TenantResourceFilter(session, tenant_id)
        matches = []
        for zone in await self.client.list_zones():
            if domain != zone.name and not domain.endswith(f".{zone.name}"):
                continue
            if await tenant_filter.is_resource_accessible(
                provider=PROVIDER_CLOUDFLARE,
                resource_type=RESOURCE_TYPE_DNS_ZONE,
                external_id=zone.id,
            ):
                matches.append(zone)
        return max(matches, key=lambda z: len(z.name)) if matches else None

    # ── Who changed what ──────────────────────────────────────────────────

    async def note(
        self, session: AsyncSession, admin: AdminUser, action: str, zone_id: str, details: str
    ) -> None:
        """Record a change that was made. Never the content of a record: TXT can hold keys."""
        name = await self._zone_name(zone_id)
        zone = await resource_of(
            session, admin.tenant_id, provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE,
            external_id=zone_id,
        )
        record(session, admin, action, name, details, account=zone.tenant_id if zone else None)

    async def _zone_name(self, zone_id: str) -> str:
        try:
            zones = await self.client.list_zones()
        except ProviderAPIError:
            return zone_id
        return next((zone.name for zone in zones if zone.id == zone_id), zone_id)

    async def label_of(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, record_id: str
    ) -> str:
        """Type and name of a record, for the event about its removal. Empty when unknown."""
        await self._ensure_zone_access(session, tenant_id, zone_id)
        try:
            records = await self.client.list_dns_records(zone_id)
        except ProviderAPIError:
            return ""
        return next((f"{r.type} {r.name}" for r in records if r.id == record_id), "")

    async def _ensure_unchanged(self, zone_id: str, record_id: str, was: dict) -> None:
        records = await self.client.list_dns_records(zone_id, refresh=True)
        now = next((r for r in records if r.id == record_id), None)
        if now is None:
            raise ProviderAPIError(
                service="Cloudflare", message="This record no longer exists.", status_code=404
            )
        if now.model_dump(include=set(was)) != was:
            raise ProviderAPIError(
                service="Cloudflare", status_code=409,
                message="Somebody changed this record meanwhile. The list shows it as it is now.",
            )

    async def load_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        *,
        zone_id: str | None = None,
        refresh: bool = False,
    ) -> tuple[list[CloudflareZone], list[CloudflareDNSRecord], str]:
        """The team's zones, and the records of one of them: ``zone_id`` when it is theirs,
        else the first. The records of a zone that isn't theirs are never read."""
        zones = await TenantResourceFilter(session, tenant_id).filter_zones(
            await self.client.list_zones(refresh=refresh)
        )
        ids = [zone.id for zone in zones]
        selected = zone_id if zone_id in ids else next(iter(ids), "")
        records = await self.client.list_dns_records(selected, refresh=refresh) if selected else []
        return zones, records, selected

    async def create_record(
        self,
        zone_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        proxied: bool = False,
        priority: int | None = None,
    ) -> dict:
        return await self.client.create_dns_record(
            zone_id,
            record_type=record_type,
            name=name,
            content=content,
            ttl=ttl,
            proxied=proxied,
            priority=priority,
        )

    async def update_record(
        self,
        zone_id: str,
        record_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        proxied: bool = False,
        priority: int | None = None,
    ) -> dict:
        return await self.client.update_dns_record(
            zone_id,
            record_id,
            record_type=record_type,
            name=name,
            content=content,
            ttl=ttl,
            proxied=proxied,
            priority=priority,
        )

    async def delete_record(self, zone_id: str, record_id: str) -> dict:
        return await self.client.delete_dns_record(zone_id, record_id)

    # ── Tenant-guarded mutations (for the /api/v1 contract) ───────────────

    async def create_record_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        zone_id: str,
        *,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        proxied: bool = False,
        priority: int | None = None,
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.create_record(
            zone_id,
            record_type=record_type,
            name=name,
            content=content,
            ttl=ttl,
            proxied=proxied,
            priority=priority,
        )

    async def update_record_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        zone_id: str,
        record_id: str,
        *,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        proxied: bool = False,
        priority: int | None = None,
        was: dict | None = None,
    ) -> dict:
        """``was`` is the record as the person saw it."""
        await self._ensure_zone_access(session, tenant_id, zone_id)
        if was is not None:
            await self._ensure_unchanged(zone_id, record_id, was)
        return await self.update_record(
            zone_id,
            record_id,
            record_type=record_type,
            name=name,
            content=content,
            ttl=ttl,
            proxied=proxied,
            priority=priority,
        )

    async def delete_record_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        zone_id: str,
        record_id: str,
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.delete_record(zone_id, record_id)

    # ── Zone tools (tenant-guarded) ───────────────────────────────────────

    async def get_zone_settings_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.client.get_zone_settings(zone_id)

    async def update_zone_setting_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, setting: str, value: str
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        logger.info("zone %s: setting %s -> %s (tenant %s)", zone_id, setting, value, tenant_id)
        return await self.client.update_zone_setting(zone_id, setting, value)

    async def update_dnssec_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, status: str
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        logger.info("zone %s: DNSSEC -> %s (tenant %s)", zone_id, status, tenant_id)
        return await self.client.update_dnssec(zone_id, status)

    async def purge_cache_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        zone_id: str,
        *,
        everything: bool = True,
        files: list[str] | None = None,
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        logger.info("zone %s: purging cache (tenant %s)", zone_id, tenant_id)
        return await self.client.purge_cache(zone_id, everything=everything, files=files)

    # ── Analytics + bulk import/export (tenant-guarded) ───────────────────

    async def get_zone_analytics_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, *, days: int = 7
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.client.get_zone_analytics(zone_id, days=days)

    async def export_records_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str
    ) -> str:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.client.export_dns_records(zone_id)

    async def import_records_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, bind_text: str
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        logger.info("zone %s: importing BIND records (tenant %s)", zone_id, tenant_id)
        return await self.client.import_dns_records(zone_id, bind_text)
