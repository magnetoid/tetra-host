"""`/api/v1/console/projects/{slug}/uptime` and `.../cards/uptime`: a project's checks and history."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.db import session_scope
from app.models import UptimeMonitor
from app.models.uptime import UptimeChange
from app.services.project_links import unlink_project
from app.services.uptime import UptimeService
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

SITE = {"name": "Shop", "url": "https://shop.example"}


def _probe(status: int | None):
    def answer(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError("no route")
        return httpx.Response(status)

    return httpx.MockTransport(answer)


def check_all(status: int | None) -> None:
    async def go():
        async with session_scope() as session:
            await UptimeService(session, transport=_probe(status)).run_all_due(notify=_quiet)

    asyncio.run(go())


async def _quiet(*_):
    return None


def test_a_check_is_added_to_the_project(shop):  # noqa: F811
    made = shop.call("POST", "/uptime", SITE)
    assert made.status_code == 201, made.text
    check = made.json()
    assert check.pop("id")
    assert check == {
        "name": "Shop", "url": "https://shop.example", "enabled": True, "status": "unknown",
        "checkedAt": None, "latencyMs": 0, "detail": "", "changes": [],
    }
    listed = shop.call("GET", "/uptime").json()
    assert [c["name"] for c in listed["checks"]] == ["Shop"] and listed["unlinked"] == []


def test_history_starts_at_the_first_check_and_keeps_the_changes(shop):  # noqa: F811
    shop.call("POST", "/uptime", SITE)
    check_all(200)
    check_all(200)
    check_all(503)
    check_all(200)
    check = shop.call("GET", "/uptime").json()["checks"][0]
    assert check["status"] == "up" and check["detail"] == "HTTP 200" and check["checkedAt"]
    assert [c["status"] for c in check["changes"]] == ["up", "down", "up"]
    card = shop.call("GET", "/cards/uptime").json()
    assert card["outages"] == 1 and card["since"] == check["changes"][-1]["at"]
    assert [(c["name"], c["status"]) for c in card["checks"]] == [("Shop", "up")]


def test_the_card_counts_from_the_first_check_after_the_changes_expire(shop):  # noqa: F811
    """A check from before this history, already up, gets no change, and old changes expire."""
    shop.call("POST", "/uptime", SITE)

    async def as_before_history():
        async with session_scope() as session:
            monitor = await session.scalar(select(UptimeMonitor))
            monitor.status = "up"

    asyncio.run(as_before_history())
    check_all(200)
    first = shop.call("GET", "/cards/uptime").json()
    assert first["since"] and first["checks"] == [{"name": "Shop", "status": "up"}]
    assert shop.call("GET", "/uptime").json()["checks"][0]["changes"] == []

    async def forget_changes():
        async with session_scope() as session:
            await session.execute(UptimeChange.__table__.delete())

    asyncio.run(forget_changes())
    check_all(200)
    assert shop.call("GET", "/cards/uptime").json()["since"] == first["since"]


def test_the_card_without_checks_says_so(shop):  # noqa: F811
    assert shop.call("GET", "/cards/uptime").json() == {"checks": [], "outages": 0, "since": None}


def test_changes_older_than_90_days_are_dropped(shop):  # noqa: F811
    check_id = shop.call("POST", "/uptime", SITE).json()["id"]

    async def old():
        async with session_scope() as session:
            team = await team_id("acme")
            session.add(UptimeChange(
                monitor_id=check_id, tenant_id=team, status="down",
                at=datetime.now(UTC) - timedelta(days=91),
            ))

    asyncio.run(old())
    check_all(200)
    assert [c["status"] for c in shop.call("GET", "/uptime").json()["checks"][0]["changes"]] == ["up"]


def test_a_check_is_paused_and_deleted_with_its_history(shop):  # noqa: F811
    check_id = shop.call("POST", "/uptime", SITE).json()["id"]
    paused = shop.call("PATCH", f"/uptime/{check_id}", {"enabled": False})
    assert paused.status_code == 200 and paused.json()["enabled"] is False
    check_all(503)
    assert shop.call("GET", "/uptime").json()["checks"][0]["status"] == "unknown"
    shop.call("PATCH", f"/uptime/{check_id}", {"enabled": True})
    check_all(503)
    assert shop.call("DELETE", f"/uptime/{check_id}").status_code == 204

    async def left():
        async with session_scope() as session:
            return list(await session.scalars(select(UptimeChange)))

    assert asyncio.run(left()) == [] and shop.call("GET", "/uptime").json()["checks"] == []


def test_a_check_of_no_project_is_offered_and_moved_here(shop):  # noqa: F811
    async def unlinked():
        async with session_scope() as session:
            monitor = await UptimeService(session).create(await team_id("acme"), name="Old", url="https://old.example")
            return monitor.id

    old = asyncio.run(unlinked())
    listed = shop.call("GET", "/uptime").json()
    assert listed["checks"] == [] and [c["id"] for c in listed["unlinked"]] == [old]
    moved = shop.call("POST", f"/uptime/{old}/move")
    assert moved.status_code == 200, moved.text
    listed = shop.call("GET", "/uptime").json()
    assert [c["id"] for c in listed["checks"]] == [old] and listed["unlinked"] == []


def test_another_teams_check_is_not_found(shop):  # noqa: F811
    async def theirs():
        async with session_scope() as session:
            monitor = await UptimeService(session).create(await team_id("other"), name="X", url="https://x.example")
            return monitor.id

    other = asyncio.run(theirs())
    assert shop.call("GET", "/uptime").json()["unlinked"] == []
    for method, path in [("PATCH", f"/uptime/{other}"), ("DELETE", f"/uptime/{other}"), ("POST", f"/uptime/{other}/move")]:
        assert shop.call(method, path, {"enabled": False}).status_code == 404


def test_a_member_can_look_but_not_change(shop):  # noqa: F811
    member = shop.people.member
    assert shop.call("GET", "/uptime", who=member).status_code == 200
    refused = shop.call("POST", "/uptime", SITE, who=member)
    assert refused.status_code == 403


def test_only_web_addresses_are_checked(shop):  # noqa: F811
    for url in ["ftp://shop.example", "shop.example", "", "https://shop.example:abc", "https:///shop"]:
        answer = shop.call("POST", "/uptime", {"name": "Shop", "url": url})
        assert answer.status_code == 422, url
    assert shop.call("POST", "/uptime", {"name": " ", "url": "https://shop.example"}).json()["name"] == "shop.example"


def test_alerts_go_to_the_teams_webhooks_that_ask_for_them(shop):  # noqa: F811
    def hook(name, events):
        made = shop.call_api("POST", "/account/notifications", {"name": name, "url": "https://hooks.example/x", "events": events})
        assert made.status_code in (200, 201), made.text

    hook("Everything", "*")
    hook("Deploys", "deploy.failed")
    hook("Down", "app.down,app.up")
    assert shop.call("GET", "/uptime").json()["alertsTo"] == ["Everything", "Down"]


def test_a_deleted_projects_checks_are_kept_in_no_project(shop):  # noqa: F811
    shop.call("POST", "/uptime", SITE)

    async def unlink():
        async with session_scope() as session:
            project_id = await session.scalar(select(UptimeMonitor.project_id))
            assert project_id
            await unlink_project(session, project_id)
            return list(await session.scalars(select(UptimeMonitor.project_id)))

    assert asyncio.run(unlink()) == [None]


def test_the_command_line_files_a_check_in_a_project(shop):  # noqa: F811
    made = shop.call_api("POST", "/account/monitors", {**SITE, "project": "shop"})
    assert made.status_code in (200, 201), made.text
    assert made.json()["project"] == "shop"
    assert [c["name"] for c in shop.call("GET", "/uptime").json()["checks"]] == ["Shop"]
    assert shop.call_api("POST", "/account/monitors", {**SITE, "project": "nope"}).status_code == 404
