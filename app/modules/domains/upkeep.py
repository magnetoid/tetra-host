"""What the panel sets right about the routes of own domains when it starts."""

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models import Domain
from app.models.domain import DOMAIN_VERIFIED
from app.modules.domains.routes_stack import DomainRoutes
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.stack_names import routes_stack

logger = logging.getLogger(__name__)


async def log_requests_of_own_domains(engine: DockerEngine) -> None:
    """Routes made before 2026-12-24 don't make the router write down what it serves. They are made
    again, which the app doesn't notice; its own address follows with its next deployment."""
    routes = DomainRoutes(engine)
    if not routes.active():
        return
    if await engine.router_log_never_ends():
        logger.warning("Analytics can't count: run scripts/install-edge.sh --renew, which limits the router's log")
        return
    old = {c.stack for c in await engine.edge_containers() if not c.logged}
    async with session_scope() as session:
        rows = await session.execute(
            select(Domain.tenant_id, Domain.project).where(Domain.status == DOMAIN_VERIFIED).distinct()
        )
        projects = [(tenant_id, project) for tenant_id, project in rows if routes_stack(project) in old]
    for tenant_id, project in projects:
        try:
            await routes.sync(tenant_id, project)
        except DockerEngineError as exc:
            logger.warning("the route of '%s' couldn't be made again: %s", project, exc)
