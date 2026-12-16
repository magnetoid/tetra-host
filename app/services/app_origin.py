"""How an app was added: deployed from Git, imported from another server, or from a template.

A Git deploy writes a new one-container stack without volumes and removes the app's other
containers. On an imported or template app that would cut the app off from its data, so every
way to start one asks here first.
"""

from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Deployment
from app.models.deployment import BUILDER_IMPORT, BUILDER_TEMPLATE
from app.services.docker_engine import DockerEngineError

Origin = Literal["git", "imported", "template"]

NOT_FROM_GIT = "Deploying from Git isn't available for this app."


def origin_from(builders: set[str], *, has_git: bool) -> Origin | None:
    """An app that was ever imported or installed stays that, whatever was run on it later."""
    if BUILDER_IMPORT in builders:
        return "imported"
    if BUILDER_TEMPLATE in builders:
        return "template"
    return "git" if has_git else None


async def app_origin(session: AsyncSession, tenant_id: str | None, project: str) -> Origin | None:
    """``None`` when nothing on record says where the app came from."""
    rows = (
        await session.execute(
            select(Deployment.builder, Deployment.git_url)
            .where(
                Deployment.tenant_id == (tenant_id or ""),
                Deployment.project == project,
                Deployment.removed_at.is_(None),
            )
            .distinct()
        )
    ).all()
    return origin_from({row.builder for row in rows}, has_git=any(row.git_url for row in rows))


async def refuse_other_origins(
    session: AsyncSession, tenant_id: str | None, project: str, *, known: bool = False
) -> None:
    """409 for imported and template apps. With ``known`` also when the origin isn't on record."""
    origin = await app_origin(session, tenant_id, project)
    if origin in ("imported", "template") or (known and origin is None):
        raise DockerEngineError(message=NOT_FROM_GIT, code=409)
