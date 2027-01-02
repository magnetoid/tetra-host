"""What a restart of the panel leaves behind."""

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models import Deployment
from app.models.deployment import (
    BUILDER_TEMPLATE,
    KIND_ROLLBACK,
    STATUS_BUILDING,
    STATUS_ERROR,
    STATUS_QUEUED,
)
from app.modules.deploys.records import give_place_back
from app.modules.deploys.running import accept_deployments
from app.modules.deploys.steps import ALL_STEPS, ROLLBACK_STEPS, StepLog
from app.modules.deploys.taking_over import health_copy_name
from app.modules.deploys.tools import Tools
from app.modules.deploys.work import DeploymentWork
from app.services.docker_engine import FILLER, DockerEngineError

logger = logging.getLogger(__name__)

INTERRUPTED = "The panel restarted during this deployment."
INSTALL_INTERRUPTED = "The panel restarted during this installation."


def _cut_off(deployment: Deployment) -> list[dict]:
    """Its steps, with the restart at the one that ran, or at the next one when none did. A deployment
    that still waited for its turn has no steps yet."""
    names = ROLLBACK_STEPS if deployment.kind == KIND_ROLLBACK else ALL_STEPS
    steps = [dict(step) for step in deployment.steps or StepLog(names).view()]
    begun = [step for step in steps if step["state"] == "running"]
    waiting = [step for step in steps if step["state"] == "waiting"]
    for step in begun or waiting[:1]:
        step.update(state="failed", why="restart")
    return steps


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
            if deployment.builder != BUILDER_TEMPLATE:
                copies.append(health_copy_name(deployment.project, deployment.id))
            running = next((s["name"] for s in deployment.steps or [] if s["state"] == "running"), None)
            removed = deployment.removed_at is not None
            if running == "live" and deployment.image and tools.actions_enabled and not removed:
                unfinished.append(deployment.id)
                continue
            deployment.status = STATUS_ERROR
            deployment.error = INSTALL_INTERRUPTED if deployment.builder == BUILDER_TEMPLATE else INTERRUPTED
            deployment.log = f"{deployment.log}\n✗ {deployment.error}".lstrip("\n")
            deployment.steps = _cut_off(deployment)
        await session.flush()
        # An app from the marketplace is found again by its place, and taken off the server
        # (``take_back_unfinished``). That gives the place back too.
        for tenant_id, project in {(d.tenant_id, d.project) for d in left if d.builder != BUILDER_TEMPLATE}:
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
