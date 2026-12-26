"""Managed databases — create, control, connect, back up and restore a tenant's databases.

A database is one compose stack on the Tetra Engine (``app/services/db_engines.py`` renders it)
on the tenant's private network (``app/services/tenant_network.py``). Backups are gzipped SQL
dumps streamed out of the container to ``DATABASE_BACKUP_DIR``; restores stream one back in.
Backups and restores run as background tasks and record their outcome on the backup row.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import Tenant, TenantResource, UnfinishedInstall
from app.models.database import (
    BACKUP_ERROR,
    BACKUP_OK,
    BACKUP_RUNNING,
    TRIGGER_BEFORE_RESTORE,
    TRIGGER_MANUAL,
    TRIGGER_SCHEDULED,
    DatabaseBackup,
    ManagedDatabase,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import KIND_DATABASE, Environment, WorkspaceApp
from app.modules.workspaces.service import WorkspaceService
from app.services import db_engines
from app.services.app_origin import app_origin
from app.services.app_turns import being_installed, is_being_installed
from app.services.backup_schedule import adopt_environment_schedule
from app.services.cron import cron_matches, is_valid_cron
from app.services.db_engines import ENGINES, EngineSpec, InvalidDatabaseSpec
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.placement import placement_environment
from app.services.plugin_settings import plugin_settings
from app.services.quota import QuotaService
from app.services.secrets import decrypt, encrypt
from app.services.tenant_network import tenant_network_name
from app.services.undo import undo

logger = logging.getLogger(__name__)

# Strong references to running backup/restore tasks (asyncio keeps only weak ones).
_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _now() -> datetime:
    return datetime.now(UTC)


def _backup_root() -> Path:
    root = Path(get_settings().database_backup_dir)
    return root if root.is_absolute() else Path.cwd() / root


def _database_dir(db: ManagedDatabase) -> Path:
    return _backup_root() / (db.tenant_id or "platform") / db.id


DEFAULT_TIME = "03:00"
DEFAULT_DAYS = 7
_DAILY = re.compile(r"^(\d{1,2}) (\d{1,2}) \* \* \*$")


@dataclass(slots=True)
class ScheduledDatabase:
    id: str
    name: str
    supports_backup: bool
    last_backup_at: datetime | None
    last_status: str


@dataclass(slots=True)
class BackupSchedule:
    """When the databases of one environment are backed up, and for how many days."""

    time: str
    days: int
    databases: list[ScheduledDatabase]


def _time_of(cron: str) -> str | None:
    """"30 1 * * *" is "01:30". Anything else isn't once a day at one time."""
    match = _DAILY.match(cron.strip())
    if not match:
        return None
    minute, hour = int(match.group(1)), int(match.group(2))
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


@dataclass(slots=True)
class DatabaseView:
    db: ManagedDatabase
    status: str
    spec: EngineSpec


async def tenant_has_databases(session: AsyncSession, tenant_id: str | None) -> bool:
    count = await session.scalar(
        select(func.count())
        .select_from(ManagedDatabase)
        .where(ManagedDatabase.tenant_id == (tenant_id or ""))
    )
    return bool(count)


class DatabasesService:
    def __init__(self, engine: DockerEngine | None = None) -> None:
        settings = get_settings()
        self.engine = engine or DockerEngine(docker_bin=settings.docker_bin)
        self.actions_enabled = settings.enable_provider_actions

    # ── helpers ───────────────────────────────────────────────────────

    def _require_actions(self) -> None:
        if not self.actions_enabled:
            raise DockerEngineError(
                message="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).", code=403
            )

    @staticmethod
    def spec_for(db: ManagedDatabase) -> EngineSpec:
        return ENGINES[db.engine]

    @staticmethod
    def credentials(db: ManagedDatabase) -> dict[str, str]:
        try:
            return json.loads(decrypt(db.secret) or "{}")
        except json.JSONDecodeError:
            return {}

    def connection(self, db: ManagedDatabase) -> dict[str, str | int]:
        spec = self.spec_for(db)
        creds = self.credentials(db)
        if not creds.get("password"):
            raise DockerEngineError(
                message="The stored credentials can't be read (was APP_SECRET rotated?).",
                code=409,
            )
        return {
            "host": db.name,
            "port": spec.port,
            "user": creds.get("user", ""),
            "database": creds.get("database", ""),
            "password": creds["password"],
            "url": db_engines.connection_url(spec, host=db.name, creds=creds),
        }

    async def get_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str
    ) -> ManagedDatabase:
        db = await session.get(ManagedDatabase, database_id)
        if db is None or db.tenant_id != (tenant_id or ""):
            raise DockerEngineError(message="Database not found.", code=404)
        return db

    async def _status_map(self) -> dict[str, str]:
        try:
            stacks = await self.engine.list_stacks()
        except DockerEngineError:
            return {}
        return {
            str(s.get("Name") or ""): str(s.get("Status") or "")
            for s in stacks
            if s.get("Name")
        }

    async def _check_quota(self, session: AsyncSession, tenant_id: str) -> None:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is not None and tenant.is_platform_scope:
            return
        limit = get_settings().max_databases_per_tenant
        count = await session.scalar(
            select(func.count())
            .select_from(ManagedDatabase)
            .where(ManagedDatabase.tenant_id == tenant_id)
        )
        if (count or 0) >= limit:
            raise DockerEngineError(
                message=f"Database limit reached ({limit}). Remove one before creating another.",
                code=402,
            )

    # ── lifecycle ─────────────────────────────────────────────────────

    async def list_for_tenant(
        self, session: AsyncSession, tenant_id: str | None
    ) -> list[DatabaseView]:
        rows = list(
            (
                await session.scalars(
                    select(ManagedDatabase)
                    .where(ManagedDatabase.tenant_id == (tenant_id or ""))
                    .order_by(ManagedDatabase.name)
                )
            ).all()
        )
        status = await self._status_map() if rows else {}
        return [self._view(row, status) for row in rows]

    async def view_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str
    ) -> DatabaseView:
        db = await self.get_for_tenant(session, tenant_id, database_id)
        return self._view(db, await self._status_map())

    async def create_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        *,
        name: str,
        engine: str,
        version: str | None = None,
        environment_id: str | None = None,
    ) -> ManagedDatabase:
        self._require_actions()
        env = await placement_environment(session, tenant_id, environment_id)
        try:
            name = db_engines.validate_name(name)
            spec, version = db_engines.resolve_engine(engine, version)
        except InvalidDatabaseSpec as exc:
            raise DockerEngineError(message=str(exc), code=422) from exc
        tenant = tenant_id or ""
        taken = await session.scalar(
            select(ManagedDatabase).where(
                ManagedDatabase.tenant_id == tenant, ManagedDatabase.name == name
            )
        )
        if taken is not None:
            raise DockerEngineError(message=f"A database named '{name}' already exists.", code=409)
        await self._check_quota(session, tenant)

        chosen = await plugin_settings(session, "databases", tenant)
        hour, minute = chosen["backup_time"].split(":")
        creds = db_engines.new_credentials(spec, name)
        database_id = str(uuid4())
        db = ManagedDatabase(
            id=database_id, tenant_id=tenant, name=name, engine=spec.key, version=version,
            # Compose project names are global on the host, so key them by id, not name.
            project=f"tdb-{database_id.replace('-', '')[:12]}",
            secret=encrypt(json.dumps(creds)),
            backup_cron=f"{int(minute)} {int(hour)} * * *" if spec.supports_backup else "",
            backup_keep=int(chosen["backup_keep"]),
            environment_id=env.id if env is not None else None,
        )
        session.add(db)
        await session.flush()
        if env is not None:
            await adopt_environment_schedule(session, db)
            await WorkspaceService(session).place(env, db.project, kind=KIND_DATABASE, name=name)

        allocation = await QuotaService(session, tenant).plan_allocation()
        network = tenant_network_name(tenant)
        compose = db_engines.compose_for_database(
            spec, version, name=name, creds=creds, network=network,
            cpu_millicores=allocation.cpu_millicores, mem_mb=allocation.mem_mb,
        )
        logger.info("creating %s database '%s' (tenant %s)", spec.key, name, tenant)
        project = db.project
        with being_installed(project):
            session.add(UnfinishedInstall(record_id=database_id, kind=KIND_DATABASE))
            # Images can take minutes to come, and nobody else can save anything while this is open.
            await session.commit()
            try:
                await self.engine.ensure_network(network, labels={"tetra.tenant": tenant or "platform"})
                await self.engine.deploy_stack(project, compose, {})
                try:
                    # Saved at once: until then a restart would take the database back.
                    await session.execute(
                        delete(UnfinishedInstall).where(UnfinishedInstall.record_id == database_id)
                    )
                    await session.commit()
                except BaseException:
                    # What is open here would keep the undoing from saving.
                    await session.rollback()
                    raise
            except BaseException:  # Also that the request was cancelled.
                logger.exception("database '%s' failed to start; removing it", name)
                await undo(self.take_back(tenant, database_id, project))
                raise
        return db

    async def take_back(self, tenant_id: str, database_id: str, project: str) -> None:
        """A database that never ran, off the server and off the records."""
        try:
            await self.engine.remove_stack(project, volumes=True)
        except DockerEngineError as exc:
            logger.warning("database %s didn't start and wasn't cleared: %s", project, exc)
        async with session_scope() as session:
            await session.execute(delete(ManagedDatabase).where(ManagedDatabase.id == database_id))
            await session.execute(
                delete(UnfinishedInstall).where(UnfinishedInstall.record_id == database_id)
            )
            await session.execute(
                delete(WorkspaceApp).where(
                    WorkspaceApp.tenant_id == tenant_id, WorkspaceApp.external_id == project
                )
            )

    @staticmethod
    def _refuse_while_starting(db: ManagedDatabase) -> None:
        if is_being_installed(db.project):
            raise DockerEngineError(
                message=f"'{db.name}' is still starting. Try again when it runs.", code=409
            )

    def _view(self, db: ManagedDatabase, stacks: dict[str, str]) -> DatabaseView:
        status = "starting" if is_being_installed(db.project) else stacks.get(db.project, "unknown")
        return DatabaseView(db=db, status=status, spec=self.spec_for(db))

    async def control_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str, action: str
    ) -> ManagedDatabase:
        self._require_actions()
        db = await self.get_for_tenant(session, tenant_id, database_id)
        self._refuse_while_starting(db)
        if action == "start":
            await self.engine.start_stack(db.project)
        elif action == "stop":
            await self.engine.stop_stack(db.project)
        elif action == "restart":
            await self.engine.restart_stack(db.project)
        else:
            raise DockerEngineError(message=f"Unknown action '{action}'.", code=400)
        return db

    async def delete_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str
    ) -> None:
        """Remove the database, its data volume and all of its backups."""
        self._require_actions()
        db = await self.get_for_tenant(session, tenant_id, database_id)
        self._refuse_while_starting(db)
        if await self._busy(session, db.id):
            raise DockerEngineError(
                message="A backup or restore is running; try again when it finishes.", code=409
            )
        logger.info("removing database '%s' (tenant %s)", db.name, db.tenant_id)
        await self.engine.remove_stack(db.project, volumes=True)
        shutil.rmtree(_database_dir(db), ignore_errors=True)
        await session.execute(delete(DatabaseBackup).where(DatabaseBackup.database_id == db.id))
        await session.delete(db)

    async def link_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        database_id: str,
        *,
        project: str,
        key: str = "DATABASE_URL",
    ) -> None:
        """Point an env var of one of the tenant's apps at this database with a service
        reference (``${{name.url}}``), filled in at each deploy. The app and the database
        must share an environment."""
        from app.modules.deploys.service import DeploysService
        from app.modules.workspaces.references import ServiceReferenceError, ServiceReferences

        db = await self.get_for_tenant(session, tenant_id, database_id)
        key = (key or "").strip()
        if not key or not key.replace("_", "").isalnum() or key[0].isdigit():
            raise DockerEngineError(message="Env var name must be letters, digits and _.", code=422)
        owned = await session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == project,
            )
        )
        if owned is None:
            raise DockerEngineError(message="App is not assigned to this tenant.", code=403)
        # A template or imported app is never redeployed and its variables can't be changed,
        # so the reference would do nothing except tie it to its environment.
        origin = await app_origin(session, tenant_id, project)
        if origin in ("template", "imported"):
            came = "came from a template" if origin == "template" else "was imported"
            raise DockerEngineError(
                message=f"Only an app deployed from Git can be connected: {project} {came}.", code=422
            )
        reference = f"${{{{{db.name}.url}}}}"
        try:
            await ServiceReferences(session).check(tenant_id, project, reference)
        except ServiceReferenceError as exc:
            raise DockerEngineError(
                message=f"'{db.name}' and '{project}' are in different environments. Move one "
                "of them so they share an environment, then link again.",
                code=409,
            ) from exc
        await DeploysService(None).set_env_for_tenant(
            session, tenant_id, project, key=key, value=reference
        )

    async def update_backup_schedule(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        database_id: str,
        *,
        cron: str | None = None,
        keep: int | None = None,
    ) -> ManagedDatabase:
        db = await self.get_for_tenant(session, tenant_id, database_id)
        if cron is not None:
            cron = cron.strip()
            if cron and not self.spec_for(db).supports_backup:
                raise DockerEngineError(
                    message=f"{self.spec_for(db).label} backups are not supported yet.", code=422
                )
            if cron and not is_valid_cron(cron):
                raise DockerEngineError(message=f"'{cron}' is not a valid cron expression.", code=422)
            db.backup_cron = cron
        if keep is not None:
            if not 1 <= keep <= 90:
                raise DockerEngineError(message="Keep between 1 and 90 backups.", code=422)
            db.backup_keep = keep
        return db

    # ── one schedule for an environment ─────────────────────────────

    async def _environment(
        self, session: AsyncSession, tenant_id: str | None, environment_id: str
    ) -> Environment:
        env = await session.scalar(
            select(Environment).where(
                Environment.id == environment_id, Environment.tenant_id == (tenant_id or "")
            )
        )
        if env is None:
            raise DockerEngineError(message="Environment not found.", code=404)
        return env

    async def _in_environment(
        self, session: AsyncSession, tenant_id: str | None, environment_id: str
    ) -> list[ManagedDatabase]:
        return list(
            await session.scalars(
                select(ManagedDatabase)
                .where(
                    ManagedDatabase.tenant_id == tenant_id,
                    ManagedDatabase.environment_id == environment_id,
                )
                .order_by(ManagedDatabase.name)
            )
        )

    async def schedule_for_environment(
        self, session: AsyncSession, tenant_id: str | None, environment_id: str
    ) -> BackupSchedule:
        await self._environment(session, tenant_id, environment_id)
        dbs = await self._in_environment(session, tenant_id, environment_id)
        backed_up = [d for d in dbs if self.spec_for(d).supports_backup]
        first = next((d for d in backed_up if _time_of(d.backup_cron)), None)
        listed = []
        for db in dbs:
            last = await session.scalar(
                select(DatabaseBackup)
                .where(DatabaseBackup.database_id == db.id)
                .order_by(DatabaseBackup.created_at.desc())
                .limit(1)
            )
            listed.append(
                ScheduledDatabase(
                    id=db.id, name=db.name, supports_backup=self.spec_for(db).supports_backup,
                    last_backup_at=last.created_at if last else None,
                    last_status=last.status if last else "",
                )
            )
        return BackupSchedule(
            time=_time_of(first.backup_cron) if first else DEFAULT_TIME,
            days=first.backup_keep if first else DEFAULT_DAYS,
            databases=listed,
        )

    async def set_schedule_for_environment(
        self, session: AsyncSession, tenant_id: str | None, environment_id: str,
        *, time: str | None = None, days: int | None = None,
    ) -> tuple[Environment, BackupSchedule]:
        """Every database there that can be backed up: once a day at ``time``, kept ``days``.
        Either can be left out to keep what is set now."""
        env = await self._environment(session, tenant_id, environment_id)
        now = await self.schedule_for_environment(session, tenant_id, environment_id)
        time, days = time or now.time, days if days is not None else now.days
        if not 1 <= days <= 90:
            raise DockerEngineError(message="Keep backups for 1 to 90 days.", code=422)
        if not any(db.supports_backup for db in now.databases):
            raise DockerEngineError(message="There is no database here to back up yet.", code=409)
        hour, _, minute = time.partition(":")
        for db in await self._in_environment(session, tenant_id, environment_id):
            if self.spec_for(db).supports_backup:
                db.backup_cron = f"{int(minute)} {int(hour)} * * *"
                db.backup_keep = days
        await session.flush()
        return env, await self.schedule_for_environment(session, tenant_id, environment_id)

    # ── backups ───────────────────────────────────────────────────────

    @staticmethod
    async def _busy(session: AsyncSession, database_id: str) -> bool:
        running = await session.scalar(
            select(func.count())
            .select_from(DatabaseBackup)
            .where(
                DatabaseBackup.database_id == database_id,
                (DatabaseBackup.status == BACKUP_RUNNING)
                | (DatabaseBackup.restore_status == BACKUP_RUNNING),
            )
        )
        return bool(running)

    async def list_backups_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str
    ) -> list[DatabaseBackup]:
        db = await self.get_for_tenant(session, tenant_id, database_id)
        return list(
            (
                await session.scalars(
                    select(DatabaseBackup)
                    .where(DatabaseBackup.database_id == db.id)
                    .order_by(DatabaseBackup.created_at.desc())
                )
            ).all()
        )

    async def start_backup(
        self, tenant_id: str | None, database_id: str, *, trigger: str = TRIGGER_MANUAL
    ) -> DatabaseBackup:
        """Record a running backup and start the dump in the background."""
        self._require_actions()
        async with session_scope() as session:
            db = await self.get_for_tenant(session, tenant_id, database_id)
            if not self.spec_for(db).supports_backup:
                raise DockerEngineError(
                    message=f"{self.spec_for(db).label} backups are not supported yet.", code=422
                )
            self._refuse_while_starting(db)
            if await self._busy(session, db.id):
                raise DockerEngineError(
                    message="A backup or restore is already running for this database.", code=409
                )
            backup = await self._new_backup(session, db, trigger)
        _spawn(self._run_backup(backup.id))
        return backup

    @staticmethod
    async def _new_backup(
        session: AsyncSession, db: ManagedDatabase, trigger: str
    ) -> DatabaseBackup:
        backup = DatabaseBackup(database_id=db.id, tenant_id=db.tenant_id, trigger=trigger)
        session.add(backup)
        await session.flush()
        stamp = _now().strftime("%Y%m%dT%H%M%SZ")
        backup.filename = f"{db.tenant_id or 'platform'}/{db.id}/{stamp}-{backup.id[:8]}.sql.gz"
        return backup

    async def _run_backup(self, backup_id: str) -> str:
        """Returns what went wrong, or nothing."""
        async with session_scope() as session:
            backup = await session.get(DatabaseBackup, backup_id)
            db = await session.get(ManagedDatabase, backup.database_id) if backup else None
            if backup is None or db is None:
                return "The backup is gone."
            project, spec = db.project, self.spec_for(db)
            path = _backup_root() / backup.filename
            scheduled = backup.trigger == TRIGGER_SCHEDULED
        status, error, size = BACKUP_OK, "", 0
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            await self.engine.exec_to_gzip(
                project, db_engines.SERVICE, db_engines.dump_script(spec), str(path)
            )
            size = path.stat().st_size
            logger.info("backup %s written (%d bytes)", backup_id, size)
        except asyncio.CancelledError:
            path.unlink(missing_ok=True)
            status, error = BACKUP_ERROR, "Interrupted (the panel restarted)."
            await self._finish_backup(backup_id, status, error, size)
            raise
        except Exception as exc:  # noqa: BLE001 — record every failure on the row
            logger.warning("backup %s failed: %s", backup_id, exc)
            path.unlink(missing_ok=True)
            status, error = BACKUP_ERROR, str(exc)[:500]
        await self._finish_backup(backup_id, status, error, size)
        # Only a scheduled one takes the place of an older one. The one before a restore would
        # otherwise delete what is about to be restored.
        if scheduled and status == BACKUP_OK:
            await self._prune(backup_id)
        return error

    async def _finish_backup(self, backup_id: str, status: str, error: str, size: int) -> None:
        async with session_scope() as session:
            backup = await session.get(DatabaseBackup, backup_id)
            if backup is not None:
                backup.status, backup.error, backup.size_bytes = status, error, size
                backup.finished_at = _now()

    async def _prune(self, backup_id: str) -> None:
        """Keep the newest ``backup_keep`` scheduled backups; the others are left alone."""
        async with session_scope() as session:
            backup = await session.get(DatabaseBackup, backup_id)
            db = await session.get(ManagedDatabase, backup.database_id) if backup else None
            if db is None:
                return
            scheduled = list(
                (
                    await session.scalars(
                        select(DatabaseBackup)
                        .where(
                            DatabaseBackup.database_id == db.id,
                            DatabaseBackup.trigger == TRIGGER_SCHEDULED,
                            DatabaseBackup.status == BACKUP_OK,
                            DatabaseBackup.restore_status != BACKUP_RUNNING,
                        )
                        .order_by(DatabaseBackup.created_at.desc())
                    )
                ).all()
            )
            for old in scheduled[db.backup_keep:]:
                (_backup_root() / old.filename).unlink(missing_ok=True)
                await session.delete(old)

    async def delete_backup_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, database_id: str, backup_id: str
    ) -> None:
        backup = await self._backup(session, tenant_id, database_id, backup_id)
        if BACKUP_RUNNING in (backup.status, backup.restore_status):
            raise DockerEngineError(message="This backup is in use; try again shortly.", code=409)
        if backup.filename:
            (_backup_root() / backup.filename).unlink(missing_ok=True)
        await session.delete(backup)

    async def _backup(
        self, session: AsyncSession, tenant_id: str | None, database_id: str, backup_id: str
    ) -> DatabaseBackup:
        db = await self.get_for_tenant(session, tenant_id, database_id)
        backup = await session.get(DatabaseBackup, backup_id)
        if backup is None or backup.database_id != db.id:
            raise DockerEngineError(message="Backup not found.", code=404)
        return backup

    async def start_restore(
        self, tenant_id: str | None, database_id: str, backup_id: str
    ) -> DatabaseBackup:
        """Replace the database's contents with a backup, in the background. What is there now is
        backed up first."""
        self._require_actions()
        async with session_scope() as session:
            backup = await self._backup(session, tenant_id, database_id, backup_id)
            if backup.status != BACKUP_OK:
                raise DockerEngineError(message="Only a finished backup can be restored.", code=409)
            if not (_backup_root() / backup.filename).is_file():
                raise DockerEngineError(message="The backup file is missing on the host.", code=410)
            if await self._busy(session, database_id):
                raise DockerEngineError(
                    message="A backup or restore is already running for this database.", code=409
                )
            backup.restore_status, backup.restore_error = BACKUP_RUNNING, ""
            db = await session.get(ManagedDatabase, backup.database_id)
            before = await self._new_backup(session, db, TRIGGER_BEFORE_RESTORE)
        _spawn(self._run_restore(backup_id, before.id))
        return backup

    async def _run_restore(self, backup_id: str, before_id: str) -> None:
        async with session_scope() as session:
            backup = await session.get(DatabaseBackup, backup_id)
            db = await session.get(ManagedDatabase, backup.database_id) if backup else None
            if backup is None or db is None:
                return
            project, spec = db.project, self.spec_for(db)
            path = _backup_root() / backup.filename
        status, error = BACKUP_OK, ""
        prepared = path.with_name("restore.gz")
        try:
            if failed := await self._run_backup(before_id):
                raise DockerEngineError(
                    f"The backup before the restore failed, so nothing was changed: {failed}"
                )
            await asyncio.to_thread(db_engines.write_restore, spec, path, prepared)
            await self.engine.exec_from_gzip(
                project, db_engines.SERVICE, db_engines.restore_script(spec), str(prepared)
            )
            logger.info("restore from backup %s finished", backup_id)
        except asyncio.CancelledError:
            status, error = BACKUP_ERROR, "Interrupted (the panel restarted); check the data."
            await self._finish_restore(backup_id, status, error)
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("restore from backup %s failed: %s", backup_id, exc)
            status, error = BACKUP_ERROR, str(exc)[:500]
        finally:
            prepared.unlink(missing_ok=True)
        await self._finish_restore(backup_id, status, error)

    async def _finish_restore(self, backup_id: str, status: str, error: str) -> None:
        async with session_scope() as session:
            backup = await session.get(DatabaseBackup, backup_id)
            if backup is not None:
                backup.restore_status, backup.restore_error = status, error
                backup.restored_at = _now()


async def run_scheduled_backups(*minutes: datetime) -> int:
    """Start a backup, once, for every database whose schedule matches one of ``minutes``. Returns
    how many."""
    async with session_scope() as session:
        due = [
            (db.tenant_id, db.id)
            for db in (await session.scalars(select(ManagedDatabase))).all()
            if db.backup_cron and ENGINES[db.engine].supports_backup
            and any(cron_matches(db.backup_cron, minute) for minute in minutes)
        ]
    service = DatabasesService()
    started = 0
    for tenant_id, database_id in due:
        try:
            await service.start_backup(tenant_id, database_id, trigger=TRIGGER_SCHEDULED)
            started += 1
        except Exception as exc:  # noqa: BLE001 — the other databases still get theirs
            logger.warning("scheduled backup of database %s skipped: %s", database_id, exc)
    return started


async def mark_interrupted_operations() -> None:
    """On startup, close backups and restores a previous process left running."""
    async with session_scope() as session:
        for backup in (
            await session.scalars(
                select(DatabaseBackup).where(
                    (DatabaseBackup.status == BACKUP_RUNNING)
                    | (DatabaseBackup.restore_status == BACKUP_RUNNING)
                )
            )
        ).all():
            if backup.status == BACKUP_RUNNING:
                backup.status, backup.error = BACKUP_ERROR, "Interrupted (the panel restarted)."
                backup.finished_at = _now()
            if backup.restore_status == BACKUP_RUNNING:
                backup.restore_status = BACKUP_ERROR
                backup.restore_error = "Interrupted (the panel restarted); check the data."
