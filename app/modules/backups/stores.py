"""Where a team's backups are: one encrypted store on this server, and one off it."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from weakref import WeakKeyDictionary

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models.backup import BackupStorage, BackupStore
from app.services.refusals import Refused
from app.services.restic import Repo, Restic, away, here
from app.services.secrets import decrypt, encrypt

# How long somebody who waits for an answer waits for the turn, in seconds.
_A_MOMENT = 1.0

_turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()


class BackupsNotReady(Refused):
    status_code = 409


@asynccontextmanager
async def ones_turn() -> AsyncIterator[None]:
    """One backup, restore or tidying at a time, for the whole panel."""
    async with _turn():
        yield


@asynccontextmanager
async def turn_now(otherwise: str) -> AsyncIterator[None]:
    """The turn for what somebody waits for. A copy can take hours, so ``otherwise`` says no."""
    turn = _turn()
    try:
        async with asyncio.timeout(_A_MOMENT):
            await turn.acquire()
    except TimeoutError as exc:
        raise BackupsNotReady(otherwise) from exc
    try:
        yield
    finally:
        turn.release()


def _turn() -> asyncio.Lock:
    return _turns.setdefault(asyncio.get_running_loop(), asyncio.Lock())


@dataclass(frozen=True, slots=True)
class Stores:
    here: Repo
    # None until a platform admin connects a storage.
    away: Repo | None


async def stores_of(tenant_id: str) -> Stores:
    """The team's stores. Its password is made the first time. ``""`` is the panel itself."""
    async with session_scope() as session:
        store = await session.scalar(select(BackupStore).where(BackupStore.tenant_id == tenant_id))
        if store is None:
            if not tenant_id:
                raise BackupsNotReady("Make the recovery key first.")
            store = BackupStore(tenant_id=tenant_id, secret=encrypt(token_urlsafe(32)))
            session.add(store)
        password = decrypt(store.secret)
        storage = await session.get(BackupStorage, 1)
    if not password:
        raise BackupsNotReady("The key of these backups can't be read. Was APP_SECRET changed?")
    folder = Path(get_settings().backup_dir).resolve() / (tenant_id or "panel")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    elsewhere = None
    if storage is not None and storage.bucket:
        secret = decrypt(storage.secret)
        if not secret:
            raise BackupsNotReady("The storage's key can't be read. Connect the storage again.")
        elsewhere = away(
            storage.endpoint, storage.bucket, storage.key_id, secret, tenant_id, password
        )
    return Stores(here(folder, password), elsewhere)


async def open_here(restic: Restic, tenant_id: str, stores: Stores) -> None:
    await _open(restic, tenant_id, stores.here, "ready_here")


async def open_away(restic: Restic, tenant_id: str, stores: Stores) -> None:
    assert stores.away is not None
    # Made like the one here, so that copies store what they have in common once.
    await open_here(restic, tenant_id, stores)
    await _open(restic, tenant_id, stores.away, "ready_away", like=stores.here)


async def _open(
    restic: Restic, tenant_id: str, repo: Repo, ready: str, *, like: Repo | None = None
) -> None:
    async with session_scope() as session:
        store = await session.scalar(select(BackupStore).where(BackupStore.tenant_id == tenant_id))
        if store is not None and getattr(store, ready):
            return
    await restic.init(repo, like=like)
    async with session_scope() as session:
        store = await session.scalar(select(BackupStore).where(BackupStore.tenant_id == tenant_id))
        if store is not None:
            setattr(store, ready, True)
