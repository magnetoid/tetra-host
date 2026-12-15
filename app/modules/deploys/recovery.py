"""What a restart of the panel leaves behind."""

import logging

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment
from app.models.deployment import STATUS_BUILDING, STATUS_ERROR, STATUS_QUEUED
from app.modules.deploys.service import health_copy_name
from app.services.docker_engine import DockerEngine
from app.services.health import HealthCheck

logger = logging.getLogger(__name__)

INTERRUPTED = "The panel restarted during this deployment."


async def close_interrupted_deployments() -> None:
    """Builds run inside the panel, so none survives a restart. Call before any can start."""
    copies: list[str] = []
    async with session_scope() as session:
        for deployment in await session.scalars(
            select(Deployment).where(Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)))
        ):
            deployment.status = STATUS_ERROR
            deployment.error = INTERRUPTED
            deployment.log = f"{deployment.log}\n✗ {INTERRUPTED}".lstrip("\n")
            deployment.steps = [
                {**step, "state": "failed"} if step["state"] == "running" else step
                for step in deployment.steps or []
            ]
            copies.append(health_copy_name(deployment.project, deployment.id))
    if copies:
        logger.warning("closed %d deployments that a restart interrupted", len(copies))
    settings = get_settings()
    if settings.enable_provider_actions:
        health = HealthCheck(DockerEngine(docker_bin=settings.docker_bin))
        for copy in copies:
            await health.remove(copy)
