"""`/api/v1/dashboard`: what is going on, at a glance."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ProviderSummary, provider_summary, when
from app.api.deps import get_current_api_admin, get_plugin_state
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.apps.service import AppsService
from app.modules.dashboard.schemas import DashboardMetrics, DashboardResponse, RecentDeployment
from app.modules.dns.service import DnsService
from app.modules.mail.service import MailService
from app.services.http import ProviderAPIError
from app.services.plugin_state import PluginStateService

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get("/dashboard", response_model=DashboardResponse)
async def api_dashboard(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
    plugins: PluginStateService = Depends(get_plugin_state),
) -> DashboardResponse:
    """What is going on, at a glance."""
    apps_service = AppsService(request)

    domains = []
    mailboxes = []
    zones = []
    providers: list[ProviderSummary] = []

    # Engine apps (git deploys, marketplace installs, imports) are the panel's apps.
    apps = await apps_service.list_installed_for_tenant(session, current_admin.tenant_id)
    providers.append(provider_summary("Tetra Engine", True, f"{len(apps)} apps"))

    mail_service = MailService(request)
    try:
        domains, mailboxes = await mail_service.load_for_tenant(session, current_admin.tenant_id)
        detail = "Credentials missing"
        if mail_service.client.is_configured():
            detail = f"{len(domains)} domains · {len(mailboxes)} mailboxes"
        providers.append(provider_summary("Mailcow", mail_service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Mailcow", status="degraded", detail=str(exc)))

    dns_service = DnsService(request)
    try:
        zones, _records, _selected_zone = await dns_service.load_for_tenant(session, current_admin.tenant_id)
        detail = "Token missing"
        if dns_service.client.is_configured():
            detail = f"{len(zones)} DNS zones"
        providers.append(provider_summary("Cloudflare", dns_service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Cloudflare", status="degraded", detail=str(exc)))

    admin_count = await session.scalar(
        select(func.count()).select_from(AdminUser).where(AdminUser.tenant_id == current_admin.tenant_id)
    ) or 0
    unhealthy_apps = sum(1 for a in apps if "unhealthy" in a.status or "exited" in a.status)

    # ── Editorial-dashboard aggregates, all over existing tables ──────────────
    from datetime import UTC, timedelta

    from app.models import Deployment, UptimeMonitor
    from app.models.deployment import STATUS_READY

    tid = current_admin.tenant_id
    since = datetime.now(UTC) - timedelta(hours=24)
    deploys_24h = await session.scalar(
        select(func.count()).select_from(Deployment).where(
            Deployment.tenant_id == tid, Deployment.created_at >= since
        )
    ) or 0
    deploys_ok_24h = await session.scalar(
        select(func.count()).select_from(Deployment).where(
            Deployment.tenant_id == tid, Deployment.created_at >= since,
            Deployment.status == STATUS_READY,
        )
    ) or 0
    monitors_total = monitors_up = 0
    if await plugins.is_on("uptime", tid):
        monitors_total = await session.scalar(
            select(func.count()).select_from(UptimeMonitor).where(UptimeMonitor.tenant_id == tid)
        ) or 0
        monitors_up = await session.scalar(
            select(func.count()).select_from(UptimeMonitor).where(
                UptimeMonitor.tenant_id == tid, UptimeMonitor.status == "up"
            )
        ) or 0
    recent_rows = (
        await session.scalars(
            select(Deployment)
            .where(Deployment.tenant_id == tid)
            .order_by(Deployment.created_at.desc())
            .limit(6)
        )
    ).all()
    recent_deployments = [
        RecentDeployment(
            id=row.id, project=row.project, ref=row.ref, commit=(row.commit or "")[:7],
            status=row.status, domain=row.domain,
            created_at=when(row.created_at),
        )
        for row in recent_rows
    ]

    return DashboardResponse(
        providers=providers,
        recent_deployments=recent_deployments,
        metrics=DashboardMetrics(
            projects=len(apps),
            unhealthy_projects=unhealthy_apps,
            mail_domains=len(domains),
            dns_zones=len(zones),
            admins=int(admin_count),
            mailboxes=len(mailboxes),
            deploys_24h=int(deploys_24h),
            deploys_ok_24h=int(deploys_ok_24h),
            monitors_total=int(monitors_total),
            monitors_up=int(monitors_up),
        ),
    )
