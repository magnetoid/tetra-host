"""Places on a project's map, which go when their environment goes."""

from collections.abc import Iterable

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MapPlace


async def forget_places(session: AsyncSession, environment_ids: Iterable[str]) -> None:
    await session.execute(delete(MapPlace).where(MapPlace.environment_id.in_(list(environment_ids))))
