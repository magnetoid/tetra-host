"""`/api/v1/infra`: the platform's own servers at Hetzner, for platform admins."""

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.answers import paginate
from app.api.deps import require_platform_admin
from app.models import AdminUser
from app.modules.infra.schemas import (
    InfraServerCreated,
    InfraServerCreateRequest,
    InfraServerSummary,
)
from app.modules.infra.service import InfraService

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get("/infra/servers", response_model=list[InfraServerSummary])
async def api_infra_servers(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(require_platform_admin),
) -> list[InfraServerSummary]:
    return paginate(response, await InfraService(request).servers(), limit, offset)


@router.post("/infra/servers", response_model=InfraServerCreated)
async def api_infra_provision(
    payload: InfraServerCreateRequest,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> InfraServerCreated:
    """Make a server at Hetzner (it costs money) with Docker, or with ``role="mail"`` one for
    Mailcow, whose name goes in ``mail_hostname``. ``action_status`` tells only of the server
    itself: what is installed on it goes on after the start."""
    return await InfraService(request).create(payload)


@router.delete("/infra/servers/{server_id}")
async def api_infra_destroy(
    server_id: int,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> dict[str, bool]:
    await InfraService(request).delete(server_id)
    return {"ok": True}
