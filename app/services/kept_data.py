"""The data of removed apps, and whose it is.

A volume belongs to the name of its stack. Whoever starts something under that name gets what is
in it, so the name stays taken until the data is gone.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KeptData
from app.models.deployment import utc_now


async def keep(
    session: AsyncSession, tenant_id: str | None, stack: str, environment_id: str,
    volumes: Iterable[str],
) -> KeptData:
    row = await session.scalar(select(KeptData).where(KeptData.stack == stack))
    if row is None:
        row = KeptData(stack=stack)
        session.add(row)
    row.tenant_id, row.environment_id = tenant_id or "", environment_id
    row.volumes, row.removed_at = sorted(volumes), utc_now()
    await session.flush()
    return row


async def owner(session: AsyncSession, stack: str) -> str | None:
    """The team whose data is kept under this name, or ``None``."""
    return await session.scalar(select(KeptData.tenant_id).where(KeptData.stack == stack))
