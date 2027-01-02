"""What the panel does with CrowdSec every minute, beside the scheduler: it keeps it running while a
platform admin wants it, sends it what is new in the router's log, and asks what it found.

How far the log was sent is saved after each part that CrowdSec took, so a restart loses nothing and
sends at most one part twice.
"""

import asyncio
import hashlib
import logging
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import AttackWatch
from app.modules.crowdsec import attacks, engine, notices
from app.modules.crowdsec.lines import for_engine
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import edge_enabled
from app.services.http import ProviderAPIError
from app.services.plugin_state import PLATFORM, PluginStateService
from app.services.router_log import new_lines
from app.services.secrets import decrypt, encrypt
from app.times import aware, utc_now

logger = logging.getLogger("tetra.security")

# Lines that are sent at once. CrowdSec takes 10 MB.
PART = 2000
# What is older says little about who attacks now.
_LATEST = timedelta(hours=1)
# An attack is known by when it began, and is found only once it went on for a while.
_LOOK_BACK = timedelta(hours=1)
# When the platform's own team is told that nobody watches.
_LATE = timedelta(minutes=15)
# CrowdSec forgets after a week.
_LONGEST = timedelta(days=7)

Reach = Callable[[str, str], engine.CrowdSec]

_round: asyncio.Task | None = None


def _as_docker_writes(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.000000000Z")


async def watch_of(session: AsyncSession, *, lock: bool = False) -> AttackWatch | None:
    asked = select(AttackWatch).where(AttackWatch.id == 1)
    return await session.scalar(asked.with_for_update() if lock else asked)


async def want(session: AsyncSession, wanted: bool, now: datetime) -> bool:
    """Whether that changed anything. What was written into the log before isn't looked at."""
    row = await watch_of(session, lock=True)
    if row is None:
        if not wanted:
            return False
        row = AttackWatch(
            id=1, wanted=False, password_enc=encrypt(secrets.token_urlsafe(32)),
            feed_key_enc=encrypt(secrets.token_urlsafe(32)),
        )
        session.add(row)
    if row.wanted == wanted:
        return False
    row.wanted, row.wanted_at, row.seen_at, row.problem, row.told = wanted, now, None, "", False
    row.read_to = _as_docker_writes(now)
    await session.flush()
    return True


async def _save(**values: object) -> None:
    async with session_scope() as session:
        row = await watch_of(session, lock=True)
        if row is not None:
            for name, value in values.items():
                setattr(row, name, value)


async def _send_log(docker: DockerEngine, crowdsec: engine.CrowdSec, read_to: str, now: datetime) -> None:
    oldest = max(read_to, _as_docker_writes(now - _LATEST))
    lines, _ = await new_lines(docker, get_settings().edge_container, oldest)
    lines.sort(key=lambda line: line[0])  # Docker gives what was written as errors after all the rest.
    for start in range(0, len(lines), PART):
        part = lines[start : start + PART]
        if said := [made for _, line in part if (made := for_engine(line))]:
            await crowdsec.feed(said)
        await _save(read_to=part[-1][0])


async def _start(docker: DockerEngine, compose: str, runs: str) -> None:
    logger.info("starting CrowdSec")
    await docker.deploy_stack(engine.STACK, compose)
    await _save(runs=runs)


async def one_round(now: datetime, docker: DockerEngine, reach: Reach) -> None:
    async with session_scope() as session:
        row = await watch_of(session)
        if row is None:
            return
        wanted = row.wanted and edge_enabled()
        on = wanted and await PluginStateService(session, get_settings()).is_on("crowdsec", PLATFORM)
        ran, read_to = row.runs, row.read_to
        password, feed_key = decrypt(row.password_enc), decrypt(row.feed_key_enc)
        since, told = aware(row.seen_at or row.wanted_at or now), row.told
    if not on:
        if ran:
            logger.info("stopping CrowdSec")
            await docker.remove_stack(engine.STACK)
            await _save(runs="", seen_at=None)
        return

    compose = engine.stack(get_settings(), password, feed_key)
    runs = hashlib.sha256(compose.encode()).hexdigest()
    problem = ""
    try:
        if ran != runs:
            await _start(docker, compose, runs)
        crowdsec = reach(password, feed_key)
        try:
            await _send_log(docker, crowdsec, read_to, now)
            found = await crowdsec.attacks_since(int(min(now - since + _LOOK_BACK, _LONGEST).total_seconds()))
        except ProviderAPIError as exc:
            logger.info("CrowdSec doesn't answer: %s", exc.message)
            problem = "CrowdSec is starting." if ran != runs else "CrowdSec doesn't answer. It is being started again."
            if ran == runs:
                await _start(docker, compose, runs)
    except DockerEngineError as exc:
        logger.warning("CrowdSec can't be looked after: %s", exc)
        problem = f"Docker says: {exc.message}"[:300]
    if problem:
        late = not told and now - since > _LATE
        await _save(problem=problem, told=told or late)
        if late:
            await notices.tell_unwatched(since)
        return
    new = await attacks.keep(found, now)
    await _save(problem="", seen_at=now, told=False)
    await notices.tell_of_attacks(new, now)


# ── Beside the scheduler ─────────────────────────────────────────────────


async def _guarded(now: datetime) -> None:
    settings = get_settings()
    try:
        await one_round(
            now, DockerEngine(docker_bin=settings.docker_bin),
            lambda password, feed_key: engine.CrowdSec(settings, password, feed_key),
        )
    except DockerEngineError as exc:
        logger.warning("CrowdSec couldn't be stopped: %s", exc)
    except Exception:  # noqa: BLE001 — the next round tries again
        logger.exception("attacks couldn't be looked for")


def tick(now: datetime | None = None) -> None:
    """Called every minute, and when somebody switches it. Starting can take minutes, because its image
    is fetched first, so nothing waits for it and a round has none beside it."""
    global _round
    if _round is None or _round.done():
        _round = asyncio.create_task(_guarded(now or utc_now()))


async def stop() -> None:
    global _round
    if _round is not None and not _round.done():
        _round.cancel()
        await asyncio.gather(_round, return_exceptions=True)
    _round = None
