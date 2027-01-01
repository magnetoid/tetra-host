"""Reseller — resell Cloudflare plans + services on tenant zones (Path A).

Everything runs on the platform Cloudflare token; resold plans/services are scoped to
tenants via ``TenantResource`` (exactly like DNS). Ownership is fail-closed: the target
zone must be a tenant-accessible ``dns_zone`` or the call 404s (never leak which zones
exist). All writes are gated behind ``ENABLE_PROVIDER_ACTIONS``. The Cloudflare Tenant
API (real customer sub-accounts) is Path B — added when partner onboarding lands.
"""

import logging
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    RESOURCE_TYPE_CLOUDFLARE_SERVICE,
    RESOURCE_TYPE_DNS_ZONE,
    TenantResource,
)
from app.services.cloudflare import CloudflareClient
from app.services.http import ProviderAPIError
from app.services.refusals import Refused
from app.services.tenant_resources import TenantResourceFilter, resource_of

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResellableService:
    key: str
    name: str
    category: str  # plan | security | performance | developer
    activation: str  # plan | toggle | addon
    rate_plan: str = ""  # for activation == "plan"
    description: str = ""


# The resellable Cloudflare catalog. `plan`/security services activate by (up)grading the
# zone's rate plan; `toggle` services flip a zone endpoint; `addon` services are account-
# level (Workers/R2/LB) — recorded as pending until account provisioning is wired.
CLOUDFLARE_SERVICES: list[ResellableService] = [
    ResellableService("plan_pro", "Pro Plan", "plan", "plan", rate_plan="pro",
                      description="WAF, image optimization, and enhanced performance."),
    ResellableService("plan_business", "Business Plan", "plan", "plan", rate_plan="business",
                      description="Advanced WAF, 100% uptime SLA, custom SSL."),
    ResellableService("plan_enterprise", "Enterprise Plan", "plan", "plan", rate_plan="enterprise",
                      description="Enterprise support and advanced controls."),
    ResellableService("waf_managed", "WAF Managed Rules", "security", "plan", rate_plan="pro",
                      description="Cloudflare-managed WAF rulesets (Pro plan or above)."),
    ResellableService("rate_limiting", "Advanced Rate Limiting", "security", "plan", rate_plan="business",
                      description="Granular rate limiting (Business plan or above)."),
    ResellableService("argo", "Argo Smart Routing", "performance", "toggle",
                      description="Route traffic over Cloudflare's fastest paths."),
    ResellableService("load_balancing", "Load Balancing", "performance", "addon",
                      description="Traffic steering + health-checked failover (add-on subscription)."),
    ResellableService("workers", "Workers", "developer", "addon",
                      description="Serverless functions at the edge (account add-on)."),
    ResellableService("r2", "R2 Storage", "developer", "addon",
                      description="S3-compatible object storage (account add-on)."),
]

_SERVICE_BY_KEY = {s.key: s for s in CLOUDFLARE_SERVICES}


class ResellerError(Refused):
    pass


class ResellerService:
    def __init__(self, request: Request) -> None:
        self.request = request
        self.client = CloudflareClient.from_settings(
            http_client=request.app.state.http_client,
            cache=request.app.state.cache,
        )
        self.settings = request.state.settings

    def catalog(self) -> list[ResellableService]:
        return CLOUDFLARE_SERVICES

    async def _ensure_zone_access(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str
    ) -> None:
        allowed = await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE, external_id=zone_id,
        )
        if not allowed:
            raise ResellerError("Zone not found.", status_code=404)

    def _require_actions(self) -> None:
        if not self.settings.enable_provider_actions:
            raise ResellerError("Provider actions are disabled.", status_code=403)

    def _require_cf_billing(self) -> None:
        """Hard stop on anything that would incur a real Cloudflare charge until the
        platform billing/markup model is live (``reseller_cloudflare_billing_enabled``)."""
        if not self.settings.reseller_cloudflare_billing_enabled:
            raise ResellerError(
                "Cloudflare plan billing is disabled on this platform — no real charges are made.",
                status_code=403,
            )

    def can_buy(self) -> bool:
        """Whether plans and other paid services can be turned on from the panel."""
        return bool(
            self.client.is_configured() and self.settings.enable_provider_actions
            and self.settings.reseller_cloudflare_billing_enabled
        )

    async def zones_for_tenant(self, session: AsyncSession, tenant_id: str | None) -> list[dict]:
        """The team's zones, each with its plan and the services turned on for it."""
        rows = list(
            await session.scalars(
                select(TenantResource).where(
                    TenantResource.tenant_id == (tenant_id or ""),
                    TenantResource.provider == PROVIDER_CLOUDFLARE,
                    TenantResource.resource_type.in_(
                        (RESOURCE_TYPE_DNS_ZONE, RESOURCE_TYPE_CLOUDFLARE_SERVICE)
                    ),
                )
            )
        )
        owned = {r.external_id for r in rows if r.resource_type == RESOURCE_TYPE_DNS_ZONE}
        turned_on: dict[str, list[str]] = {}
        for r in rows:
            zone, _, what = r.external_id.partition(":")
            if r.resource_type == RESOURCE_TYPE_CLOUDFLARE_SERVICE and what.startswith("service:"):
                turned_on.setdefault(zone, []).append(what.removeprefix("service:"))
        zones = []
        for zone in await self.client.list_zones():
            if zone.id not in owned:
                continue
            try:
                sub = await self.client.get_zone_subscription(zone.id)
            except ProviderAPIError:
                sub = {}  # no subscription: the free plan
            rate_plan = sub.get("rate_plan") if isinstance(sub.get("rate_plan"), dict) else {}
            zones.append({
                "id": zone.id, "name": zone.name,
                "plan": str(rate_plan.get("public_name") or rate_plan.get("id") or ""),
                "price": float(sub.get("price") or 0), "currency": str(sub.get("currency") or ""),
                "frequency": str(sub.get("frequency") or ""),
                "services": sorted(turned_on.get(zone.id, [])),
            })
        return zones

    @staticmethod
    async def account_of(session: AsyncSession, tenant_id: str | None, zone_id: str) -> str | None:
        """The account that has the zone, for the event about it."""
        zone = await resource_of(
            session, tenant_id, provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE,
            external_id=zone_id,
        )
        return zone.tenant_id if zone else None

    async def zone_name(self, zone_id: str) -> str:
        """For the event about a change, which was made whether Cloudflare tells the name or not."""
        try:
            zones = await self.client.list_zones()
        except ProviderAPIError:
            return zone_id
        return next((zone.name for zone in zones if zone.id == zone_id), zone_id)

    async def list_plans_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str
    ) -> list[dict]:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        return await self.client.list_available_plans(zone_id)

    async def get_subscription_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str
    ) -> dict:
        await self._ensure_zone_access(session, tenant_id, zone_id)
        try:
            return await self.client.get_zone_subscription(zone_id)
        except ProviderAPIError:
            return {}  # no subscription yet — treated as "on free"

    async def activate_plan_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str,
        rate_plan_id: str, *, frequency: str = "monthly",
    ) -> dict:
        self._require_actions()
        self._require_cf_billing()
        await self._ensure_zone_access(session, tenant_id, zone_id)
        logger.info(
            "activating Cloudflare rate plan %s on zone %s (tenant %s)",
            rate_plan_id, zone_id, tenant_id,
        )
        existing = await self.get_subscription_for_tenant(session, tenant_id, zone_id)
        result = await self.client.set_zone_subscription(
            zone_id, rate_plan_id, frequency=frequency, update=bool(existing.get("id")),
        )
        await self._record(session, tenant_id, zone_id, f"plan:{rate_plan_id}")
        return result

    async def activate_service_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, service_key: str
    ) -> dict:
        self._require_actions()
        await self._ensure_zone_access(session, tenant_id, zone_id)
        service = _SERVICE_BY_KEY.get(service_key)
        if service is None:
            raise ResellerError(f"Unknown service '{service_key}'.", status_code=404)

        logger.info(
            "activating Cloudflare service '%s' on zone %s (tenant %s)",
            service_key, zone_id, tenant_id,
        )
        result: dict = {}
        if service.activation == "plan":
            self._require_cf_billing()  # paid plan → real charge
            existing = await self.get_subscription_for_tenant(session, tenant_id, zone_id)
            result = await self.client.set_zone_subscription(
                zone_id, service.rate_plan, update=bool(existing.get("id")),
            )
            note = f"{service.name} activated via the {service.rate_plan} plan."
        elif service.activation == "toggle" and service.key == "argo":
            self._require_cf_billing()  # Argo is usage-billed → real charge
            result = await self.client.set_argo_smart_routing(zone_id, True)
            note = "Argo Smart Routing enabled."
        else:  # account-level add-on — recorded pending, incurs no charge here
            note = f"{service.name} requested — account-level provisioning, recorded as pending."

        await self._record(session, tenant_id, zone_id, f"service:{service_key}")
        return {"service": service_key, "note": note, "result": result}

    async def _record(
        self, session: AsyncSession, tenant_id: str | None, zone_id: str, display: str
    ) -> None:
        """Register the activation as a TenantResource (idempotent per zone+service)."""
        if not tenant_id:
            return
        external_id = f"{zone_id}:{display}"
        existing = await session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == tenant_id,
                TenantResource.provider == PROVIDER_CLOUDFLARE,
                TenantResource.resource_type == RESOURCE_TYPE_CLOUDFLARE_SERVICE,
                TenantResource.external_id == external_id,
            )
        )
        if existing is None:
            session.add(
                TenantResource(
                    tenant_id=tenant_id, provider=PROVIDER_CLOUDFLARE,
                    resource_type=RESOURCE_TYPE_CLOUDFLARE_SERVICE,
                    external_id=external_id, display_name=display,
                )
            )
            await session.flush()
