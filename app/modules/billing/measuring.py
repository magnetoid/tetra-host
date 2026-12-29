"""Measuring what apps use: memory and processor every five minutes, disk once a day.

One question to Docker answers for the whole server. No database session is open while it is waited
for: SQLite has one writer.
"""

import asyncio
import logging
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.config import get_settings
from app.db import session_scope
from app.models.usage import ALL, UsageDay, UsageHour
from app.services.docker_engine import MEASURER, DockerEngine, DockerEngineError, Use
from app.services.plugin_state import PluginStateService
from app.services.stack_names import stack_owners

logger = logging.getLogger(__name__)

EVERY = timedelta(minutes=5)
# When most of the nightly work is done, in UTC.
DISK_FROM_HOUR = 4
DISK_SECONDS = 900
KEEP_HOURS = 90 * 24
KEEP_DAYS = 366

_begun: datetime | None = None
_rounds: dict[str, asyncio.Task] = {}


def _hour(at: datetime) -> int:
    return int(at.timestamp()) // 3600


def _day(at: datetime) -> int:
    return int(at.timestamp()) // 86_400


async def _measured_stacks() -> dict[str, str]:
    """The stacks of the teams that have Usage, and whose each is."""
    async with session_scope() as session:
        off = await PluginStateService(session, get_settings()).paused("usage")
        owners = await stack_owners(session)
        return {stack: team for stack, team in owners.items() if not off.covers(team)}


async def measure(engine: DockerEngine, at: datetime) -> int:
    """One round. Answers how many stacks were running."""
    owners = await _measured_stacks()
    if not owners:
        return 0
    running = {stack: use for stack, use in (await engine.use_by_stack()).items() if stack in owners}
    # Docker couldn't measure all of a team's apps: this round isn't counted for it.
    unknown = {owners[stack] for stack, use in running.items() if use is None}
    if unknown:
        logger.info("a round isn't counted for %d team(s): Docker was too slow", len(unknown))
    running = {stack: use for stack, use in running.items() if use and owners[stack] not in unknown}
    # A team whose apps all stand still uses nothing, which is known.
    teams = {team: Use(0, 0) for team in owners.values() if team not in unknown}
    for stack, use in running.items():
        so_far = teams[owners[stack]]
        teams[owners[stack]] = Use(so_far.cpu + use.cpu, so_far.memory + use.memory)
    found = {(owners[stack], stack): use for stack, use in running.items()}
    found |= {(team, ALL): use for team, use in teams.items()}
    async with session_scope() as session:
        # Docker took a while. An app that was removed meanwhile left its name to the next one.
        now = await stack_owners(session)
        found = {(team, stack): use for (team, stack), use in found.items() if stack == ALL or now.get(stack) == team}
        for table, when in ((UsageHour, _hour(at)), (UsageDay, _day(at))):
            there = await session.scalars(select(table).where(table.at == when))
            rows = {(row.tenant_id, row.stack): row for row in there}
            for (team, stack), use in found.items():
                row = rows.get((team, stack))
                if row is None:
                    row = table(
                        tenant_id=team, at=when, stack=stack, samples=0, cpu=0, memory=0, memory_most=0
                    )
                    session.add(row)
                row.samples += 1
                row.cpu += use.cpu
                row.memory += use.memory
                row.memory_most = max(row.memory_most, use.memory)
    return len(running)


# ── Disk ─────────────────────────────────────────────────────────────────


async def disk_is_due(at: datetime) -> bool:
    if at.hour < DISK_FROM_HOUR:
        return False
    async with session_scope() as session:
        return await session.get(UsageDay, (ALL, _day(at), ALL)) is None


async def _keep_disk(team: str, day: int, stack: str, size: int) -> None:
    async with session_scope() as session:
        row = await session.get(UsageDay, (team, day, stack))
        if row is None:
            row = UsageDay(tenant_id=team, at=day, stack=stack, samples=0, cpu=0, memory=0, memory_most=0)
            session.add(row)
        row.disk = size


async def _measured_already(day: int) -> set[str]:
    async with session_scope() as session:
        rows = select(UsageDay.stack).where(UsageDay.at == day, UsageDay.disk.is_not(None))
        return set(await session.scalars(rows))


async def _size(engine: DockerEngine, stack: str, volumes: list[str]) -> int:
    if not volumes:
        return 0
    async with asyncio.timeout(DISK_SECONDS):
        return await engine.size_of_volumes(
            volumes, name=f"{MEASURER}{stack}", image=get_settings().import_helper_image
        )


async def measure_disk(engine: DockerEngine, at: datetime) -> None:
    """How large the volumes of each stack are, one stack at a time. After a restart it goes on where
    it was. What can't be measured stays unknown until the next day. Then the numbers that are too
    old go."""
    await engine.remove_named(MEASURER)
    day = _day(at)
    for stack in sorted((await _measured_stacks()).keys() - await _measured_already(day)):
        try:
            # Asked for again each time: all of this can take hours, and apps go meanwhile.
            team = (await _measured_stacks()).get(stack)
            if team is not None:
                volumes = (await engine.volumes_by_stack()).get(stack, [])
                await _keep_disk(team, day, stack, await _size(engine, stack, volumes))
        except Exception as exc:  # noqa: BLE001 — one mustn't keep the others waiting
            logger.warning("the volumes of %s couldn't be measured: %s", stack, exc)
    await _keep_disk(ALL, day, ALL, 0)
    async with session_scope() as session:
        await session.execute(delete(UsageHour).where(UsageHour.at < _hour(at) - KEEP_HOURS))
        await session.execute(delete(UsageDay).where(UsageDay.at < day - KEEP_DAYS))


# ── Beside the scheduler ─────────────────────────────────────────────────


def _start(what: str, work: Coroutine[None, None, None]) -> None:
    async def guarded() -> None:
        try:
            await work
        except DockerEngineError as exc:
            logger.warning("%s couldn't be measured: %s", what, exc)
        except Exception:  # noqa: BLE001 — the next round tries again
            logger.exception("%s couldn't be measured", what)

    _rounds[what] = asyncio.create_task(guarded())


def _is_running(what: str) -> bool:
    return what in _rounds and not _rounds[what].done()


async def _round(now: datetime) -> None:
    engine = DockerEngine(docker_bin=get_settings().docker_bin)
    # Disk can take an hour, and mustn't keep the next rounds waiting.
    if not _is_running("disk") and await disk_is_due(now):
        _start("disk", measure_disk(engine, now))
    await measure(engine, now)


def tick(now: datetime | None = None) -> None:
    """Called every minute. A round that takes long has none beside it."""
    global _begun
    now = now or datetime.now(UTC)
    if _is_running("use") or (_begun is not None and timedelta(0) <= now - _begun < EVERY):
        return
    _begun = now
    _start("use", _round(now))


async def stop() -> None:
    global _begun
    left = [task for task in _rounds.values() if not task.done()]
    for task in left:
        task.cancel()
    await asyncio.gather(*left, return_exceptions=True)
    _rounds.clear()
    _begun = None
