"""`/api/v1/deploys`: putting apps from Git live, how each time went, and an app's settings and variables.

``project`` is the app's stack name.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate, when
from app.api.deps import get_current_api_admin
from app.db import DB_SESSION
from app.models import AdminUser, PreviewEnv
from app.modules.deploys.app_settings import AppSettingsService, shown, without_password
from app.modules.deploys.log_stream import stream_log
from app.modules.deploys.records import deployment_of, page_of_deployments
from app.modules.deploys.schemas import (
    AppEnvVarRequest,
    AppEnvVarSummary,
    BuildDiagnosis,
    DeploymentStatus,
    DeployStartResponse,
    EnvWaitingOut,
    GitDeployRequest,
    ServiceReferenceTarget,
)
from app.modules.deploys.service import DeploysService
from app.modules.deploys.variables import AppVariables, NewValue
from app.modules.deploys.variables_seen import waiting
from app.modules.workspaces.references import ServiceReferences, find_references
from app.services.app_origin import app_origin, refuse_other_origins
from app.services.build_diagnostics import diagnose
from app.services.docker_engine import DockerEngineError
from app.services.secrets import decrypt

router = APIRouter(prefix="/api/v1", tags=["api"])


class RedeployRequest(BaseModel):
    # One that was deployed before. Empty: the newest of the app's branch.
    commit: str = ""


class AppSettingsOut(BaseModel):
    repository: str
    branch: str
    folder: str
    build_command: str
    start_command: str
    health_path: str
    health_seconds: int


class AppSettingsUpdate(BaseModel):
    repository: str | None = None
    branch: str | None = None
    folder: str | None = None
    build_command: str | None = None
    start_command: str | None = None
    health_path: str | None = None
    health_seconds: int | None = None


async def _require_app(session: AsyncSession, admin: AdminUser, project: str) -> None:
    if await app_origin(session, admin.tenant_id, project) is None:
        raise DockerEngineError(message="App not found.", code=404)
    await refuse_other_origins(session, admin.tenant_id, project)


@router.post("/deploys/{project}/redeploy", response_model=DeployStartResponse)
async def api_redeploy(
    project: str,
    payload: RedeployRequest,
    request: Request,
    admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Build and deploy an app from Git again."""
    deployment_id = await DeploysService(request).deploy_again(
        admin.tenant_id, project, commit=payload.commit, by=admin
    )
    return DeployStartResponse(deployment_id=deployment_id)


@router.get("/deploys/{project}/settings", response_model=AppSettingsOut)
async def api_app_settings(
    project: str,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> AppSettingsOut:
    """Where the app's code is, how it is built, and how a new version is checked."""
    await _require_app(session, admin, project)
    return AppSettingsOut(**shown(await AppSettingsService(session).get(admin.tenant_id, project)))


@router.patch("/deploys/{project}/settings", response_model=AppSettingsOut)
async def api_update_app_settings(
    project: str,
    payload: AppSettingsUpdate,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> AppSettingsOut:
    """Change some of them. They count from the next deployment."""
    await _require_app(session, admin, project)
    if await session.scalar(
        select(PreviewEnv.id).where(
            PreviewEnv.tenant_id == (admin.tenant_id or ""), PreviewEnv.preview_project == project
        )
    ):
        raise DockerEngineError(message="A preview uses the settings of its app.", code=409)
    config = await AppSettingsService(session).update(
        admin.tenant_id, project, payload.model_dump(exclude_none=True), by=admin
    )
    return AppSettingsOut(**shown(config))


def _deployment_status(deployment) -> DeploymentStatus:
    return DeploymentStatus(
        id=deployment.id, project=deployment.project, status=deployment.status,
        source="app" if deployment.builder == "app" else "git",
        git_url=without_password(deployment.git_url), ref=deployment.ref, builder=deployment.builder,
        image=deployment.image, commit=deployment.commit, port=deployment.port,
        domain=deployment.domain, log=deployment.log, error=deployment.error,
        created_at=when(deployment.created_at),
        kind=deployment.kind, commit_message=deployment.commit_message,
        commit_author=deployment.commit_author, started_by=deployment.started_by,
        steps=deployment.steps or [],
        live_at=when(deployment.live_at),
    )


@router.post("/deploys/git", response_model=DeployStartResponse)
async def api_deploy_git(
    payload: GitDeployRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    service = DeploysService(request)
    deployment_id = await service.start_deploy_for_tenant(
        current_admin.tenant_id,
        git_url=payload.git_url, ref=payload.ref, name=payload.name, port=payload.port,
        environment_id=payload.environment_id, by=current_admin,
    )
    return DeployStartResponse(deployment_id=deployment_id)


@router.get("/deploys", response_model=list[DeploymentStatus])
async def api_list_deploys(
    request: Request,
    response: Response,
    limit: int = Query(20, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    project: str | None = Query(None, description="The stack name of an app."),
    environment: str | None = Query(None, description="The id of an environment."),
    since: datetime | None = Query(None, description="Started at this time or later."),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[DeploymentStatus]:
    """Newest first. ``X-Total-Count`` says how many there are in all."""
    deployments, total = await page_of_deployments(
        session, current_admin.tenant_id, project=project, environment_id=environment, since=since,
        limit=limit, offset=offset,
    )
    response.headers["X-Total-Count"] = str(total)
    return [_deployment_status(deployment) for deployment in deployments]


@router.get("/deploys/{deployment_id}", response_model=DeploymentStatus)
async def api_deploy_status(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeploymentStatus:
    deployment = await deployment_of(session, current_admin.tenant_id, deployment_id)
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return _deployment_status(deployment)


@router.get("/deploys/{deployment_id}/explain", response_model=BuildDiagnosis)
async def api_explain_deploy(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> BuildDiagnosis:
    """Diagnose why a deployment's build/run turned out the way it did.

    Always runs the offline heuristic analyzer; enriches with the Anthropic API when
    ANTHROPIC_API_KEY is configured (best-effort, falls back to the heuristic)."""
    deployment = await deployment_of(session, current_admin.tenant_id, deployment_id)
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    diagnosis = await diagnose(deployment.log, deployment.status, deployment.error)
    return BuildDiagnosis(
        deployment_id=deployment_id,
        status=deployment.status,
        **diagnosis.to_dict(),
    )


@router.get("/deploys/{deployment_id}/logs/stream")
async def api_stream_deploy_logs(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> StreamingResponse:
    """Live SSE build-log stream for a native (Tetra Engine) deployment.

    Validates tenant access up front (the request DB session is not safely usable
    inside the long-lived generator), then streams status/log/done events.
    """
    deployment = await deployment_of(session, current_admin.tenant_id, deployment_id)
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return StreamingResponse(
        stream_log(current_admin.tenant_id, deployment_id, request, person_id=current_admin.id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/deploys/{deployment_id}/rollback", response_model=DeployStartResponse)
async def api_rollback_deploy(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Instant rollback: redeploy a prior successful deployment's image (no rebuild)."""
    service = DeploysService(request)
    new_id = await service.rollback_for_tenant(
        current_admin.tenant_id, deployment_id, by=current_admin
    )
    return DeployStartResponse(deployment_id=new_id)


@router.post("/deploys/{deployment_id}/cancel", response_model=DeployStartResponse)
async def api_cancel_deploy(
    deployment_id: str,
    request: Request,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Cancel a queued or building deploy; the app keeps running its current version."""
    service = DeploysService(request)
    status = await service.cancel_for_tenant(current_admin.tenant_id, deployment_id, by=current_admin)
    return DeployStartResponse(deployment_id=deployment_id, status=status)


def _env_summary(row) -> AppEnvVarSummary:
    """Mask secret values on read; non-secret values are returned decrypted. The
    references a value makes are listed either way (they name services, not secrets)."""
    value = decrypt(row.value)
    return AppEnvVarSummary(
        key=row.key,
        value="••••••" if row.is_secret else value,
        is_secret=row.is_secret,
        is_build_time=row.is_build_time,
        references=[str(ref) for ref in find_references(value)],
    )


@router.get("/deploys/{project}/env", response_model=list[AppEnvVarSummary])
async def api_list_deploy_env(
    project: str,
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppEnvVarSummary]:
    rows = await AppVariables(session, current_admin.tenant_id, project).all()
    return paginate(response, [_env_summary(row) for row in rows], limit, offset)


@router.get("/deploys/{project}/env/waiting", response_model=EnvWaitingOut)
async def api_deploy_env_waiting(
    project: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> EnvWaitingOut:
    """Whether changes to the variables wait for a deployment. A restart doesn't bring them."""
    found = await waiting(session, current_admin.tenant_id, project)
    return EnvWaitingOut(waiting=found.changes, applies=found.applies, unreadable=found.unreadable)


@router.post("/deploys/{project}/env", response_model=list[AppEnvVarSummary])
async def api_set_deploy_env(
    project: str,
    payload: AppEnvVarRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppEnvVarSummary]:
    key = payload.key.strip()
    if not key:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Env var key is required.")
    variables = AppVariables(session, current_admin.tenant_id, project)
    await variables.change(
        [NewValue(key, payload.value, payload.is_secret, payload.is_build_time)], by=current_admin
    )
    return [_env_summary(row) for row in await variables.all()]


@router.get("/deploys/{project}/references", response_model=list[ServiceReferenceTarget])
async def api_deploy_references(
    project: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ServiceReferenceTarget]:
    """Services in the app's environment that its variables can reference as
    ``${{service.field}}`` (filled in at deploy time)."""
    targets = await ServiceReferences(session).available(current_admin.tenant_id, project)
    return [
        ServiceReferenceTarget(
            service=t.service, kind=t.kind, engine=t.engine, fields=list(t.fields)
        )
        for t in targets
    ]


@router.delete("/deploys/{project}/env/{key}")
async def api_delete_deploy_env(
    project: str,
    key: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    removed = await AppVariables(session, current_admin.tenant_id, project).delete(key, by=current_admin)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Env var not found.")
    return {"ok": True}
