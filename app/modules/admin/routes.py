from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import DB_SESSION
from app.models import AdminUser, Tenant, TenantResource
from app.modules.platform_accounts.schemas import (
    TenantAdminCreateRequest,
    TenantResourceCreateRequest,
)
from app.modules.platform_accounts.tenants import TenantsService
from app.routes.deps import require_platform_admin, verify_csrf_token
from app.services.refusals import Refused
from app.templating import build_templates

templates = build_templates()
router = APIRouter(prefix="/admin", tags=["admin"])


def _redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status_code=status.HTTP_303_SEE_OTHER)


def _refused(why: Refused) -> RedirectResponse:
    return _redirect(f"/admin?{urlencode({'error': str(why)})}")


async def _load_admin_page_data(request: Request, session: AsyncSession, current_admin: AdminUser) -> dict[str, object]:
    admins = list(
        (
            await session.scalars(
                select(AdminUser)
                .options(selectinload(AdminUser.tenant))
                .order_by(AdminUser.created_at)
            )
        ).all()
    )
    tenants = list((await session.scalars(select(Tenant).order_by(Tenant.created_at))).all())
    resources = list(
        (
            await session.scalars(
                select(TenantResource)
                .options(selectinload(TenantResource.tenant))
                .order_by(TenantResource.created_at)
            )
        ).all()
    )
    platform_checks = [
        {
            "name": "Mailcow",
            "configured": bool(request.state.settings.mailcow_url and request.state.settings.mailcow_api_key),
            "detail": request.state.settings.mailcow_url or "Missing URL and API key",
        },
        {
            "name": "Cloudflare",
            "configured": bool(request.state.settings.cloudflare_api_token),
            "detail": "Scoped token present" if request.state.settings.cloudflare_api_token else "Missing API token",
        },
    ]
    return {
        "admins": admins,
        "tenants": tenants,
        "resources": resources,
        "tenant_name": current_admin.tenant.name if current_admin.tenant else "",
        "platform_checks": platform_checks,
        "provider_options": ["docker", "mailcow", "cloudflare"],
        "resource_type_options": ["app", "mail_domain", "mailbox", "dns_zone", "dns_record"],
        "error": request.query_params.get("error"),
        "success": request.query_params.get("success"),
        "csrf_token": request.state.csrf_token,
    }


@router.get("")
async def admin_index(
    request: Request,
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    payload = await _load_admin_page_data(request, session, current_admin)
    return templates.TemplateResponse(request, "admin/index.html", payload)


@router.post("/tenants")
async def create_tenant(
    request: Request,
    name: str = Form(...),
    slug: str = Form(...),
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).create(name, slug, current_admin)
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Tenant+created")


@router.post("/tenants/{tenant_slug}/activate")
async def activate_tenant(
    request: Request,
    tenant_slug: str,
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).set_active(tenant_slug, True, current_admin)
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Tenant+activated")


@router.post("/tenants/{tenant_slug}/deactivate")
async def deactivate_tenant(
    request: Request,
    tenant_slug: str,
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).set_active(tenant_slug, False, current_admin)
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Tenant+deactivated")


@router.post("/admins")
async def create_tenant_admin(
    request: Request,
    tenant_slug: str = Form(...),
    email: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).add_admin(
            TenantAdminCreateRequest(tenant_slug=tenant_slug, email=email, full_name=full_name, password=password),
            current_admin,
        )
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Tenant+admin+created")


@router.post("/resources")
async def create_tenant_resource(
    request: Request,
    tenant_slug: str = Form(...),
    provider: str = Form(...),
    resource_type: str = Form(...),
    external_id: str = Form(...),
    display_name: str = Form(...),
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).give(
            TenantResourceCreateRequest(
                tenant_slug=tenant_slug, provider=provider, resource_type=resource_type,
                external_id=external_id, display_name=display_name,
            ),
            current_admin,
        )
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Resource+assigned")


@router.post("/resources/{resource_id}/delete")
async def delete_tenant_resource(
    request: Request,
    resource_id: str,
    csrf_token: str = Form(...),
    current_admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
):
    verify_csrf_token(request, csrf_token)
    try:
        await TenantsService(session).take(resource_id, current_admin)
    except Refused as exc:
        return _refused(exc)
    return _redirect("/admin?success=Resource+assignment+removed")
