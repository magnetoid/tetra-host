"""`/api/v1/console/activity`: what happened in the team, and who did it."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.db import session_scope
from app.models.audit import AuditEvent
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

ACTIVITY = "/api/v1/console/activity"


def _add(**event) -> None:
    async def add():
        async with session_scope() as session:
            session.add(AuditEvent(**event))

    asyncio.run(add())


def test_the_team_sees_its_own_events_newest_first(client, shop):  # noqa: F811
    acme, other = asyncio.run(team_id("acme")), asyncio.run(team_id("other"))
    now = datetime.now(UTC)
    _add(tenant_id=acme, actor_email="admin@acme.example", action="domain.add", target="www.acme.example",
         created_at=now - timedelta(minutes=5))
    # Older writers leave the team out: a member's event is still the team's.
    _add(tenant_id=None, actor_email="member@acme.example", action="api_token.create", target="tth_1",
         created_at=now - timedelta(minutes=4))
    _add(tenant_id=other, actor_email="owner@other.example", action="domain.add", target="other.example",
         created_at=now - timedelta(minutes=3))
    _add(tenant_id=None, actor_email="owner@other.example", action="api_token.create", target="tth_2",
         created_at=now - timedelta(minutes=2))
    _add(tenant_id=None, actor_email="system", action="platform.thing", target="x", created_at=now)

    seen = client.get(ACTIVITY, headers=shop.people.member)
    assert seen.status_code == 200, seen.text
    events = seen.json()["events"]
    targets = [e["target"] for e in events]
    assert "other.example" not in targets and "tth_2" not in targets and "x" not in targets
    assert targets.index("tth_1") < targets.index("www.acme.example")
    first = next(e for e in events if e["target"] == "www.acme.example")
    assert set(first) == {"id", "actor", "action", "target", "details", "at"}
    assert first["actor"] == "admin@acme.example" and first["action"] == "domain.add"


def test_the_consoles_own_changes_carry_the_team(client, shop):  # noqa: F811
    shop.call("POST", "/environments", {"name": "QA"})
    shop.call("POST", "/settings/git/pushes", {"previews": True})
    actions = [e["action"] for e in client.get(ACTIVITY, headers=shop.people.owner).json()["events"]]
    assert "app.pushes.on" in actions and "environment.create" in actions
    other = client.get(ACTIVITY, headers=shop.people.other).json()["events"]
    assert not {"app.pushes.on", "environment.create"} & {e["action"] for e in other}


def test_older_events_come_in_pages(client, shop):  # noqa: F811
    acme = asyncio.run(team_id("acme"))
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for minute in range(7):
        _add(tenant_id=acme, actor_email="owner@acme.example", action="test.step", target=f"t{minute}",
             created_at=start + timedelta(minutes=minute))
    page = client.get(ACTIVITY, headers=shop.people.owner, params={"limit": 3, "action": "test."}).json()
    assert [e["target"] for e in page["events"]] == ["t6", "t5", "t4"] and page["more"] is True
    page = client.get(
        ACTIVITY, headers=shop.people.owner, params={"limit": 3, "action": "test.", "before": page["events"][-1]["at"]}
    ).json()
    assert [e["target"] for e in page["events"]] == ["t3", "t2", "t1"]
    last = client.get(
        ACTIVITY, headers=shop.people.owner, params={"limit": 3, "action": "test.", "before": page["events"][-1]["at"]}
    ).json()
    assert [e["target"] for e in last["events"]] == ["t0"] and last["more"] is False
