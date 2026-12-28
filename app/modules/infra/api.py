"""`/api/v1/infra`: the platform's own servers at Hetzner, for platform admins."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.api.answers import paginate
from app.api.deps import require_platform_admin
from app.config import get_settings
from app.models import AdminUser
from app.modules.infra.schemas import (
    InfraServerCreated,
    InfraServerCreateRequest,
    InfraServerSummary,
)
from app.services.hetzner import (
    DEFAULT_CLOUD_INIT,
    HetznerClient,
    mailcow_cloud_init,
    normalize_server,
)
from app.services.http import ProviderAPIError

router = APIRouter(prefix="/api/v1", tags=["api"])


# Mailcow recommends >= 6GB RAM; a dedicated mail host defaults to an 8GB box.
MAIL_HOST_SERVER_TYPE = "cx32"


def _hetzner(request: Request) -> HetznerClient:
    return HetznerClient.from_settings(
        http_client=request.app.state.http_client, cache=request.app.state.cache
    )


def _infra_summary(server) -> InfraServerSummary:
    return InfraServerSummary(
        id=server.id, name=server.name, status=server.status, server_type=server.server_type,
        ipv4=server.ipv4, location=server.location, created=server.created,
    )


@router.get("/infra/servers", response_model=list[InfraServerSummary])
async def api_infra_servers(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(require_platform_admin),
) -> list[InfraServerSummary]:
    client = _hetzner(request)
    if not client.is_configured():
        return paginate(response, [], limit, offset)
    try:
        servers = await client.list_servers()
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return paginate(response, [_infra_summary(s) for s in servers], limit, offset)


@router.post("/infra/servers", response_model=InfraServerCreated)
async def api_infra_provision(
    payload: InfraServerCreateRequest,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> InfraServerCreated:
    """Provision a Hetzner server (billable!) with a cloud-init bootstrap.

    ``role="docker"`` (default) brings up bare Docker; ``role="mail"`` stands up a
    dedicated Mailcow host (requires ``mail_hostname``, defaults to an 8GB box) —
    the automated form of ``scripts/install-mailcow.sh``.

    cloud-init is fire-and-forget: the returned action covers VM creation only; the
    bootstrap (Docker, or the ~15-min Mailcow install) continues after boot and must
    be confirmed before use. For mail, then create an API key in the Mailcow UI and
    set ``MAILCOW_URL`` / ``MAILCOW_API_KEY`` to activate the mail surface.
    """
    settings = get_settings()
    if not settings.enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled.")
    client = _hetzner(request)
    if not client.is_configured():
        raise HTTPException(status_code=503, detail="Hetzner is not configured (HETZNER_API_TOKEN).")
    role = (payload.role or "docker").strip().lower()
    if role not in {"docker", "mail"}:
        raise HTTPException(status_code=422, detail="role must be 'docker' or 'mail'.")
    if role == "mail":
        mail_hostname = payload.mail_hostname.strip().lower()
        # Mailcow needs a real FQDN (MX target) and >= 6GB RAM — default to an 8GB box.
        if not mail_hostname or mail_hostname.count(".") < 2:
            raise HTTPException(
                status_code=422,
                detail="role 'mail' requires a FQDN mail_hostname like mail.example.com.",
            )
        user_data = mailcow_cloud_init(mail_hostname)
        default_server_type = MAIL_HOST_SERVER_TYPE
    else:
        user_data = DEFAULT_CLOUD_INIT
        default_server_type = settings.hetzner_server_type
    try:
        result = await client.create_server(
            name=payload.name.strip(),
            server_type=payload.server_type or default_server_type,
            image=payload.image or settings.hetzner_image,
            location=payload.location or settings.hetzner_location,
            user_data=user_data,
            labels={"managed-by": "tetra", "role": role},
        )
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    server_item = result.get("server") or {}
    action = result.get("action") or {}
    action_status = str(action.get("status") or "")
    if action.get("id"):
        action_status = await client.wait_action(int(action["id"]), max_seconds=120.0)
    return InfraServerCreated(
        server=_infra_summary(normalize_server(server_item)),
        action_status=action_status,
        root_password=str(result.get("root_password") or ""),
    )


@router.delete("/infra/servers/{server_id}")
async def api_infra_destroy(
    server_id: int,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> dict[str, bool]:
    if not get_settings().enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled.")
    client = _hetzner(request)
    if not client.is_configured():
        raise HTTPException(status_code=503, detail="Hetzner is not configured (HETZNER_API_TOKEN).")
    try:
        await client.delete_server(server_id)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return {"ok": True}
