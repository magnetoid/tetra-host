"""Whether visitors can reach the apps on this server at all.

Apps can run while nobody gets in: after Docker restarted, the router may stay stopped, and its
network may be gone. The panel can't see that from an app, so it asks for the router itself.
"""

import asyncio
from dataclasses import dataclass

from app.config import get_settings
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import edge_enabled

_PATIENCE = 5.0


@dataclass(frozen=True, slots=True)
class EdgeStatus:
    # None: nobody knows, because Docker can't be asked or no router is set up.
    works: bool | None
    reason: str


async def edge_status(engine: DockerEngine) -> EdgeStatus:
    if not edge_enabled():
        return EdgeStatus(None, "No router is set up in the panel's settings.")
    settings = get_settings()
    router = f"The router ({settings.edge_container})"
    try:
        found = await asyncio.wait_for(engine.look_at(settings.edge_container), _PATIENCE)
    except (DockerEngineError, TimeoutError):
        return EdgeStatus(None, "Docker didn't answer.")
    if found is None:
        return EdgeStatus(False, f"{router} isn't on this server.")
    if found.status != "running":
        return EdgeStatus(False, f"{router} is stopped.")
    if settings.edge_network not in found.networks:
        return EdgeStatus(False, f"{router} isn't on the network {settings.edge_network}.")
    return EdgeStatus(True, "")
