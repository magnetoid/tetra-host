"""Putting a backup back in the place of what is there.

The present state is backed up first. If anything fails after that, it is put back, so a restore
either works or changes nothing.
"""

import asyncio
import logging
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, WorkspaceApp
from app.models.backup import BEFORE_RESTORE, ERROR, FILES, MAIL, OK, PANEL, RUNNING, Backup
from app.models.deployment import STATUS_BUILDING, STATUS_QUEUED
from app.models.workspace import KIND_APP
from app.modules.backups.items import BackupItem
from app.modules.backups.runner import (
    DUMP,
    GB,
    PROBLEMS,
    BackupRunner,
    plan_of,
    words,
    work_folder,
)
from app.modules.backups.stores import BackupsNotReady, ones_turn, stores_of
from app.services.app_turns import being_restored
from app.services.docker_engine import Mount
from app.services.refusals import Refused
from app.services.restic import TARGET, Repo
from app.services.stack_names import stack_owner

logger = logging.getLogger("tetra.backups")

_tasks: set[asyncio.Task] = set()
# Those of this process, which weren't cut off by a restart.
_going: set[str] = set()
# Since when those that were cut off can't go back, and how long that is tried again. Other
# backups wait meanwhile, so it isn't tried for ever.
_stuck: dict[str, datetime] = {}
_PATIENCE = timedelta(hours=1)
# A restore may use more of the disk than a backup, but never all of it.
KEEP_FREE_GB = 5


class BackupNotFound(Refused):
    """It doesn't exist, or is another team's. Nobody learns which."""

    def __init__(self) -> None:
        super().__init__("There is no such backup or project.", 404)


class WrongName(Refused):
    status_code = 422


async def app_of(session: AsyncSession, backup: Backup) -> WorkspaceApp | None:
    return await session.scalar(
        select(WorkspaceApp).where(
            WorkspaceApp.tenant_id == backup.tenant_id,
            WorkspaceApp.external_id == backup.stack, WorkspaceApp.kind == KIND_APP,
        )
    )


class Restores:
    def __init__(self, runner: BackupRunner | None = None) -> None:
        self.runner = runner or BackupRunner()
        self.engine = self.runner.engine

    async def start(self, tenant_id: str, backup_id: str, confirm: str) -> Backup:
        """Check everything that can be checked, and do the rest beside the request."""
        _going.add(backup_id)
        try:
            backup = await self.accept(tenant_id, backup_id, confirm)
        except BaseException:
            _going.discard(backup_id)
            raise
        task = asyncio.get_running_loop().create_task(self.run(backup.id))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return backup

    async def accept(self, tenant_id: str, backup_id: str, confirm: str) -> Backup:
        async with session_scope() as session:
            backup = await session.get(Backup, backup_id)
            if backup is None or backup.tenant_id != tenant_id or backup.kind in {PANEL, MAIL}:
                raise BackupNotFound
            app = await app_of(session, backup)
            if app is None or not backup.environment_id:
                raise BackupsNotReady("This app was removed.")
            if confirm.strip() not in {app.name, app.external_id}:
                raise WrongName(f"Type {app.name} to restore it.")
            if backup.status != OK or not (backup.here_id or backup.away_id):
                raise BackupsNotReady("There is nothing in this backup to restore.")
            await self._check_free(session, backup, app.name)
        await self.runner.item_of(backup)
        # Nobody else may have started one while Docker was asked.
        async with session_scope() as session:
            await self._check_free(session, backup, app.name)
            backup = await session.get(Backup, backup_id)
            backup.restore_status, backup.restore_error = RUNNING, ""
            backup.restore_before_id, backup.restored_at = "", None
        return backup

    @staticmethod
    async def _check_free(session: AsyncSession, backup: Backup, name: str) -> None:
        if await session.scalar(
            select(Backup.id).where(Backup.stack == backup.stack, Backup.restore_status == RUNNING)
            .limit(1)
        ):
            raise BackupsNotReady(f"{name} is being restored already.")
        if await session.scalar(
            select(Deployment.id).where(
                Deployment.tenant_id == backup.tenant_id, Deployment.project == backup.stack,
                Deployment.status.in_([STATUS_QUEUED, STATUS_BUILDING]),
            ).limit(1)
        ):
            raise BackupsNotReady(f"{name} is being deployed. Restore it when that is done.")

    async def run(self, backup_id: str) -> None:
        try:
            await self._run(backup_id)
        finally:
            _going.discard(backup_id)

    async def _run(self, backup_id: str) -> None:
        before = None
        async with ones_turn():
            async with session_scope() as session:
                backup = await session.get(Backup, backup_id)
                if backup is None:
                    return
                app = await app_of(session, backup)
                name = app.name if app else backup.stack
            try:
                async with being_restored(backup.stack):
                    before = await self._replace(backup, name)
            except Exception as exc:  # noqa: BLE001 — people must hear of it, whatever it was
                logger.exception("restore of %s failed", backup.stack)
                await self.runner.save(backup_id, restore_status=ERROR, restore_error=words(exc))
            if before is not None and before.here_id and (await stores_of(before.tenant_id)).away:
                await self.runner.copy_away(before)

    async def _replace(self, backup: Backup, name: str) -> Backup | None:
        """Answers with the backup of the state before."""
        item = await self.runner.item_of(backup)
        running = await self._running(backup.stack)
        started = item.database is not None and item.service not in running
        if started:  # One that is stopped can't say what it holds.
            await self.engine.start_stack(backup.stack, [item.service])
        async with session_scope() as session:
            plan = await plan_of(session, backup.tenant_id, backup.environment_id)
            before = self.runner.new_backup(plan, backup.stack, item, BEFORE_RESTORE)
            before.status = RUNNING
            session.add(before)
        before = await self.runner.make(before, copy=False)
        if before.status != OK:
            why = f"{name} couldn't be backed up first, so nothing was changed. {before.error}"
        else:
            why = self._no_room(backup, before)
        if why:
            if started:
                await self.engine.stop_services(backup.stack, [item.service])
            await self._failed(backup, why)
            return before if before.status == OK else None
        await self.runner.save(backup.id, restore_before_id=before.id)
        try:
            await self._put(backup, item, running)
        except PROBLEMS as exc:
            logger.warning("restore of %s failed, going back: %s", backup.stack, exc)
            await self._go_back(backup, before, name, running, words(exc))
            return before
        await self.runner.save(
            backup.id, restore_status=OK, restore_error="", restored_at=self.runner.now()
        )
        return before

    def _no_room(self, backup: Backup, before: Backup) -> str:
        """What the disk needs: how much more the backup holds than what is there now, and for a
        database also the file that it is read from."""
        needed = max(backup.size_bytes - before.size_bytes, 0)
        needed += backup.size_bytes if backup.kind != FILES else 0
        keep = min(KEEP_FREE_GB, get_settings().backup_keep_free_gb) * GB
        missing = needed - (self.runner.free() - keep)
        if not needed or missing <= 0:
            return ""
        return f"Not enough space, so nothing was changed: {-(-missing // GB)} GB more is needed."

    async def _go_back(
        self, backup: Backup, before: Backup, name: str, running: list[str] | None, why: str,
        *, again: bool = False,
    ) -> None:
        """``again``: what may pass is raised, because somebody tries again."""
        try:
            await self._put(before, await self.runner.item_of(before), running)
        except PROBLEMS as exc:
            if again and not isinstance(exc, BackupsNotReady):
                raise
            logger.error("%s couldn't go back to before its restore: %s", backup.stack, exc)
            at = before.created_at.strftime("%d %B, %H:%M")
            said = (
                f"The restore failed, and so did going back. {name} may be stopped. "
                f"Restore its backup of {at} UTC. {words(exc)}"
            )
        else:
            said = f"The restore failed. {name} is as it was. {why}"
        await self._failed(backup, said)

    async def _failed(self, backup: Backup, said: str) -> None:
        await self.runner.save(backup.id, restore_status=ERROR, restore_error=said[:500])

    async def _running(self, stack: str) -> list[str]:
        """The services to start again. One that has done its work, such as a migration, isn't."""
        return sorted({
            str(((c.get("Config") or {}).get("Labels") or {}).get("com.docker.compose.service") or "")
            for c in await self.engine.inspect_stack(stack)
            if (c.get("State") or {}).get("Running")
        } - {""})

    async def _put(self, backup: Backup, item: BackupItem, running: list[str] | None) -> None:
        """Make the item what the backup holds. ``running`` is None when nobody knows any more
        what ran, and then all of it is started. Otherwise what didn't run doesn't afterwards."""
        stores = await stores_of(backup.tenant_id)
        repo, snapshot = stores.here, backup.here_id
        if not snapshot:
            if stores.away is None:
                raise BackupsNotReady("This backup is only at the storage, which isn't connected.")
            repo, snapshot = stores.away, backup.away_id
        if item.database is None:
            await self.engine.stop_stack(backup.stack)
            if not backup.size_bytes:  # From an empty backup restic removes nothing.
                await self.runner.restic.empty(Mount(item.volume, TARGET))
            await self.runner.restic.restore(repo, snapshot, Mount(item.volume, TARGET))
        else:
            await self._load(backup, item, repo, snapshot, running)
        if running is None or running:
            await self.engine.start_stack(backup.stack, running)
        if item.database is not None and running is not None and item.service not in running:
            await self.engine.stop_services(backup.stack, [item.service])

    async def _load(
        self, backup: Backup, item: BackupItem, repo: Repo, snapshot: str,
        running: Iterable[str] | None,
    ) -> None:
        # Fetched before the app stops, so that it is offline for less long.
        async with work_folder(f"{backup.id}-restore") as folder:
            await self.runner.restic.restore(repo, snapshot, Mount(str(folder), TARGET))
            dump = Path(folder) / DUMP
            if not dump.is_file():
                raise BackupsNotReady("The backup holds no database.")
            await self.engine.start_stack(backup.stack, [item.service])
            if running is None:
                running = await self._running(backup.stack)
            await self.engine.stop_services(
                backup.stack, [service for service in running if service != item.service]
            )
            await self.runner.until_ready(backup.stack, item)
            await self.engine.exec_from_file(
                backup.stack, item.service, item.database.restore_script, str(dump)
            )

    # ── After a restart of the panel ─────────────────────────────────────

    async def recover(self) -> int:
        """Restores that were cut off go back to the state before. Whoever calls it has the turn,
        and calls it again when it raises: then one of them couldn't yet."""
        async with session_scope() as session:
            cut_off = list(await session.scalars(
                select(Backup).where(Backup.restore_status == RUNNING)
            ))
        cut_off = [backup for backup in cut_off if backup.id not in _going]
        problem = None
        for backup in cut_off:
            async with session_scope() as session:
                app = await app_of(session, backup)
                before = await session.get(Backup, backup.restore_before_id or "-")
                owner = await stack_owner(session, backup.stack)
            if owner not in (None, backup.tenant_id):
                await self._failed(backup, "This app was removed.")
            elif before is None:
                await self._failed(
                    backup, "The panel restarted before anything was changed. Start the restore again."
                )
            else:
                now = self.runner.now()
                since = _stuck.setdefault(backup.id, now)
                try:
                    async with being_restored(backup.stack):
                        await self._go_back(
                            backup, before, app.name if app else backup.stack, None,
                            "The panel restarted during the restore.", again=now - since < _PATIENCE,
                        )
                except PROBLEMS as exc:
                    logger.warning("%s can't go back to before its restore yet: %s", backup.stack, exc)
                    problem = exc
                    continue
            _stuck.pop(backup.id, None)
        if problem is not None:
            raise problem
        return len(cut_off)
