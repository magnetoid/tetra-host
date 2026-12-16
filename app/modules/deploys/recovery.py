"""What a restart of the panel leaves behind."""

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models import Deployment, PreviewEnv
from app.models.deployment import STATUS_BUILDING, STATUS_ERROR, STATUS_QUEUED
from app.modules.deploys.service import (
    DeploysService,
    accept_deployments,
    health_copy_name,
    was_live,
)
from app.services.quota import QuotaService

logger = logging.getLogger(__name__)

INTERRUPTED = "The panel restarted during this deployment."


async def close_interrupted_deployments() -> None:
    """Deployments run inside the panel, so none survives a restart. Call before any can start.

    One that was replacing the old version goes on: its version passed the health check, and the
    old one may be stopped already. Every other one failed, and the old version still runs."""
    accept_deployments()
    service = DeploysService(None)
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
            if running == "live" and deployment.image and service.actions_enabled and not removed:
                unfinished.append(deployment.id)
                continue
            deployment.status = STATUS_ERROR
            deployment.error = INTERRUPTED
            deployment.log = f"{deployment.log}\n✗ {INTERRUPTED}".lstrip("\n")
            deployment.steps = [
                {**step, "state": "failed"} if step["state"] == "running" else step
                for step in deployment.steps or []
            ]
        await session.flush()
        going_on = {(d.tenant_id, d.project) for d in left if d.id in unfinished}
        for tenant_id, project in {(d.tenant_id, d.project) for d in left} - going_on:
            # A first deployment that fails gives its place in the plan back. It can be tried again.
            preview = await session.scalar(
                select(PreviewEnv.id).where(
                    PreviewEnv.tenant_id == tenant_id, PreviewEnv.preview_project == project
                )
            )
            if preview is None and not await was_live(session, tenant_id, project):
                await QuotaService(session, tenant_id).release(project)
    if left:
        logger.warning("a restart interrupted %d deployments, %d go on", len(left), len(unfinished))
    if service.actions_enabled:
        for copy in copies:
            await service.health.remove(copy)
    for deployment_id in unfinished:
        service.go_on(deployment_id)
