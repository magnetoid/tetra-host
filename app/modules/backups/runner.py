"""The queue: what waits, one backup at a time, the copies off the server, and what is dropped.

The rows of ``backups`` are the queue. No database session stays open while restic runs, because
a large copy takes hours and SQLite has one writer.
"""

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import Environment, WorkspaceApp
from app.models.backup import (
    BEFORE_RESTORE,
    ERROR,
    FILES,
    MAIL,
    MAIL_EVERY_HOURS,
    MANUAL,
    OK,
    PANEL,
    RUNNING,
    SCHEDULED,
    WAITING,
    Backup,
    BackupMailbox,
    BackupPlan,
    BackupStorage,
    BackupStore,
    MailboxRestore,
    utc_now,
)
from app.models.workspace import ENV_PREVIEW, KIND_APP
from app.modules.backups import mail, panel
from app.modules.backups.begun import begin, begun
from app.modules.backups.items import BackupItem, items_of, stacks_in
from app.modules.backups.owners import CHANGED_HANDS, Owners, owners, platform_teams
from app.modules.backups.stores import (
    BackupsNotReady,
    Stores,
    ones_turn,
    open_away,
    open_here,
    stores_of,
)
from app.services.app_databases import note_about
from app.services.app_turns import being_read, no_button_works, standing_still
from app.services.docker_engine import DockerEngine, DockerEngineError, Mount
from app.services.notifications import BACKUP_COPY_LATE, BACKUP_FAILED, NotificationService
from app.services.plugin_state import PluginStateService
from app.services.restic import CONTAINER_PREFIX, SOURCE, Repo, Restic, ResticError, Snapshot
from app.services.stack_names import stack_owner
from app.times import aware

logger = logging.getLogger("tetra.backups")

GB = 1000**3
# Below this a change in size means nothing.
_SMALL = 1_000_000
_TRY_AGAIN = timedelta(hours=1)
_DAY = timedelta(days=1)
_WEEK = timedelta(days=7)
PAUSED = "paused"
STILL = "The app stands still since its files were copied. The panel tries each minute to wake it."
CUT_OFF = "The panel restarted meanwhile."
# Before the apps, so that the newest keys and names are there too.
PANEL_TIME = "02:30"
NO_MAILCOW = "Mailcow isn't on this server."
NO_ROOM_HERE = "No copy on this server: not enough space"
DUMP = "dump.sql"
# One made by hand is kept at least this long off the server.
_BY_HAND = 30
# How long to wait for a database that starts: so many times, a second each.
_PATIENCE = 60
_MOMENT = 1.0
# How often mail is copied at once, one pass after the other, until nothing is left out.
_PASSES = 3
# An update of Mailcow removes its containers and makes them anew. So long it may take.
_MAILCOW_AWAY = timedelta(hours=1)

PROBLEMS = (DockerEngineError, ResticError, BackupsNotReady, OSError)

# Environments without anything to back up, and the time for which that was found.
_nothing_there: dict[str, datetime] = {}


class NotEnoughSpace(OSError):
    pass


def words(problem: Exception) -> str:
    return str(problem)[:500] or "It failed without saying why."


def last_time(plan: BackupPlan, now: datetime) -> datetime:
    """When a backup was last due."""
    hour, minute = (int(part) for part in plan.time.split(":"))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


def last_mail_time(every_hours: int, now: datetime) -> datetime:
    """When mail was last due: on the hour, counted from midnight UTC."""
    return now.replace(hour=now.hour - now.hour % every_hours, minute=0, second=0, microsecond=0)


def free_space() -> int:
    folder = Path(get_settings().backup_dir)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return shutil.disk_usage(folder).free


@dataclass(frozen=True, slots=True)
class Room:
    here: bool
    missing: int = 0


class BackupRunner:
    def __init__(
        self, engine: DockerEngine | None = None, restic: Restic | None = None, *,
        now: Callable[[], datetime] = utc_now, free: Callable[[], int] = free_space,
    ) -> None:
        self.engine = engine or DockerEngine(docker_bin=get_settings().docker_bin)
        self.restic = restic or Restic(self.engine)
        self.now = now
        self.free = free

    # ── What waits ───────────────────────────────────────────────────────

    async def enqueue(
        self, tenant_id: str, environment_id: str, trigger: str, *, days_away: int | None = None
    ) -> list[Backup]:
        """One backup of everything in the environment. What waits already isn't added again."""
        async with session_scope() as session:
            stacks = await stacks_in(session, tenant_id, environment_id)
        found = [(stack, item) for stack in stacks for item in await items_of(self.engine, stack)]
        async with session_scope() as session:
            plan = await plan_of(session, tenant_id, environment_id)
            waiting = {
                (b.stack, b.item): b
                for b in await session.scalars(
                    select(Backup).where(
                        Backup.tenant_id == tenant_id, Backup.environment_id == environment_id,
                        Backup.status.in_([WAITING, RUNNING]),
                    )
                )
            }
            queued = []
            for stack, item in found:
                backup = waiting.get((stack, item.key))
                if backup is None:
                    backup = self.new_backup(plan, stack, item, trigger, days_away=days_away)
                    session.add(backup)
                elif days_away:
                    until = self.now() + timedelta(days=days_away)
                    backup.away_until = max(aware(backup.away_until or until), until)
                queued.append(backup)
            await session.flush()
            return queued

    def new_backup(
        self, plan: BackupPlan, stack: str, item: BackupItem, trigger: str, *,
        days_away: int | None = None,
    ) -> Backup:
        now = self.now()
        if days_away is None:
            days_away = max(plan.days_away, _BY_HAND) if trigger == MANUAL else plan.days_away
        return Backup(
            tenant_id=plan.tenant_id, environment_id=plan.environment_id, stack=stack,
            item=item.key, kind=item.kind, label=item.label, trigger=trigger, created_at=now,
            here_until=now + timedelta(days=plan.days_here),
            away_until=now + timedelta(days=days_away),
        )

    async def run_due(self, now: datetime) -> int:
        """Queue every environment whose time has come. One that passed while the panel was off
        counts as well, once."""
        async with session_scope() as session:
            storage = await session.get(BackupStorage, 1)
            if storage is None or storage.recovery_confirmed_at is None:
                return 0
            paused = await PluginStateService(session, get_settings()).paused("backups")
            rows = await session.execute(
                select(Environment.id, Environment.tenant_id)
                .join(WorkspaceApp, WorkspaceApp.environment_id == Environment.id)
                .where(WorkspaceApp.kind == KIND_APP, Environment.kind != ENV_PREVIEW)
                .distinct()
            )
            due = []
            for environment_id, tenant_id in rows.all():
                if paused.covers(tenant_id):
                    continue
                plan = await plan_of(session, tenant_id, environment_id)
                at = last_time(plan, now)
                done = await session.scalar(
                    select(Backup.id).where(
                        Backup.environment_id == environment_id, Backup.trigger == SCHEDULED,
                        Backup.created_at >= at,
                    ).limit(1)
                )
                if done is None and _nothing_there.get(environment_id) != at:
                    due.append((tenant_id, environment_id, at))
        count = 0
        for tenant_id, environment_id, at in due:
            try:
                queued = await self.enqueue(tenant_id, environment_id, SCHEDULED)
            except DockerEngineError as exc:  # The next minute tries again.
                logger.warning("backups of environment %s couldn't start: %s", environment_id, exc)
                continue
            if not any(b.trigger == SCHEDULED for b in queued):
                _nothing_there[environment_id] = at
            count += len(queued)
        return count

    async def enqueue_panel(self, trigger: str) -> Backup:
        """The panel itself. It has no team, and doesn't ask whether the plugin is on."""
        async with session_scope() as session:
            storage = await session.get(BackupStorage, 1)
            if storage is None or storage.recovery_confirmed_at is None:
                raise BackupsNotReady("Write down the recovery key first.")
            waiting = await session.scalar(
                select(Backup).where(
                    Backup.kind == PANEL, Backup.status.in_([WAITING, RUNNING])
                ).limit(1)
            )
            if waiting is not None:
                return waiting
            item = BackupItem(key=PANEL, kind=PANEL, label="The panel", service="")
            backup = self.new_backup(BackupPlan.default("", ""), PANEL, item, trigger)
            session.add(backup)
        return backup

    async def run_due_panel(self, now: datetime) -> bool:
        at = last_time(BackupPlan(time=PANEL_TIME), now)
        async with session_scope() as session:
            done = await session.scalar(
                select(Backup.id).where(
                    Backup.kind == PANEL, Backup.trigger == SCHEDULED, Backup.created_at >= at
                ).limit(1)
            )
        if done is not None:
            return False
        try:
            await self.enqueue_panel(SCHEDULED)
        except BackupsNotReady:
            return False
        return True

    async def enqueue_mail(self, trigger: str) -> Backup:
        """The whole mail server. It belongs to no team, and doesn't ask whether the plugin is
        on. The first time the panel is backed up before it: only its database has the key."""
        async with session_scope() as session:
            storage = await session.get(BackupStorage, 1)
            if storage is None or storage.recovery_confirmed_at is None:
                raise BackupsNotReady("Write down the recovery key first.")
            waiting = await session.scalar(
                select(Backup).where(
                    Backup.kind == MAIL, Backup.status.in_([WAITING, RUNNING])
                ).limit(1)
            )
            if waiting is not None:
                return waiting
            has_store = await session.scalar(
                select(BackupStore.id).where(BackupStore.tenant_id == MAIL)
            )
        if not await self._mailcow_is_here():
            raise BackupsNotReady(NO_MAILCOW)
        if has_store is None:
            await stores_of(MAIL)
            await self.enqueue_panel(trigger)
        return await self._add_mail(trigger)

    async def _add_mail(self, trigger: str) -> Backup:
        async with session_scope() as session:
            item = BackupItem(key=MAIL, kind=MAIL, label="The mail server", service="")
            backup = self.new_backup(BackupPlan.default("", MAIL), MAIL, item, trigger)
            session.add(backup)
        return backup

    async def _mailcow_is_here(self) -> bool:
        try:
            return await mail.find(self.engine) is not None
        except BackupsNotReady:  # Something is wrong with it, and its backup says what.
            return True

    async def run_due_mail(self, now: datetime) -> bool:
        async with session_scope() as session:
            storage = await session.get(BackupStorage, 1)
            if storage is None or storage.recovery_confirmed_at is None:
                return False
            at = last_mail_time(storage.mail_every_hours or MAIL_EVERY_HOURS, now)
            done = await session.scalar(
                select(Backup.id).where(
                    Backup.kind == MAIL, Backup.trigger == SCHEDULED, Backup.created_at >= at
                ).limit(1)
            )
        if done is not None or _nothing_there.get(MAIL) == at:
            return False
        try:
            backup = await self.enqueue_mail(SCHEDULED)
        except BackupsNotReady:
            if not await self._had_mail(now):
                _nothing_there[MAIL] = at
                return False
            if now - at < _MAILCOW_AWAY:
                return False
            # It was here a few days ago, so somebody must hear of it. The backup fails and says why.
            backup = await self._add_mail(SCHEDULED)
        except DockerEngineError as exc:  # The next minute tries again.
            logger.warning("the backup of mail couldn't start: %s", exc)
            return False
        return backup.trigger == SCHEDULED

    @staticmethod
    async def _had_mail(now: datetime) -> bool:
        async with session_scope() as session:
            return bool(await session.scalar(
                select(Backup.id).where(
                    Backup.kind == MAIL, Backup.status == OK, Backup.created_at > now - _WEEK
                ).limit(1)
            ))

    # ── One backup ───────────────────────────────────────────────────────

    async def work(self) -> bool:
        """Make the backup that waited longest. False when none waits."""
        async with ones_turn():
            backup = await self._claim()
            if backup is None:
                return False
            await self.make(backup)
            return True

    async def _claim(self) -> Backup | None:
        async with session_scope() as session:
            # The panel goes first, and a database before the files of its app.
            oldest = await session.scalar(
                select(Backup.id).where(Backup.status == WAITING)
                .order_by(
                    Backup.created_at, Backup.kind != PANEL, Backup.stack, Backup.kind == FILES,
                    Backup.id,
                ).limit(1)
            )
            taken = await session.execute(
                update(Backup).where(Backup.id == oldest, Backup.status == WAITING)
                .values(status=RUNNING)
            )
            return await session.get(Backup, oldest) if taken.rowcount else None

    async def make(self, backup: Backup, *, copy: bool = True) -> Backup:
        """Back up one item, here and then away. Whoever calls it has the turn. The result is on
        the row that it answers with; only what stops the panel is raised. Without ``copy`` it is
        only made, and the copy is left to the caller."""
        try:
            stores = await stores_of(backup.tenant_id)
            made, in_store, note = await self._make(backup, stores)
        except PROBLEMS as exc:
            logger.warning("backup of %s %s failed: %s", backup.stack, backup.item, exc)
            return await self.save(
                backup.id, status=ERROR, error=words(exc), finished_at=self.now()
            )
        stands = (await self.save(backup.id)).step == PAUSED
        saved = await self.save(
            backup.id, status=OK, error=STILL if stands else "", note=note, size_bytes=made.bytes, added_bytes=made.added,
            suspicious=await self._much_smaller(backup, made.bytes), finished_at=self.now(),
            **({"here_id": made.id} if in_store is stores.here
               else {"away_id": made.id, "away_status": OK}),
        )
        if copy and in_store is stores.here and stores.away is not None:
            saved = await self.copy_away(saved)
        if backup.kind == MAIL:
            await self.forget_strays()
        return saved

    async def _make(self, backup: Backup, stores: Stores) -> tuple[Snapshot, Repo, str]:
        tags = [f"backup:{backup.id}", f"app:{backup.stack}", f"item:{backup.item}"]
        host = f"{backup.stack}/{backup.item}"
        if backup.kind == PANEL:
            async with work_folder(backup.id) as folder:
                await panel.copy_into(folder, self.engine)
                source, inside = Mount(str(folder), SOURCE, True), panel.folders_inside(SOURCE)
                size = sum([await self.restic.size(m) for m in (source, *inside)])
                store, note = await self._store_for(backup, stores, size, dumped=False)
                made = await self.restic.backup(store, source, tags, host=host, inside=inside)
                return made, store, note
        if backup.kind == MAIL:
            return await self._make_mail(backup, stores, tags, host)
        item = await self.item_of(backup)
        size = await self.restic.size(Mount(item.volume, SOURCE, True)) if item.volume else 0
        store, note = await self._store_for(backup, stores, size, dumped=item.database is not None)
        if item.database is not None:
            await self.until_ready(backup.stack, item)
            async with work_folder(backup.id) as folder:
                await self.engine.exec_to_file(
                    backup.stack, item.service, item.database.dump_script, str(folder / DUMP)
                )
                source = Mount(str(folder), SOURCE, True)
                return await self.restic.backup(store, source, tags, host=host), store, note
        source = Mount(item.volume, SOURCE, True)
        warning = note_about(await self.restic.names_in(source))
        async with self._standing_still(backup):
            made = await self.restic.backup(store, source, tags, host=host)
        return made, store, ". ".join(part for part in (note, warning) if part)

    async def _make_mail(
        self, backup: Backup, stores: Stores, tags: list[str], host: str
    ) -> tuple[Snapshot, Repo, str]:
        server = await mail.find(self.engine)
        if server is None:
            raise BackupsNotReady(NO_MAILCOW)
        await self.forget_strays()
        # What a mailbox was brought back from, if the panel was stopped before it could remove it.
        try:
            await self.engine.exec_output(server.stack, mail.DOVECOT, mail.remove_script())
        except DockerEngineError as exc:  # It takes room in this backup, and no more than that.
            logger.warning("what was left of a mailbox's restore couldn't be removed: %s", exc)
        async with work_folder(backup.id) as folder:
            await mail.copy_into(folder, self.engine, server)
            who = await mail.mailboxes(self.engine, server)
            async with session_scope() as session:
                whose = await owners(session)
            source, inside = Mount(str(folder), SOURCE, True), mail.folders_inside(server, SOURCE)
            size = sum([await self.restic.size(m, moving=True) for m in (source, *inside)])
            store, note = await self._store_for(backup, stores, size, dumped=False)
            tags = [*tags, begin(backup.id)]
            made, left_out = await self._until_whole(store, server, source, inside, tags, host)
        await self._write_down(backup.id, who, whose)
        return made, store, ". ".join(part for part in (note, _left_out(left_out)) if part)

    async def _until_whole(
        self, store: Repo, server: mail.MailServer, source: Mount, inside: list[Mount],
        tags: list[str], host: str,
    ) -> tuple[Snapshot, int]:
        """People go on reading and sorting while their mail is copied, and restic leaves out what
        gets another name at that moment, without a word. Another pass takes seconds, as only that
        is new. Answers the backup that has the most, and how many messages it is without."""
        async def one_pass() -> tuple[Snapshot, set, set]:
            made = await self.restic.backup(
                store, source, tags, host=host, inside=inside, moving=True
            )
            try:
                files = await self.restic.files_in(mail.messages_in(server, SOURCE))
                # Beside the loop: with a lot of mail this takes a second, and the panel must answer.
                there = await asyncio.to_thread(mail.messages_of, files)
                files = await self.restic.listed(store, made.id, f"{SOURCE}/vmail")
                in_it = await asyncio.to_thread(mail.messages_of, files)
            except PROBLEMS:
                await self._forget_quietly(store, made)
                raise
            return made, there, in_it

        best, has, added, left_out = None, set(), 0, 0
        for number in range(_PASSES):
            try:
                made, there, in_it = await one_pass()
            except PROBLEMS as exc:
                logger.warning("mail couldn't be copied in pass %s: %s", number + 1, exc)
                if best is not None:
                    break
                if number or not isinstance(exc, ResticError):
                    raise
                continue  # Names that change can also make restic stumble.
            added += made.added
            other = made
            if best is None or len(there - in_it) <= len(there - has):
                other, best, has = best, made, in_it
            left_out = len(there - has)
            if other is not None:
                await self._forget_quietly(store, other)
            if not left_out:
                break
        assert best is not None
        return replace(best, added=added), left_out

    async def _forget_quietly(self, store: Repo, snapshot: Snapshot) -> None:
        try:
            await self.restic.forget(store, [snapshot.id])
        except PROBLEMS as exc:
            logger.warning("a backup of mail that isn't needed is forgotten later: %s", exc)

    async def forget_strays(self) -> None:
        """What backups of mail left in the stores when the panel was stopped between two passes,
        a pass couldn't be forgotten, or one was deleted while a store didn't answer."""
        try:
            notes = begun()
            if not notes:
                return
            repos = await stores_of(MAIL)
            async with session_scope() as session:
                store = await session.scalar(select(BackupStore).where(BackupStore.tenant_id == MAIL))
                rows = {n.backup_id: await session.get(Backup, n.backup_id) for n in notes}
            later = set()
            for place in ("here", "away"):
                repo = getattr(repos, place)
                if repo is None or not getattr(store, f"ready_{place}"):
                    continue
                stray, there = [], await self.restic.snapshots(repo)
                for note in notes:
                    row = rows[note.backup_id]
                    named = getattr(row, f"{place}_id") if row else ""
                    found = [i for i, tags in there if note.tag in tags]
                    if row and row.status == OK and not named:
                        # A copy whose id wasn't written down is as good as one. It goes with its row.
                        later |= {note} if found else set()
                    else:
                        stray += [i for i in found if not (named and i.startswith(named))]
                if stray:
                    await self.restic.forget(repo, stray)
            for note in set(notes) - later:
                note.file.unlink(missing_ok=True)
        except PROBLEMS as exc:  # The next backup tries again.
            logger.warning("what a backup of mail left couldn't be forgotten: %s", exc)

    @staticmethod
    async def _write_down(backup_id: str, who: list[mail.HeldMailbox], before: Owners) -> None:
        """Who was in it, and whose they were then. The copy may have taken hours: one that
        changed hands meanwhile is brought back by nobody, so that no team gets another's mail."""
        async with session_scope() as session:
            after = await owners(session)
            await session.execute(delete(BackupMailbox).where(BackupMailbox.backup_id == backup_id))
            for held in who:
                team = after.of(held.address)
                session.add(BackupMailbox(
                    backup_id=backup_id, address=held.address,
                    domain=held.address.rpartition("@")[2],
                    tenant_id=team if team == before.of(held.address) else CHANGED_HANDS,
                    messages=held.messages, bytes=held.bytes, quota_bytes=held.quota_bytes,
                ))

    async def until_ready(self, stack: str, item: BackupItem) -> None:
        """One that has just started takes a moment. What doesn't answer in time is asked anyway,
        because its own words say best what is wrong."""
        assert item.database is not None
        for _ in range(_PATIENCE):
            if await self.engine.exec_works(stack, item.service, item.database.ready_script):
                return
            await asyncio.sleep(_MOMENT)

    async def _store_for(
        self, backup: Backup, stores: Stores, size: int, *, dumped: bool
    ) -> tuple[Repo, str]:
        room = await self._room(backup, size, dumped=dumped)
        if room.missing or (not room.here and stores.away is None):
            missing = max(-(-room.missing // GB), 1)
            raise NotEnoughSpace(f"Not enough space: {missing} GB more is needed.")
        if room.here:
            await open_here(self.restic, backup.tenant_id, stores)
            return stores.here, ""
        assert stores.away is not None
        await open_away(self.restic, backup.tenant_id, stores)
        return stores.away, NO_ROOM_HERE

    async def item_of(self, backup: Backup) -> BackupItem:
        """As the app is now. Docker would make a volume that is gone anew, and empty. The name may be
        another team's since the backup was asked for or made."""
        async with session_scope() as session:
            owner = await stack_owner(session, backup.stack)
        items = await items_of(self.engine, backup.stack) if owner == backup.tenant_id else []
        for item in items:
            if item.key == backup.item:
                return item
        raise BackupsNotReady("The app is gone, or no longer has this.")

    async def _room(self, backup: Backup, size: int, *, dumped: bool) -> Room:
        """Whether the store here may grow by this backup. Of one that is here already, only
        what changed is added."""
        before = await self._newest(backup, Backup.here_id != "")
        grows = size if before is None else max(size - before.size_bytes, size // 10)
        left = self.free() - get_settings().backup_keep_free_gb * GB
        if dumped:
            # A dump is written to the disk first, wherever it goes then.
            if left < size:
                return Room(here=False, missing=size - left)
            left -= size
        if left >= grows:
            return Room(here=True)
        async with session_scope() as session:
            storage = await session.get(BackupStorage, 1)
        elsewhere = storage is not None and bool(storage.bucket)
        return Room(here=False, missing=0 if elsewhere else grows - left)

    async def _newest(self, backup: Backup, *more) -> Backup | None:
        async with session_scope() as session:
            return await session.scalar(
                select(Backup).where(
                    Backup.tenant_id == backup.tenant_id, Backup.stack == backup.stack,
                    Backup.item == backup.item, Backup.status == OK, Backup.id != backup.id,
                    # Not of an app of the same name that was removed with its data.
                    (Backup.environment_id != "") == bool(backup.environment_id), *more,
                ).order_by(Backup.created_at.desc()).limit(1)
            )

    async def _much_smaller(self, backup: Backup, size: int) -> bool:
        before = await self._newest(backup)
        return before is not None and before.size_bytes > _SMALL and size * 2 < before.size_bytes

    @asynccontextmanager
    async def _standing_still(self, backup: Backup) -> AsyncIterator[None]:
        async with session_scope() as session:
            plan = await plan_of(session, backup.tenant_id, backup.environment_id)
        if backup.stack not in plan.paused:
            yield
            return
        async with standing_still(backup.stack):
            with being_read(backup.stack):
                # The second half of a restart would wake it.
                await no_button_works(backup.stack)
                # Written down first: after a restart of the panel the app must go on.
                await self.save(backup.id, step=PAUSED)
                try:
                    await self.engine.pause_stack(backup.stack)
                    yield
                finally:
                    if await self._unpause(backup.stack):
                        await self.save(backup.id, step="")

    async def go_on(self, stack: str) -> bool:
        """Not while a deployment copies the app's files."""
        async with standing_still(stack):
            return await self._unpause(stack)

    async def _unpause(self, stack: str) -> bool:
        try:
            await self.engine.unpause_stack(stack)
        except DockerEngineError as exc:
            if "not paused" not in str(exc):
                logger.error("%s couldn't go on after its backup: %s", stack, exc)
                return False
        return True

    async def wake(self) -> None:
        """Apps that stood still for their backup and didn't go on."""
        async with session_scope() as session:
            asleep = list(await session.scalars(
                select(Backup).where(Backup.step == PAUSED, Backup.status != RUNNING)
            ))
        for backup in asleep:
            if await self.go_on(backup.stack):
                error = "" if backup.error == STILL else backup.error
                await self.save(backup.id, step="", error=error)

    # ── The copy off the server ──────────────────────────────────────────

    async def copy_away(self, backup: Backup) -> Backup:
        """What fails here is tried again each hour. The backup on this server is good anyway."""
        await self.save(backup.id, away_status=RUNNING, away_tried_at=self.now())
        try:
            stores = await stores_of(backup.tenant_id)
            if stores.away is None:
                return await self.save(backup.id, away_status="")
            await open_away(self.restic, backup.tenant_id, stores)
            made = await self.restic.copy(
                stores.here, stores.away, backup.here_id, f"backup:{backup.id}"
            )
        except PROBLEMS as exc:
            logger.warning("copy of backup %s failed: %s", backup.id, exc)
            return await self.save(backup.id, away_status=ERROR, away_error=words(exc))
        return await self.save(backup.id, away_status=OK, away_error="", away_id=made)

    async def retry_away(self, now: datetime) -> int:
        async with session_scope() as session:
            late = list(await session.scalars(
                select(Backup).where(
                    Backup.status == OK, Backup.away_status == ERROR, Backup.here_id != "",
                    Backup.away_until > now, Backup.away_tried_at <= now - _TRY_AGAIN,
                ).order_by(Backup.created_at)
            ))
        for backup in late:
            async with ones_turn():
                await self.copy_away(backup)
        return len(late)

    # ── What goes ────────────────────────────────────────────────────────

    async def drop_old(self, now: datetime) -> int:
        """In each place what is over its date there. The newest good one of an item stays as
        long as its app does, and so does one that is being restored."""
        dropped = 0
        for place in ("here", "away"):
            held, until = getattr(Backup, f"{place}_id"), getattr(Backup, f"{place}_until")
            async with session_scope() as session:
                over = list(await session.scalars(
                    select(Backup).where(
                        held != "", until <= now, Backup.status == OK,
                        Backup.restore_status != RUNNING, Backup.away_status != RUNNING,
                    )
                ))
                apps = set(await session.scalars(select(WorkspaceApp.external_id)))
                spared = await _spared(session)
            old = []
            for backup in over:
                newest = await self._newest(backup, held != "", Backup.created_at > backup.created_at)
                there = backup.tenant_id in {"", MAIL} or (backup.environment_id and backup.stack in apps)
                if (newest is not None or not there) and backup.id not in spared:
                    old.append(backup)
            dropped += await self.drop(old, place)
        async with session_scope() as session:
            for backup in await session.scalars(
                select(Backup).where(
                    Backup.here_id == "", Backup.away_id == "", Backup.status.in_([OK, ERROR]),
                    Backup.away_until <= now, Backup.restore_status != RUNNING,
                )
            ):
                await session.delete(backup)
            await session.flush()
            await session.execute(
                delete(BackupMailbox).where(BackupMailbox.backup_id.not_in(select(Backup.id)))
            )
        return dropped

    async def drop(self, backups: Iterable[Backup], place: str) -> int:
        """Take these out of the store ``here`` or ``away``. Whoever asks has checked them."""
        teams: dict[str, list[Backup]] = {}
        for backup in backups:
            if getattr(backup, f"{place}_id"):
                teams.setdefault(backup.tenant_id, []).append(backup)
        count = 0
        for tenant_id, theirs in teams.items():
            async with ones_turn():
                try:
                    repo = getattr(await stores_of(tenant_id), place)
                    if repo is None:
                        continue
                    await self.restic.forget(repo, [getattr(b, f"{place}_id") for b in theirs])
                except PROBLEMS as exc:  # They stay on the list and are tried again.
                    logger.warning("old backups of %s weren't dropped: %s", tenant_id or "the panel", exc)
                    continue
            for backup in theirs:
                await self.save(backup.id, **{f"{place}_id": ""})
            count += len(theirs)
        return count

    async def tidy_week(self, now: datetime) -> int:
        async with session_scope() as session:
            stores = list(await session.scalars(
                select(BackupStore).where(
                    BackupStore.ready_here.is_(True),
                    BackupStore.tidied_at.is_(None) | (BackupStore.tidied_at <= now - _WEEK),
                )
            ))
        for store in stores:
            async with ones_turn():
                try:
                    repos = await stores_of(store.tenant_id)
                    await self.restic.tidy(repos.here)
                    if repos.away is not None and store.ready_away:
                        await self.restic.tidy(repos.away)
                except PROBLEMS as exc:
                    logger.warning("a store couldn't be tidied: %s", exc)
            async with session_scope() as session:
                await session.execute(
                    update(BackupStore).where(BackupStore.id == store.id).values(tidied_at=now)
                )
        return len(stores)

    # ── Telling people ───────────────────────────────────────────────────

    async def tell(self, now: datetime) -> int:
        """The team's webhooks hear of a backup that failed and of a copy that is a day late,
        once a day for each item. Those of the panel and of mail go to the platform's own team.
        File names and what a program said stay in the panel."""
        async with session_scope() as session:
            wrong = list(await session.scalars(
                select(Backup).where(
                    Backup.told_at.is_(None),
                    (Backup.environment_id != "") | Backup.kind.in_([PANEL, MAIL]),
                    ((Backup.status == ERROR) & (Backup.trigger != BEFORE_RESTORE)
                     & (Backup.created_at > now - _DAY))
                    | ((Backup.status == OK) & (Backup.away_status == ERROR)
                       & (Backup.created_at <= now - _DAY)),
                ).order_by(Backup.created_at)
            ))
        count = 0
        for backup in wrong:
            async with session_scope() as session:
                told = await session.scalar(
                    select(Backup.id).where(
                        Backup.tenant_id == backup.tenant_id, Backup.stack == backup.stack,
                        Backup.item == backup.item, Backup.told_at > now - _DAY,
                    ).limit(1)
                )
            if told is not None:
                continue
            await self.save(backup.id, told_at=now)
            event = BACKUP_FAILED if backup.status == ERROR else BACKUP_COPY_LATE
            ours = backup.kind in {PANEL, MAIL}
            kind = backup.kind if ours or backup.kind == FILES else "database"
            async with session_scope() as session:
                for team in await platform_teams(session) if ours else [backup.tenant_id]:
                    await NotificationService(session).dispatch(
                        team, event,
                        {"app": "" if ours else backup.stack, "kind": kind, "backup_id": backup.id,
                         "started_at": aware(backup.created_at).isoformat()},
                    )
            count += 1
        return count

    # ── After a restart of the panel ─────────────────────────────────────

    async def recover(self) -> int:
        """Put right what was cut off. Whoever calls it has the turn. Restores come after this,
        in ``restore.py``."""
        await self.engine.remove_named(CONTAINER_PREFIX)
        root = Path(get_settings().backup_work_dir)
        for folder in root.iterdir() if root.is_dir() else []:
            await asyncio.to_thread(shutil.rmtree, folder, True)
        async with session_scope() as session:
            cut_off = list(await session.scalars(select(Backup).where(Backup.status == RUNNING)))
            copying = list(await session.scalars(select(Backup).where(Backup.away_status == RUNNING)))
        for backup in cut_off:
            step = PAUSED if backup.step == PAUSED and not await self.go_on(backup.stack) else ""
            if backup.error or backup.trigger == BEFORE_RESTORE:
                await self.save(
                    backup.id, status=ERROR, step=step, error=CUT_OFF, finished_at=self.now()
                )
            else:  # Once more, and the reason stays on it until that is done.
                await self.save(backup.id, status=WAITING, step=step, error=CUT_OFF)
        for backup in copying:
            await self.save(
                backup.id, away_status=ERROR, away_error=CUT_OFF, away_tried_at=self.now() - _TRY_AGAIN
            )
        return len(cut_off) + len(copying)

    async def save(self, backup_id: str, **values) -> Backup:
        async with session_scope() as session:
            backup = await session.get(Backup, backup_id)
            if backup is None:
                raise BackupsNotReady("This backup was deleted meanwhile.")
            for name, value in values.items():
                setattr(backup, name, value)
        return backup


async def forget_stack(session: AsyncSession, tenant_id: str, stack: str) -> None:
    """The app was removed with its data: its backups on this server go within the hour. Those off
    it stay until their date. Without an environment they belong to no app any more."""
    await session.execute(
        update(Backup).where(Backup.tenant_id == tenant_id, Backup.stack == stack)
        .values(environment_id="", here_until=utc_now())
    )


async def plan_of(session: AsyncSession, tenant_id: str, environment_id: str) -> BackupPlan:
    return await session.get(BackupPlan, environment_id) or BackupPlan.default(
        environment_id, tenant_id
    )


def _left_out(count: int) -> str:
    if not count:
        return ""
    if count == 1:
        return "1 message came or was moved meanwhile. It is in the next backup."
    return f"{count:,} messages came or were moved meanwhile. They are in the next backup."


async def _spared(session: AsyncSession) -> set[str]:
    """What a running restore would go back to, or brings a mailbox back from."""
    return set(await session.scalars(
        select(Backup.restore_before_id).where(Backup.restore_status == RUNNING)
    )) | set(await session.scalars(
        select(MailboxRestore.backup_id).where(MailboxRestore.status.in_([WAITING, RUNNING]))
    ))


@asynccontextmanager
async def work_folder(name: str) -> AsyncIterator[Path]:
    """For a dump on its way in or out. It holds an app's data unencrypted, so only the panel may
    read it, and it goes whatever happens."""
    root = Path(get_settings().backup_work_dir).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    folder = root / name
    folder.mkdir(mode=0o700, exist_ok=True)
    try:
        yield folder
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)
