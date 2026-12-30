"""What people ask of backups: how a project stands, its schedule, and what a platform admin sees."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import Environment, Tenant, WorkspaceApp
from app.models.backup import (
    ERROR,
    MAIL,
    MAIL_EVERY_HOURS,
    OK,
    PANEL,
    RUNNING,
    WAITING,
    Backup,
    BackupPlan,
    BackupStorage,
    BackupStore,
    MailboxRestore,
    utc_now,
)
from app.modules.backups import mail
from app.modules.backups.begun import write_down
from app.modules.backups.items import items_of, stacks_in
from app.modules.backups.nightly import start_work
from app.modules.backups.restore import BackupNotFound
from app.modules.backups.runner import BackupRunner, free_space, plan_of
from app.modules.backups.stores import BackupsNotReady, ones_turn
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.refusals import Refused
from app.times import aware

NOT_SET_UP = "Backups aren't set up yet. Ask the platform's admin."
_HISTORY = 200
MAIL_HOURS = (6, 24)

_tasks: set[asyncio.Task] = set()


@dataclass(frozen=True, slots=True)
class ItemView:
    key: str
    kind: str
    label: str
    last: Backup | None


@dataclass(slots=True)
class AppView:
    stack: str
    name: str
    paused: bool
    items: list[ItemView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ProjectBackups:
    ready: bool
    has_storage: bool
    plan: BackupPlan
    apps: list[AppView]
    # Docker didn't answer: the list is what was backed up before.
    problem: str = ""


@dataclass(frozen=True, slots=True)
class TeamBackups:
    tenant_id: str
    name: str
    last_at: datetime | None
    failed: int
    late: int
    here_bytes: int
    away_bytes: int


async def standing(session: AsyncSession) -> tuple[bool, bool]:
    """Whether backups are set up, and whether they also go off the server."""
    storage = await session.get(BackupStorage, 1)
    if storage is None:
        return False, False
    return storage.recovery_confirmed_at is not None, bool(storage.bucket)


async def is_ready(session: AsyncSession) -> bool:
    return (await standing(session))[0]


async def environment(session: AsyncSession, tenant_id: str | None, environment_id: str) -> Environment:
    found = await session.get(Environment, environment_id)
    if found is None or found.tenant_id != (tenant_id or ""):
        raise BackupNotFound
    return found


async def newest_of(session: AsyncSession, tenant_id: str, stacks: list[str]) -> dict[tuple[str, str], Backup]:
    """The last backup of each item, whether it worked or not."""
    rows = await session.scalars(
        select(Backup).where(
            Backup.tenant_id == tenant_id, Backup.stack.in_(stacks), Backup.environment_id != "",
        ).order_by(Backup.created_at)
    )
    return {(b.stack, b.item): b for b in rows}


async def of_environment(
    session: AsyncSession, tenant_id: str, environment_id: str, engine: DockerEngine
) -> ProjectBackups:
    await environment(session, tenant_id, environment_id)
    stacks = await stacks_in(session, tenant_id, environment_id)
    plan = await plan_of(session, tenant_id, environment_id)
    storage = await session.get(BackupStorage, 1)
    names = dict((await session.execute(
        select(WorkspaceApp.external_id, WorkspaceApp.name).where(
            WorkspaceApp.tenant_id == tenant_id, WorkspaceApp.external_id.in_(stacks)
        )
    )).all())
    newest = await newest_of(session, tenant_id, stacks)
    apps, problem = [], ""
    for stack in stacks:
        view = AppView(stack=stack, name=names.get(stack, stack), paused=stack in plan.paused)
        try:
            view.items = [
                ItemView(i.key, i.kind, i.label, newest.get((stack, i.key)))
                for i in await items_of(engine, stack)
            ]
        except DockerEngineError:
            problem = "The server didn't answer. This is what was backed up before."
            view.items = [
                ItemView(b.item, b.kind, b.label, b) for (of, _), b in newest.items() if of == stack
            ]
        apps.append(view)
    return ProjectBackups(
        ready=storage is not None and storage.recovery_confirmed_at is not None,
        has_storage=storage is not None and bool(storage.bucket), plan=plan, apps=apps,
        problem=problem,
    )


async def set_plan(
    session: AsyncSession, tenant_id: str, environment_id: str, *, time: str, days_here: int,
    days_away: int, paused_apps: list[str],
) -> BackupPlan:
    """What exists keeps its own dates. The new ones count from the next backup on."""
    await environment(session, tenant_id, environment_id)
    known = set(await stacks_in(session, tenant_id, environment_id))
    plan = await session.get(BackupPlan, environment_id)
    # One that is in the plan already may be gone since, and that mustn't hold up a new time.
    if unknown := sorted(set(paused_apps) - known - set(plan.paused if plan else [])):
        raise Refused(f"There is no app called {unknown[0]} here.", 422)
    if plan is None:
        plan = BackupPlan.default(environment_id, tenant_id)
        session.add(plan)
    plan.time, plan.days_here, plan.days_away = time, days_here, days_away
    plan.paused = paused_apps
    await session.flush()
    return plan


async def history(
    session: AsyncSession, tenant_id: str, environment_id: str, item: str = "", app: str = ""
) -> list[Backup]:
    """The newest first, of everything in the environment, one item or one app."""
    await environment(session, tenant_id, environment_id)
    stacks = await stacks_in(session, tenant_id, environment_id)
    only = [Backup.item == item] if item else []
    if app:
        only.append(Backup.stack == app)
    return list(await session.scalars(
        select(Backup).where(
            Backup.tenant_id == tenant_id, Backup.stack.in_(stacks), Backup.environment_id != "", *only
        ).order_by(Backup.created_at.desc()).limit(_HISTORY)
    ))


async def start_now(
    runner: BackupRunner, tenant_id: str, environment_id: str, *, days_away: int | None
) -> list[Backup]:
    async with session_scope() as session:
        await environment(session, tenant_id, environment_id)
        if not await is_ready(session):
            raise BackupsNotReady(NOT_SET_UP)
    queued = await runner.enqueue(tenant_id, environment_id, "manual", days_away=days_away)
    if not queued:
        raise BackupsNotReady("There is nothing to back up here: no app has files or a database.")
    start_work()
    return queued


# ── For platform admins ──────────────────────────────────────────────────


async def all_teams(session: AsyncSession) -> list[TeamBackups]:
    """Those with something wrong first."""
    teams = dict((await session.execute(select(Tenant.id, Tenant.name))).all())
    found: dict[str, dict] = {}
    newest: dict[tuple[str, str, str], Backup] = {}
    # Only what is counted here is read: the table has a row for each item and night.
    for backup in await session.scalars(
        select(Backup).where(Backup.tenant_id.not_in(["", MAIL])).order_by(Backup.created_at)
    ):
        team = found.setdefault(backup.tenant_id, {"here": 0, "away": 0, "last": None})
        team["here"] += backup.added_bytes if backup.here_id else 0
        team["away"] += backup.added_bytes if backup.away_id else 0
        if backup.status == OK:
            team["last"] = backup.finished_at
        if backup.environment_id:
            newest[(backup.tenant_id, backup.stack, backup.item)] = backup
    views = [
        TeamBackups(
            tenant_id=tenant_id, name=teams.get(tenant_id, "A team that was removed"),
            last_at=numbers["last"], here_bytes=numbers["here"], away_bytes=numbers["away"],
            failed=sum(b.status == ERROR for k, b in newest.items() if k[0] == tenant_id),
            late=sum(b.away_status == ERROR for k, b in newest.items() if k[0] == tenant_id),
        )
        for tenant_id, numbers in found.items()
    ]
    return sorted(views, key=lambda t: (-t.failed, -t.late, t.name.lower()))


async def of_the_panel(session: AsyncSession) -> list[Backup]:
    return list(await session.scalars(
        select(Backup).where(Backup.kind == PANEL).order_by(Backup.created_at.desc()).limit(10)
    ))


@dataclass(frozen=True, slots=True)
class MailBackups:
    found: bool | None  # None: Docker didn't answer.
    problem: str
    every_hours: int
    backups: list[Backup]


async def mail_state(session: AsyncSession, engine: DockerEngine) -> MailBackups:
    found, problem = None, ""
    try:
        found = await mail.find(engine) is not None
    except BackupsNotReady as exc:
        found, problem = True, str(exc)
    except DockerEngineError:
        problem = "The server didn't answer, so it isn't known whether Mailcow is here."
    storage = await session.get(BackupStorage, 1)
    return MailBackups(
        found, problem, (storage and storage.mail_every_hours) or MAIL_EVERY_HOURS,
        await of_the_mail(session),
    )


async def mail_is_late(session: AsyncSession, now: datetime) -> bool:
    """Whether there should be a newer backup of the mail server: two didn't come."""
    storage = await session.get(BackupStorage, 1)
    hours = (storage and storage.mail_every_hours) or MAIL_EVERY_HOURS
    last = await session.scalar(
        select(Backup.created_at).where(Backup.kind == MAIL, Backup.status == OK)
        .order_by(Backup.created_at.desc()).limit(1)
    )
    return last is not None and now - aware(last) > timedelta(hours=2 * hours)


async def of_the_mail(session: AsyncSession) -> list[Backup]:
    return list(await session.scalars(
        select(Backup).where(Backup.kind == MAIL).order_by(Backup.created_at.desc())
    ))


async def set_mail_hours(session: AsyncSession, hours: int) -> BackupStorage:
    if hours not in MAIL_HOURS:
        raise Refused("Mail is backed up every 6 hours or once a day.", 422)
    storage = await session.get(BackupStorage, 1)
    if storage is None:
        storage = BackupStorage(id=1)
        session.add(storage)
    storage.mail_every_hours = hours
    await session.flush()
    return storage


async def key_was_made(session: AsyncSession) -> bool:
    return bool(await session.scalar(
        select(func.count()).select_from(BackupStore).where(BackupStore.tenant_id == "")
    ))


def room_left() -> int:
    return free_space()


async def delete_now(runner: BackupRunner, backup_id: str) -> Backup:
    """Somebody asked for their data to be erased. It is written down first, so that the hourly
    tidying finishes it if the panel stops before."""
    async with session_scope() as session:
        backup = await session.get(Backup, backup_id)
        if backup is None:
            raise BackupNotFound
        used = await session.scalar(
            select(MailboxRestore.id).where(
                MailboxRestore.backup_id == backup_id, MailboxRestore.status.in_([WAITING, RUNNING])
            ).limit(1)
        )
        if used or backup.status not in {OK, ERROR} or backup.restore_status == RUNNING:
            raise BackupsNotReady("This backup is in use. Delete it when that is done.")
        gone = utc_now() - timedelta(seconds=1)
        await session.execute(
            update(Backup).where(Backup.id == backup_id)
            .values(environment_id="", here_until=gone, away_until=gone)
        )
    task = asyncio.get_running_loop().create_task(_delete(runner, backup_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return backup


async def _delete(runner: BackupRunner, backup_id: str) -> None:
    async with session_scope() as session:
        backup = await session.get(Backup, backup_id)
    of_mail = backup is not None and backup.kind == MAIL
    if of_mail:  # Whatever a store has of it goes, also when it doesn't answer now.
        write_down(f"backup:{backup_id}", backup_id)
    for place in ("here", "away"):
        async with session_scope() as session:
            backup = await session.get(Backup, backup_id)
        if backup is not None:
            await runner.drop([backup], place)
    async with session_scope() as session:
        backup = await session.get(Backup, backup_id)
        if backup is not None and not (backup.here_id or backup.away_id):
            await session.delete(backup)
    if of_mail:
        async with ones_turn():
            await runner.forget_strays()
