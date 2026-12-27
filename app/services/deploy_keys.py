"""A team's deploy keys: one per private repository, made here and pasted at the Git host.

Only the public half ever leaves this file whole. The private half goes, decrypted, to the one
call of git that needs it (``GitAccess``), and only for deploys of the team that owns it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deploy_key import IN_USE, WAITING, DeployKey
from app.models.deployment import utc_now
from app.services import secrets
from app.services.app_turns import one_at_a_time
from app.services.builder import HOST_CHANGED, NO_ACCESS, NO_ANSWER, WHY_NOT, Read
from app.services.git_host_keys import HOST_KEYS
from app.services.git_ssh import GitAccess, fingerprint
from app.services.repository import Repository, add_key_url, repository_of

READABLE = "The panel can read it."
UNREADABLE_KEY = "The key can't be read any more. Make a new one."
# More answers of a check, beside those of ``Builder.readable``.
OLD_KEY, PUBLIC, KEY_LOST = "old_key", "public", "key_lost"
MESSAGES = {
    **WHY_NOT,
    "": READABLE,
    NO_ANSWER: "The Git host didn't answer. Try again in a moment.",
    OLD_KEY: "The panel can read it with the old key. The Git host doesn't know the new one yet.",
    PUBLIC: "The panel can read it, as anybody can. The Git host doesn't know the new key yet.",
    KEY_LOST: UNREADABLE_KEY,
}
NO_KEY = "The panel can't read this repository. Check the address. A private one needs a deploy key."


class KeyProblem(Exception):
    def __init__(self, message: str, code: int = 409) -> None:
        super().__init__(message)
        self.message, self.code = message, code


class Git(Protocol):
    async def readable(
        self, git_url: str, *, access: GitAccess | None = None, panel_access: bool = False
    ) -> Read: ...


@dataclass(frozen=True, slots=True)
class Half:
    """The public half of a key."""

    public_key: str
    fingerprint: str
    made_at: datetime
    checked_at: datetime | None


@dataclass(frozen=True, slots=True)
class KeyView:
    """What a team may see of a repository's keys. All empty for an address without an SSH way."""

    repository: str = ""
    # The address the panel reads from, to compare with what the Git host shows.
    address: str = ""
    add_url: str = ""
    in_use: Half | None = None
    waiting: Half | None = None
    host_fingerprint: str = ""
    offered_host_fingerprint: str = ""


@dataclass(frozen=True, slots=True)
class Check:
    readable: bool
    # Empty, or what stands in the way. ``OLD_KEY`` and ``PUBLIC`` come with a repository that can be
    # read, though not with the key that waits.
    reason: str
    message: str
    key: KeyView


def _utc(moment: datetime | None) -> datetime | None:
    """SQLite gives times back without their zone."""
    return moment.replace(tzinfo=UTC) if moment and moment.tzinfo is None else moment


def _prints(host_key: str) -> str:
    return ", ".join(fingerprint(line) for line in host_key.splitlines())


def _half(row: DeployKey | None) -> Half | None:
    if row is None:
        return None
    return Half(
        f"{row.public_key} tetra {row.repository}", fingerprint(row.public_key), _utc(row.made_at),
        _utc(row.checked_at),
    )


def _shown(repository: Repository) -> str:
    if repository.host in HOST_KEYS:
        return f"{repository.user}@{repository.host}:{repository.path}"
    return repository.ssh_url


class DeployKeys:
    def __init__(self, session: AsyncSession, git: Git) -> None:
        self.session, self.git = session, git

    async def _rows(self, tenant_id: str, repository: Repository) -> dict[str, DeployKey]:
        found = await self.session.scalars(
            select(DeployKey)
            .where(DeployKey.tenant_id == tenant_id, DeployKey.repository == repository.key)
            .execution_options(populate_existing=True)
        )
        return {row.state: row for row in found}

    async def _known_host(self, tenant_id: str, repository: Repository) -> str:
        """The identity this team already expects from the host: what its last good check there saw."""
        found = await self.session.execute(
            select(DeployKey.repository, DeployKey.host_key)
            .where(DeployKey.tenant_id == tenant_id, DeployKey.host_key != "")
            # Not "nulls last", which the SQLite of enterprise Linux 8 doesn't know.
            .order_by(DeployKey.checked_at.is_(None), DeployKey.checked_at.desc())
        )
        for key, host_key in found:
            other = repository_of(key)
            if other and (other.host, other.port) == (repository.host, repository.port):
                return host_key
        return ""

    async def _view(self, tenant_id: str, repository: Repository | None) -> KeyView:
        if repository is None:
            return KeyView()
        rows = await self._rows(tenant_id, repository)
        any_row = next(iter(rows.values()), None)
        return KeyView(
            repository=repository.key,
            address=_shown(repository),
            add_url=add_key_url(repository),
            in_use=_half(rows.get(IN_USE)),
            waiting=_half(rows.get(WAITING)),
            host_fingerprint=_prints(any_row.host_key) if any_row else "",
            offered_host_fingerprint=_prints(any_row.offered_host_key) if any_row else "",
        )

    async def get(self, tenant_id: str, address: str) -> KeyView:
        return await self._view(tenant_id, repository_of(address))

    async def make(self, tenant_id: str, address: str) -> KeyView:
        """A new key that waits. The one in use, if any, works until a check passes with this one."""
        repository = repository_of(address)
        if repository is None:
            raise KeyProblem(
                "For this Git host, enter the SSH address of the repository, such as "
                "git@git.example.com:acme/shop.git.",
                422,
            )
        await self.session.commit()  # as in ``check``
        async with one_at_a_time(f"deploy-keys:{tenant_id}"):
            rows = await self._rows(tenant_id, repository)
            known = next(iter(rows.values()), None)
            if WAITING in rows:
                await self.session.delete(rows[WAITING])
                await self.session.flush()
            key = Ed25519PrivateKey.generate()
            private = key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode()
            self.session.add(DeployKey(
                tenant_id=tenant_id,
                repository=repository.key,
                state=WAITING,
                public_key=key.public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode(),
                private_key=secrets.encrypt(private),
                # A new key says nothing about who the host is.
                host_key=(known.host_key if known else "") or await self._known_host(tenant_id, repository),
                offered_host_key=known.offered_host_key if known else "",
            ))
            await self.session.commit()  # before the next one's turn, who must see it
            return await self._view(tenant_id, repository)

    async def remove(self, tenant_id: str, address: str) -> None:
        if repository := repository_of(address):
            await self._remove(tenant_id, repository.key)

    async def _remove(self, tenant_id: str, key: str) -> None:
        await self.session.execute(
            delete(DeployKey).where(DeployKey.tenant_id == tenant_id, DeployKey.repository == key)
        )

    async def access(self, tenant_id: str, address: str) -> GitAccess | None:
        """How this team's deploys read the repository. None: as anybody does."""
        repository = repository_of(address)
        if repository is None:
            return None
        row = (await self._rows(tenant_id, repository)).get(IN_USE)
        return self._access(repository, row.private_key, row.host_key) if row else None

    def _access(self, repository: Repository, token: str, host_key: str) -> GitAccess:
        private = secrets.decrypt(token)
        if not private:
            raise KeyProblem(UNREADABLE_KEY)
        return GitAccess(repository, private, HOST_KEYS.get(repository.host) or host_key)

    async def accept_host(self, tenant_id: str, address: str, print_seen: str) -> KeyView:
        """The host changed its identity, and somebody who compared the fingerprint says it is right."""
        repository = repository_of(address)
        rows = await self._rows(tenant_id, repository) if repository else {}
        offered = next((row.offered_host_key for row in rows.values() if row.offered_host_key), "")
        if not offered or not print_seen or _prints(offered) != print_seen.strip():
            raise KeyProblem("That isn't the fingerprint the Git host shows now. Check access again.")
        await self.session.execute(
            update(DeployKey)
            .where(DeployKey.tenant_id == tenant_id, DeployKey.repository == repository.key)
            .values(host_key=offered, offered_host_key="")
        )
        return await self._view(tenant_id, repository)

    async def check(self, tenant_id: str, address: str, *, panel_access: bool = False) -> Check:
        """Whether the team's deploys can read the repository now.

        A waiting key that the host knows takes the place of the one in use.
        """
        repository = repository_of(address)
        # Nothing of the database is held while git talks to a host, or while this waits for its
        # turn: a few checks of a slow host would take all the connections that the panel has.
        await self.session.commit()
        async with one_at_a_time(f"deploy-keys:{tenant_id}"):
            read, message = await self._look(tenant_id, repository, address, panel_access)
            await self.session.commit()  # before the next one's turn, who must see it
            return Check(read.ok, read.reason, message or MESSAGES.get(read.reason, read.reason),
                         await self._view(tenant_id, repository))

    async def _look(
        self, tenant_id: str, repository: Repository | None, address: str, panel_access: bool
    ) -> tuple[Read, str]:
        """What the host says, and words of its own if the usual ones for it don't fit."""
        rows = await self._rows(tenant_id, repository) if repository else {}
        for row in rows.values():
            # Made before the team's first check of this host, which has been since.
            row.host_key = row.host_key or await self._known_host(tenant_id, repository)
        tries = [
            (state, rows[state].id, rows[state].private_key, rows[state].host_key)
            for state in (WAITING, IN_USE) if state in rows
        ]
        await self.session.commit()
        refused, lost = False, False
        for state, row_id, token, host_key in tries:
            try:
                access = self._access(repository, token, host_key)
            except KeyProblem:
                lost = True
                continue
            read = await self.git.readable(access.repository.ssh_url, access=access)
            await self._heard(tenant_id, access, read)
            await self.session.commit()  # a write left open would lock everybody out while the next one is asked
            if read.ok:
                await self._passed(row_id)
                return (Read(True, OLD_KEY) if refused and state == IN_USE else read), ""
            if read.reason != NO_ACCESS:
                return read, ""
            refused = True
        read = await self.git.readable(address, panel_access=panel_access)
        if read.ok and IN_USE in rows:
            # The host forgot the key and needs none: a deploy mustn't go on offering it.
            await self.session.execute(delete(DeployKey).where(DeployKey.id == rows[IN_USE].id))
        if read.ok and WAITING in rows:
            return Read(True, PUBLIC), ""
        if read.reason == NO_ACCESS and not refused:
            return (Read(False, KEY_LOST), "") if lost else (read, NO_KEY)
        return read, ""

    async def _heard(self, tenant_id: str, access: GitAccess, read: Read) -> None:
        """Keeps who the host said it is, if that isn't one the panel comes with."""
        if access.repository.host in HOST_KEYS:
            return
        if read.reason == HOST_CHANGED:
            await self._host_changed(tenant_id, access)
        elif read.host_key and not access.host_key:
            await self._set_host(tenant_id, access.repository, host_key=read.host_key)
        elif read.ok or read.reason == NO_ACCESS:
            # It showed the identity it had to: another one that was seen before isn't on offer any more.
            await self._set_host(tenant_id, access.repository, offered_host_key="")

    async def _set_host(self, tenant_id: str, repository: Repository, **values: str) -> None:
        await self.session.execute(
            update(DeployKey)
            .where(DeployKey.tenant_id == tenant_id, DeployKey.repository == repository.key)
            .values(**values)
        )

    async def _host_changed(self, tenant_id: str, access: GitAccess) -> None:
        """Keeps who the host says it is now. It is asked without a key: nobody knows yet who it is."""
        repository = access.repository
        seen = await self.git.readable(repository.ssh_url, access=GitAccess(repository, "", ""))
        if seen.host_key and seen.reason != HOST_CHANGED:
            await self._set_host(tenant_id, repository, offered_host_key=seen.host_key)

    async def _passed(self, row_id: str) -> None:
        row = await self.session.get(DeployKey, row_id, populate_existing=True)
        if row is None:  # removed while the host was asked
            return
        if row.state == WAITING:
            await self.session.execute(delete(DeployKey).where(
                DeployKey.tenant_id == row.tenant_id, DeployKey.repository == row.repository,
                DeployKey.state == IN_USE,
            ))
            row.state = IN_USE
        row.checked_at = utc_now()
        await self.session.flush()


UNUSED_DAYS = 7


async def repositories_of(session: AsyncSession, tenant_id: str, project: str | None = None) -> set[str]:
    """The repositories that the team's apps are deployed from, or one of its apps."""
    from app.models import AppSettings, DeployHook, Deployment

    found: set[str] = set()
    for column, more in (
        (AppSettings.repository, AppSettings), (DeployHook.git_url, DeployHook), (Deployment.git_url, Deployment),
    ):
        asked = select(column).where(more.tenant_id == tenant_id).distinct()
        if project is not None:
            asked = asked.where(more.project == project)
        if more is Deployment:
            asked = asked.where(Deployment.removed_at.is_(None))
        for address in await session.scalars(asked):
            if repository := repository_of(address or ""):
                found.add(repository.key)
    return found


async def drop_keys_without_an_app(session: AsyncSession, tenant_id: str, repositories: set[str]) -> None:
    """An app was removed. A key that only it used would stay able to read the repository for ever."""
    if gone := repositories - await repositories_of(session, tenant_id):
        await session.execute(
            delete(DeployKey).where(DeployKey.tenant_id == tenant_id, DeployKey.repository.in_(gone))
        )


async def drop_unused(now: datetime) -> int:
    """Keys that were made or checked and then never deployed with."""
    from app.db import session_scope

    old = now - timedelta(days=UNUSED_DAYS)
    dropped = 0
    async with session_scope() as session:
        rows = list(await session.scalars(select(DeployKey).where(DeployKey.made_at < old)))
        used: dict[str, set[str]] = {}
        for row in rows:
            if row.checked_at and _utc(row.checked_at) >= old:
                continue
            if row.tenant_id not in used:
                used[row.tenant_id] = await repositories_of(session, row.tenant_id)
            if row.repository not in used[row.tenant_id]:
                await session.delete(row)
                dropped += 1
    return dropped
