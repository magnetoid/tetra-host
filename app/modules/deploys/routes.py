"""`/api/v1/deploys/{project}/settings` and `/redeploy`: an app that is already there.

``project`` is the app's stack name, as in the other ``/deploys`` routes.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.contracts import DeployStartResponse
from app.api.deps import get_current_api_admin
from app.db import get_db_session
from app.models import AdminUser, PreviewEnv
from app.modules.deploys.app_settings import AppSettingsService, shown
from app.modules.deploys.service import DeploysService
from app.services.app_origin import app_origin, refuse_other_origins
from app.services.docker_engine import DockerEngineError

router = APIRouter(prefix="/api/v1/deploys", tags=["api"])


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


def to_http(exc: DockerEngineError) -> HTTPException:
    return HTTPException(status_code=exc.code or 502, detail=exc.message)


async def _require_app(session: AsyncSession, admin: AdminUser, project: str) -> None:
    if await app_origin(session, admin.tenant_id, project) is None:
        raise DockerEngineError(message="App not found.", code=404)
    await refuse_other_origins(session, admin.tenant_id, project)


@router.post("/{project}/redeploy", response_model=DeployStartResponse)
async def api_redeploy(
    project: str,
    payload: RedeployRequest,
    request: Request,
    admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Build and deploy an app from Git again."""
    try:
        deployment_id = await DeploysService(request).deploy_again(
            admin.tenant_id, project, commit=payload.commit, started_by=admin.full_name
        )
    except DockerEngineError as exc:
        raise to_http(exc) from exc
    return DeployStartResponse(deployment_id=deployment_id)


@router.get("/{project}/settings", response_model=AppSettingsOut)
async def api_app_settings(
    project: str,
    session: AsyncSession = Depends(get_db_session),
    admin: AdminUser = Depends(get_current_api_admin),
) -> AppSettingsOut:
    """Where the app's code is, how it is built, and how a new version is checked."""
    try:
        await _require_app(session, admin, project)
    except DockerEngineError as exc:
        raise to_http(exc) from exc
    return AppSettingsOut(**shown(await AppSettingsService(session).get(admin.tenant_id, project)))


@router.patch("/{project}/settings", response_model=AppSettingsOut)
async def api_update_app_settings(
    project: str,
    payload: AppSettingsUpdate,
    session: AsyncSession = Depends(get_db_session),
    admin: AdminUser = Depends(get_current_api_admin),
) -> AppSettingsOut:
    """Change some of them. They count from the next deployment."""
    try:
        await _require_app(session, admin, project)
        if await session.scalar(
            select(PreviewEnv.id).where(
                PreviewEnv.tenant_id == (admin.tenant_id or ""), PreviewEnv.preview_project == project
            )
        ):
            raise DockerEngineError(message="A preview uses the settings of its app.", code=409)
        config = await AppSettingsService(session).update(
            admin.tenant_id, project, payload.model_dump(exclude_none=True)
        )
    except DockerEngineError as exc:
        raise to_http(exc) from exc
    return AppSettingsOut(**shown(config))
