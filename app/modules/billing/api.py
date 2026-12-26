"""The measured use of a team, for itself and for platform admins."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_platform_admin, require_plugin
from app.db import DB_SESSION
from app.models import Tenant
from app.modules.billing.measured import MeasuredUseOut, measured_use
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get(
    "/console/usage", response_model=MeasuredUseOut, dependencies=[Depends(require_plugin("usage"))]
)
async def api_console_usage(
    period: str = "7d", console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> MeasuredUseOut:
    """What the team's apps and databases really use, by project (24h, 7d or 30d; anything else is 7d)."""
    await console.refresh_index()
    return await measured_use(session, console.team, period)


@router.get(
    "/admin/usage/{slug}", response_model=MeasuredUseOut,
    dependencies=[Depends(require_platform_admin), Depends(require_plugin("usage", level="platform"))],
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
