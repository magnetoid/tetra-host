"""What is going on in a team, at a glance."""

from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ProviderSummary, provider_summary, when
from app.models import AdminUser, Deployment, UptimeMonitor
from app.models.deployment import STATUS_READY
from app.modules.apps.service import AppsService
from app.modules.dashboard.schemas import DashboardMetrics, DashboardResponse, RecentDeployment
from app.modules.dns.service import DnsService
from app.modules.mail.service import MailService
from app.services.http import ProviderAPIError
from app.services.plugin_state import PluginStateService


class DashboardService:
    def __init__(
        self, request: Request, session: AsyncSession, tenant_id: str, plugins: PluginStateService
    ) -> None:
        self.request, self.session, self.tenant_id, self.plugins = request, session, tenant_id, plugins

    async def at_a_glance(self) -> DashboardResponse:
        # Engine apps (git deploys, marketplace installs, imports) are the panel's apps.
        apps = await AppsService(self.request).list_installed_for_tenant(self.session, self.tenant_id)
        mail, domains, mailboxes = await self._mail()
        dns, zones = await self._dns()
        lately = Deployment.created_at >= datetime.now(UTC) - timedelta(hours=24)
        uptime = await self.plugins.is_on("uptime", self.tenant_id)
        return DashboardResponse(
            providers=[provider_summary("Tetra Engine", True, f"{len(apps)} apps"), mail, dns],
            recent_deployments=await self._recent_deployments(),
            metrics=DashboardMetrics(
                projects=len(apps),
                unhealthy_projects=sum("unhealthy" in a.status or "exited" in a.status for a in apps),
                mail_domains=domains,
                dns_zones=zones,
                admins=await self._count(AdminUser),
                mailboxes=mailboxes,
                deploys_24h=await self._count(Deployment, lately),
                deploys_ok_24h=await self._count(Deployment, lately, Deployment.status == STATUS_READY),
                monitors_total=await self._count(UptimeMonitor) if uptime else 0,
                monitors_up=await self._count(UptimeMonitor, UptimeMonitor.status == "up") if uptime else 0,
            ),
        )

    async def _count(
        self, model: type[AdminUser] | type[Deployment] | type[UptimeMonitor], *wanted: ColumnElement[bool]
    ) -> int:
        """How many of these the team has."""
        return await self.session.scalar(
            select(func.count()).select_from(model).where(model.tenant_id == self.tenant_id, *wanted)
        ) or 0

    async def _mail(self) -> tuple[ProviderSummary, int, int]:
        """Mailcow, and how many domains and mailboxes the team has there."""
        service = MailService(self.request)
        try:
            domains, mailboxes = await service.load_for_tenant(self.session, self.tenant_id)
        except ProviderAPIError as exc:
            return ProviderSummary(name="Mailcow", status="degraded", detail=str(exc)), 0, 0
        ready = service.client.is_configured()
        detail = f"{len(domains)} domains · {len(mailboxes)} mailboxes" if ready else "Credentials missing"
        return provider_summary("Mailcow", ready, detail), len(domains), len(mailboxes)

    async def _dns(self) -> tuple[ProviderSummary, int]:
        """Cloudflare, and how many zones the team has there."""
        service = DnsService(self.request)
        try:
            zones, _, _ = await service.load_for_tenant(self.session, self.tenant_id)
        except ProviderAPIError as exc:
            return ProviderSummary(name="Cloudflare", status="degraded", detail=str(exc)), 0
        ready = service.client.is_configured()
        return provider_summary("Cloudflare", ready, f"{len(zones)} DNS zones" if ready else "Token missing"), len(zones)

    async def _recent_deployments(self) -> list[RecentDeployment]:
        rows = await self.session.scalars(
            select(Deployment).where(Deployment.tenant_id == self.tenant_id)
            .order_by(Deployment.created_at.desc()).limit(6)
        )
        return [
            RecentDeployment(
                id=row.id, project=row.project, ref=row.ref, commit=(row.commit or "")[:7],
                status=row.status, domain=row.domain, created_at=when(row.created_at),
            )
            for row in rows
        ]
