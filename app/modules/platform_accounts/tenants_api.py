"""`/api/v1/tenants`: accounts as `tetra tenants` handles them, for platform admins."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import AdminSummary, TenantSummary, admin_summary, paginate, tenant_summary
from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser, Tenant, TenantResource
from app.models.audit import AuditEvent
from app.models.plan import Plan
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED, TENANT_SUSPENDED
from app.modules.auth.service import AuthService
from app.modules.platform_accounts.schemas import (
    TenantAdminCreateRequest,
    TenantCreateRequest,
    TenantResourceCreateRequest,
    TenantResourceSummary,
)
from app.services.account_mail import account_was_approved, account_was_refused

router = APIRouter(prefix="/api/v1", tags=["api"])


def _tenant_resource_summary(resource: TenantResource) -> TenantResourceSummary:
    return TenantResourceSummary(
        id=resource.id,
        tenant_id=resource.tenant_id,
        tenant_slug=resource.tenant.slug if resource.tenant else "",
        tenant_name=resource.tenant.name if resource.tenant else "",
        provider=resource.provider,
        resource_type=resource.resource_type,
        external_id=resource.external_id,
        display_name=resource.display_name,
    )


@router.post("/tenants", response_model=TenantSummary)
async def api_create_tenant(
    payload: TenantCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    normalized_slug = auth_service.normalize_slug(payload.slug)
    existing = await auth_service.get_tenant_by_slug(normalized_slug)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tenant slug already exists.")

    tenant = Tenant(name=payload.name.strip(), slug=normalized_slug, status=TENANT_ACTIVE)
    session.add(tenant)
    await session.flush()
    return tenant_summary(tenant)


@router.get("/tenants", response_model=list[TenantSummary])
async def api_list_tenants(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[TenantSummary]:
    tenants = list((await session.scalars(select(Tenant).order_by(Tenant.created_at, Tenant.id))).all())
    # Build a plan_id → plan_key map for all tenants in one query
    plan_ids = {t.plan_id for t in tenants if t.plan_id}
    plan_key_map: dict[str, str] = {}
    if plan_ids:
        plans = list((await session.scalars(select(Plan).where(Plan.id.in_(plan_ids)))).all())
        plan_key_map = {p.id: p.key for p in plans}
    items = [
        tenant_summary(t, plan_key_map.get(t.plan_id, "") if t.plan_id else "") for t in tenants
    ]
    return paginate(response, items, limit, offset)


@router.post("/tenants/{tenant_slug}/activate", response_model=TenantSummary)
async def api_activate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    tenant.status = TENANT_ACTIVE
    await session.flush()
    return tenant_summary(tenant)


@router.post("/tenants/{tenant_slug}/deactivate", response_model=TenantSummary)
async def api_deactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    tenant.status = TENANT_SUSPENDED
    await session.flush()
    return tenant_summary(tenant)


async def _resolve_plan_key(session: AsyncSession, plan_id: str | None) -> str:
    if not plan_id:
        return ""
    plan = await session.get(Plan, plan_id)
    return plan.key if plan else ""


@router.post("/tenants/{tenant_slug}/approve", response_model=TenantSummary)
async def api_approve_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_ACTIVE
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.approve",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    await account_was_approved(session, tenant)
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/reject", response_model=TenantSummary)
async def api_reject_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reject a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_REJECTED
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.reject",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    await account_was_refused(session, tenant)
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/suspend", response_model=TenantSummary)
async def api_suspend_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot suspend a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_SUSPENDED
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.suspend",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/reactivate", response_model=TenantSummary)
async def api_reactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reactivate a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_ACTIVE
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.reactivate",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return tenant_summary(tenant, plan_key)


@router.post("/tenant-admins", response_model=AdminSummary)
async def api_create_tenant_admin(
    payload: TenantAdminCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> AdminSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(payload.tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    normalized_email = auth_service.normalize_email(payload.email)
    existing = await auth_service.get_admin_by_email(normalized_email)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin email already exists.")

    admin = AdminUser(
        tenant_id=tenant.id,
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=auth_service.hash_password(payload.password),
        is_active=True,
    )
    session.add(admin)
    await session.flush()
    refreshed = await auth_service.get_admin_by_id(admin.id)
    assert refreshed is not None
    return admin_summary(refreshed)


@router.post("/tenant-resources", response_model=TenantResourceSummary)
async def api_create_tenant_resource(
    payload: TenantResourceCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantResourceSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(payload.tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if payload.provider.strip().lower() == "coolify":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Coolify apps are no longer managed by the panel; import them with `tetra import`.",
        )

    resource = await session.scalar(
        select(TenantResource).where(
            TenantResource.provider == payload.provider.strip().lower(),
            TenantResource.resource_type == payload.resource_type.strip().lower(),
            TenantResource.external_id == payload.external_id.strip(),
        )
    )
    if resource is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Resource already assigned.")

    resource = TenantResource(
        tenant_id=tenant.id,
        provider=payload.provider.strip().lower(),
        resource_type=payload.resource_type.strip().lower(),
        external_id=payload.external_id.strip(),
        display_name=payload.display_name.strip() or payload.external_id.strip(),
    )
    session.add(resource)
    await session.flush()
    await session.refresh(resource, attribute_names=["tenant"])
    return _tenant_resource_summary(resource)
