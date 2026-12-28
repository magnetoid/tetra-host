"""`/api/v1/storage`: a team's file storage. What a project shows of it is in ``storage_project_api.py``."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate, project_of
from app.api.deps import get_current_api_admin, require_plugin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.reseller.schemas import (
    BucketCreated,
    BucketProvisionRequest,
    BucketSummary,
    StorageStatusResponse,
)
from app.modules.reseller.service import ResellerError
from app.modules.reseller.storage_service import StorageService
from app.services.http import ProviderAPIError
from app.services.project_links import project_slugs

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("storage"))])

# Making, changing or buying: owners and admins only, as in the console.
_WRITE = [Depends(require_team_manager)]


@router.get("/storage/status", response_model=StorageStatusResponse)
async def api_storage_status(
    request: Request,
    _: AdminUser = Depends(get_current_api_admin),
) -> StorageStatusResponse:
    service = StorageService(request)
    return StorageStatusResponse(
        configured=service.is_configured(),
        can_issue_credentials=service.client.can_issue_credentials(),
        endpoint=service.client.s3_endpoint if service.is_configured() else "",
    )


@router.get("/storage/buckets", response_model=list[BucketSummary])
async def api_list_buckets(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[BucketSummary]:
    rows = await StorageService(request).list_buckets_for_tenant(session, current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    summaries = [
        BucketSummary(
            name=r["name"], display_name=r["display_name"], endpoint=r["endpoint"],
            project=projects.get(r["project_id"] or "", ""),
        )
        for r in rows
    ]
    return paginate(response, summaries, limit, offset)


@router.post("/storage/buckets", response_model=BucketCreated, dependencies=_WRITE)
async def api_provision_bucket(
    payload: BucketProvisionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> BucketCreated:
    """Provision a tenant R2 bucket; S3 credentials (if configured) are returned ONCE."""
    service = StorageService(request)
    project_id = await project_of(session, current_admin, payload.project)
    try:
        out = await service.provision_bucket_for_tenant(
            session, current_admin.tenant_id, name=payload.name, project_id=project_id
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return BucketCreated(**out)


@router.delete("/storage/buckets/{name}", dependencies=_WRITE)
async def api_delete_bucket(
    name: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = StorageService(request)
    try:
        await service.delete_bucket_for_tenant(session, current_admin.tenant_id, name)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return {"ok": True}
