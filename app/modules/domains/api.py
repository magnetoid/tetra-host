"""`/api/v1`: what the screens of Domains need besides the endpoints in ``app/api/routes.py``."""

from fastapi import APIRouter, Depends

from app.api.contracts import RoutingStatus
from app.api.deps import get_current_api_admin, require_plugin
from app.config import get_settings
from app.models import AdminUser
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.services.docker_engine import DockerEngine
from app.services.edge_status import edge_status

router = APIRouter(
    prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("domains"))]
)


@router.get("/domains/routing", response_model=RoutingStatus)
async def api_domains_routing(
    admin: AdminUser = Depends(get_current_api_admin),
) -> RoutingStatus:
    """Whether visitors can reach the apps on this server. Why not is for platform admins."""
    status = await edge_status(DockerEngine(docker_bin=get_settings().docker_bin))
    reason = status.reason if admin.role == ROLE_PLATFORM_ADMIN else ""
    return RoutingStatus(works=status.works, reason=reason)
