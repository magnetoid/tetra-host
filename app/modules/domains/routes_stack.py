"""The route of an app's own addresses: a stack beside the app, so the app isn't touched.

The router reads its routes from the labels of containers. An app's own container carries only the
address it got from the panel. Its own domains are on one idle container in the stack
``{project}_domains``, which does nothing but carry the label and points at the app's container by
name. That name stays the same when a new version replaces the old one.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary

import yaml

from app.config import get_settings
from app.db import session_scope
from app.modules.domains.verified import verified_hostnames
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import LOG_LABELS, edge_enabled
from app.services.stack_names import routes_stack, stack_owner

logger = logging.getLogger(__name__)

_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def _one_at_a_time(project: str) -> AsyncIterator[None]:
    lock = _locks.get(project)
    if lock is None:
        lock = _locks[project] = asyncio.Lock()
    async with lock:
        yield


def route_compose(hostnames: list[str], upstream: str) -> str:
    return yaml.safe_dump(
        {
            "services": {
                "route": {
                    "image": get_settings().edge_route_image,
                    "entrypoint": ["sleep", "infinity"],
                    "network_mode": "none",
                    "restart": "unless-stopped",
                    # It has nothing to finish, and every second it takes to stop is one in which
                    # the other addresses of the app don't answer.
                    "stop_signal": "SIGKILL",
                    "mem_limit": "16m",
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "labels": {
                        "tetra": ", ".join(f"http://{host}" for host in sorted(hostnames)),
                        "tetra.reverse_proxy": upstream,
                        **LOG_LABELS,
                    },
                }
            }
        },
        sort_keys=False,
    )


class RouteNameTaken(DockerEngineError):
    """An app from before the name was reserved runs under the name of the route. It can belong
    to another team, so it is never touched, and there is no route."""


class DomainRoutes:
    def __init__(self, engine: DockerEngine) -> None:
        self.engine = engine

    @staticmethod
    def active() -> bool:
        return edge_enabled() and get_settings().enable_provider_actions

    async def still_answers(self, project: str, hostname: str) -> bool:
        """Whether the app's own container names the address, as one does that was deployed
        before routes were apart. Only its next deployment ends that."""
        if not self.active():
            return False
        try:
            containers = await self.engine.edge_containers()
        except DockerEngineError:
            return False
        return any(c.running and c.stack == project and hostname in c.addresses for c in containers)

    async def sync(self, tenant_id: str | None, project: str) -> None:
        """Make the route match the app's proven addresses, as the database has them now: commit
        a change first. Raises ``DockerEngineError`` when Docker refuses or doesn't answer."""
        if not self.active():
            return
        stack = routes_stack(project)
        async with _one_at_a_time(project):
            async with session_scope() as session:
                if await stack_owner(session, stack) is not None:
                    raise RouteNameTaken(
                        message=f"The name '{stack}' is taken by an older app on this server.",
                        code=409,
                    )
                # Another team's by now when the app of these addresses never went live. The route has
                # that team's addresses then, and none that this one had proven before.
                owner = await stack_owner(session, project)
                wanted = await verified_hostnames(session, tenant_id if owner is None else owner, project)
            if not wanted:
                await self.engine.remove_stack(stack)
                return
            app = await self.engine.public_container(project)
            if app is None:
                logger.info("no container of '%s' to send its own addresses to", project)
                return
            # The router refuses a whole configuration with an address in it twice, and then no
            # app on the server can be reached.
            elsewhere = {
                address
                for container in await self.engine.edge_containers()
                if container.stack != stack
                for address in container.addresses
            }
            if left_out := sorted(set(wanted) & elsewhere):
                logger.warning("'%s': another container still names %s", project, left_out)
            hostnames = [host for host in wanted if host not in elsewhere]
            if hostnames:
                await self.engine.deploy_stack(stack, route_compose(hostnames, ":".join(app)))
            else:
                await self.engine.remove_stack(stack)
