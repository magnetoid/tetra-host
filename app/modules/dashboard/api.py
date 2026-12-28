"""`/api/v1/dashboard`: what is going on, at a glance."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, get_plugin_state
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.dashboard.schemas import DashboardResponse
from app.modules.dashboard.service import DashboardService
from app.services.plugin_state import PluginStateService

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get("/dashboard", response_model=DashboardResponse)
async def api_dashboard(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
    plugins: PluginStateService = Depends(get_plugin_state),
) -> DashboardResponse:
    """What is going on, at a glance."""
    return await DashboardService(request, session, current_admin.tenant_id, plugins).at_a_glance()
