"""`/api/v1/tenants`: accounts as `tetra tenants` handles them, for platform admins."""

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import AdminSummary, TenantSummary, admin_summary, paginate
from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser, TenantResource
from app.modules.platform_accounts.schemas import (
    TenantAdminCreateRequest,
    TenantCreateRequest,
    TenantResourceCreateRequest,
    TenantResourceSummary,
)
from app.modules.platform_accounts.tenants import TenantsService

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
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).create(payload.name, payload.slug, current_admin)


@router.get("/tenants", response_model=list[TenantSummary])
async def api_list_tenants(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[TenantSummary]:
    return paginate(response, await TenantsService(session).all(), limit, offset)


@router.post("/tenants/{tenant_slug}/activate", response_model=TenantSummary)
async def api_activate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).set_active(tenant_slug, True, current_admin)


@router.post("/tenants/{tenant_slug}/deactivate", response_model=TenantSummary)
async def api_deactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).set_active(tenant_slug, False, current_admin)


@router.post("/tenants/{tenant_slug}/approve", response_model=TenantSummary)
async def api_approve_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).move(tenant_slug, "approve", current_admin)


@router.post("/tenants/{tenant_slug}/reject", response_model=TenantSummary)
async def api_reject_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).move(tenant_slug, "reject", current_admin)


@router.post("/tenants/{tenant_slug}/suspend", response_model=TenantSummary)
async def api_suspend_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).move(tenant_slug, "suspend", current_admin)


@router.post("/tenants/{tenant_slug}/reactivate", response_model=TenantSummary)
async def api_reactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    return await TenantsService(session).move(tenant_slug, "reactivate", current_admin)


@router.post("/tenant-admins", response_model=AdminSummary)
async def api_create_tenant_admin(
    payload: TenantAdminCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> AdminSummary:
    return admin_summary(await TenantsService(session).add_admin(payload, current_admin))


@router.post("/tenant-resources", response_model=TenantResourceSummary)
async def api_create_tenant_resource(
    payload: TenantResourceCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantResourceSummary:
    return _tenant_resource_summary(await TenantsService(session).give(payload, current_admin))
