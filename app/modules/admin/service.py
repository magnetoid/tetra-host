"""The whole platform at a glance, and the audit log."""

import csv
import io
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import TenantSummary, tenant_summary, when
from app.models import AdminUser, Tenant, TenantResource
from app.models.audit import AuditEvent
from app.models.billing import MICRO_USD_PER_USD, AiUsageEvent, ResellerCharge, TenantCredit
from app.models.plan import Plan
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED, TENANT_SUSPENDED
from app.models.tenant_resource import RESOURCE_TYPE_APP, RESOURCE_TYPE_DATABASE
from app.modules.admin.schemas import (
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

# An export never holds more events than this.
MOST_EXPORTED = 10_000
_COLUMNS = ("created_at", "actor_email", "action", "target", "details", "team", "through")


class AuditLog:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def page(
        self, *, action: str, actor: str, account: str, limit: int, offset: int
    ) -> AuditLogResponse:
        limit, offset = max(1, min(limit, 200)), max(0, offset)
        wanted = self._wanted(action, actor, account)
        total = await self.session.scalar(select(func.count()).select_from(AuditEvent).where(*wanted)) or 0
        return AuditLogResponse(
            events=await self._events(wanted, limit, offset), total=int(total), limit=limit, offset=offset
        )

    async def recent(self, count: int) -> list[AuditEventSummary]:
        return await self._events([], count)

    async def as_csv(self, *, action: str, actor: str, account: str) -> str:
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(_COLUMNS)
        for event in await self._events(self._wanted(action, actor, account), MOST_EXPORTED):
            writer.writerow([plain_cell(getattr(event, column)) for column in _COLUMNS])
        return out.getvalue()

    @staticmethod
    def _wanted(action: str, actor: str, account: str) -> list[ColumnElement[bool]]:
        """Events whose action, person's address, and account's name or address have these words in them."""
        found = []
        if action.strip():
            found.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
        if actor.strip():
            found.append(AuditEvent.actor_email.ilike(f"%{actor.strip()}%"))
        if account.strip():
            words = f"%{account.strip()}%"
            found.append(AuditEvent.tenant_id.in_(
                select(Tenant.id).where(or_(Tenant.name.ilike(words), Tenant.slug.ilike(words)))
            ))
        return found

    async def _events(
        self, wanted: list[ColumnElement[bool]], limit: int, offset: int = 0
    ) -> list[AuditEventSummary]:
        """The newest first, with the names of their teams, which are read in one query."""
        events = (
            await self.session.scalars(
                select(AuditEvent).where(*wanted)
                .order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()
        # A subquery and not a list of ids: an export can name more teams than SQLite
        # takes parameters.
        rows = await self.session.execute(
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


class PlatformService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def overview(self) -> PlatformOverview:
        teams = await self._teams()
        since = datetime.now(UTC) - timedelta(days=30)
        return PlatformOverview(
            tenant_status=teams,
            totals=await self._totals(teams.total),
            committed_resources=await self._committed(),
            revenue=await self._revenue(since),
            ai=await self._ai(since),
            pending_tenants=await self._waiting(),
            recent_events=await AuditLog(self.session).recent(20),
        )

    async def _teams(self) -> TenantStatusCounts:
        rows = await self.session.execute(select(Tenant.status, func.count()).group_by(Tenant.status))
        count: dict[str, int] = {row[0]: row[1] for row in rows}
        return TenantStatusCounts(
            active=count.get(TENANT_ACTIVE, 0),
            pending=count.get(TENANT_PENDING, 0),
            suspended=count.get(TENANT_SUSPENDED, 0),
            rejected=count.get(TENANT_REJECTED, 0),
            total=sum(count.values()),
        )

    async def _totals(self, teams: int) -> PlatformTotals:
        rows = await self.session.execute(
            select(TenantResource.resource_type, func.count()).group_by(TenantResource.resource_type)
        )
        count: dict[str, int] = {row[0]: row[1] for row in rows}
        admins = await self.session.scalar(select(func.count()).select_from(AdminUser))
        plans = await self.session.scalar(
            select(func.count()).select_from(Plan).where(Plan.is_archived.is_(False))
        )
        return PlatformTotals(
            tenants=teams,
            admins=admins or 0,
            apps=count.get(RESOURCE_TYPE_APP, 0),
            databases=count.get(RESOURCE_TYPE_DATABASE, 0),
            plans=plans or 0,
        )

    async def _committed(self) -> PlatformResourceUsage:
        """What the apps and databases of all teams may use, added up."""
        cpu, mem, disk = (
            await self.session.execute(
                select(
                    func.coalesce(func.sum(TenantResource.cpu_millicores), 0),
                    func.coalesce(func.sum(TenantResource.mem_mb), 0),
                    func.coalesce(func.sum(TenantResource.disk_mb), 0),
                )
            )
        ).one()
        return PlatformResourceUsage(cpu_millicores=int(cpu), mem_mb=int(mem), disk_mb=int(disk))

    async def _waiting(self) -> list[TenantSummary]:
        """Teams that wait for approval, the longest first."""
        rows = await self.session.execute(
            select(Tenant, Plan.key).outerjoin(Plan, Plan.id == Tenant.plan_id)
            .where(Tenant.status == TENANT_PENDING).order_by(Tenant.created_at)
        )
        return [tenant_summary(team, plan) for team, plan in rows]

    async def _revenue(self, since: datetime) -> PlatformRevenue:
        resale, margin, charges = (
            await self.session.execute(
                select(
                    func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0),
                    func.coalesce(func.sum(ResellerCharge.margin_cents), 0),
                    func.count(),
                )
            )
        ).one()
        lately = await self.session.scalar(
            select(func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0)).where(
                ResellerCharge.created_at >= since
            )
        )
        return PlatformRevenue(
            resale_total_usd=int(resale) / 100,
            margin_total_usd=int(margin) / 100,
            resale_30d_usd=int(lately or 0) / 100,
            charges=int(charges),
        )

    async def _ai(self, since: datetime) -> PlatformAiSummary:
        credit = await self.session.scalar(
            select(func.coalesce(func.sum(TenantCredit.balance_micro_usd), 0))
        )
        spent, requests = (
            await self.session.execute(
                select(func.coalesce(func.sum(AiUsageEvent.billed_micro_usd), 0), func.count()).where(
                    AiUsageEvent.created_at >= since
                )
            )
        ).one()
        return PlatformAiSummary(
            credit_float_usd=int(credit or 0) / MICRO_USD_PER_USD,
            spend_30d_usd=int(spent) / MICRO_USD_PER_USD,
            requests_30d=int(requests),
        )
