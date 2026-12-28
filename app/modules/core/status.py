"""Whether the platform works, for the status page, which is open to everybody."""

from datetime import UTC, datetime

from fastapi import Request

from app.modules.core.schemas import StatusComponent, StatusResponse
from app.services.cloudflare import CloudflareClient
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.http import ProviderAPIError

# So that visitors of the page can't become as many calls of Cloudflare.
_KEPT_SECONDS = 30


async def platform_status(request: Request) -> StatusResponse:
    kept = await request.app.state.cache.get_or_set("status:public", _KEPT_SECONDS, lambda: _look(request))
    return StatusResponse.model_validate(kept)


async def _look(request: Request) -> dict:
    settings = request.state.settings
    parts = [_part("Control plane API", "Responding")]
    try:
        await DockerEngine(docker_bin=settings.docker_bin).list_stacks()
        parts.append(_part("Applications", "Reachable"))
    except DockerEngineError as exc:
        parts.append(_part("Applications", str(exc)[:120], "degraded"))

    cloudflare = CloudflareClient.from_settings(
        http_client=request.app.state.http_client, cache=request.app.state.cache
    )
    if cloudflare.is_configured():
        try:
            await cloudflare.list_zones()
            parts.append(_part("DNS", "Reachable"))
        except ProviderAPIError as exc:
            parts.append(_part("DNS", str(exc)[:120], "degraded"))

    if settings.openrouter_runtime_key or settings.openrouter_provisioning_key:
        parts.append(_part("AI gateway", "Configured"))
    fine = all(part.status == "operational" for part in parts)
    return StatusResponse(
        overall="operational" if fine else "degraded",
        updated_at=datetime.now(UTC).isoformat(),
        components=parts,
    ).model_dump()


def _part(name: str, detail: str, status: str = "operational") -> StatusComponent:
    return StatusComponent(name=name, status=status, detail=detail)
