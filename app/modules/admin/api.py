"""`/api/v1/admin` and `/audit`: the whole platform at a glance, for platform admins."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import admin_summary, provider_summary, tenant_summary, when
from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser, Tenant, TenantResource
from app.models.audit import AuditEvent
from app.models.billing import MICRO_USD_PER_USD, AiUsageEvent, ResellerCharge, TenantCredit
from app.models.plan import Plan
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED, TENANT_SUSPENDED
from app.models.tenant_resource import RESOURCE_TYPE_APP, RESOURCE_TYPE_DATABASE
from app.modules.admin.schemas import (
    AdminResponse,
    AuditEventSummary,
    AuditLogResponse,
    PlatformAiSummary,
    PlatformOverview,
    PlatformResourceUsage,
    PlatformRevenue,
    PlatformTotals,
    TenantStatusCounts,
)
from app.services.csv_cells import plain_cell

router = APIRouter(prefix="/api/v1", tags=["api"])


async def _audit_event_summaries(
    session: AsyncSession, events: list[AuditEvent]
) -> list[AuditEventSummary]:
    """The events with the names of their teams, which are read in one query."""
    # A subquery and not a list of ids: an export can name more teams than SQLite
    # takes parameters.
    rows = await session.execute(
        select(Tenant.id, Tenant.name).where(
            Tenant.id.in_(select(AuditEvent.tenant_id).where(AuditEvent.tenant_id.is_not(None)))
        )
    )
    names: dict[str, str] = {row[0]: row[1] for row in rows}
    return [
        AuditEventSummary(
            actor_email=event.actor_email,
            action=event.action,
            target=event.target,
            details=event.details,
            created_at=when(event.created_at),
            team=names.get(event.tenant_id or "", ""),
            through=event.through,
        )
        for event in events
    ]


@router.get("/admin/overview", response_model=PlatformOverview)
async def api_admin_overview(
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> PlatformOverview:
    """Aggregate platform state for the super-admin command center.

    Platform-admin only. Composes tenant status counts, headline totals, committed
    resource allocation, the pending-approval queue, and recent audit events into a
    single payload so the console renders the command center without fan-out.
    """
    # Tenant counts bucketed by lifecycle status (single grouped query).
    status_rows = (
        await session.execute(select(Tenant.status, func.count()).group_by(Tenant.status))
    ).all()
    status_map: dict[str, int] = {row[0]: row[1] for row in status_rows}
    tenant_status = TenantStatusCounts(
        active=status_map.get(TENANT_ACTIVE, 0),
        pending=status_map.get(TENANT_PENDING, 0),
        suspended=status_map.get(TENANT_SUSPENDED, 0),
        rejected=status_map.get(TENANT_REJECTED, 0),
        total=sum(status_map.values()),
    )

    # Resource counts bucketed by resource_type.
    resource_rows = (
        await session.execute(
            select(TenantResource.resource_type, func.count()).group_by(
                TenantResource.resource_type
            )
        )
    ).all()
    resource_map: dict[str, int] = {row[0]: row[1] for row in resource_rows}

    admins_total = await session.scalar(select(func.count()).select_from(AdminUser)) or 0
    plans_total = (
        await session.scalar(
            select(func.count()).select_from(Plan).where(Plan.is_archived.is_(False))
        )
        or 0
    )
    totals = PlatformTotals(
        tenants=tenant_status.total,
        admins=admins_total,
        apps=resource_map.get(RESOURCE_TYPE_APP, 0),
        databases=resource_map.get(RESOURCE_TYPE_DATABASE, 0),
        plans=plans_total,
    )

    # Committed resource allocation summed across every tenant resource.
    alloc = (
        await session.execute(
            select(
                func.coalesce(func.sum(TenantResource.cpu_millicores), 0),
                func.coalesce(func.sum(TenantResource.mem_mb), 0),
                func.coalesce(func.sum(TenantResource.disk_mb), 0),
            )
        )
    ).one()
    committed = PlatformResourceUsage(
        cpu_millicores=int(alloc[0] or 0),
        mem_mb=int(alloc[1] or 0),
        disk_mb=int(alloc[2] or 0),
    )

    # Pending-approval queue (oldest first), plan keys resolved in one extra query.
    pending = list(
        (
            await session.scalars(
                select(Tenant).where(Tenant.status == TENANT_PENDING).order_by(Tenant.created_at)
            )
        ).all()
    )
    plan_ids = {t.plan_id for t in pending if t.plan_id}
    plan_key_map: dict[str, str] = {}
    if plan_ids:
        plan_rows = list((await session.scalars(select(Plan).where(Plan.id.in_(plan_ids)))).all())
        plan_key_map = {p.id: p.key for p in plan_rows}
    pending_tenants = [
        tenant_summary(t, plan_key_map.get(t.plan_id, "") if t.plan_id else "") for t in pending
    ]

    # Reseller revenue rolled up from the charge ledger + AI money across all tenants.
    from datetime import UTC, timedelta

    since = datetime.now(UTC) - timedelta(days=30)
    rev = (
        await session.execute(
            select(
                func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0),
                func.coalesce(func.sum(ResellerCharge.margin_cents), 0),
                func.count(),
            )
        )
    ).one()
    resale_30d = await session.scalar(
        select(func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0)).where(
            ResellerCharge.created_at >= since
        )
    ) or 0
    revenue = PlatformRevenue(
        resale_total_usd=int(rev[0] or 0) / 100,
        margin_total_usd=int(rev[1] or 0) / 100,
        resale_30d_usd=int(resale_30d) / 100,
        charges=int(rev[2] or 0),
    )

    credit_float = await session.scalar(
        select(func.coalesce(func.sum(TenantCredit.balance_micro_usd), 0))
    ) or 0
    ai_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(AiUsageEvent.billed_micro_usd), 0),
                func.count(),
            ).where(AiUsageEvent.created_at >= since)
        )
    ).one()
    ai_summary = PlatformAiSummary(
        credit_float_usd=int(credit_float) / MICRO_USD_PER_USD,
        spend_30d_usd=int(ai_row[0] or 0) / MICRO_USD_PER_USD,
        requests_30d=int(ai_row[1] or 0),
    )

    # Most recent audit events across the whole platform.
    events = list(
        (
            await session.scalars(
                select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(20)
            )
        ).all()
    )

    return PlatformOverview(
        tenant_status=tenant_status,
        totals=totals,
        committed_resources=committed,
        revenue=revenue,
        ai=ai_summary,
        pending_tenants=pending_tenants,
        recent_events=await _audit_event_summaries(session, list(events)),
    )


@router.get("/audit", response_model=AuditLogResponse)
async def api_audit_log(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    action: str = "",
    actor: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> AuditLogResponse:
    """Filtered, paginated platform audit log (platform-admin only).

    Audit events are platform-global (no tenant scope), so this is a super-admin
    surface. Filters: substring match on ``action`` and/or ``actor`` email.
    """
    limit = max(1, min(limit, 200))
    offset = max(0, offset)

    conditions = []
    if action.strip():
        conditions.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if actor.strip():
        conditions.append(AuditEvent.actor_email.ilike(f"%{actor.strip()}%"))

    rows_q = select(AuditEvent)
    count_q = select(func.count()).select_from(AuditEvent)
    for condition in conditions:
        rows_q = rows_q.where(condition)
        count_q = count_q.where(condition)

    total = await session.scalar(count_q) or 0
    rows = list(
        (
            await session.scalars(
                rows_q.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()
    )
    return AuditLogResponse(
        events=await _audit_event_summaries(session, rows),
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/audit/export.csv")
async def api_audit_log_csv(
    action: str = "",
    actor: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> Response:
    """Download the (filtered) audit log as CSV — a compliance/record-keeping export.

    Same filters as ``/audit``; caps at 10k rows to bound the response."""
    import csv
    import io

    conditions = []
    if action.strip():
        conditions.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if actor.strip():
        conditions.append(AuditEvent.actor_email.ilike(f"%{actor.strip()}%"))
    rows_q = select(AuditEvent)
    for condition in conditions:
        rows_q = rows_q.where(condition)
    rows = list(
        (await session.scalars(rows_q.order_by(AuditEvent.created_at.desc()).limit(10_000))).all()
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = ["created_at", "actor_email", "action", "target", "details", "team", "through"]
    writer.writerow(columns)
    for event in await _audit_event_summaries(session, rows):
        writer.writerow([plain_cell(getattr(event, column)) for column in columns])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'},
    )


@router.get("/admin", response_model=AdminResponse)
async def api_admin(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> AdminResponse:
    admins = list(
        (
            await session.scalars(
                select(AdminUser)
                .where(AdminUser.tenant_id == current_admin.tenant_id)
                .order_by(AdminUser.created_at)
            )
        ).all()
    )
    providers = [
        provider_summary(
            "Mailcow",
            bool(request.state.settings.mailcow_url and request.state.settings.mailcow_api_key),
            request.state.settings.mailcow_url or "Missing URL and API key",
        ),
        provider_summary(
            "Cloudflare",
            bool(request.state.settings.cloudflare_api_token),
            "Scoped token present" if request.state.settings.cloudflare_api_token else "Missing API token",
        ),
    ]
    return AdminResponse(admins=[admin_summary(admin) for admin in admins], providers=providers)
