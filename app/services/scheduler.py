"""In-process cron scheduler — fires due ScheduledJobs at each minute boundary.

A single asyncio task started in the app lifespan. Every minute it loads enabled jobs, matches
them against the wall clock (UTC) with the dependency-free ``cron_matches``, makes the outbound
HTTP call, and records a JobRun. Errors never kill the loop. Suited to a single-instance panel;
a multi-instance deploy would move this to a leader/queue (documented follow-up).
"""

import asyncio
import logging
import time
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models.job import JOB_STATUS_ERROR, JOB_STATUS_OK, JobRun, ScheduledJob
from app.services.cron import cron_matches
from app.services.docker_engine import DockerEngine
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService

logger = logging.getLogger("tetra.scheduler")

JOBS_AT_ONCE = 10


async def _execute(http_client: httpx.AsyncClient, job: ScheduledJob, patience: float = 30.0) -> tuple[str, str, int]:
    start = time.monotonic()
    try:
        resp = await http_client.request(job.method, job.url, timeout=patience)
        duration = int((time.monotonic() - start) * 1000)
        if resp.status_code < 400:
            return JOB_STATUS_OK, str(resp.status_code), duration
        return JOB_STATUS_ERROR, f"HTTP {resp.status_code}"[:500], duration
    except Exception as exc:  # noqa: BLE001 — a mistyped address raises many things
        return JOB_STATUS_ERROR, str(exc)[:500], int((time.monotonic() - start) * 1000)


async def run_due_jobs(http_client: httpx.AsyncClient, now: datetime) -> int:
    """Run every enabled job whose cron matches ``now``. Returns how many fired.

    Jobs of teams that switched the plugin off stay as they are and don't catch up later. No
    session is open while an address is waited for: SQLite has one writer.
    """
    async with session_scope() as session:
        paused = await PluginStateService(session, get_settings()).paused("cron")
        jobs = await session.scalars(select(ScheduledJob).where(ScheduledJob.enabled.is_(True)))
        due = [
            (job, float((await plugin_settings(session, "cron", job.tenant_id))["patience"]))
            for job in jobs.all()
            if cron_matches(job.cron, now) and not paused.covers(job.tenant_id)
        ]
    turns = asyncio.Semaphore(JOBS_AT_ONCE)

    async def run(job: ScheduledJob, patience: float) -> None:
        async with turns:
            try:
                await _record_run(job.id, now, await _execute(http_client, job, patience))
            except Exception:  # noqa: BLE001 — one team's job must never stop another's
                logger.exception("scheduled job %s wasn't recorded", job.id)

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


async def run_database_backups(now: datetime) -> int:
    """Start scheduled managed-database backups (they run as background tasks)."""
    from app.modules.databases.service import run_scheduled_backups

    return await run_scheduled_backups(now)


async def delete_old_page_views(now: datetime) -> None:
    """Once a night."""
    if (now.hour, now.minute) == (3, 17):
        from app.modules.analytics.counting import delete_old_views

        logger.info("deleted %d old page view(s)", await delete_old_views())


async def scheduler_loop(app) -> None:
    uptime_enabled = getattr(app.state, "uptime_checks_enabled", True)
    try:
        from app.modules.databases.service import mark_interrupted_operations

        await mark_interrupted_operations()
    except Exception:  # noqa: BLE001 — recovery must never stop the scheduler
        logger.exception("could not close interrupted database backups")
    try:
        from app.modules.backups.nightly import recover

        recover()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("could not put interrupted backups right")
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
        tick = datetime.now(UTC).replace(second=0, microsecond=0)
        try:
            fired = await run_due_jobs(app.state.http_client, tick)
            if fired:
                logger.info("scheduler fired %d job(s) at %s", fired, tick.isoformat())
        except Exception:  # noqa: BLE001 — a scheduler error must never kill the loop
            logger.exception("scheduler tick failed")
        try:
            backups = await run_database_backups(tick)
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
            from app.modules.analytics.counting import count_new

            await count_new()
        except Exception:  # noqa: BLE001 — what wasn't counted now is counted the next time
            logger.exception("the router's requests couldn't be counted")
        try:
            await delete_old_page_views(tick)
        except Exception:  # noqa: BLE001 — cleaning up must never kill the loop
            logger.exception("old page views couldn't be deleted")
        if uptime_enabled:
            try:
                checked = await run_uptime_checks()
                if checked:
                    logger.debug("uptime probed %d monitor(s) at %s", checked, tick.isoformat())
            except Exception:  # noqa: BLE001 — uptime probing must never kill the loop
                logger.exception("uptime check tick failed")


def start_scheduler(app) -> None:
    app.state._scheduler_task = asyncio.create_task(scheduler_loop(app))


async def stop_scheduler(app) -> None:
    task = getattr(app.state, "_scheduler_task", None)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    from app.modules.backups.nightly import stop_work

    await stop_work()
