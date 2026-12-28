"""What a team uses, its credit for AI models, and prices: for itself and for platform admins."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate, when
from app.api.deps import get_current_api_admin, require_platform_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser, Tenant, TenantResource
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.billing import MICRO_USD_PER_USD
from app.models.plan import Plan
from app.models.tenant_resource import RESOURCE_TYPE_DNS_ZONE
from app.modules.billing.credits import CreditService
from app.modules.billing.measured import MeasuredUseOut, measured_use
from app.modules.billing.schemas import (
    CreditBalanceResponse,
    CreditTopupRequest,
    CreditTransactionSummary,
    PriceQuote,
    PricingRuleRequest,
    PricingRuleSummary,
    ResellerChargeSummary,
    TenantCreditOverview,
    UsageResponse,
)
from app.modules.billing.service import BillingError, BillingService, compute_resale_cents
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.mail.service import MailService
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.quota import QuotaService

router = APIRouter(prefix="/api/v1", tags=["api"])

_USAGE = [Depends(require_plugin("usage"))]
_USAGE_PLATFORM = [Depends(require_plugin("usage", level="platform"))]


@router.get("/console/usage", response_model=MeasuredUseOut, dependencies=_USAGE)
async def api_console_usage(
    period: str = "7d", console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> MeasuredUseOut:
    """What the team's apps and databases really use, by project (24h, 7d or 30d; anything else is 7d)."""
    await console.refresh_index()
    return await measured_use(session, console.team, period)


@router.get(
    "/admin/usage/{slug}", response_model=MeasuredUseOut,
    dependencies=[Depends(require_platform_admin), *_USAGE_PLATFORM],
)
async def api_account_usage(
    slug: str, period: str = "7d", console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> MeasuredUseOut:
    """The same, of any account."""
    team = await session.scalar(select(Tenant.id).where(Tenant.slug == slug))
    if team is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    await console.refresh_index()
    return await measured_use(session, team, period)


def _credit_balance_response(balance_micro: int, txns) -> CreditBalanceResponse:
    return CreditBalanceResponse(
        balance_usd=balance_micro / MICRO_USD_PER_USD,
        transactions=[
            CreditTransactionSummary(
                kind=t.kind, amount_usd=t.delta_micro_usd / MICRO_USD_PER_USD,
                reference=t.reference, created_at=when(t.created_at),
            )
            for t in txns
        ],
    )


@router.get("/billing/credits", response_model=CreditBalanceResponse, dependencies=_USAGE)
async def api_billing_credits(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> CreditBalanceResponse:
    """The caller tenant's prepaid AI credit balance + recent wallet transactions."""
    svc = CreditService(session)
    tenant_id = current_admin.tenant_id or ""
    return _credit_balance_response(await svc.balance(tenant_id), await svc.transactions(tenant_id))


@router.get(
    "/billing/credits/overview", response_model=list[TenantCreditOverview], dependencies=_USAGE_PLATFORM
)
async def api_billing_credits_overview(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[TenantCreditOverview]:
    """Platform-admin: every tenant's AI credit balance + 30-day spend."""
    rows = await CreditService(session).overview()
    return paginate(response, [TenantCreditOverview(**r) for r in rows], limit, offset)


@router.post("/billing/credits", response_model=CreditBalanceResponse, dependencies=_USAGE_PLATFORM)
async def api_billing_topup(
    payload: CreditTopupRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> CreditBalanceResponse:
    """Platform-admin: add prepaid AI credit to a tenant's wallet (after payment)."""
    tenant = await session.get(Tenant, payload.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    svc = CreditService(session)
    await svc.topup(
        payload.tenant_id, round(payload.amount_usd * MICRO_USD_PER_USD), reference="admin top-up"
    )
    record(session, current_admin, "credit.add", tenant.slug, f"${payload.amount_usd:,.2f}")
    return _credit_balance_response(
        await svc.balance(payload.tenant_id), await svc.transactions(payload.tenant_id)
    )


def _pricing_rule_summary(rule) -> PricingRuleSummary:
    return PricingRuleSummary(
        offering_key=rule.offering_key, provider=rule.provider, cost_shape=rule.cost_shape,
        wholesale_cost_cents=rule.wholesale_cost_cents, unit=rule.unit,
        rule=rule.rule, rule_value=rule.rule_value,
        resale_price_cents=compute_resale_cents(rule.wholesale_cost_cents, rule.rule, rule.rule_value),
    )


def _charge_summary(charge) -> ResellerChargeSummary:
    return ResellerChargeSummary(
        id=charge.id, tenant_id=charge.tenant_id, offering_key=charge.offering_key,
        provider=charge.provider, wholesale_cost_cents=charge.wholesale_cost_cents,
        resale_price_cents=charge.resale_price_cents, margin_cents=charge.margin_cents,
        status=charge.status, created_at=when(charge.created_at),
    )


@router.get(
    "/billing/pricing", response_model=list[PricingRuleSummary], dependencies=_USAGE_PLATFORM
)
async def api_billing_pricing(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[PricingRuleSummary]:
    service = BillingService(session, request.state.settings)
    rules = await service.list_rules()
    return paginate(response, [_pricing_rule_summary(r) for r in rules], limit, offset)


@router.put(
    "/billing/pricing/{offering_key}", response_model=PricingRuleSummary, dependencies=_USAGE_PLATFORM
)
async def api_billing_set_pricing(
    offering_key: str,
    payload: PricingRuleRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> PricingRuleSummary:
    """Set/replace the pricing rule for an offering (platform-admin)."""
    service = BillingService(session, request.state.settings)
    rule = await service.set_rule(
        offering_key, provider=payload.provider, cost_shape=payload.cost_shape,
        wholesale_cost_cents=payload.wholesale_cost_cents, unit=payload.unit,
        rule=payload.rule, rule_value=payload.rule_value,
    )
    return _pricing_rule_summary(rule)


@router.get("/billing/quote/{offering_key}", response_model=PriceQuote, dependencies=_USAGE)
async def api_billing_quote(
    offering_key: str,
    request: Request,
    wholesale_cents: int | None = None,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(get_current_api_admin),
) -> PriceQuote:
    """Resolve the resale price for an offering (its rule, else the platform default markup)."""
    service = BillingService(session, request.state.settings)
    try:
        quote = await service.quote(offering_key, wholesale_cents=wholesale_cents)
    except BillingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return PriceQuote(**quote)


@router.get("/billing/charges", response_model=list[ResellerChargeSummary], dependencies=_USAGE)
async def api_billing_charges(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ResellerChargeSummary]:
    """The reseller charge ledger — platform-admins see all tenants; others see their own."""
    service = BillingService(session, request.state.settings)
    tenant_scope = None if current_admin.role == ROLE_PLATFORM_ADMIN else current_admin.tenant_id
    charges = await service.list_charges(tenant_id=tenant_scope)
    return paginate(response, [_charge_summary(c) for c in charges], limit, offset)


async def _resolve_plan_for_tenant(session: AsyncSession, tenant_id: str) -> Plan | None:
    """Return the Plan for the tenant, falling back to the free plan, then None."""
    tenant = await session.get(Tenant, tenant_id)
    plan: Plan | None = None
    if tenant and tenant.plan_id:
        plan = await session.get(Plan, tenant.plan_id)
    if plan is None:
        plan = await session.scalar(select(Plan).where(Plan.key == "free"))
    return plan


@router.get("/usage", response_model=UsageResponse, dependencies=_USAGE)
async def api_usage(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UsageResponse:
    """Return the calling tenant's quota usage versus their plan limits.

    Accessible by any authenticated admin for their own tenant — not gated to
    platform-admin.  Only ``apps`` is enforced; cpu/mem/disk/domains are advisory.
    """
    tenant_id = current_admin.tenant_id

    # --- usage from QuotaService ---
    quota_svc = QuotaService(session, tenant_id)
    used = await quota_svc.usage()

    # --- plan limits ---
    plan = await _resolve_plan_for_tenant(session, tenant_id)
    if plan is not None:
        plan_key = plan.key
        apps_limit = plan.max_apps
        cpu_limit = plan.cpu_millicores
        mem_limit = plan.mem_mb
        disk_limit = plan.disk_mb
        domains_limit = plan.max_domains
    else:
        # Absolute fallback — no plan row at all.
        from app.services.quota import DEFAULT_FREE_MAX_APPS
        plan_key = ""
        apps_limit = DEFAULT_FREE_MAX_APPS
        cpu_limit = 0
        mem_limit = 0
        disk_limit = 0
        domains_limit = 0

    # --- domains used: count DNS-zone TenantResource rows ---
    domains_used: int = (
        await session.scalar(
            select(func.count()).select_from(TenantResource).where(
                TenantResource.tenant_id == tenant_id,
                TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE,
            )
        )
    ) or 0

    # --- mail: counted in Mailcow, when Mailcow answers ---
    mailboxes_used = mail_storage_used = None
    try:
        mail = await MailService(request).usage_for_tenant(session, tenant_id)
        mailboxes_used, mail_storage_used = mail.mailboxes_used, mail.storage_mb_used
    except ProviderAPIError:
        pass  # Unknown, which isn't 0.

    return UsageResponse(
        plan_key=plan_key,
        plan_name=plan.name if plan is not None else "",
        mailboxes_used=mailboxes_used,
        mailboxes_limit=plan.max_mailboxes if plan is not None else 0,
        mail_storage_mb_used=mail_storage_used,
        mail_storage_mb_limit=plan.mail_storage_mb if plan is not None else 0,
        apps_used=used["apps"],
        apps_limit=apps_limit,
        cpu_millicores_used=used["cpu_millicores"],
        cpu_millicores_limit=cpu_limit,
        mem_mb_used=used["mem_mb"],
        mem_mb_limit=mem_limit,
        disk_mb_used=used["disk_mb"],
        disk_mb_limit=disk_limit,
        domains_used=domains_used,
        domains_limit=domains_limit,
        enforced=["apps"],
    )
