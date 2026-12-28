"""What a team has taken of its plan."""

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, TenantResource
from app.models.plan import Plan
from app.models.tenant_resource import RESOURCE_TYPE_DNS_ZONE
from app.modules.billing.schemas import UsageResponse
from app.modules.mail.service import MailService
from app.modules.plans.service import DEFAULT_PLAN_KEY
from app.services.http import ProviderAPIError
from app.services.quota import DEFAULT_FREE_MAX_APPS, QuotaService


async def plan_use(request: Request, session: AsyncSession, tenant_id: str) -> UsageResponse:
    """Only the number of apps is enforced. The rest is for information."""
    used = await QuotaService(session, tenant_id).usage()
    plan = await _plan_of(session, tenant_id)
    mailboxes, mail_storage = await _mail(request, session, tenant_id)
    return UsageResponse(
        plan_key=plan.key if plan else "",
        plan_name=plan.name if plan else "",
        mailboxes_used=mailboxes,
        mailboxes_limit=plan.max_mailboxes if plan else 0,
        mail_storage_mb_used=mail_storage,
        mail_storage_mb_limit=plan.mail_storage_mb if plan else 0,
        apps_used=used["apps"],
        apps_limit=plan.max_apps if plan else DEFAULT_FREE_MAX_APPS,
        cpu_millicores_used=used["cpu_millicores"],
        cpu_millicores_limit=plan.cpu_millicores if plan else 0,
        mem_mb_used=used["mem_mb"],
        mem_mb_limit=plan.mem_mb if plan else 0,
        disk_mb_used=used["disk_mb"],
        disk_mb_limit=plan.disk_mb if plan else 0,
        domains_used=await _domains(session, tenant_id),
        domains_limit=plan.max_domains if plan else 0,
        enforced=["apps"],
    )


async def _plan_of(session: AsyncSession, tenant_id: str) -> Plan | None:
    """The team's plan, or else the one that teams start on."""
    team = await session.get(Tenant, tenant_id)
    plan = await session.get(Plan, team.plan_id) if team and team.plan_id else None
    return plan or await session.scalar(select(Plan).where(Plan.key == DEFAULT_PLAN_KEY))


async def _domains(session: AsyncSession, tenant_id: str) -> int:
    return await session.scalar(
        select(func.count()).select_from(TenantResource).where(
            TenantResource.tenant_id == tenant_id,
            TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE,
        )
    ) or 0


async def _mail(request: Request, session: AsyncSession, tenant_id: str) -> tuple[int | None, int | None]:
    """Mailboxes and MB of mail, counted in Mailcow. None is unknown, which isn't 0."""
    try:
        mail = await MailService(request).usage_for_tenant(session, tenant_id)
    except ProviderAPIError:
        return None, None
    return mail.mailboxes_used, mail.storage_mb_used
