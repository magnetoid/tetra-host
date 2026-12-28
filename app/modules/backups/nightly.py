"""What the scheduler starts each minute. The work itself goes on beside it, one thing at a time,
because a large backup takes hours and the scheduler has other things to do."""

import asyncio
import logging
from datetime import datetime, timedelta

import httpx

from app.config import get_settings
from app.db import session_scope
from app.models.backup import BackupStorage
from app.modules.backups.mailboxes import Mailboxes
from app.modules.backups.restore import Restores
from app.modules.backups.runner import BackupRunner
from app.modules.backups.setup import check_storage
from app.modules.backups.stores import ones_turn
from app.services.backblaze import Backblaze
from app.times import aware, utc_now

logger = logging.getLogger("tetra.backups")

_EACH = timedelta(hours=1)
_worker: asyncio.Task | None = None
_last_upkeep: datetime | None = None
# Something may be half done: after a start, and after a problem that nobody expected.
_half_done = False


async def tick(now: datetime, client: httpx.AsyncClient) -> int:
    """Queue what is due and see that somebody works on it. Answers how many were queued."""
    if not get_settings().enable_provider_actions:
        return 0
    runner = BackupRunner()
    queued = int(await runner.run_due_panel(now)) + int(await runner.run_due_mail(now))
    queued += await runner.run_due(now)
    start_work(client, now=now)
    return queued


def start_work(client: httpx.AsyncClient | None = None, *, now: datetime | None = None) -> None:
    global _worker
    if _worker is None or _worker.done():
        _worker = asyncio.get_running_loop().create_task(_work(client, now))


async def stop_work() -> None:
    if _worker is not None and not _worker.done():
        _worker.cancel()
        await asyncio.gather(_worker, return_exceptions=True)


def recover() -> None:
    """When the panel starts. Going back from a restore that was cut off can take long, so it
    isn't waited for; everything else waits its turn behind it."""
    global _worker, _half_done
    _half_done = True
    if get_settings().enable_provider_actions:
        _worker = asyncio.get_running_loop().create_task(_recover())


async def _recover() -> bool:
    """Until it worked once, each minute tries again and nothing else is started."""
    global _half_done
    runner = BackupRunner()
    try:
        async with ones_turn():
            await runner.recover()
            await Restores(runner).recover()
            await Mailboxes(runner).recover()
    except Exception:  # noqa: BLE001 — Docker may be down, and the panel must go on anyway
        logger.exception("what was cut off couldn't be put right")
        return False
    _half_done = False
    return True


async def _work(client: httpx.AsyncClient | None, now: datetime | None) -> None:
    global _last_upkeep, _half_done
    if _half_done and not await _recover():
        return
    runner = BackupRunner()
    try:
        await runner.wake()
        await Mailboxes(runner).pick_up()
        while await runner.work():
            pass
        await runner.tell(utc_now())
        if now is None or (_last_upkeep is not None and now - _last_upkeep < _EACH):
            return
        _last_upkeep = now
        await runner.retry_away(now)
        await runner.drop_old(now)
        await runner.tidy_week(now)
        if client is not None:
            await _check_storage_daily(client, now)
    except Exception:  # noqa: BLE001 — the next minute starts again
        logger.exception("work on backups stopped")
        _half_done = True


async def _check_storage_daily(client: httpx.AsyncClient, now: datetime) -> None:
    async with session_scope() as session:
        storage = await session.get(BackupStorage, 1)
        if storage is None or not storage.bucket:
            return
        if storage.checked_at and now - aware(storage.checked_at) < timedelta(days=1):
            return
        await check_storage(session, Backblaze(client))
