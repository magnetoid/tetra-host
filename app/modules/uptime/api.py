"""`/api/v1/account/monitors`: a team's uptime checks. What a project shows of them is in ``project_api.py``."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import project_of, when
from app.api.deps import get_current_api_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.uptime.schemas import CreateUptimeMonitorRequest, UptimeMonitorSummary
from app.services.audit import record
from app.services.project_links import place_of, project_slugs
from app.services.uptime import UptimeService
from app.services.web_address import is_web_address, without_secrets

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("uptime"))])


def _uptime_summary(monitor, projects: dict[str, str]) -> UptimeMonitorSummary:
    return UptimeMonitorSummary(
        project=projects.get(monitor.project_id or "", ""),
        id=monitor.id,
        name=monitor.name,
        url=monitor.url,
        enabled=monitor.enabled,
        status=monitor.status,
        last_checked_at=when(monitor.last_checked_at),
        last_latency_ms=monitor.last_latency_ms,
        last_detail=monitor.last_detail or "",
        created_at=when(monitor.created_at),
    )


@router.get("/account/monitors", response_model=list[UptimeMonitorSummary])
async def api_list_monitors(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[UptimeMonitorSummary]:
    rows = await UptimeService(session).list_for_tenant(current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return [_uptime_summary(row, projects) for row in rows]


@router.post(
    "/account/monitors",
    response_model=UptimeMonitorSummary,
    status_code=status.HTTP_201_CREATED,
)
async def api_create_monitor(
    body: CreateUptimeMonitorRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UptimeMonitorSummary:
    url = body.url.strip()
    if not is_web_address(url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a full address that starts with http:// or https://."
        )
    project_id = await project_of(session, current_admin, body.project)
    monitor = await UptimeService(session).create(
        current_admin.tenant_id, name=body.name, url=url, project_id=project_id
    )
    place = await place_of(session, monitor.tenant_id, project_id)
    record(session, current_admin, "uptime.create", place, f"{monitor.name}, {without_secrets(url)}")
    return _uptime_summary(monitor, {project_id: body.project} if project_id else {})


@router.delete("/account/monitors/{monitor_id}")
async def api_delete_monitor(
    monitor_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = UptimeService(session)
    monitor = await service.get(current_admin.tenant_id, monitor_id)
    if monitor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitor not found.")
    await service.delete(monitor.tenant_id, monitor.id)
    place = await place_of(session, monitor.tenant_id, monitor.project_id)
    record(session, current_admin, "uptime.delete", place, monitor.name)
    return {"ok": True}


@router.post(
    "/account/monitors/{monitor_id}/check", response_model=UptimeMonitorSummary
)
async def api_check_monitor(
    monitor_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UptimeMonitorSummary:
    """Probe a monitor on demand (also fires alerts on a state transition)."""
    service = UptimeService(session)
    monitor = await service.get(current_admin.tenant_id, monitor_id)
    if monitor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitor not found.")
    await service.check_one(monitor)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return _uptime_summary(monitor, projects)
