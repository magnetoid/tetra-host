"""`/api/v1/marketplace/popular`: what is popular on GitHub, and which of it can be installed here."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ActionResponse
from app.api.deps import get_current_api_admin, require_platform_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.modules.apps.popular import hide, lists
from app.modules.apps.schemas import HideRequest, PopularApps
from app.services.audit import record

router = APIRouter(prefix="/api/v1/marketplace/popular", tags=["api"])


@router.get("", response_model=PopularApps, dependencies=[Depends(require_plugin("templates"))])
async def api_marketplace_popular(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> PopularApps:
    return await lists(session, with_hidden=current_admin.role == ROLE_PLATFORM_ADMIN)


@router.put(
    "/hidden", response_model=ActionResponse, dependencies=[Depends(require_plugin("templates", level="platform"))]
)
async def api_marketplace_popular_hide(
    payload: HideRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> ActionResponse:
    if repo := await hide(session, payload.repo, payload.hidden):
        record(session, current_admin, "marketplace.hide" if payload.hidden else "marketplace.unhide", repo)
    return ActionResponse(message="Hidden for everybody." if payload.hidden else "Shown again.")
