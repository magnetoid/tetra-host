"""Installs that were cut off because the panel was killed. One that is only stopped takes back itself
what it began (`app/services/undo.py`)."""

import logging
from contextlib import ExitStack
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
from app.services.docker_engine import DockerEngine, DockerEngineError

logger = logging.getLogger(__name__)


async def take_back_unfinished(app: FastAPI) -> None:
    """Nobody was told that they run, or how to sign in to them. Call it before any new one can end."""
    settings = get_settings()
    if not settings.enable_provider_actions:
        return
    found: list[tuple[str, str, str, str]] = []  # the record's id, kind, team and stack
    async with session_scope() as session:
        for row in (await session.scalars(select(UnfinishedInstall))).all():
            if row.kind == KIND_DATABASE:
                db = await session.get(ManagedDatabase, row.record_id)
                record = db and (db.tenant_id, db.project)
            else:
                resource = await session.get(TenantResource, row.record_id)
                record = resource and (resource.tenant_id, resource.external_id)
            if record:
                found.append((row.record_id, row.kind, *record))
            else:  # Somebody removed it by hand.
                await session.delete(row)
    engine = DockerEngine(docker_bin=settings.docker_bin)
    with ExitStack() as turns:
        for *_, stack in found:
            turns.enter_context(being_installed(stack))
        for record_id, kind, team, stack in found:
            logger.warning("'%s' was cut off while it was installed; taking it back", stack)
            try:
                # The name stays taken for as long as something may be left under it.
                await engine.remove_stack(stack, volumes=True)
                if kind == KIND_DATABASE:
                    await DatabasesService().take_back(team, record_id, stack)
                else:
                    await AppsService(SimpleNamespace(app=app)).take_back(team, stack)
                async with session_scope() as session:
                    await session.execute(
                        delete(UnfinishedInstall).where(UnfinishedInstall.record_id == record_id)
                    )
            except DockerEngineError as exc:
                logger.warning("'%s' couldn't be taken back, the next start tries again: %s", stack, exc)
