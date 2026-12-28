"""`/api/v1/backups` for teams, and `/api/v1/admin/backups` for platform admins."""

from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_api_admin,
    require_platform_admin,
    require_plugin,
    require_team_manager,
)
from app.config import get_settings
from app.db import session_scope
from app.db.session import DB_SESSION
from app.models import AdminUser
from app.models.backup import MANUAL, Backup, BackupPlan, BackupStorage
from app.modules.backups import service
from app.modules.backups.nightly import start_work
from app.modules.backups.restore import BackupNotFound, Restores, WrongName
from app.modules.backups.runner import BackupRunner
from app.modules.backups.setup import confirm_recovery_key, connect_storage, new_recovery_key
from app.modules.backups.stores import BackupsNotReady
from app.services.audit import record
from app.services.backblaze import Backblaze
from app.services.docker_engine import DockerEngineError
from app.services.http import ProviderAPIError
from app.times import aware

router = APIRouter(
    prefix="/api/v1/backups", tags=["api"], dependencies=[Depends(require_plugin("backups"))]
)
admin_router = APIRouter(
    prefix="/api/v1/admin/backups", tags=["api"],
    dependencies=[Depends(require_plugin("backups", level="platform"))],
)

TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class BackupOut(BaseModel):
    id: str
    app: str
    item: str
    label: str
    kind: str
    trigger: str
    status: str
    error: str
    note: str
    size_bytes: int
    here: bool
    here_until: datetime | None
    away: bool
    away_until: datetime | None
    away_status: str
    away_error: str
    suspicious: bool
    restore_status: str
    restore_error: str
    restored_at: datetime | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, backup: Backup) -> "BackupOut":
        times = {
            name: aware(at) if (at := getattr(backup, name)) else None
            for name in ("here_until", "away_until", "restored_at", "created_at", "finished_at")
        }
        same = (
            "id", "item", "label", "kind", "trigger", "status", "error", "note", "size_bytes",
            "away_status", "away_error", "suspicious", "restore_status", "restore_error",
        )
        return cls(
            app=backup.stack, here=bool(backup.here_id), away=bool(backup.away_id), **times,
            **{name: getattr(backup, name) for name in same},
        )


class BackupPlanOut(BaseModel):
    time: str
    days_here: int
    days_away: int
    paused_apps: list[str]

    @classmethod
    def of(cls, plan: BackupPlan) -> "BackupPlanOut":
        return cls(
            time=plan.time, days_here=plan.days_here, days_away=plan.days_away,
            paused_apps=plan.paused,
        )


class BackupPlanIn(BaseModel):
    time: str = Field(pattern=TIME)
    days_here: int = Field(ge=1, le=7)
    days_away: int = Field(ge=7, le=90)
    paused_apps: list[str] = []


class BackupItemOut(BaseModel):
    key: str
    kind: str
    label: str
    last: BackupOut | None


class BackupAppOut(BaseModel):
    app: str
    name: str
    paused: bool
    items: list[BackupItemOut]


class ProjectBackupsOut(BaseModel):
    # False until a platform admin has set backups up.
    ready: bool
    has_storage: bool
    plan: BackupPlanOut
    apps: list[BackupAppOut]
    problem: str


class BackupNowIn(BaseModel):
    days_away: int | None = Field(default=None, ge=7, le=365)


class RestoreIn(BaseModel):
    # The app's name, typed.
    confirm: str


class BackupStorageOut(BaseModel):
    connected: bool
    bucket: str
    key_id: str
    protected: bool
    problem: str
    checked_at: datetime | None


class TeamBackupsOut(BaseModel):
    team: str
    last_at: datetime | None
    failed: int
    late: int
    here_bytes: int
    away_bytes: int


class MailServerBackupsOut(BaseModel):
    # Whether Mailcow is on this server. Null when Docker didn't answer.
    found: bool | None
    problem: str
    every_hours: int
    backups: list[BackupOut]

    @classmethod
    def of(cls, state: service.MailBackups) -> "MailServerBackupsOut":
        return cls(
            found=state.found, problem=state.problem, every_hours=state.every_hours,
            backups=[BackupOut.of(b) for b in state.backups],
        )


class MailServerBackupsIn(BaseModel):
    every_hours: int


class AdminBackupsOut(BaseModel):
    recovery_key_made: bool
    recovery_key_confirmed_at: datetime | None
    storage: BackupStorageOut
    teams: list[TeamBackupsOut]
    panel: list[BackupOut]
    mail: MailServerBackupsOut
    free_bytes: int
    keep_free_bytes: int


class RecoveryKeyOut(BaseModel):
    """The only answer that ever holds it."""

    key: str


class RecoveryKeyIn(BaseModel):
    key: str = Field(max_length=200)


class BackupStorageIn(BaseModel):
    bucket: str = Field(min_length=6, max_length=63, pattern=r"^[A-Za-z0-9-]+$")
    key_id: str = Field(min_length=1, max_length=100, pattern=r"^\w+$")
    secret: str = Field(min_length=1, max_length=200)
    # Another bucket, although some backups are only in the one before.
    leave_old: bool = False


class BackupDone(BaseModel):
    ok: bool = True
    message: str


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, BackupNotFound):
        return HTTPException(404, "There is no such backup or project.")
    if isinstance(exc, ValueError):
        return HTTPException(422, str(exc))
    if isinstance(exc, DockerEngineError):
        return HTTPException(int(exc.code or 502), str(exc))
    if isinstance(exc, ProviderAPIError):
        return HTTPException(int(exc.status_code or 502), str(exc))
    return HTTPException(409, str(exc))


_REFUSALS = (BackupNotFound, ValueError, DockerEngineError, ProviderAPIError, BackupsNotReady)


def _runner() -> BackupRunner:
    if not get_settings().enable_provider_actions:
        raise HTTPException(403, "Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).")
    return BackupRunner()


def _team(admin: AdminUser) -> str:
    return admin.tenant_id or ""


# ── Teams ────────────────────────────────────────────────────────────────


@router.get("", response_model=ProjectBackupsOut)
async def project_backups(
    environment_id: str, admin: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> ProjectBackupsOut:
    try:
        found = await service.of_environment(
            session, _team(admin), environment_id, BackupRunner().engine
        )
    except _REFUSALS as exc:
        raise _http(exc) from exc
    return ProjectBackupsOut(
        ready=found.ready, has_storage=found.has_storage, plan=BackupPlanOut.of(found.plan),
        problem=found.problem,
        apps=[
            BackupAppOut(
                app=app.stack, name=app.name, paused=app.paused,
                items=[
                    BackupItemOut(
                        key=i.key, kind=i.kind, label=i.label,
                        last=BackupOut.of(i.last) if i.last else None,
                    )
                    for i in app.items
                ],
            )
            for app in found.apps
        ],
    )


@router.put("/plan", response_model=BackupPlanOut)
async def set_backup_plan(
    environment_id: str, body: BackupPlanIn, admin: AdminUser = Depends(require_team_manager),
    session: AsyncSession = DB_SESSION,
) -> BackupPlanOut:
    try:
        plan = await service.set_plan(session, _team(admin), environment_id, **body.model_dump())
        where = await service.environment(session, _team(admin), environment_id)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(
        session, admin, "backup.plan", where.name,
        f"{plan.time} UTC, {plan.days_here} days here, {plan.days_away} days away",
    )
    return BackupPlanOut.of(plan)


@router.post("", response_model=list[BackupOut], status_code=202)
async def back_up_now(
    environment_id: str, body: BackupNowIn, admin: AdminUser = Depends(require_team_manager),
    session: AsyncSession = DB_SESSION,
) -> list[BackupOut]:
    runner = _runner()
    # The queue writes in a session of its own, and SQLite has one writer.
    await session.commit()
    try:
        queued = await service.start_now(
            runner, _team(admin), environment_id, days_away=body.days_away
        )
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(session, admin, "backup.start", ", ".join(sorted({b.stack for b in queued})))
    return [BackupOut.of(b) for b in queued]


@router.get("/history", response_model=list[BackupOut])
async def backup_history(
    environment_id: str, item: str = "", app: str = "",
    admin: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> list[BackupOut]:
    try:
        rows = await service.history(session, _team(admin), environment_id, item, app)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    return [BackupOut.of(b) for b in rows]


@router.post("/{backup_id}/restore", response_model=BackupOut, status_code=202)
async def restore_backup(
    backup_id: str, body: RestoreIn, admin: AdminUser = Depends(require_team_manager),
    session: AsyncSession = DB_SESSION,
) -> BackupOut:
    runner = _runner()
    await session.commit()
    try:
        backup = await Restores(runner).start(_team(admin), backup_id, body.confirm)
    except _REFUSALS as exc:
        if not isinstance(exc, BackupNotFound):
            why = "the wrong name was typed" if isinstance(exc, WrongName) else str(exc)
            # An error undoes this request's own changes.
            async with session_scope() as own:
                record(own, admin, "backup.restore_refused", backup_id, why)
        raise _http(exc) from exc
    record(
        session, admin, "backup.restore", backup.stack,
        f"{backup.label}, of {aware(backup.created_at):%Y-%m-%d %H:%M} UTC",
    )
    return BackupOut.of(backup)


# ── Platform admins ──────────────────────────────────────────────────────


@admin_router.get("", response_model=AdminBackupsOut)
async def all_backups(
    _: AdminUser = Depends(require_platform_admin), session: AsyncSession = DB_SESSION
) -> AdminBackupsOut:
    storage = await session.get(BackupStorage, 1) or BackupStorage(
        endpoint="", bucket="", key_id="", protected=False, problem=""
    )
    return AdminBackupsOut(
        recovery_key_made=await service.key_was_made(session),
        recovery_key_confirmed_at=(
            aware(storage.recovery_confirmed_at) if storage.recovery_confirmed_at else None
        ),
        storage=_storage_out(storage),
        teams=[
            TeamBackupsOut(
                team=t.name, last_at=aware(t.last_at) if t.last_at else None, failed=t.failed,
                late=t.late, here_bytes=t.here_bytes, away_bytes=t.away_bytes,
            )
            for t in await service.all_teams(session)
        ],
        panel=[BackupOut.of(b) for b in await service.of_the_panel(session)],
        mail=MailServerBackupsOut.of(await service.mail_state(session, BackupRunner().engine)),
        free_bytes=service.room_left(),
        keep_free_bytes=get_settings().backup_keep_free_gb * 1000**3,
    )


def _storage_out(storage: BackupStorage) -> BackupStorageOut:
    return BackupStorageOut(
        connected=bool(storage.bucket), bucket=storage.bucket, key_id=storage.key_id,
        protected=storage.protected, problem=storage.problem,
        checked_at=aware(storage.checked_at) if storage.checked_at else None,
    )


@admin_router.post("/recovery-key", response_model=RecoveryKeyOut)
async def make_recovery_key(
    admin: AdminUser = Depends(require_platform_admin), session: AsyncSession = DB_SESSION
) -> RecoveryKeyOut:
    try:
        key = await new_recovery_key(session)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(session, admin, "backup.recovery_key", "platform")
    return RecoveryKeyOut(key=key)


@admin_router.post("/recovery-key/confirm", response_model=BackupDone)
async def confirm_key(
    body: RecoveryKeyIn, admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
) -> BackupDone:
    if not await confirm_recovery_key(session, body.key):
        raise HTTPException(422, "That isn't the recovery key. Look at what you wrote down.")
    record(session, admin, "backup.recovery_key_confirm", "platform")
    return BackupDone(message="Backups start tonight.")


@admin_router.put("/storage", response_model=BackupStorageOut)
async def set_storage(
    body: BackupStorageIn, request: Request, admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
) -> BackupStorageOut:
    client: httpx.AsyncClient = request.app.state.http_client
    try:
        storage = await connect_storage(session, Backblaze(client), **body.model_dump())
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(session, admin, "backup.storage", body.bucket)
    return _storage_out(storage)


@admin_router.post("/panel", response_model=BackupOut, status_code=202)
async def back_up_panel(
    admin: AdminUser = Depends(require_platform_admin), session: AsyncSession = DB_SESSION
) -> BackupOut:
    runner = _runner()
    await session.commit()
    try:
        backup = await runner.enqueue_panel(MANUAL)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    start_work()
    record(session, admin, "backup.panel", "platform")
    return BackupOut.of(backup)


@admin_router.post("/mail", response_model=BackupOut, status_code=202)
async def back_up_mail(
    admin: AdminUser = Depends(require_platform_admin), session: AsyncSession = DB_SESSION
) -> BackupOut:
    runner = _runner()
    await session.commit()
    try:
        backup = await runner.enqueue_mail(MANUAL)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    start_work()
    record(session, admin, "backup.mail", "platform")
    return BackupOut.of(backup)


@admin_router.put("/mail", response_model=MailServerBackupsOut)
async def set_mail_backups(
    body: MailServerBackupsIn, admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
) -> MailServerBackupsOut:
    try:
        await service.set_mail_hours(session, body.every_hours)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(session, admin, "backup.mail_schedule", "platform", f"every {body.every_hours} hours")
    return MailServerBackupsOut.of(await service.mail_state(session, BackupRunner().engine))


@admin_router.delete("/{backup_id}", response_model=BackupDone, status_code=202)
async def delete_backup(
    backup_id: str, admin: AdminUser = Depends(require_platform_admin),
    session: AsyncSession = DB_SESSION,
) -> BackupDone:
    runner = _runner()
    await session.commit()
    try:
        backup = await service.delete_now(runner, backup_id)
    except _REFUSALS as exc:
        raise _http(exc) from exc
    record(session, admin, "backup.delete", backup.stack, backup.label)
    return BackupDone(
        message="It is being deleted. The storage keeps what was deleted for up to 30 more days."
    )
