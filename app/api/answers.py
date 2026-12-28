"""What the answers of `/api/v1` have in common, whichever module gives them."""

from datetime import datetime
from typing import TypeVar

from fastapi import HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Tenant
from app.services.project_links import ProjectNotFound, project_id_of
from app.times import aware

_T = TypeVar("_T")


class AdminSummary(BaseModel):
    id: str
    email: str
    full_name: str
    is_active: bool
    tenant_id: str
    tenant_slug: str
    tenant_name: str
    role: str = ""
    tenant_status: str = ""


class AuthResponse(BaseModel):
    token: str
    admin: AdminSummary


class ProviderSummary(BaseModel):
    name: str
    status: str
    detail: str


class ActionResponse(BaseModel):
    ok: bool = True
    message: str
    deployment_id: str = ""


class TenantSummary(BaseModel):
    id: str
    name: str
    slug: str
    is_active: bool
    status: str = ""
    plan_key: str = ""


def when(at: datetime | None) -> str:
    """With its zone: a browser takes a time without one for its own."""
    return aware(at).isoformat() if at else ""


def paginate(response: Response, items: list[_T], limit: int, offset: int) -> list[_T]:
    """Opt-in pagination for plain-array list endpoints.

    The body stays a plain array (the console, CLI, and MCP all expect that shape);
    ``X-Total-Count`` carries the pre-slice length. The default limit (500) keeps
    today's behavior effectively unchanged while capping pathological payloads.
    """
    response.headers["X-Total-Count"] = str(len(items))
    return items[offset : offset + limit]


def provider_summary(name: str, configured: bool, detail: str) -> ProviderSummary:
    return ProviderSummary(
        name=name,
        status="connected" if configured else "not_configured",
        detail=detail,
    )


def admin_summary(admin: AdminUser) -> AdminSummary:
    return AdminSummary(
        id=admin.id,
        email=admin.email,
        full_name=admin.full_name,
        is_active=admin.is_active,
        tenant_id=admin.tenant_id,
        tenant_slug=admin.tenant.slug if admin.tenant else "",
        tenant_name=admin.tenant.name if admin.tenant else "",
        role=admin.role,
        tenant_status=admin.tenant.status if admin.tenant else "",
    )


def tenant_summary(tenant: Tenant, plan_key: str | None = "") -> TenantSummary:
    # Coerce nullable/absent values to "" — a tenant with no plan (plan_key None)
    # or a legacy row with a null status must not 500 the endpoint on a str-type
    # validation error.
    return TenantSummary(
        id=tenant.id,
        name=tenant.name or "",
        slug=tenant.slug or "",
        is_active=tenant.is_active,
        status=tenant.status or "",
        plan_key=plan_key or "",
    )


def engine_error(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None) or status.HTTP_502_BAD_GATEWAY
    return HTTPException(status_code=int(code), detail=str(exc))


async def project_of(session: AsyncSession, admin: AdminUser, slug: str) -> str | None:
    """The id of the team's project with that address, None for no project."""
    if not slug.strip():
        return None
    try:
        return await project_id_of(session, admin.tenant_id or "", slug.strip())
    except ProjectNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.") from exc
