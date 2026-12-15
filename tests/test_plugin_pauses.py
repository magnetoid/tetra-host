"""What stands still while a plugin is off, and what doesn't."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select

from app.db import close_db, init_db, session_scope
from app.models import JobRun, PluginSwitch, ScheduledJob, UptimeMonitor
from app.modules.databases.service import run_scheduled_backups
from app.services.scheduler import run_due_jobs
from app.services.uptime import UptimeService
from tests.test_databases import _headers, _seed, engine_fakes  # noqa: F401  (fixture)

NOON = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
ACME, OTHER = "tenant-acme", "tenant-other"


def run(scenario):
    async def go():
        await init_db()
        try:
            return await scenario()
        finally:
            await close_db()

    return asyncio.run(go())


async def add(*rows) -> None:
    async with session_scope() as session:
        session.add_all(rows)


def off(key: str, tenant_id: str = "") -> PluginSwitch:
    return PluginSwitch(plugin_key=key, tenant_id=tenant_id, enabled=False)


def job(tenant_id: str) -> ScheduledJob:
    return ScheduledJob(
        tenant_id=tenant_id, name="ping", url=f"https://{tenant_id}.example/", cron="* * * * *"
    )


async def tick(now: datetime = NOON) -> tuple[int, list[str]]:
    """One minute of the scheduler: how many it says ran, and the hosts it really called."""
    called: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        called.append(request.url.host)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        return await run_due_jobs(client, now), called


async def rows(model) -> list:
    async with session_scope() as session:
        return list((await session.scalars(select(model))).all())


def test_jobs_of_a_team_with_cron_off_do_not_run():
    async def scenario():
        await add(job(ACME), job(OTHER), off("cron", ACME))
        assert await tick() == (1, [f"{OTHER}.example"])
        assert [r.tenant_id for r in await rows(JobRun)] == [OTHER]
        paused = next(j for j in await rows(ScheduledJob) if j.tenant_id == ACME)
        assert paused.enabled is True and paused.last_run_at is None

    run(scenario)


def test_no_job_runs_when_cron_is_off_for_the_platform():
    async def scenario():
        await add(job(ACME), job(OTHER), off("cron"))
        assert await tick() == (0, [])

    run(scenario)


def test_a_job_runs_again_once_and_does_not_catch_up():
    async def scenario():
        await add(job(ACME), off("cron", ACME))
        for minute in range(3):
            await tick(NOON + timedelta(minutes=minute))
        async with session_scope() as session:
            await session.execute(delete(PluginSwitch))
        assert await tick(NOON + timedelta(minutes=3)) == (1, [f"{ACME}.example"])

    run(scenario)


@pytest.mark.parametrize(("level", "checked"), [(ACME, ["other.example"]), ("", [])])
def test_uptime_checks_and_alerts_pause(level, checked):
    async def scenario():
        await add(
            UptimeMonitor(tenant_id=ACME, url="https://acme.example", status="up"),
            UptimeMonitor(tenant_id=OTHER, url="https://other.example", status="up"),
            off("uptime", level),
        )
        probed, alerted = [], []

        def down(request: httpx.Request) -> httpx.Response:
            probed.append(request.url.host)
            return httpx.Response(500)

        async def notify(tenant_id, event, payload):
            alerted.append(tenant_id)

        async with session_scope() as session:
            service = UptimeService(session, transport=httpx.MockTransport(down))
            assert await service.run_all_due(notify) == len(checked)
        assert probed == checked
        assert alerted == [OTHER for _ in checked]
        acme = next(m for m in await rows(UptimeMonitor) if m.tenant_id == ACME)
        assert (acme.status, acme.last_checked_at) == ("up", None)

    run(scenario)


def test_backups_go_on_when_databases_is_off(client, engine_fakes):  # noqa: F811
    asyncio.run(_seed("acme"))
    headers = _headers(client, "acme")
    created = client.post(
        "/api/v1/databases", json={"name": "blog-db", "engine": "postgres"}, headers=headers
    ).json()
    scheduled = client.patch(
        f"/api/v1/databases/{created['id']}", json={"backup_cron": "0 3 * * *"}, headers=headers
    )
    assert scheduled.status_code == 200, scheduled.text

    async def backup() -> int:
        await add(off("databases"))
        started = await run_scheduled_backups(datetime(2026, 12, 15, 3, 0, tzinfo=UTC))
        await asyncio.sleep(0.3)  # it runs in the background
        return started

    assert asyncio.run(backup()) == 1
    assert client.get("/api/v1/databases", headers=headers).status_code == 404
