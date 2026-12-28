"""Bringing back one mailbox from a backup of the mail server.

Its files are taken out of the backup into a folder of their own beside the live mail, and
Dovecot's own import puts them into a new folder of that mailbox. Nothing that is there now changes:
no script here deletes or replaces mail.
"""

import asyncio
import logging
import re
import shlex
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models.backup import (
    ERROR,
    MAIL,
    OK,
    RUNNING,
    WAITING,
    Backup,
    BackupMailbox,
    MailboxRestore,
)
from app.modules.backups import mail
from app.modules.backups.mail import DOVECOT, MailServer
from app.modules.backups.owners import owners
from app.modules.backups.restore import KEEP_FREE_GB, BackupNotFound
from app.modules.backups.runner import GB, NO_MAILCOW, PROBLEMS, BackupRunner
from app.modules.backups.stores import BackupsNotReady, ones_turn, stores_of
from app.services.docker_engine import DockerEngineError, DockerTooOld, Mount
from app.services.mailcow import is_address
from app.services.restic import SOURCE, TARGET, ResticError
from app.times import aware

logger = logging.getLogger("tetra.backups")

MB = 1000**2
_NO_MAIL = "There was no mail in this mailbox then."
_BROKE = "The mail server couldn't do it. Ask the platform's admin."
_NOT_READ = (
    "No mail was brought back: this backup couldn't be read from the storage. "
    "Ask the platform's admin."
)
# As Dovecot answers: the format, the folder, and where it keeps its own notes.
_WHERE = re.compile(rf"maildir:{mail.LIVE}/([^:]+?)/?(:.*)?")

_tasks: set[asyncio.Task] = set()
# Those that this process works on, from the request to the end. What isn't here was cut off.
_going: set[str] = set()


class Mailboxes:
    def __init__(self, runner: BackupRunner | None = None) -> None:
        self.runner = runner or BackupRunner()
        self.engine = self.runner.engine

    # ── What there is ────────────────────────────────────────────────────

    async def holding(
        self, session: AsyncSession, tenant_id: str, address: str, *, everybody: bool
    ) -> list[tuple[Backup, BackupMailbox]]:
        """The backups that have this mailbox, the newest first. A team gets those from the time
        when it was theirs; ``everybody`` is for the platform's own team, which gets all but
        those from when a mailbox was another team's than now."""
        return await self._found(
            session, tenant_id, BackupMailbox.address == address, everybody=everybody
        )

    async def in_domain(
        self, session: AsyncSession, tenant_id: str, domain: str, *, everybody: bool
    ) -> list[tuple[Backup, BackupMailbox]]:
        """Every mailbox that a backup has of this domain, each with its newest one."""
        newest: dict[str, tuple[Backup, BackupMailbox]] = {}
        for backup, held in await self._found(
            session, tenant_id, BackupMailbox.domain == domain, everybody=everybody
        ):
            newest.setdefault(held.address, (backup, held))
        return [newest[address] for address in sorted(newest)]

    async def last_in_domain(
        self, session: AsyncSession, tenant_id: str, domain: str, *, everybody: bool
    ) -> datetime | None:
        found = await self.in_domain(session, tenant_id, domain, everybody=everybody)
        return max((aware(backup.created_at) for backup, _ in found), default=None)

    @staticmethod
    async def _found(
        session: AsyncSession, tenant_id: str, which, *, everybody: bool
    ) -> list[tuple[Backup, BackupMailbox]]:
        whose = [] if everybody else [BackupMailbox.tenant_id == tenant_id]
        rows = await session.execute(
            select(Backup, BackupMailbox).join(BackupMailbox, BackupMailbox.backup_id == Backup.id)
            .where(
                which, *whose, Backup.kind == MAIL, Backup.status == OK,
                (Backup.here_id != "") | (Backup.away_id != ""),
            ).order_by(Backup.created_at.desc())
        )
        whole = [(backup, held) for backup, held in rows.all()]
        if not everybody:
            return whole
        now = await owners(session)
        return [(backup, held) for backup, held in whole if not now.changed(held)]

    async def restores(
        self, session: AsyncSession, tenant_id: str, address: str, *, everybody: bool
    ) -> list[MailboxRestore]:
        whose = [] if everybody else [MailboxRestore.tenant_id == tenant_id]
        return list(await session.scalars(
            select(MailboxRestore).where(MailboxRestore.address == address, *whose)
            .order_by(MailboxRestore.created_at.desc()).limit(10)
        ))

    # ── Bringing one back ────────────────────────────────────────────────

    async def start(
        self, tenant_id: str, backup_id: str, address: str, room: int | None, *, everybody: bool
    ) -> MailboxRestore:
        """Check what can be checked, and do the rest beside the request."""
        wanted = await self.accept(tenant_id, backup_id, address, room, everybody=everybody)
        self.begin(wanted.id)
        return wanted

    def begin(self, restore_id: str) -> None:
        _going.add(restore_id)
        task = asyncio.get_running_loop().create_task(self.run(restore_id))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    async def accept(
        self, tenant_id: str, backup_id: str, address: str, room: int | None, *, everybody: bool
    ) -> MailboxRestore:
        """``room`` is how many bytes the mailbox has left, and None when it has no limit."""
        if not is_address(address):
            raise BackupNotFound(backup_id)
        restore_id = str(uuid4())
        _going.add(restore_id)
        try:
            return await self._accept(restore_id, tenant_id, backup_id, address, room, everybody)
        except BaseException:
            _going.discard(restore_id)
            raise

    async def _accept(
        self, restore_id: str, tenant_id: str, backup_id: str, address: str, room: int | None,
        everybody: bool,
    ) -> MailboxRestore:
        async with session_scope() as session:
            held = await self._in_backup(session, tenant_id, backup_id, address, everybody=everybody)
            if (await owners(session)).changed(held):
                raise BackupsNotReady("The team that has the domain can bring this mailbox back.")
            if await session.scalar(
                select(MailboxRestore.id).where(
                    MailboxRestore.address == address, MailboxRestore.status.in_([WAITING, RUNNING])
                ).limit(1)
            ):
                raise BackupsNotReady("Mail is being brought back to this mailbox already.")
            _refuse_when_full(held.bytes, room)
            backup = await session.get(Backup, backup_id)
            assert backup is not None
            wanted = MailboxRestore(
                id=restore_id, backup_id=backup_id, tenant_id=tenant_id, address=address,
                # Named once mail goes into it: only then is it known which name is free.
                folder="", status=WAITING, created_at=self.runner.now(),
            )
            session.add(wanted)
        return wanted

    async def look_first(self, backup_id: str, address: str) -> None:
        """What would stop it for certain, said while somebody still waits for the answer."""
        try:
            await self._look_for_room(await self._server(), backup_id, address)
            await self.engine.refuse_when_old()
        except (BackupsNotReady, DockerTooOld) as exc:
            raise BackupsNotReady(str(exc)) from exc
        except PROBLEMS as exc:
            logger.warning("the mail server couldn't be looked at: %s", exc)
            raise BackupsNotReady(_BROKE) from exc

    async def _server(self) -> MailServer:
        server = await mail.find(self.engine)
        if server is None:
            raise BackupsNotReady(NO_MAILCOW)
        return server

    async def withdraw(self, restore_id: str) -> None:
        """It was accepted, and then the mailbox for it couldn't be made."""
        try:
            async with session_scope() as session:
                wanted = await session.get(MailboxRestore, restore_id)
                if wanted is not None and wanted.status == WAITING:
                    await session.delete(wanted)
        finally:
            _going.discard(restore_id)

    async def _in_backup(
        self, session: AsyncSession, tenant_id: str, backup_id: str, address: str, *, everybody: bool
    ) -> BackupMailbox:
        for _, held in await self.holding(session, tenant_id, address, everybody=everybody):
            if held.backup_id == backup_id:
                return held
        then = await session.get(BackupMailbox, (backup_id, address))
        if everybody and then is not None and (await owners(session)).changed(then):
            raise BackupsNotReady("This mailbox was another team's then.")
        domain = address.rpartition("@")[2]
        of_domain = await self._found(
            session, tenant_id, BackupMailbox.domain == domain, everybody=everybody
        )
        if everybody or any(held.backup_id == backup_id for _, held in of_domain):
            raise BackupsNotReady("This mailbox isn't in that backup.")
        raise BackupNotFound(backup_id)

    async def run(self, restore_id: str) -> None:
        _going.add(restore_id)
        try:
            async with ones_turn():
                await self._run(restore_id)
        finally:
            _going.discard(restore_id)

    async def _run(self, restore_id: str) -> None:
        async with session_scope() as session:
            wanted = await session.get(MailboxRestore, restore_id)
            if wanted is None or wanted.status != WAITING:
                return
            backup = await session.get(Backup, wanted.backup_id)
            held = await session.get(BackupMailbox, (wanted.backup_id, wanted.address))
            # It may have waited for hours.
            given_away = held is not None and (await owners(session)).changed(held)
            wanted.status = RUNNING
        try:
            if backup is None:
                raise BackupsNotReady("This backup isn't there any more.")
            if given_away:
                raise BackupsNotReady("This mailbox is another team's now.")
            end = await self._bring_back(wanted, backup)
        except (BackupsNotReady, DockerTooOld) as exc:
            end = {"status": ERROR, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 — people must hear of it, whatever it was
            logger.warning("a mailbox couldn't be brought back: %s", exc)
            end = {"status": ERROR, "error": f"No mail was brought back. {_BROKE}"}
        await self._save(restore_id, finished_at=self.runner.now(), **end)

    async def _bring_back(self, wanted: MailboxRestore, backup: Backup) -> dict:
        server = await self._server()
        await self._look_for_room(server, wanted.backup_id, wanted.address)
        where = await self._where(server, wanted.address)
        name = await self._free_name(server, wanted.address, _named(backup))
        await self._in_dovecot(server, mail.make_script(wanted.id))
        try:
            await self._take_out(server, wanted, backup, where)
            expected = _number(await self._in_dovecot(server, mail.count_script(wanted.id)))
            if not expected:
                raise BackupsNotReady(_NO_MAIL)
            await self._save(wanted.id, folder=name)
            return await self._import(server, wanted.address, wanted.id, name, expected)
        finally:
            # Not when the panel stops: Dovecot may still be at work, and after the start
            # ``recover`` ends that first.
            if not _stopping():
                await self._remove(server, wanted.id)

    async def _look_for_room(self, server: MailServer, backup_id: str, address: str) -> None:
        """Dovecot doesn't look, and this may have waited for hours."""
        async with session_scope() as session:
            held = await session.get(BackupMailbox, (backup_id, address))
        size = held.bytes if held else 0
        for now in await mail.mailboxes(self.engine, server):
            if now.address == address and now.quota_bytes:
                _refuse_when_full(size, now.quota_bytes - now.bytes)
        # Dovecot links the files it was given, and copies them when it can't.
        keep = min(KEEP_FREE_GB, get_settings().backup_keep_free_gb) * GB
        missing = 2 * size + keep - await self._free_for_mail(server)
        if missing > 0:
            raise BackupsNotReady(
                f"There isn't enough space on the server: {_size(missing)} more is needed."
            )

    async def _free_for_mail(self, server: MailServer) -> int:
        """On the disk of the live mail, which needn't be that of the backups."""
        said = (await self._in_dovecot(server, mail.space_script())).split()
        try:
            return int(said[-3]) * 1024
        except (IndexError, ValueError) as exc:
            raise DockerEngineError("The free space for mail couldn't be measured.") from exc

    async def _where(self, server: MailServer, address: str) -> str:
        """The mailbox's folder below that of all mail."""
        said = (await self._in_dovecot(
            server, f"doveadm user -f mail {shlex.quote(address)} || [ $? = 67 ]"
        )).strip()
        if not said:
            raise BackupsNotReady(
                "This mailbox is switched off, or isn't there any more. Switch it on first."
            )
        found = _WHERE.fullmatch(said)
        if found is None or {"", ".", ".."} & set(found[1].split("/")) or found[1].startswith("_"):
            logger.error("Dovecot keeps a mailbox where the panel doesn't expect it: %s", said)
            raise BackupsNotReady("The panel can't tell where this mailbox keeps its mail.")
        return found[1]

    async def _free_name(self, server: MailServer, address: str, name: str) -> str:
        """Into a folder that is there Dovecot would put every message a second time."""
        listed = await self._in_dovecot(server, f"doveadm mailbox list -u {shlex.quote(address)}")
        taken = {folder.split("/")[0].lower() for folder in listed.splitlines()}
        number, free = 1, name
        while free.lower() in taken:
            number += 1
            free = f"{name} {number}"
        return free

    async def _take_out(
        self, server: MailServer, wanted: MailboxRestore, backup: Backup, where: str
    ) -> None:
        stores = await stores_of(MAIL)
        repo, snapshot = stores.here, backup.here_id
        if not snapshot:
            if stores.away is None:
                raise BackupsNotReady("This backup is only at the storage, which isn't connected.")
            repo, snapshot = stores.away, backup.away_id
        target = Mount(server.volumes["vmail"], TARGET, folder=f"{mail.RESTORED}/{wanted.id}")
        try:
            await self.runner.restic.take_out(repo, snapshot, f"{SOURCE}/vmail/{where}", target)
        except ResticError as exc:
            if exc.message.rstrip().endswith(": not found"):
                raise BackupsNotReady(_NO_MAIL) from exc
            if repo is stores.away:
                logger.warning("a backup of mail couldn't be read from the storage: %s", exc)
                raise BackupsNotReady(_NOT_READ) from exc
            raise

    async def _import(
        self, server: MailServer, address: str, restore_id: str, name: str, expected: int
    ) -> dict:
        whole = True
        try:
            await self._in_dovecot(server, import_script(address, mail.staged(restore_id), name))
        except DockerEngineError as exc:
            logger.warning("Dovecot's import stopped: %s", exc)
            whole = False
        try:
            await self._in_dovecot(server, names_script(address, name))
        except DockerEngineError as exc:
            logger.warning("folders that came back keep an odd name: %s", exc)
        count = await self._count(server, address, name)
        if whole and count == expected:
            return {"status": OK, "error": "", "messages": count}
        if whole and count is not None:
            said = f"Only {count:,} of {expected:,} messages came back. They are in “{name}”."
        else:
            said = f"It stopped halfway. What came back so far is in “{name}”."
        return {"status": ERROR, "error": said, "messages": count}

    async def _count(self, server: MailServer, address: str, name: str) -> int | None:
        """How many messages the new folder has. The mailbox is counted anew too, because the
        import didn't."""
        user, count = shlex.quote(address), None
        for script in (
            f"doveadm quota recalc -u {user}",
            f"doveadm -f tab mailbox status -u {user} -t messages {shlex.quote(name + '/*')}",
        ):
            try:
                count = _number(await self._in_dovecot(server, script))
            except DockerEngineError as exc:
                logger.warning("a mailbox couldn't be counted: %s", exc)
                count = None
        return count

    async def _remove(self, server: MailServer, restore_id: str) -> None:
        try:
            await self._in_dovecot(server, mail.remove_script(restore_id))
        except DockerEngineError as exc:
            logger.warning("what was taken out of a backup is removed later: %s", exc)

    async def _in_dovecot(self, server: MailServer, script: str) -> str:
        return await self.engine.exec_output(server.stack, DOVECOT, script)

    async def _save(self, restore_id: str, **values) -> None:
        async with session_scope() as session:
            wanted = await session.get(MailboxRestore, restore_id)
            if wanted is not None:
                for name, value in values.items():
                    setattr(wanted, name, value)

    # ── What was cut off ─────────────────────────────────────────────────

    async def pick_up(self) -> int:
        """Each minute: what nobody works on, because the database refused at the wrong moment.
        Otherwise nothing more could be brought back to that mailbox until the panel restarts."""
        if not await self._left():
            return 0
        async with ones_turn():
            return await self.recover()

    @staticmethod
    async def _left() -> list[MailboxRestore]:
        async with session_scope() as session:
            left = list(await session.scalars(
                select(MailboxRestore).where(MailboxRestore.status.in_([WAITING, RUNNING]))
                .order_by(MailboxRestore.created_at)
            ))
        return [wanted for wanted in left if wanted.id not in _going]

    async def recover(self) -> int:
        """Whoever calls it has the turn. What ran ends as failed, and what only waited starts."""
        left = await self._left()
        cut_off = [wanted for wanted in left if wanted.status == RUNNING]
        if cut_off:
            await self._tidy_after([wanted.address for wanted in cut_off])
        for wanted in cut_off:
            error = "It was cut off before any mail came back. Try again."
            if wanted.folder:
                error = f"It was cut off. What came back so far is in “{wanted.folder}”."
            await self._save(wanted.id, status=ERROR, finished_at=self.runner.now(), error=error)
        for wanted in left:
            if wanted.status == WAITING:
                self.begin(wanted.id)
        return len(left)

    async def _tidy_after(self, addresses: list[str]) -> None:
        try:
            server = await mail.find(self.engine)
            if server is None:
                return
            await self._in_dovecot(server, mail.remove_script())
            for address in addresses:
                await self._in_dovecot(server, f"doveadm quota recalc -u {shlex.quote(address)}")
        except PROBLEMS as exc:  # The next backup of mail removes it.
            logger.warning("after a restart mail couldn't be put in order: %s", exc)


def import_script(address: str, folder: str, name: str) -> str:
    """Dovecot's import, which answers how it ended and the end of what it says.

    It runs without the plugins for quota and sharing. With the first it crashes halfway when the
    mailbox gets full, and writes people a warning before. With the second the sharing of today
    would become that of the backup. A dot in the name of a folder is ``\\2e`` on the disk, which
    this Dovecot only reads when it may call it ``^2e``; ``names_script`` puts it right."""
    source = f"maildir:{folder}:INDEX=MEMORY:BROKENCHAR=^"
    told = (
        f"doveadm -o plugin/acl= -o plugin/quota= import -u {shlex.quote(address)} "
        f"-s {shlex.quote(source)} {shlex.quote(name)} all"
    )
    # It says a line for each message, with whose it is.
    return (
        f"code=$( {{ {{ {told} 2>&1 >/dev/null; echo $? >&3; }} | "
        "{ grep -v 'Info: copy from' || true; } | tail -n 3 >&2; } 3>&1 )\n"
        'exit "$code"\n'
    )


def names_script(address: str, name: str) -> str:
    """Folders with a dot in their name get it back. One whose parent had one too was renamed
    with it, and is then found under the parent's new name."""
    user = shlex.quote(address)
    return f"""doveadm mailbox list -u {user} {shlex.quote(name + '/*')} | grep -F '^2e' | sort |
while IFS= read -r old; do
  new=$(printf %s "$old" | sed 's/\\^2e/./g')
  half="$(printf %s "${{old%/*}}" | sed 's/\\^2e/./g')/${{old##*/}}"
  doveadm mailbox rename -s -u {user} "$old" "$new" </dev/null || [ "$half" = "$new" ] ||
    doveadm mailbox rename -s -u {user} "$half" "$new" </dev/null || true
done"""


def _stopping() -> bool:
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


def _named(backup: Backup) -> str:
    return f"Restored {backup.created_at.day} {backup.created_at:%b}"


def _number(said: str) -> int | None:
    """The last line, when it is a number."""
    last = said.strip().splitlines()[-1:] or [""]
    return int(last[0]) if last[0].strip().isdigit() else None


def _refuse_when_full(size: int, room: int | None) -> None:
    if room is not None and size > room:
        raise BackupsNotReady(
            f"There isn't enough room in this mailbox: {_size(size - room)} more is needed. "
            "Make it larger first."
        )


def _size(count: int) -> str:
    """Never less than it is."""
    if count > 999 * MB:
        return f"{-(-count // (100 * MB)) / 10:.1f} GB"
    return f"{-(-count // MB)} MB"
