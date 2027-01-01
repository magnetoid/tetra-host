"""`/api/v1/admin` and `/audit`: the whole platform at a glance, for platform admins."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import admin_summary, provider_summary
from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.admin.schemas import AdminResponse, AuditLogResponse, PlatformOverview
from app.modules.admin.service import AuditLog, PlatformService

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get("/admin/overview", response_model=PlatformOverview)
async def api_admin_overview(
    session: AsyncSession = DB_SESSION, _: AdminUser = Depends(require_platform_admin)
) -> PlatformOverview:
    """Everything the first page of Platform admin shows, in one answer."""
    return await PlatformService(session).overview()


@router.get("/audit", response_model=AuditLogResponse)
async def api_audit_log(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    action: str = "",
    actor: str = "",
    account: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> AuditLogResponse:
    """What was done on the whole platform. ``action``, ``actor`` and ``account`` find words in the
    action, in the person's address, and in the account's name or address."""
    return await AuditLog(session).page(action=action, actor=actor, account=account, limit=limit, offset=offset)


@router.get("/audit/export.csv")
async def api_audit_log_csv(
    action: str = "",
    actor: str = "",
    account: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> Response:
    """The same as a file, at most 10,000 events."""
    return Response(
        content=await AuditLog(session).as_csv(action=action, actor=actor, account=account),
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
