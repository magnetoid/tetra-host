"""Installs that were cut off because the panel was killed. One that is only stopped takes back itself
what it began (`app/services/undo.py`)."""

import asyncio
import logging
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi import FastAPI
from sqlalchemy import delete, select

from app.config import get_settings
from app.db import session_scope
from app.models import ManagedDatabase, TenantResource, UnfinishedInstall
from app.models.workspace import KIND_DATABASE
from app.modules.apps.service import AppsService
from app.modules.databases.service import DatabasesService
from app.services.app_turns import being_installed
from app.services.docker_engine import DockerEngine
from app.times import aware

logger = logging.getLogger(__name__)

AGAIN_SECONDS = 60
LONG_AGO = timedelta(days=1)


async def unfinished_installs() -> set[str]:
    """Their records' ids. Asked before any can begin, these are the ones that were cut off."""
    async with session_scope() as session:
        return set(await session.scalars(select(UnfinishedInstall.record_id)))


async def take_back_unfinished(app: FastAPI, cut_off: Collection[str]) -> None:
    """Nobody was told that they run, or how to sign in to them. ``cut_off`` is what
    ``unfinished_installs`` found at the start: what began since is being installed now.

    It ends when all of them are gone, however long Docker doesn't answer. Nobody can use them until
    then: what people put into one would go with it."""
    if not cut_off or not get_settings().enable_provider_actions:
        return
    found: list[tuple[str, str, str, str]] = []  # the record's id, kind, team and stack
    async with session_scope() as session:
        rows = select(UnfinishedInstall).where(UnfinishedInstall.record_id.in_(cut_off))
        for row in (await session.scalars(rows)).all():
            if row.kind == KIND_DATABASE:
                db = await session.get(ManagedDatabase, row.record_id)
                record = db and (db.tenant_id, db.project)
            else:
                resource = await session.get(TenantResource, row.record_id)
                record = resource and (resource.tenant_id, resource.external_id)
            if not record:  # Somebody removed it by hand.
                await session.delete(row)
            elif aware(row.created_at) < datetime.now(UTC) - LONG_AGO:
                # A panel from before these marks may have run since, and let people use it.
                logger.warning("'%s' was cut off while it was installed, but long ago; it is kept", record[1])
                await session.delete(row)
            else:
                found.append((row.record_id, row.kind, *record))
    await asyncio.gather(*(_take_back(app, *one) for one in found))


async def _take_back(app: FastAPI, record_id: str, kind: str, team: str, stack: str) -> None:
    logger.warning("'%s' was cut off while it was installed; taking it back", stack)
    with being_installed(stack):
        while True:
            try:
                # The name stays taken for as long as something may be left under it.
                await DockerEngine(docker_bin=get_settings().docker_bin).remove_stack(stack, volumes=True)
                if kind == KIND_DATABASE:
                    await DatabasesService().take_back(team, record_id, stack)
                else:
                    await AppsService(SimpleNamespace(app=app)).take_back(team, stack)
                async with session_scope() as session:
                    await session.execute(
                        delete(UnfinishedInstall).where(UnfinishedInstall.record_id == record_id)
                    )
                return
            except Exception as exc:  # noqa: BLE001 — whatever it is, it isn't gone yet
                logger.warning("'%s' couldn't be taken back, it is tried again: %s", stack, exc)
            await asyncio.sleep(AGAIN_SECONDS)
