"""`/api/v1/apps/{project}/volumes`: the folders that an app keeps through its deployments."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.deploys.schemas import AppMount
from app.modules.deploys.volumes import SeenVolume, VolumesOfApp, may_change
from app.services.app_volumes import Volume, VolumeProblem
from app.services.audit import record
from app.services.docker_engine import DockerEngineError

router = APIRouter(prefix="/api/v1/apps/{project}/volumes", tags=["api"])


class AppVolumeOut(BaseModel):
    name: str
    path: str
    attached: bool
    # Unknown when Docker didn't answer.
    in_use: bool | None
    holds_files: bool | None


class AppVolumesResponse(BaseModel):
    project: str
    mounts: list[AppMount] = []
    can_change: bool = False
    volumes: list[AppVolumeOut] = []


class AppVolumeIn(BaseModel):
    name: str
    path: str


class AppVolumeChange(BaseModel):
    path: str | None = None
    attached: bool | None = None


class AppVolumeSaved(BaseModel):
    name: str
    path: str
    attached: bool


@contextmanager
def _answers() -> Iterator[None]:
    try:
        yield
    except (VolumeProblem, DockerEngineError) as exc:
        raise HTTPException(status_code=exc.code or 502, detail=exc.message) from exc


def shown(volume: SeenVolume) -> AppVolumeOut:
    return AppVolumeOut(
        name=volume.name, path=volume.path, attached=volume.attached, in_use=volume.in_use,
        holds_files=volume.holds_files,
    )


def _saved(volume: Volume) -> AppVolumeSaved:
    return AppVolumeSaved(name=volume.name, path=volume.path, attached=volume.attached)


@router.get("", response_model=AppVolumesResponse)
async def api_app_volumes(
    project: str, session: AsyncSession = DB_SESSION, admin: AdminUser = Depends(get_current_api_admin),
) -> AppVolumesResponse:
    """The volumes and bind mounts of what runs now, and the folders that the app keeps."""
    with _answers():
        seen = await VolumesOfApp(session, admin.tenant_id, project).see()
    return AppVolumesResponse(
        project=project, mounts=[AppMount(**m) for m in seen.mounts], can_change=may_change(seen, admin),
        volumes=[shown(v) for v in seen.volumes],
    )


@router.post("", response_model=AppVolumeSaved, status_code=201)
async def api_app_volume_add(
    project: str, payload: AppVolumeIn, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> AppVolumeSaved:
    """Keep a folder from the next deploy on. Files that are in it now come along."""
    with _answers():
        volume = await VolumesOfApp(session, admin.tenant_id, project).add(payload.name, payload.path)
    record(session, admin, "app.volume_add", project, f"{volume.name} at {volume.path}")
    return _saved(volume)


@router.patch("/{name}", response_model=AppVolumeSaved)
async def api_app_volume_change(
    project: str, name: str, payload: AppVolumeChange, session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> AppVolumeSaved:
    """Another folder, or whether the app has the volume. Applies at the next deploy."""
    with _answers():
        done = await VolumesOfApp(session, admin.tenant_id, project).change(
            name, path=payload.path, attached=payload.attached
        )
    for action, volume in done:
        about = f"{name} to {volume.path}" if action == "move" else name
        record(session, admin, f"app.volume_{action}", project, about)
    return _saved(done[-1][1])


@router.delete("/{name}", status_code=204)
async def api_app_volume_delete(
    project: str, name: str, confirm: str = "", session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> Response:
    """Delete a detached volume with its files. ``confirm`` is its name, typed."""
    with _answers():
        await VolumesOfApp(session, admin.tenant_id, project).delete(name, confirm=confirm)
    record(session, admin, "app.volume_delete", project, name)
    return Response(status_code=204)
