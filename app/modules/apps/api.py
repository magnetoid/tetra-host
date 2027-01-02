"""`/api/v1/apps`: the catalogue, installing from it, and what every app can do however it was added."""

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate
from app.api.deps import get_current_api_admin, require_plugin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.apps.schemas import (
    AppActionResponse,
    AppComputeResponse,
    AppComputeSample,
    AppInstallRequest,
    AppInstallResponse,
    AppTemplateSummary,
    InstalledAppSummary,
)
from app.modules.apps.service import AppsService
from app.services.app_logs import MOST_LINES, Period
from app.services.audit import record

router = APIRouter(prefix="/api/v1", tags=["api"])

# Installing from the catalogue. Running apps are the core's, however they were added.
_TEMPLATES = [Depends(require_plugin("templates"))]


@router.get("/apps/catalog", response_model=list[AppTemplateSummary], dependencies=_TEMPLATES)
async def api_apps_catalog(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppTemplateSummary]:
    service = AppsService(request)
    templates = await service.list_catalog(
        search=request.query_params.get("search"),
        category=request.query_params.get("category"),
    )
    items = [
        AppTemplateSummary(
            slug=t.slug, name=t.name, description=t.description,
            category=t.category, tags=t.tags, logo=t.logo, port=t.port,
        )
        for t in templates
    ]
    return paginate(response, items, limit, offset)


@router.get("/apps", response_model=list[InstalledAppSummary])
async def api_apps_installed(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[InstalledAppSummary]:
    service = AppsService(request)
    apps = await service.list_installed_for_tenant(session, current_admin.tenant_id)
    items = [InstalledAppSummary(**app.model_dump()) for app in apps]
    return paginate(response, items, limit, offset)


@router.post("/apps/install", response_model=AppInstallResponse, dependencies=_TEMPLATES)
async def api_apps_install(
    payload: AppInstallRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppInstallResponse:
    service = AppsService(request)
    app = {
        "slug": payload.slug, "name": payload.name, "domain": payload.domain, "by": current_admin,
        "wait": payload.wait,
    }
    if payload.new_project is None:
        result = await service.install_for_tenant(
            session, current_admin.tenant_id, **app, environment_id=payload.environment_id
        )
    else:
        result = await service.install_into_new_project(
            session, current_admin.tenant_id, payload.new_project, actor=current_admin.email, **app
        )
    return AppInstallResponse(
        message="App installed." if payload.wait else "The installation has begun.",
        project=str(result.get("project", "")),
        domain=str(result.get("domain", "")),
        placed_in=str(result.get("placed_in", "")),
        deployment_id=result["deployment_id"],
        environment_id=result["environment_id"],
    )


@router.post("/apps/{project}/start", response_model=AppActionResponse)
async def api_apps_start(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    await service.control_for_tenant(session, current_admin.tenant_id, project, "start")
    record(session, current_admin, "app.start", project)
    return AppActionResponse(message="App started.", project=project)


@router.post("/apps/{project}/stop", response_model=AppActionResponse)
async def api_apps_stop(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    await service.control_for_tenant(session, current_admin.tenant_id, project, "stop")
    record(session, current_admin, "app.stop", project)
    return AppActionResponse(message="App stopped.", project=project)


@router.post("/apps/{project}/restart", response_model=AppActionResponse)
async def api_apps_restart(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    await service.control_for_tenant(session, current_admin.tenant_id, project, "restart")
    record(session, current_admin, "app.restart", project)
    return AppActionResponse(message="App restarted.", project=project)


@router.delete("/apps/{project}", response_model=AppActionResponse)
async def api_apps_remove(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    volumes = request.query_params.get("volumes") in {"1", "true", "yes"}
    await service.remove_for_tenant(session, current_admin.tenant_id, project, volumes=volumes)
    record(session, current_admin, "app.remove", project, "with its data" if volumes else "")
    return AppActionResponse(message="App removed.", project=project)


@router.get("/apps/{project}/logs")
async def api_apps_logs(
    project: str,
    request: Request,
    lines: int = Query(200, ge=1, le=MOST_LINES),
    period: Period | None = None,
    times: bool = False,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, str]:
    """The newest ``lines`` of each container. ``period`` leaves out older ones, ``times`` adds when."""
    service = AppsService(request)
    logs = await service.logs_for_tenant(
        session, current_admin.tenant_id, project, tail=lines, since=period or "", timestamps=times
    )
    return {"logs": logs}


@router.get("/apps/{project}/compute", response_model=AppComputeResponse)
async def api_apps_compute(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AppComputeResponse:
    """Live per-container CPU/mem/net snapshot for a tenant's app (Vercel-style compute)."""
    service = AppsService(request)
    samples = await service.compute_for_tenant(session, current_admin.tenant_id, project)
    out = [
        AppComputeSample(
            name=s.name, cpu_percent=s.cpu_percent, mem_used_mb=s.mem_used_mb,
            mem_limit_mb=s.mem_limit_mb, mem_percent=s.mem_percent,
            net_rx_mb=s.net_rx_mb, net_tx_mb=s.net_tx_mb, pids=s.pids,
        )
        for s in samples
    ]
    return AppComputeResponse(
        project=project,
        samples=out,
        cpu_percent=round(sum(s.cpu_percent for s in out), 2),
        mem_used_mb=round(sum(s.mem_used_mb for s in out), 2),
    )
