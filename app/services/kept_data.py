"""The data of removed apps, and whose it is.

A volume belongs to the name of its stack. Whoever starts something under that name gets what is
in it, so the name stays taken until the data is gone.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KeptData
from app.models.deployment import utc_now
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.removals import data_is_gone

logger = logging.getLogger(__name__)


async def keep(
    session: AsyncSession, tenant_id: str | None, stack: str, environment_id: str,
    volumes: Iterable[str],
) -> KeptData:
    row = await session.scalar(select(KeptData).where(KeptData.stack == stack))
    if row is None:
        row = KeptData(stack=stack, tenant_id=tenant_id or "", volumes=[])
        session.add(row)
    elif row.tenant_id != (tenant_id or ""):
        logger.error("data of '%s' is kept for another team already", stack)
        raise DockerEngineError(message=f"The name '{stack}' is taken.", code=409)
    row.environment_id = environment_id
    row.volumes, row.removed_at = sorted({*row.volumes, *volumes}), utc_now()
    await session.flush()
    return row


async def owner(session: AsyncSession, stack: str) -> str | None:
    """The team whose data is kept under this name, or ``None``."""
    return await session.scalar(select(KeptData.tenant_id).where(KeptData.stack == stack))


async def in_environments(session: AsyncSession, environment_ids: Iterable[str]) -> list[KeptData]:
    return list(
        await session.scalars(
            select(KeptData).where(KeptData.environment_id.in_(list(environment_ids))).order_by(KeptData.stack)
        )
    )


async def delete(session: AsyncSession, engine: DockerEngine, row: KeptData) -> bool:
    """Whether all of it is gone. What stays is still listed, under the same name."""
    try:
        left = await engine.remove_volumes(row.volumes)
    except DockerEngineError as exc:
        logger.warning("couldn't see what is left of '%s': %s", row.stack, exc)
        return False
    if left:
        row.volumes = left
        return False
    await session.delete(row)
    await data_is_gone(session, row.tenant_id, row.stack)
    return True
