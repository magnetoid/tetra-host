"""`/api/v1/deploy-hooks`, `/webhooks/github` and `/previews`: what a push to GitHub starts."""


from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate
from app.api.deps import get_current_api_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.deploys.pushes import heard
from app.modules.deploys.schemas import (
    DeployHookCreated,
    DeployHookRequest,
    DeployHookSummary,
    PreviewSummary,
)
from app.modules.deploys.service import DeploysService
from app.services.github_webhook import hook_url, verify_signature
from app.services.secrets import decrypt

router = APIRouter(prefix="/api/v1", tags=["api"])


# NB: management routes live under /deploy-hooks (not /deploys/hooks) so they are not
# shadowed by the GET /deploys/{deployment_id} catch-all declared earlier.
@router.post("/deploy-hooks", response_model=DeployHookCreated)
async def api_create_deploy_hook(
    payload: DeployHookRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployHookCreated:
    service = DeploysService(request)
    hook, secret = await service.create_hook_for_tenant(
        session, current_admin.tenant_id, payload.project,
        git_url=payload.git_url, ref=payload.ref, port=payload.port, previews=payload.previews,
    )
    return DeployHookCreated(
        id=hook.id, project=hook.project, ref=hook.ref, secret=secret,
        url=hook_url(hook.id),
    )


@router.get("/deploy-hooks", response_model=list[DeployHookSummary])
async def api_list_deploy_hooks(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[DeployHookSummary]:
    service = DeploysService(request)
    hooks = await service.list_hooks_for_tenant(session, current_admin.tenant_id)
    items = [
        DeployHookSummary(
            id=h.id, project=h.project, git_url=h.git_url, ref=h.ref, port=h.port,
            enabled=h.enabled, previews=h.previews,
        )
        for h in hooks
    ]
    return paginate(response, items, limit, offset)


@router.delete("/deploy-hooks/{hook_id}")
async def api_delete_deploy_hook(
    hook_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = DeploysService(request)
    removed = await service.delete_hook_for_tenant(session, current_admin.tenant_id, hook_id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")
    return {"ok": True}


@router.post("/webhooks/github/{hook_id}")
async def api_github_webhook(
    hook_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
) -> JSONResponse:
    """Unauthenticated GitHub webhook receiver — authenticity is proven by the HMAC
    signature, not a session. A push to the hook's branch redeploys its app."""
    service = DeploysService(request)
    hook = await service.get_hook(session, hook_id)
    if hook is None or not hook.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")

    body = await request.body()
    secret = decrypt(hook.secret)
    if not verify_signature(secret, body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature.")

    status_code, answer = await heard(service, session, hook, request.headers.get("X-GitHub-Event", ""), body)
    return JSONResponse(status_code=status_code, content=answer)


@router.get("/previews", response_model=list[PreviewSummary])
async def api_list_previews(
    request: Request,
    response: Response,
    project: str | None = None,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[PreviewSummary]:
    service = DeploysService(request)
    previews = await service.list_previews_for_tenant(
        session, current_admin.tenant_id, project=project
    )
    items = [
        PreviewSummary(
            id=p.id, project=p.project, branch=p.branch, preview_project=p.preview_project,
            domain=p.domain, last_deployment_id=p.last_deployment_id,
        )
        for p in previews
    ]
    return paginate(response, items, limit, offset)


@router.delete("/previews/{preview_id}")
async def api_delete_preview(
    preview_id: str,
    request: Request,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = DeploysService(request)
    removed = await service.delete_preview_for_tenant(current_admin.tenant_id, preview_id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview not found.")
    return {"ok": True}
