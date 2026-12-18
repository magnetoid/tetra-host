"""One backup schedule per environment, kept when a database joins one."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ManagedDatabase
from app.services.db_engines import ENGINES


async def adopt_environment_schedule(session: AsyncSession, db: ManagedDatabase) -> None:
    """An environment has one backup schedule: a database added or moved in takes it from the
    others there, so the schedule shown is the one every database keeps to."""
    if not db.environment_id or not ENGINES[db.engine].supports_backup:
        return
    others = await session.scalars(
        select(ManagedDatabase)
        .where(
            ManagedDatabase.tenant_id == db.tenant_id,
            ManagedDatabase.environment_id == db.environment_id,
            ManagedDatabase.id != db.id,
            ManagedDatabase.backup_cron != "",
        )
        .order_by(ManagedDatabase.name)
    )
    source = next((o for o in others if ENGINES[o.engine].supports_backup), None)
    if source is not None:
        db.backup_cron, db.backup_keep = source.backup_cron, source.backup_keep
