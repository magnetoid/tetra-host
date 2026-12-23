"""`/api/v1/console/activity`: what happened in the team, and who did it."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import Domain, ManagedDatabase, WorkspaceApp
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
    assert set(first) == {"id", "actor", "action", "target", "details", "at", "through"}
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


def _staff_in(team: str) -> None:
    """Platform staff who belongs to a team: their work is often for other teams."""
    from app.models import AdminUser

    staff = AdminUser(tenant_id=team, email="staff@acme.example", full_name="Staff",
                          password_hash="x", role="platform_admin")

    async def add():
        async with session_scope() as session:
            session.add(staff)

    asyncio.run(add())


def test_platform_staff_work_for_other_teams_stays_out(client, shop):  # noqa: F811
    acme = asyncio.run(team_id("acme"))
    _staff_in(acme)
    # Platform work, with no team.
    _add(tenant_id=None, actor_email="staff@acme.example", action="tenant.suspend", target="other")
    # The shared helper files staff work under the staff's own team, whichever team it was for.
    _add(tenant_id=acme, actor_email="staff@acme.example", action="dns.record_add", target="other.example")
    events = client.get(ACTIVITY, headers=shop.people.member).json()["events"]
    assert not {"other", "other.example"} & {e["target"] for e in events}


def test_a_project_made_for_another_team_is_that_teams(client, shop):  # noqa: F811
    made = client.post("/api/v1/teams/other/projects", headers=shop.people.platform, json={"name": "Staff Made"})
    assert made.status_code in (200, 201), made.text
    def projects(who):
        return [e["target"] for e in client.get(ACTIVITY, headers=who).json()["events"]
                if e["action"] == "project.create"]
    assert any(t.endswith("/staff-made") for t in projects(shop.people.other))
    assert not any(t.endswith("/staff-made") for t in projects(shop.people.owner))


def _targets(client, headers, **params) -> list[str]:
    answer = client.get(ACTIVITY, headers=headers, params={"limit": 200, **params})
    assert answer.status_code == 200, answer.text
    return [f"{e['action']} {e['target']}" for e in answer.json()["events"]]


def test_a_projects_changes_leave_out_the_rest_of_the_team(client, shop):  # noqa: F811
    acme = asyncio.run(team_id("acme"))

    async def add():
        async with session_scope() as session:
            environment = await session.scalar(select(WorkspaceApp.environment_id).where(WorkspaceApp.external_id == "shop"))
            session.add(Domain(tenant_id=acme, project="shop", hostname="shop.acme.example"))
            session.add(Domain(tenant_id=acme, project="blog", hostname="blog.acme.example"))
            session.add(ManagedDatabase(tenant_id=acme, name="orders", engine="postgres", project="db-orders"))
            session.add(ManagedDatabase(tenant_id=acme, name="posts", engine="postgres", project="db-posts"))
            session.add(WorkspaceApp(
                tenant_id=acme, environment_id=environment, name="orders", external_id="db-orders", kind="database", driver="",
            ))

    asyncio.run(add())
    ours = [
        ("app.restart", "shop"), ("app.variables.set", f"{acme}/shop"), ("domain.add", "shop.acme.example"),
        ("database.backup", "orders"), ("project.rename", f"{acme}/shop"),
        ("environment.create", f"{acme}/shop/staging"), ("uptime.create", f"{acme}/shop"),
    ]
    theirs = [
        ("app.restart", "blog"), ("app.restart", "shop-two"), ("app.variables.set", f"{acme}/shop-two"),
        ("domain.add", "blog.acme.example"), ("database.backup", "posts"), ("project.rename", f"{acme}/shop-two"),
        ("environment.create", f"{acme}/shop_two/staging"), ("team.rename", "shop"), ("mail.mailbox_add", "shop"),
    ]
    for action, target in ours + theirs:
        _add(tenant_id=acme, actor_email="owner@acme.example", action=action, target=target)

    seen = _targets(client, shop.people.member, project="shop")
    assert {f"{a} {t}" for a, t in ours} <= set(seen)
    assert not {f"{a} {t}" for a, t in theirs} & set(seen)
    assert {f"{a} {t}" for a, t in ours + theirs} <= set(_targets(client, shop.people.member))


def test_another_teams_project_is_not_found(client, shop):  # noqa: F811
    for slug in ("shop", "nope"):
        answer = client.get(ACTIVITY, headers=shop.people.other, params={"project": slug})
        assert answer.status_code == 404, answer.text


def test_a_name_from_another_team_shows_nothing_of_it(client, shop):  # noqa: F811
    other = asyncio.run(team_id("other"))
    _add(tenant_id=other, actor_email="owner@other.example", action="app.restart", target="shop", details="secret")
    answer = client.get(ACTIVITY, headers=shop.people.owner, params={"project": "shop"})
    assert "secret" not in answer.text
