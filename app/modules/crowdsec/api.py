"""`/api/v1/console/security/attacks` for a team, and `/api/v1/admin/security` for platform admins."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_api_admin,
    require_platform_admin,
    require_plugin,
    require_team_manager,
)
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.crowdsec import watching
from app.modules.crowdsec.engine import IMAGE
from app.modules.crowdsec.report import AttackReport, watch_state
from app.modules.crowdsec.schemas import AttacksOut, EngineIn, EngineOut, FromAddressOut, SummaryOut
from app.services.audit import record
from app.services.edge import edge_enabled
from app.services.refusals import Refused
from app.times import aware, utc_now

router = APIRouter(
    prefix="/api/v1/console/security/attacks", tags=["api"], dependencies=[Depends(require_plugin("crowdsec"))]
)
admin_router = APIRouter(
    prefix="/api/v1/admin/security", tags=["api"],
    dependencies=[Depends(require_plugin("crowdsec", level="platform"))],
)

Period = Literal["24h", "7d", "30d", "90d"]


@router.get("/summary", response_model=SummaryOut)
async def api_attacks_summary(
    period: Period = "7d", project: str = Query("", max_length=63),
    admin: AdminUser = Depends(get_current_api_admin), session: AsyncSession = DB_SESSION,
) -> SummaryOut:
    """Numbers only, so for everybody in the team."""
    return await AttackReport(session, admin).summary(period, project, utc_now())


@router.get("", response_model=AttacksOut)
async def api_attacks(
    period: Period = "7d", project: str = Query("", max_length=63), tried: str = Query("", max_length=200),
    search: str = Query("", max_length=255), page: int = Query(1, ge=1, le=100_000),
    admin: AdminUser = Depends(require_team_manager), session: AsyncSession = DB_SESSION,
) -> AttacksOut:
    return await AttackReport(session, admin).attacks(
        period=period, project=project, tried=tried, search=search, page=page
    )


@router.get("/from/{address}", response_model=FromAddressOut)
async def api_attacks_from(
    address: str, admin: AdminUser = Depends(require_team_manager), session: AsyncSession = DB_SESSION
) -> FromAddressOut:
    return await AttackReport(session, admin).from_address(address)


async def _shown(session: AsyncSession) -> EngineOut:
    row = await watching.watch_of(session)
    return EngineOut(
        wanted=row is not None and row.wanted, state=watch_state(row, utc_now()),
        seen_at=aware(row.seen_at) if row is not None and row.seen_at else None,
        problem=row.problem if row is not None and row.wanted else "", version=IMAGE.rpartition(":v")[2],
        router=edge_enabled(),
    )


@admin_router.get("", response_model=EngineOut, dependencies=[Depends(require_platform_admin)])
async def api_attack_watch(session: AsyncSession = DB_SESSION) -> EngineOut:
    return await _shown(session)


@admin_router.put("", response_model=EngineOut)
async def api_switch_attack_watch(
    body: EngineIn, admin: AdminUser = Depends(require_platform_admin), session: AsyncSession = DB_SESSION
) -> EngineOut:
    """It starts or stops beside this answer, which can take minutes."""
    if body.wanted and not edge_enabled():
        raise Refused("There is no router on this server, so there is no log to watch.", 409)
    if await watching.want(session, body.wanted, utc_now()):
        action = "security.watch_started" if body.wanted else "security.watch_stopped"
        record(session, admin, action, "CrowdSec")
        await session.commit()
        watching.tick()
    return await _shown(session)
