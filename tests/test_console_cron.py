"""`/api/v1/console/projects/{slug}/cron-jobs`: a project's scheduled tasks and their runs."""

import asyncio
from datetime import UTC, datetime

from app.db import session_scope
from app.models.job import JobRun, ScheduledJob
from app.modules.jobs.service import JobsService
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

NIGHTLY = {"name": "Clear old carts", "schedule": "0 3 * * *", "url": "https://shop.example/cron/carts", "method": "POST"}


def test_a_job_is_added_to_the_project(shop):  # noqa: F811
    made = shop.call("POST", "/cron-jobs", NIGHTLY)
    assert made.status_code == 201, made.text
    job = made.json()
    assert job.pop("id")
    assert job == {
        "name": "Clear old carts", "schedule": "0 3 * * *", "url": "https://shop.example/cron/carts",
        "method": "POST", "enabled": True, "lastRun": None, "ok": True, "detail": "",
    }
    assert [j["name"] for j in shop.call("GET", "/cron-jobs").json()["jobs"]] == ["Clear old carts"]


def test_a_job_that_failed_says_so_with_its_runs(shop):  # noqa: F811
    job_id = shop.call("POST", "/cron-jobs", NIGHTLY).json()["id"]

    async def ran():
        async with session_scope() as session:
            team = await team_id("acme")
            job = await session.get(ScheduledJob, job_id)
            job.last_run_at, job.last_status, job.last_detail = datetime.now(UTC), "error", "HTTP 500"
            session.add_all([
                JobRun(job_id=job_id, tenant_id=team, status="ok", detail="HTTP 200", duration_ms=120,
                       started_at=datetime(2026, 12, 19, 3, tzinfo=UTC)),
                JobRun(job_id=job_id, tenant_id=team, status="error", detail="HTTP 500", duration_ms=80,
                       started_at=datetime(2026, 12, 20, 3, tzinfo=UTC)),
            ])

    asyncio.run(ran())
    job = shop.call("GET", "/cron-jobs").json()["jobs"][0]
    assert job["ok"] is False and job["detail"] == "HTTP 500" and job["lastRun"]
    runs = shop.call("GET", f"/cron-jobs/{job_id}/runs")
    assert runs.status_code == 200, runs.text
    assert runs.json() == [
        {"ok": False, "detail": "HTTP 500", "durationMs": 80, "at": "2026-12-20T03:00:00Z"},
        {"ok": True, "detail": "HTTP 200", "durationMs": 120, "at": "2026-12-19T03:00:00Z"},
    ]


def test_a_job_is_changed_paused_and_deleted(shop):  # noqa: F811
    job_id = shop.call("POST", "/cron-jobs", NIGHTLY).json()["id"]
    changed = shop.call("PATCH", f"/cron-jobs/{job_id}", {"schedule": "*/15 * * * *", "enabled": False})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["schedule"], changed.json()["enabled"]) == ("*/15 * * * *", False)
    assert shop.call("DELETE", f"/cron-jobs/{job_id}").status_code == 204
    assert shop.call("GET", "/cron-jobs").json()["jobs"] == []


def test_a_wrong_schedule_or_address_is_refused_in_plain_words(shop):  # noqa: F811
    bad = shop.call("POST", "/cron-jobs", {**NIGHTLY, "schedule": "every night"})
    assert bad.status_code == 422
    assert bad.json()["detail"] == "Write the schedule as five parts: minute, hour, day, month and weekday."
    bad = shop.call("POST", "/cron-jobs", {**NIGHTLY, "url": "shop.example/cron"})
    assert bad.status_code == 422 and bad.json()["detail"] == "The address must start with https:// or http://."
    bad = shop.call("POST", "/cron-jobs", {**NIGHTLY, "url": "https://shop.example:abc"})
    assert bad.status_code == 422 and bad.json()["detail"] == "This address can't be read. Check how it is written."
    bad = shop.call("POST", "/cron-jobs", {**NIGHTLY, "name": " "})
    assert bad.status_code == 422 and bad.json()["detail"] == "Give the job a name."


def test_a_job_of_no_project_is_offered_and_moved_here(shop):  # noqa: F811
    async def unlinked():
        async with session_scope() as session:
            job = await JobsService(session).create(
                await team_id("acme"), name="Old", cron="0 * * * *", url="https://old.example"
            )
            return job.id

    old = asyncio.run(unlinked())
    listed = shop.call("GET", "/cron-jobs").json()
    assert listed["jobs"] == [] and [j["id"] for j in listed["unlinked"]] == [old]
    assert shop.call("POST", f"/cron-jobs/{old}/move").status_code == 200
    listed = shop.call("GET", "/cron-jobs").json()
    assert [j["id"] for j in listed["jobs"]] == [old] and listed["unlinked"] == []


def test_another_teams_job_is_not_found(shop):  # noqa: F811
    async def theirs():
        async with session_scope() as session:
            job = await JobsService(session).create(
                await team_id("other"), name="X", cron="0 * * * *", url="https://x.example"
            )
            return job.id

    other = asyncio.run(theirs())
    assert shop.call("GET", "/cron-jobs").json()["unlinked"] == []
    for method, path in [
        ("PATCH", f"/cron-jobs/{other}"), ("DELETE", f"/cron-jobs/{other}"),
        ("POST", f"/cron-jobs/{other}/move"), ("GET", f"/cron-jobs/{other}/runs"),
    ]:
        assert shop.call(method, path, {"enabled": False}).status_code == 404, (method, path)


def test_a_member_can_look_but_not_change(shop):  # noqa: F811
    member = shop.people.member
    assert shop.call("GET", "/cron-jobs", who=member).status_code == 200
    assert shop.call("POST", "/cron-jobs", NIGHTLY, who=member).status_code == 403


def test_the_command_line_files_a_job_in_a_project(shop):  # noqa: F811
    made = shop.call_api("POST", "/jobs", {"name": "Ping", "cron": "0 * * * *", "url": "https://shop.example", "project": "shop"})
    assert made.status_code in (200, 201), made.text
    assert made.json()["project"] == "shop"
    assert [j["name"] for j in shop.call("GET", "/cron-jobs").json()["jobs"]] == ["Ping"]
    unknown = shop.call_api("POST", "/jobs", {"name": "Ping", "cron": "0 * * * *", "url": "https://shop.example", "project": "nope"})
    assert unknown.status_code == 404
