"""Domains — custom hostnames for native (Tetra Engine) apps, verified via DNS TXT.

A tenant claims a hostname for one of their apps; ownership is proven by publishing a
TXT record ``_tetra-challenge.<hostname>`` containing the issued token. Only verified
domains are routed at the edge and answered by the Caddy on-demand-TLS ``ask`` endpoint.
TXT lookups run through an **injectable async resolver** (default shells out to ``dig``,
mirroring the builder/docker_engine runner pattern) so verification is unit-testable
without network access.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from secrets import token_hex

import idna
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Domain, TenantResource
from app.models.domain import DOMAIN_PENDING, DOMAIN_VERIFIED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.domains.dns_lookup import DnsSilent, look_up
from app.modules.domains.routes_stack import DomainRoutes, RouteNameTaken
from app.modules.domains.state import cname_target
from app.services.app_origin import app_origin
from app.services.cloudflare import CloudflareClient
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.quota import QuotaService

logger = logging.getLogger(__name__)

# hostname -> TXT record strings
TxtResolver = Callable[[str], Awaitable[list[str]]]

_HOSTNAME = re.compile(
    r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"([a-z]{2,63}|xn--[a-z0-9-]{0,58}[a-z0-9])$"
)
CHALLENGE_PREFIX = "_tetra-challenge"
CLAIMED = "This domain is already claimed."
IMPORTED = "This app was imported. Its addresses are still set up on the server."


async def _dig_txt_resolver(name: str) -> list[str]:
    return await look_up("TXT", name)


class DomainsService:
    def __init__(
        self, resolver: TxtResolver | None = None, cf_client=None,
        routes: DomainRoutes | None = None,
    ) -> None:
        """``cf_client`` (a CloudflareClient) enables SaaS custom-hostname TLS (ADR 0009);
        None or an empty cloudflare_saas_zone_id leaves TLS wiring off (HTTP routing only).
        ``routes`` makes proven addresses open their app; without it nothing is started."""
        self._resolve = resolver or _dig_txt_resolver
        self._cf = cf_client
        self._routes = routes

    @classmethod
    def for_request(cls, request: Request) -> "DomainsService":
        """With everything that a change needs: Cloudflare and the server's Docker."""
        cf = CloudflareClient.from_settings(
            http_client=request.app.state.http_client, cache=request.app.state.cache
        )
        return cls(
            cf_client=cf,
            routes=DomainRoutes(DockerEngine(docker_bin=get_settings().docker_bin)),
        )

    @staticmethod
    def _saas_zone_id() -> str:
        return get_settings().cloudflare_saas_zone_id

    @staticmethod
    def normalize_hostname(hostname: str) -> str:
        host = (hostname or "").strip().lower().rstrip(".")
        if not host.isascii():
            # DNS, the router and Cloudflare know such a name by its xn-- form.
            try:
                host = idna.encode(host, uts46=True).decode()
            except idna.IDNAError:
                host = ""
        if not _HOSTNAME.match(host):
            raise ValueError("Enter a valid domain name, e.g. www.example.com.")
        base = get_settings().apps_base_domain
        if base and (host == base or host.endswith(f".{base}")):
            raise ValueError(f"*.{base} subdomains are assigned automatically.")
        return host

    async def _ensure_app_owned(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> None:
        owned = await session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == project,
            )
        )
        if owned is None:
            raise DockerEngineError(message="Your team has no app of this name.", code=403)

    async def add_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, *, project: str, hostname: str
    ) -> Domain:
        host = self.normalize_hostname(hostname)
        # The app stays the team's until this is saved. It also makes this one transaction on SQLite, where a
        # savepoint alone would be kept.
        await QuotaService(session, tenant_id or "").wait_turn()
        await self._ensure_app_owned(session, tenant_id, project)
        if await app_origin(session, tenant_id, project) == "imported":
            raise DockerEngineError(message=IMPORTED, code=409)
        existing = await session.scalar(select(Domain).where(Domain.hostname == host))
        if existing is not None:
            raise DockerEngineError(message=CLAIMED, code=409)
        domain = Domain(
            tenant_id=tenant_id or "", project=project, hostname=host,
            status=DOMAIN_PENDING, token=token_hex(16),
        )
        try:
            async with session.begin_nested():
                session.add(domain)
        except IntegrityError:  # Somebody else, since the question above.
            raise DockerEngineError(message=CLAIMED, code=409) from None
        logger.info("domain %s claimed for project '%s' (tenant %s)", host, project, tenant_id)
        return domain

    async def list_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str | None = None
    ) -> list[Domain]:
        query = select(Domain).where(Domain.tenant_id == (tenant_id or ""))
        if project:
            query = query.where(Domain.project == project)
        rows = await session.scalars(query.order_by(Domain.created_at.desc()))
        return list(rows.all())

    async def get_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, domain_id: str
    ) -> Domain | None:
        domain = await session.get(Domain, domain_id)
        if domain is not None and domain.tenant_id == (tenant_id or ""):
            return domain
        return None

    async def verify_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, domain_id: str
    ) -> Domain:
        domain = await self.get_for_tenant(session, tenant_id, domain_id)
        if domain is None:
            raise DockerEngineError(message="Domain not found.", code=404)
        if domain.status != DOMAIN_VERIFIED:
            try:
                records = await self._resolve(f"{CHALLENGE_PREFIX}.{domain.hostname}")
            except DnsSilent as exc:
                raise DockerEngineError(
                    message="DNS doesn't answer. Try again in a minute.", code=503
                ) from exc
            if domain.token not in records:
                raise DockerEngineError(
                    message=(
                        f"TXT record not found. Add: {CHALLENGE_PREFIX}.{domain.hostname} "
                        f"TXT \"{domain.token}\" and retry (DNS may take a few minutes)."
                    ),
                    code=409,
                )
            domain.status = DOMAIN_VERIFIED
            logger.info("domain %s verified for project '%s'", domain.hostname, domain.project)
        await self._register_certificate(domain)
        # The route is made from what is committed, so that two proofs at once both end up in it.
        await session.commit()
        if self._routes is not None:
            try:
                await self._routes.sync(tenant_id, domain.project)
            except DockerEngineError as exc:
                # Proven is proven. Checking again, or the app's next deployment, retries it.
                logger.warning("no route for %s yet: %s", domain.hostname, exc)
        return domain

    async def _register_certificate(self, domain: Domain) -> None:
        """ADR 0009: register the hostname with Cloudflare for SaaS so CF mints + renews the
        cert. Best-effort — routing works over HTTP even if it fails, and verifying again
        retries it."""
        zone_id = self._saas_zone_id()
        if self._cf is not None and zone_id and not domain.cf_hostname_id:
            try:
                result = await self._cf.create_custom_hostname(zone_id, domain.hostname)
                domain.cf_hostname_id = str(result.get("id") or "")
            except Exception:  # noqa: BLE001 — provider hiccups must not fail the verify
                logger.warning(
                    "Cloudflare SaaS registration failed for %s (retried on next verify)",
                    domain.hostname,
                )

    async def delete_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, domain_id: str
    ) -> bool:
        domain = await self.get_for_tenant(session, tenant_id, domain_id)
        if domain is None:
            return False
        await self._take_off_route(session, tenant_id, domain.project, [domain])
        await self._delete(session, domain)
        return True

    async def still_answers(self, domain: Domain) -> bool:
        return self._routes is not None and await self._routes.still_answers(
            domain.project, domain.hostname
        )

    async def remove_app(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> None:
        """The app is gone: its addresses must not lead to the next app of that name."""
        domains = await self.list_for_tenant(session, tenant_id, project)
        await self._take_off_route(session, tenant_id, project, domains)
        for domain in domains:
            await self._delete(session, domain)

    async def _take_off_route(
        self, session: AsyncSession, tenant_id: str | None, project: str, domains: list[Domain]
    ) -> None:
        """Before an address is given up, or whoever connects it next would have it in two
        places. When Docker can't do it, everything stays as it was."""
        routed = [domain for domain in domains if domain.status == DOMAIN_VERIFIED]
        if self._routes is None or not routed:
            return
        for domain in routed:
            domain.status = DOMAIN_PENDING
        await session.commit()
        try:
            await self._routes.sync(tenant_id, project)
        except RouteNameTaken:
            return  # There never was a route to take it off.
        except DockerEngineError:
            for domain in routed:
                domain.status = DOMAIN_VERIFIED
            await session.commit()
            raise

    async def _delete(self, session: AsyncSession, domain: Domain) -> None:
        zone_id = self._saas_zone_id()
        if self._cf is not None and zone_id and domain.cf_hostname_id:
            try:
                await self._cf.delete_custom_hostname(zone_id, domain.cf_hostname_id)
            except Exception:  # noqa: BLE001 — never block removal on provider errors
                logger.warning(
                    "could not remove Cloudflare SaaS hostname %s", domain.hostname
                )
        logger.info(
            "domain %s removed (project '%s', tenant %s)",
            domain.hostname, domain.project, domain.tenant_id,
        )
        await session.delete(domain)

    async def is_hostname_verified(self, session: AsyncSession, hostname: str) -> bool:
        """Edge ``ask`` check — NOT tenant-scoped (Caddy is the caller, not a session)."""
        host = (hostname or "").strip().lower().rstrip(".")
        if not host:
            return False
        domain = await session.scalar(
            select(Domain).where(Domain.hostname == host, Domain.status == DOMAIN_VERIFIED)
        )
        return domain is not None

    @staticmethod
    def instructions(domain: Domain) -> dict[str, str]:
        """What the tenant must publish: the TXT challenge + a CNAME."""
        return {
            "txt_name": f"{CHALLENGE_PREFIX}.{domain.hostname}",
            "txt_value": domain.token,
            "cname_target": cname_target(domain.project),
        }
