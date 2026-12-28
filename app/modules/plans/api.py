"""`/api/v1/plans`, and which one a team is on, for platform admins."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import TenantSummary, paginate, tenant_summary
from app.api.deps import get_current_api_admin, require_platform_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.auth.service import AuthService
from app.modules.mail.service import MailService
from app.modules.plans.schemas import (
    PlanCreateRequest,
    PlanSummary,
    PlanUpdateRequest,
    TenantPlanRequest,
)
from app.modules.plans.service import DEFAULT_PLAN_KEY, PlanInUse, PlanService, describe_changes
from app.modules.plans.team_plan import PlanRefused, PlanTooSmall, TeamPlanService
from app.services.audit import record

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("usage", level="platform"))])


@router.put(
    "/tenants/{tenant_slug}/plan", response_model=TenantSummary
)
async def api_change_tenant_plan(
    tenant_slug: str,
    payload: TenantPlanRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    """Put a team on another plan. 409 when it has more than the plan allows: send
    ``even_if_over`` to change it anyway."""
    tenant = await AuthService(session).get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    try:
        plan = await TeamPlanService(session, MailService(request)).change(
            current_admin, tenant, payload.plan_key, even_if_over=payload.even_if_over
        )
    except PlanRefused as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except PlanTooSmall as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return tenant_summary(tenant, plan.key)


def _plan_summary(plan) -> PlanSummary:
    return PlanSummary(
        id=plan.id,
        key=plan.key,
        name=plan.name,
        description=plan.description,
        price_cents=plan.price_cents,
        currency=plan.currency,
        max_apps=plan.max_apps,
        max_domains=plan.max_domains,
        max_mailboxes=plan.max_mailboxes,
        mail_storage_mb=plan.mail_storage_mb,
        cpu_millicores=plan.cpu_millicores,
        mem_mb=plan.mem_mb,
        disk_mb=plan.disk_mb,
        is_archived=plan.is_archived,
        is_default=plan.key == DEFAULT_PLAN_KEY,
        sort_order=plan.sort_order,
    )


@router.get("/plans", response_model=list[PlanSummary])
async def api_list_plans(
    response: Response,
    include_archived: bool = False,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(get_current_api_admin),
) -> list[PlanSummary]:
    service = PlanService(session)
    plans = await service.list_plans(include_archived=include_archived)
    return paginate(response, [_plan_summary(p) for p in plans], limit, offset)


@router.post("/plans", response_model=PlanSummary)
async def api_create_plan(
    payload: PlanCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    try:
        plan = await service.create(
            key=payload.key,
            name=payload.name,
            description=payload.description,
            price_cents=payload.price_cents,
            currency=payload.currency,
            max_apps=payload.max_apps,
            max_domains=payload.max_domains,
            cpu_millicores=payload.cpu_millicores,
            mem_mb=payload.mem_mb,
            disk_mb=payload.disk_mb,
            sort_order=payload.sort_order,
            max_mailboxes=payload.max_mailboxes,
            mail_storage_mb=payload.mail_storage_mb,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    record(session, current_admin, "plan.create", plan.key)
    return _plan_summary(plan)


@router.patch("/plans/{plan_id}", response_model=PlanSummary)
async def api_update_plan(
    plan_id: str,
    payload: PlanUpdateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    update_fields = payload.model_dump(exclude_none=True)
    plan = await service.get_by_id(plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
    changes = describe_changes(plan, update_fields)
    try:
        await service.update(plan_id, **update_fields)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if changes:
        record(session, current_admin, "plan.update", plan.key, changes)
    return _plan_summary(plan)


@router.post("/plans/{plan_id}/archive", response_model=PlanSummary)
async def api_archive_plan(
    plan_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    try:
        plan = await service.archive(plan_id)
    except PlanInUse as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
    record(session, current_admin, "plan.archive", plan.key)
    return _plan_summary(plan)
