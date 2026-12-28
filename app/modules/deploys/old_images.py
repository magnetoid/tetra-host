"""Images that no rollback needs any more."""

import logging

from sqlalchemy import select

from app.db import session_scope
from app.models.deployment import (
    STATUS_BUILDING,
    STATUS_ERROR,
    STATUS_QUEUED,
    STATUS_READY,
    Deployment,
)
from app.services.registry import ImageRegistry

logger = logging.getLogger(__name__)


async def drop_old_images(
    registry: ImageRegistry, keep: int, tenant_id: str | None, project: str
) -> None:
    """Retention: keep the newest ``keep`` DISTINCT images of ``project``'s
    ready deployments (that's the rollback window — distinct, because rollbacks
    create duplicate rows re-pointing at old images and must not shrink the
    window); delete older ones locally and in the registry. Failed deployments'
    pushed images are cleaned up too. Best-effort and self-contained — it must
    NEVER fail a live deploy, so every failure path is swallowed. Only runs when a
    registry is configured: without one, local images are the only rollback copies
    and are left alone. Registry blob space is reclaimed by the offline
    ``garbage-collect --delete-untagged`` job (scripts/install-registry.sh).
    """
    if keep <= 0 or not registry.enabled:
        return
    try:
        async with session_scope() as session:
            # If ANY deployment of this project is in flight (a rollback mid-pull,
            # a rebuild that hasn't recorded its ref yet), skip this cycle rather
            # than race it — prune re-runs after the next successful deploy.
            in_flight = await session.scalar(
                select(Deployment.id)
                .where(
                    Deployment.tenant_id == (tenant_id or ""),
                    Deployment.project == project,
                    Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)),
                )
                .limit(1)
            )
            if in_flight is not None:
                return
            images = list(
                await session.scalars(
                    select(Deployment.image)
                    .where(
                        Deployment.tenant_id == (tenant_id or ""),
                        Deployment.project == project,
                        Deployment.status == STATUS_READY,
                        Deployment.image != "",
                    )
                    .order_by(Deployment.created_at.desc())
                )
            )
            # Window over DISTINCT images by most-recent reference: a rollback
            # legitimately re-enters its target into the window without crowding
            # the count below N.
            ordered = list(dict.fromkeys(images))
            keep_set = set(ordered[:keep])
            # Images pushed for deployments that later FAILED are dead weight
            # unless a ready row still references them.
            error_images = list(
                await session.scalars(
                    select(Deployment.image).where(
                        Deployment.tenant_id == (tenant_id or ""),
                        Deployment.project == project,
                        Deployment.status == STATUS_ERROR,
                        Deployment.image != "",
                    )
                )
            )
            stale = [
                img
                for img in dict.fromkeys(ordered[keep:] + error_images)
                if img not in keep_set
            ]
            # Cross-tenant safety: image names are only per-tenant unique
            # (tetra-<project>:<sha>) — never delete one another tenant references.
            shared = set()
            if stale:
                shared = set(
                    await session.scalars(
                        select(Deployment.image).where(
                            Deployment.image.in_(stale),
                            Deployment.tenant_id != (tenant_id or ""),
                        )
                    )
                )
        deleted: list[str] = []
        for image in stale:
            if image in shared:
                continue
            await registry.remove_local(image)
            if not await registry.delete_remote(image):
                logger.warning("registry tag delete failed for %s (retention)", image)
            deleted.append(image)
        if deleted:
            # Clear pruned refs off ERROR rows so later cycles don't re-delete them.
            async with session_scope() as session:
                error_rows = await session.scalars(
                    select(Deployment).where(
                        Deployment.tenant_id == (tenant_id or ""),
                        Deployment.project == project,
                        Deployment.status == STATUS_ERROR,
                        Deployment.image.in_(deleted),
                    )
                )
                for row in error_rows:
                    row.image = ""
    except Exception:  # noqa: BLE001 — retention is best-effort by contract
        logger.exception("image retention pass failed for project '%s'", project)
        return
