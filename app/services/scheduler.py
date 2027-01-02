"""In-process cron scheduler — fires due ScheduledJobs at each minute boundary.

A single asyncio task started in the app lifespan. Every minute it loads enabled jobs, matches
them against the wall clock (UTC) with the dependency-free ``cron_matches``, makes the outbound
HTTP call, and records a JobRun. Errors never kill the loop. What waits for addresses (cron jobs,
uptime checks) runs beside the loop, and minutes that the loop was late for are made up for. Suited to a single-instance panel;
a multi-instance deploy would move this to a leader/queue (documented follow-up).
"""

import asyncio
import logging
import time
from collections.abc import Callable, Collection, Coroutine
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models.job import JOB_STATUS_ERROR, JOB_STATUS_OK, JobRun, ScheduledJob
from app.services import outbox
from app.services.audit import forget_addresses
from app.services.cron import cron_matches
from app.services.docker_engine import DockerEngine
from app.services.http import ProviderAPIError
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService

logger = logging.getLogger("tetra.scheduler")

JOBS_AT_ONCE = 10
# After a longer pause than this many minutes, what was due before stays undone.
CATCH_UP_MINUTES = 60

# Jobs whose address is still waited for. They aren't started a second time meanwhile.
_waiting: set[str] = set()


async def _execute(http_client: httpx.AsyncClient, job: ScheduledJob, patience: float = 30.0) -> tuple[str, str, int]:
    start = time.monotonic()
    try:
        # The timeout of httpx is for each piece of the answer. This one is for all of it.
        async with asyncio.timeout(patience):
            resp = await http_client.request(job.method, job.url, timeout=patience)
        duration = int((time.monotonic() - start) * 1000)
        if resp.status_code < 400:
            return JOB_STATUS_OK, str(resp.status_code), duration
        return JOB_STATUS_ERROR, f"HTTP {resp.status_code}"[:500], duration
    except (TimeoutError, httpx.TimeoutException):
        return JOB_STATUS_ERROR, f"No answer within {patience:g} seconds.", int((time.monotonic() - start) * 1000)
    except Exception as exc:  # noqa: BLE001 — a mistyped address raises many things
        return JOB_STATUS_ERROR, str(exc)[:500], int((time.monotonic() - start) * 1000)


async def run_due_jobs(http_client: httpx.AsyncClient, *minutes: datetime) -> int:
    """Run every enabled job whose cron matches one of ``minutes``, once. Returns how many fired.

    Jobs of teams that switched the plugin off stay as they are and don't catch up later. No
    session is open while an address is waited for: SQLite has one writer.
    """
    async with session_scope() as session:
        paused = await PluginStateService(session, get_settings()).paused("cron")
        jobs = await session.scalars(select(ScheduledJob).where(ScheduledJob.enabled.is_(True)))
        due = [
            (job, float((await plugin_settings(session, "cron", job.tenant_id))["patience"]))
            for job in jobs.all()
            if any(cron_matches(job.cron, minute) for minute in minutes)
            and not paused.covers(job.tenant_id)
        ]
    due = [(job, patience) for job, patience in due if job.id not in _waiting]
    _waiting.update(job.id for job, _ in due)
    turns = asyncio.Semaphore(JOBS_AT_ONCE)

    async def run(job: ScheduledJob, patience: float) -> None:
        try:
            async with turns:
                await _record_run(job.id, minutes[-1], await _execute(http_client, job, patience))
        except Exception:  # noqa: BLE001 — one team's job must never stop another's
            logger.exception("scheduled job %s wasn't recorded", job.id)
        finally:
            _waiting.discard(job.id)

    await asyncio.gather(*(run(*one) for one in due))
    return len(due)


async def _record_run(job_id: str, now: datetime, answer: tuple[str, str, int]) -> None:
    status, detail, duration = answer
    async with session_scope() as session:
        job = await session.get(ScheduledJob, job_id)
        if job is None:  # Removed while its address was waited for.
            return
        if status == JOB_STATUS_ERROR:
            logger.warning("scheduled job %s (%s) failed: %s", job.id, job.name, detail)
        session.add(
            JobRun(
                job_id=job.id, tenant_id=job.tenant_id, status=status,
                detail=detail, duration_ms=duration,
            )
        )
        job.last_run_at = now
        job.last_status = status
        job.last_detail = detail


async def run_uptime_checks() -> int:
    """Probe every enabled uptime monitor and alert on transitions. Self-contained
    (own session + own per-probe clients); imported lazily so the scheduler module
    stays dependency-light."""
    from app.services.uptime import UptimeService

    async with session_scope() as session:
        return await UptimeService(session).run_all_due()


async def run_database_backups(*minutes: datetime) -> int:
    """Start scheduled managed-database backups (they run as background tasks)."""
    from app.modules.databases.service import run_scheduled_backups

    return await run_scheduled_backups(*minutes)


async def add_up_visits(now: datetime) -> None:
    """Once a night."""
    if (now.hour, now.minute) == (3, 17):
        from app.modules.analytics.summing import add_up_days, delete_old

        logger.info("added up %d day(s) of visits", await add_up_days())
        logger.info("deleted %d old page view(s)", await delete_old())


async def forget_old_addresses(now: datetime) -> None:
    """Once a night."""
    if (now.hour, now.minute) == (3, 23):
        logger.info("%d old sign-in(s) no longer say where from", await forget_addresses(now))


async def forget_old_attacks(now: datetime) -> None:
    """Once a night."""
    if (now.hour, now.minute) == (3, 29):
        from app.modules.crowdsec.attacks import forget_old

        logger.info("deleted %d old attack(s)", await forget_old(now))


async def drop_unused_deploy_keys(now: datetime) -> None:
    """Once an hour."""
    if now.minute == 41:
        from app.services.deploy_keys import drop_unused

        if dropped := await drop_unused(now):
            logger.info("removed %d deploy key(s) that no app uses", dropped)


async def _popular_round(http_client: httpx.AsyncClient, now: datetime) -> None:
    from app.modules.apps.popular import count_when_due

    try:
        if await count_when_due(http_client, now):
            logger.info("counted what is popular on GitHub")
    except ProviderAPIError as exc:  # The last list stays, and the next hour tries again.
        logger.warning("what is popular on GitHub couldn't be counted: %s", exc)
    except Exception:  # noqa: BLE001 — as above
        logger.exception("what is popular on GitHub couldn't be counted")


def _this_minute() -> datetime:
    return datetime.now(UTC).replace(second=0, microsecond=0)


def _minutes_since(last: datetime, now: datetime) -> list[datetime]:
    """Every minute after ``last`` up to ``now``: a tick can take longer than a minute, and what is
    due once a day would be left out for that day."""
    late = min(int((now - last).total_seconds()) // 60, CATCH_UP_MINUTES)
    return [now - timedelta(minutes=n) for n in reversed(range(late))]


async def _jobs_round(http_client: httpx.AsyncClient, minutes: list[datetime]) -> None:
    try:
        if fired := await run_due_jobs(http_client, *minutes):
            logger.info("scheduler fired %d job(s) at %s", fired, minutes[-1].isoformat())
    except Exception:  # noqa: BLE001 — the next minute has a round of its own
        logger.exception("scheduler tick failed")


async def _uptime_round() -> None:
    try:
        if checked := await run_uptime_checks():
            logger.debug("uptime probed %d monitor(s)", checked)
    except Exception:  # noqa: BLE001 — as above
        logger.exception("uptime check tick failed")


async def _mail_round() -> None:
    try:
        await outbox.send_due()
    except Exception:  # noqa: BLE001 — what wasn't sent now is sent the next time
        logger.exception("the panel's email couldn't be sent")


async def _take_back(app, cut_off: Collection[str]) -> None:
    from app.modules.apps.unfinished import take_back_unfinished

    try:
        await take_back_unfinished(app, cut_off)
    except Exception:  # noqa: BLE001 — nobody waits for it
        logger.exception("could not take back interrupted installs")


async def scheduler_loop(app, cut_off: Collection[str] = ()) -> None:
    beside: set[asyncio.Task] = set()

    def start(round_: Coroutine[None, None, None]) -> asyncio.Task:
        task = asyncio.create_task(round_)
        beside.add(task)
        task.add_done_callback(beside.discard)
        return task

    try:
        await _loop(app, start, cut_off)
    finally:
        left = list(beside)
        for task in left:
            task.cancel()
        await asyncio.gather(*left, return_exceptions=True)


async def _loop(
    app, start: Callable[[Coroutine[None, None, None]], asyncio.Task], cut_off: Collection[str]
) -> None:
    last = _this_minute()
    uptime_enabled = getattr(app.state, "uptime_checks_enabled", True)
    uptime_round: asyncio.Task | None = None
    mail_round: asyncio.Task | None = None
    popular_round: asyncio.Task | None = None
    start(_take_back(app, cut_off))
    try:
        from app.modules.apps.upkeep import keep_installed_templates_up

        await keep_installed_templates_up()
    except Exception:  # noqa: BLE001 — Docker may be down, and the panel must start anyway
        logger.exception("installed templates couldn't be given a restart rule")
    try:
        await DockerEngine(docker_bin=get_settings().docker_bin).let_router_in_everywhere()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("the router couldn't be connected to the apps")
    try:
        from app.modules.domains.upkeep import log_requests_of_own_domains

        await log_requests_of_own_domains(DockerEngine(docker_bin=get_settings().docker_bin))
    except Exception:  # noqa: BLE001 — as above
        logger.exception("the routes of own domains couldn't be made again")
    while True:
        now = datetime.now(UTC)
        await asyncio.sleep(max(1.0, 60 - now.second - now.microsecond / 1_000_000))
        tick = _this_minute()
        minutes, last = _minutes_since(last, tick), tick
        if not minutes:  # Awake a moment too early, or the clock was set back.
            continue
        start(_jobs_round(app.state.http_client, minutes))
        # The next round waits for the end of this one.
        if uptime_enabled and (uptime_round is None or uptime_round.done()):
            uptime_round = start(_uptime_round())
        if mail_round is None or mail_round.done():
            mail_round = start(_mail_round())
        if any(minute.minute == 47 for minute in minutes) and (popular_round is None or popular_round.done()):
            popular_round = start(_popular_round(app.state.http_client, tick))
        try:
            backups = await run_database_backups(*minutes)
            if backups:
                logger.info("started %d scheduled database backup(s)", backups)
        except Exception:  # noqa: BLE001 — a backup error must never kill the loop
            logger.exception("database backup tick failed")
        try:
            from app.modules.backups.nightly import tick as back_up

            queued = await back_up(tick, app.state.http_client)
            if queued:
                logger.info("%d backup(s) wait", queued)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("backup tick failed")
        try:
            from app.modules.billing.measuring import tick as measure_use

            measure_use(tick)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("what apps use couldn't be measured")
        try:
            from app.modules.analytics.counting import count_new

            await count_new()
        except Exception:  # noqa: BLE001 — what wasn't counted now is counted the next time
            logger.exception("the router's requests couldn't be counted")
        try:
            from app.modules.crowdsec.watching import tick as watch_for_attacks

            watch_for_attacks(tick)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("attacks couldn't be looked for")
        try:
            from app.modules.mcp.connections import tidy

            if any(minute.minute == 17 for minute in minutes):
                await tidy(tick)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("old codes and tokens of AI apps couldn't be deleted")
        try:
            for minute in minutes:
                await add_up_visits(minute)
        except Exception:  # noqa: BLE001 — cleaning up must never kill the loop
            logger.exception("old page views couldn't be deleted")
        try:
            for minute in minutes:
                await forget_old_addresses(minute)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("addresses of old sign-ins couldn't be deleted")
        try:
            for minute in minutes:
                await forget_old_attacks(minute)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("old attacks couldn't be deleted")
        try:
            for minute in minutes:
                await drop_unused_deploy_keys(minute)
        except Exception:  # noqa: BLE001 — as above
            logger.exception("unused deploy keys couldn't be removed")


async def _find_what_was_cut_off() -> set[str]:
    """Ends or picks up what the panel was doing when it stopped, and gives the installs that have to
    be taken back. None of it waits for Docker."""
    installs: set[str] = set()
    try:
        from app.modules.databases.service import mark_interrupted_operations

        await mark_interrupted_operations()
    except Exception:  # noqa: BLE001 — recovery must never stop the panel
        logger.exception("could not close interrupted database backups")
    try:
        from app.modules.apps.unfinished import unfinished_installs

        installs = await unfinished_installs()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("could not look for interrupted installs")
    try:
        from app.modules.importers.service import recover_interrupted

        await recover_interrupted()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("could not end interrupted imports")
    try:
        from app.modules.backups.nightly import recover

        recover()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("could not put interrupted backups right")
    return installs


async def start_scheduler(app) -> None:
    """Wait for this before the panel answers anybody: what somebody begins after it isn't taken for
    something that was cut off."""
    app.state._scheduler_task = asyncio.create_task(scheduler_loop(app, await _find_what_was_cut_off()))


async def stop_scheduler(app) -> None:
    task = getattr(app.state, "_scheduler_task", None)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    from app.modules.backups.nightly import stop_work
    from app.modules.billing.measuring import stop as stop_measuring
    from app.modules.crowdsec.watching import stop as stop_watching

    await stop_watching()
    await stop_measuring()
    await stop_work()
