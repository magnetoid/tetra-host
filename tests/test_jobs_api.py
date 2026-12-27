import asyncio
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.db import session_scope
from app.models import AdminUser, Plan, Tenant
from app.models.job import JobRun, ScheduledJob
from app.modules.auth.service import AuthService
from app.services.scheduler import _execute, run_due_jobs
from tests.other_writer import somebody_else_saves


async def _seed() -> str:
    async with session_scope() as session:
        auth = AuthService(session)
        plan = Plan(key="j_plan", name="J", max_apps=5, max_domains=0,
                    cpu_millicores=500, mem_mb=512, disk_mb=2048)
        session.add(plan)
        await session.flush()
        tenant = Tenant(name="J Tenant", slug="jt", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()
        session.add(AdminUser(
            tenant_id=tenant.id, email="owner@j.test", full_name="J Owner",
            password_hash=auth.hash_password("j-password"), is_active=True,
        ))
        # A foreign job to prove tenant-scoped access.
        session.add(ScheduledJob(
            tenant_id="other", name="foreign", cron="* * * * *", url="https://x.test", method="GET",
        ))
        return tenant.id


def _login(client) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": "owner@j.test", "password": "j-password"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_job_crud_and_tenant_scoping(client):
    asyncio.run(_seed())
    headers = _login(client)

    # invalid cron rejected
    bad = client.post("/api/v1/jobs", headers=headers,
                      json={"name": "x", "cron": "not valid", "url": "https://a.test"})
    assert bad.status_code == 422

    created = client.post("/api/v1/jobs", headers=headers,
                          json={"name": "ping", "cron": "*/5 * * * *", "url": "https://a.test/cron"})
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    assert created.json()["enabled"] is True

    listed = client.get("/api/v1/jobs", headers=headers).json()
    assert len(listed) == 1  # only own job, not the foreign one
    assert listed[0]["id"] == job_id

    disabled = client.patch(f"/api/v1/jobs/{job_id}", headers=headers, json={"enabled": False})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    # cannot touch another tenant's job
    assert client.get("/api/v1/jobs/does-not-exist/runs", headers=headers).status_code == 404

    assert client.delete(f"/api/v1/jobs/{job_id}", headers=headers).status_code == 200
    assert client.get("/api/v1/jobs", headers=headers).json() == []


def test_scheduler_fires_due_job_and_records_run(client):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, text="ok")

    async def setup_and_run() -> tuple[str, int]:
        async with session_scope() as session:
            auth = AuthService(session)
            plan = Plan(key="j_plan", name="J", max_apps=5, max_domains=0,
                        cpu_millicores=500, mem_mb=512, disk_mb=2048)
            session.add(plan)
            await session.flush()
            tenant = Tenant(name="J Tenant", slug="jt", status="active", plan_id=plan.id)
            session.add(tenant)
            await session.flush()
            session.add(AdminUser(
                tenant_id=tenant.id, email="owner@j.test", full_name="J Owner",
                password_hash=auth.hash_password("j-password"), is_active=True,
            ))
            job = ScheduledJob(
                tenant_id=tenant.id, name="tick", cron="* * * * *",
                url="https://hook.test/run", method="GET",
            )
            session.add(job)
            await session.flush()
            job_id = job.id
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            fired = await run_due_jobs(http, datetime(2026, 7, 10, 3, 4, tzinfo=UTC))
        return job_id, fired

    job_id, fired = asyncio.run(setup_and_run())
    assert fired >= 1
    assert "https://hook.test/run" in calls

    headers = _login(client)
    runs = client.get(f"/api/v1/jobs/{job_id}/runs", headers=headers).json()
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["detail"] == "200"


async def _add_jobs(*addresses: str) -> None:
    async with session_scope() as session:
        session.add_all([
            ScheduledJob(tenant_id=f"team-{i}", name=f"job {i}", cron="* * * * *", url=url)
            for i, url in enumerate(addresses)
        ])


async def _outcomes() -> dict[str, tuple[str, str]]:
    """What each job says of its last run, by address."""
    async with session_scope() as session:
        # Asked at once: between two questions, a run may be saved.
        found = (await session.execute(
            select(ScheduledJob, JobRun.id).outerjoin(JobRun, JobRun.job_id == ScheduledJob.id)
        )).all()
        assert all(bool(run) == bool(job.last_run_at) for job, run in found)
        return {job.url: (job.last_status, job.last_detail) for job, _ in found}


def test_others_can_save_while_jobs_wait_for_an_answer(client):
    async def slow(request: httpx.Request) -> httpx.Response:
        await somebody_else_saves()
        return httpx.Response(200)

    async def go():
        await _add_jobs("https://one.test/", "https://two.test/")
        async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as http:
            assert await run_due_jobs(http, datetime(2026, 7, 10, 3, 4, tzinfo=UTC)) == 2
        return await _outcomes()

    assert asyncio.run(go()) == {"https://one.test/": ("ok", "200"), "https://two.test/": ("ok", "200")}


def test_one_mistyped_address_doesnt_stop_the_other_jobs(client):
    async def go():
        await _add_jobs("https://one.test/", "https://typo.test:abc/", "https://two.test/")
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as http:
            assert await run_due_jobs(http, datetime(2026, 7, 10, 3, 4, tzinfo=UTC)) == 3
        return await _outcomes()

    assert asyncio.run(go()) == {
        "https://one.test/": ("ok", "200"), "https://typo.test:abc/": ("error", "Invalid port: 'abc'"),
        "https://two.test/": ("ok", "200"),
    }


def test_an_address_that_cant_be_read_is_refused(client):
    asyncio.run(_seed())
    headers = _login(client)
    job = {"name": "tick", "cron": "* * * * *", "url": "https://shop.example:abc/"}
    refused = client.post("/api/v1/jobs", headers=headers, json=job)
    assert (refused.status_code, refused.json()["detail"]) == (422, "URL must be a full http(s) address.")
    made = client.post("/api/v1/jobs", headers=headers, json={**job, "url": "https://shop.example/"}).json()
    assert client.patch(f"/api/v1/jobs/{made['id']}", headers=headers, json={"url": "https://"}).status_code == 422


def test_a_job_runs_once_however_many_minutes_are_made_up_for(client):
    calls: list[str] = []

    async def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(200)

    async def go():
        await _add_jobs("https://often.test/", "https://nightly.test/", "https://later.test/")
        async with session_scope() as session:
            for job in await session.scalars(select(ScheduledJob)):
                job.cron = {"nightly": "0 3 * * *", "later": "0 4 * * *"}.get(job.url[8:].split(".")[0], job.cron)
        minutes = [datetime(2026, 7, 10, 2, 59, tzinfo=UTC) + timedelta(minutes=n) for n in range(3)]
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            return await run_due_jobs(http, *minutes)

    assert asyncio.run(go()) == 2
    assert sorted(calls) == ["nightly.test", "often.test"]


def test_a_job_that_still_waits_isnt_started_again(client):
    calls: list[str] = []

    async def go():
        release = asyncio.Event()

        async def answer(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.host)
            if request.url.host == "slow.test":
                await release.wait()
            return httpx.Response(200)

        await _add_jobs("https://slow.test/", "https://fast.test/")
        now = datetime(2026, 7, 10, 3, 4, tzinfo=UTC)
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            first = asyncio.create_task(run_due_jobs(http, now))
            async with asyncio.timeout(5):
                while (await _outcomes())["https://fast.test/"][0] != "ok":
                    await asyncio.sleep(0.01)
            assert await run_due_jobs(http, now + timedelta(minutes=1)) == 1
            release.set()
            await first
            assert await run_due_jobs(http, now + timedelta(minutes=2)) == 2

    asyncio.run(go())
    assert sorted(calls) == ["fast.test"] * 3 + ["slow.test"] * 2


def test_an_answer_without_an_end_counts_as_none(client):
    async def drips(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    async def go():
        job = ScheduledJob(name="tick", url="https://slow.test/", method="GET")
        async with httpx.AsyncClient(transport=httpx.MockTransport(drips)) as http:
            return (await _execute(http, job, 0.05))[:2]

    assert asyncio.run(go()) == ("error", "No answer within 0.05 seconds.")
