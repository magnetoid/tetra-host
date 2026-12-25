"""Setting backups up: the recovery key, which only the owner has, and the storage elsewhere."""

import re
import secrets
from datetime import UTC, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.backup import ERROR, OK, Backup, BackupStorage, BackupStore, utc_now
from app.modules.backups.stores import BackupsNotReady, turn_now
from app.services.backblaze import Backblaze
from app.services.http import ProviderAPIError
from app.services.secrets import decrypt, encrypt

# Without 0, O, 1 and I, which look alike on paper.
_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# After so long without an answer nobody knows whether the storage is still protected.
_SILENCE = timedelta(days=7)
_BUSY = "A backup is being made, copied or restored. Change the storage when that is done."
_REFUSED = "Backblaze doesn't accept this key. Is it still there, and was it typed whole?"


def _in_groups(text: str) -> str:
    plain = re.sub(r"[^A-Z0-9]", "", text.upper())
    return "-".join(plain[at:at + 4] for at in range(0, len(plain), 4))


async def the_storage(session: AsyncSession) -> BackupStorage:
    storage = await session.get(BackupStorage, 1)
    if storage is None:
        storage = BackupStorage(id=1)
        session.add(storage)
        await session.flush()
    return storage


async def new_recovery_key(session: AsyncSession) -> str:
    """The password of the panel's own store, exactly as it is shown. Nothing was stored with
    the one before, because backups start only when it was confirmed."""
    if (await the_storage(session)).recovery_confirmed_at is not None:
        raise BackupsNotReady("There is a recovery key already. A new one wouldn't open the backups that exist.")
    key = _in_groups("".join(secrets.choice(_LETTERS) for _ in range(32)))
    store = await _panel_store(session)
    if store is None:
        session.add(BackupStore(tenant_id="", secret=encrypt(key)))
    else:
        store.secret = encrypt(key)
    await session.flush()
    return key


async def confirm_recovery_key(session: AsyncSession, typed: str) -> bool:
    store = await _panel_store(session)
    key = decrypt(store.secret) if store else ""
    if not key or not secrets.compare_digest(_in_groups(typed), key):
        return False
    storage = await the_storage(session)
    storage.recovery_confirmed_at = storage.recovery_confirmed_at or utc_now()
    return True


async def _panel_store(session: AsyncSession) -> BackupStore | None:
    return await session.scalar(select(BackupStore).where(BackupStore.tenant_id == ""))


async def connect_storage(
    session: AsyncSession, provider: Backblaze, *, bucket: str, key_id: str, secret: str,
    leave_old: bool = False,
) -> BackupStorage:
    """Asks Backblaze first: what can't be used isn't kept. ``leave_old``: backups that are only
    in the bucket before this one may leave the panel. Another bucket is saved at once, before
    the next backup may start."""
    try:
        facts = await provider.look(key_id, secret, bucket)
    except ProviderAPIError as exc:
        if exc.refused:
            raise BackupsNotReady(_REFUSED) from exc
        raise
    if problem := facts.why_unusable():
        raise BackupsNotReady(problem)
    storage = await the_storage(session)

    def use() -> BackupStorage:
        storage.endpoint, storage.bucket = facts.endpoint, bucket
        storage.key_id, storage.secret = key_id, encrypt(secret)
        _judge(storage, facts.why_unprotected(bucket))
        return storage

    if not storage.bucket or (storage.bucket, storage.endpoint) == (bucket, facts.endpoint):
        return use()
    # A copy to the old bucket that ends later would be written down as one in the new bucket.
    async with turn_now(_BUSY):
        only_there = await session.scalar(
            select(func.count()).select_from(Backup)
            .where(Backup.away_id != "", Backup.here_id == "")
        )
        if only_there and not leave_old:
            many = "1 backup is" if only_there == 1 else f"{only_there} backups are"
            raise BackupsNotReady(f"{many} only in {storage.bucket}, and couldn't be restored here any more.")
        await _start_anew(session)
        use()
        await session.commit()
    return storage


async def _start_anew(session: AsyncSession) -> None:
    """The copies are in the old bucket. What is still on this server is copied to the new one."""
    await session.execute(update(BackupStore).values(ready_away=False))
    await session.execute(update(Backup).where(Backup.away_id != "").values(away_id="", away_status=""))
    await session.execute(
        update(Backup).where(Backup.status == OK, Backup.here_id != "").values(
            away_status=ERROR, away_error="The storage was changed. It is copied again.",
            away_tried_at=Backup.created_at,
        )
    )


async def check_storage(session: AsyncSession, provider: Backblaze) -> BackupStorage:
    """Whether it still is as it was when it was connected. Copies go on either way: a copy that
    a thief could delete is better than none."""
    storage = await the_storage(session)
    if not storage.bucket:
        return storage
    try:
        facts = await provider.look(storage.key_id, decrypt(storage.secret), storage.bucket)
    except ProviderAPIError as exc:
        if exc.refused:
            _judge(storage, _REFUSED)
        elif exc.status_code in (403, 404):
            _judge(storage, str(exc))
        else:  # Not answering says nothing about the bucket, for a while.
            seen = storage.checked_at
            if seen and utc_now() - (seen if seen.tzinfo else seen.replace(tzinfo=UTC)) > _SILENCE:
                storage.protected = False
            storage.problem = "Backblaze didn't answer when the storage was last checked."
        return storage
    _judge(storage, facts.why_unusable() or facts.why_unprotected(storage.bucket))
    return storage


def _judge(storage: BackupStorage, problem: str) -> None:
    storage.checked_at = utc_now()
    storage.problem = problem[:500]
    storage.protected = not problem
