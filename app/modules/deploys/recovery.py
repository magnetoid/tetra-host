"""What a restart of the panel leaves behind."""

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models import Deployment
from app.models.deployment import STATUS_BUILDING, STATUS_ERROR, STATUS_QUEUED
from app.modules.deploys.records import give_place_back
from app.modules.deploys.running import accept_deployments
from app.modules.deploys.taking_over import health_copy_name
from app.modules.deploys.tools import Tools
from app.modules.deploys.work import DeploymentWork
from app.services.docker_engine import FILLER, DockerEngineError

logger = logging.getLogger(__name__)

INTERRUPTED = "The panel restarted during this deployment."


async def close_interrupted_deployments() -> None:
    """Deployments run inside the panel, so none survives a restart. Call before any can start.

    One that was replacing the old version goes on: its version passed the health check, and the
    old one may be stopped already. Every other one failed, and the old version still runs."""
    accept_deployments()
    tools = Tools()
    copies: list[str] = []
    unfinished: list[str] = []
    async with session_scope() as session:
        left = list(
            await session.scalars(
                select(Deployment).where(Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)))
            )
        )
        for deployment in left:
            copies.append(health_copy_name(deployment.project, deployment.id))
            running = next((s["name"] for s in deployment.steps or [] if s["state"] == "running"), None)
            removed = deployment.removed_at is not None
            if running == "live" and deployment.image and tools.actions_enabled and not removed:
                unfinished.append(deployment.id)
                continue
            deployment.status = STATUS_ERROR
            deployment.error = INTERRUPTED
            deployment.log = f"{deployment.log}\n✗ {INTERRUPTED}".lstrip("\n")
            deployment.steps = [
                {**step, "state": "failed", "why": "restart"} if step["state"] == "running" else step
                for step in deployment.steps or []
            ]
        await session.flush()
        for tenant_id, project in {(d.tenant_id, d.project) for d in left}:
            await give_place_back(session, tenant_id, project)
    if left:
        logger.warning("a restart interrupted %d deployments, %d go on", len(left), len(unfinished))
    if tools.actions_enabled:
        try:
            await tools.engine.remove_named(FILLER)
        except DockerEngineError as exc:
            logger.warning("containers that filled volumes may be left: %s", exc)
        for copy in copies:
            await tools.health.remove(copy)
    for deployment_id in unfinished:
        DeploymentWork(tools).go_on(deployment_id)
