"""One backup schedule for the databases of an environment: when, and how many days to keep."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Environment, ManagedDatabase, WorkspaceApp, WorkspaceProject
from app.models.audit import AuditEvent
from app.models.workspace import KIND_DATABASE
from tests.plugin_people import seed_people, team_id
from tests.test_databases import engine_fakes  # noqa: F401

URL = "/api/v1/databases/schedule"


async def _seed(engines: list[str]) -> SimpleNamespace:
    team = await team_id("acme")
    async with session_scope() as session:
        project = WorkspaceProject(tenant_id=team, slug="shop", name="Shop")
        session.add(project)
        await session.flush()
        envs = [
            Environment(tenant_id=team, project_id=project.id, slug=slug, name=slug.title(), kind=slug)
            for slug in ("production", "staging")
        ]
        session.add_all(envs)
        await session.flush()
        dbs = [
            ManagedDatabase(
                tenant_id=team, name=f"{engine}-db", engine=engine, version="1",
                project=f"tdb-{engine}", environment_id=envs[0].id,
                backup_cron="0 3 * * *" if engine != "redis" else "",
            )
            for engine in engines
        ]
        # In staging: not touched by production's schedule.
        dbs.append(
            ManagedDatabase(
                tenant_id=team, name="other-db", engine="postgres", version="1",
                project="tdb-other", environment_id=envs[1].id,
            )
        )
        session.add_all(dbs)
        await session.flush()
        return SimpleNamespace(production=envs[0].id, staging=envs[1].id)


def _databases() -> dict[str, ManagedDatabase]:
    async def read():
        async with session_scope() as session:
            return {d.name: d for d in await session.scalars(select(ManagedDatabase))}

    return asyncio.run(read())


@pytest.fixture
def team(client):
    return seed_people(client)


def test_defaults_without_databases(client, team):
    env = asyncio.run(_seed([]))
    answer = client.get(URL, params={"environment_id": env.production}, headers=team.member)
    assert answer.json() == {"time": "03:00", "days": 7, "databases": []}


def test_sets_every_database_in_the_environment(client, team):
    env = asyncio.run(_seed(["postgres", "mysql"]))
    answer = client.patch(
        URL, params={"environment_id": env.production}, headers=team.admin,
        json={"time": "01:30", "days": 14},
    )
    assert answer.status_code == 200, answer.text
    assert (answer.json()["time"], answer.json()["days"]) == ("01:30", 14)
    assert [d["name"] for d in answer.json()["databases"]] == ["mysql-db", "postgres-db"]
    dbs = _databases()
    assert [(dbs[n].backup_cron, dbs[n].backup_keep) for n in ("postgres-db", "mysql-db")] == [
        ("30 1 * * *", 14), ("30 1 * * *", 14)
    ]
    assert (dbs["other-db"].backup_cron, dbs["other-db"].backup_keep) == ("0 3 * * *", 7)

    async def events():
        async with session_scope() as session:
            return [(e.action, e.target) for e in await session.scalars(select(AuditEvent))]

    assert ("database.schedule", "Production") in asyncio.run(events())
    again = client.get(URL, params={"environment_id": env.production}, headers=team.member).json()
    assert (again["time"], again["days"]) == ("01:30", 14)


def test_redis_without_backups_is_skipped(client, team):
    env = asyncio.run(_seed(["postgres", "redis"]))
    answer = client.patch(
        URL, params={"environment_id": env.production}, headers=team.owner,
        json={"time": "04:00", "days": 3},
    )
    assert answer.status_code == 200, answer.text
    listed = {d["name"]: d["supports_backup"] for d in answer.json()["databases"]}
    assert listed == {"postgres-db": True, "redis-db": False}
    assert _databases()["redis-db"].backup_cron == ""
    assert _databases()["postgres-db"].backup_cron == "0 4 * * *"


@pytest.mark.parametrize("engines", [[], ["redis"]])
def test_a_schedule_with_nothing_to_back_up_is_refused(client, team, engines):
    """It is kept on the databases, so there is nowhere to save it."""
    env = asyncio.run(_seed(engines))
    answer = client.patch(
        URL, params={"environment_id": env.production}, headers=team.owner, json={"time": "04:00", "days": 3},
    )
    assert (answer.status_code, answer.json()["detail"]) == (409, "There is no database here to back up yet.")

    async def events():
        async with session_scope() as session:
            return [e.action for e in await session.scalars(select(AuditEvent))]

    assert "database.schedule" not in asyncio.run(events())


@pytest.mark.parametrize("body", [{"time": "03:00", "days": 0}, {"time": "03:00", "days": 91}, {"time": "25:00", "days": 7}])
def test_days_out_of_range_is_422(client, team, body):
    env = asyncio.run(_seed(["postgres"]))
    answer = client.patch(URL, params={"environment_id": env.production}, headers=team.owner, json=body)
    assert answer.status_code == 422


def test_other_team_environment_is_404(client, team):
    env = asyncio.run(_seed(["postgres"]))
    assert client.get(URL, params={"environment_id": env.production}, headers=team.other).status_code == 404
    refused = client.patch(
        URL, params={"environment_id": env.production}, headers=team.other,
        json={"time": "01:00", "days": 2},
    )
    assert refused.status_code == 404
    assert _databases()["postgres-db"].backup_keep == 7


def test_members_cannot_change_it(client, team):
    env = asyncio.run(_seed(["postgres"]))
    refused = client.patch(
        URL, params={"environment_id": env.production}, headers=team.member,
        json={"time": "01:00", "days": 2},
    )
    assert refused.status_code == 403


def test_a_change_to_one_keeps_the_other(client, team):
    """The form sends only what changed."""
    env = asyncio.run(_seed(["postgres"]))
    answer = client.patch(URL, params={"environment_id": env.production}, headers=team.owner, json={"days": 21})
    assert (answer.status_code, answer.json()["time"], answer.json()["days"]) == (200, "03:00", 21)
    answer = client.patch(URL, params={"environment_id": env.production}, headers=team.owner, json={"time": "05:15"})
    assert (answer.json()["time"], answer.json()["days"]) == ("05:15", 21)


def test_a_database_added_or_moved_in_takes_the_environments_schedule(client, team, engine_fakes):  # noqa: F811
    """Otherwise the section would show one schedule while a database keeps to another."""
    env = asyncio.run(_seed(["postgres"]))
    saved = client.patch(
        URL, params={"environment_id": env.production}, headers=team.owner,
        json={"time": "01:30", "days": 30},
    )
    assert saved.status_code == 200, saved.text

    added = client.post(
        "/api/v1/databases", headers=team.owner,
        json={"name": "analytics", "engine": "postgres", "environment_id": env.production},
    )
    assert added.status_code == 201, added.text

    async def index_other() -> str:
        async with session_scope() as session:
            row = WorkspaceApp(
                tenant_id=await team_id("acme"), environment_id=env.staging, kind=KIND_DATABASE,
                external_id="tdb-other", name="other-db", driver="engine",
            )
            session.add(row)
            await session.flush()
            return row.id

    moved = client.post(
        f"/api/v1/teams/acme/apps/{asyncio.run(index_other())}/move",
        json={"environment_id": env.production}, headers=team.owner,
    )
    assert moved.status_code == 200, moved.text

    dbs = _databases()
    assert [(dbs[n].backup_cron, dbs[n].backup_keep) for n in ("analytics", "other-db")] == [
        ("30 1 * * *", 30), ("30 1 * * *", 30)
    ]
    shown = client.get(URL, params={"environment_id": env.production}, headers=team.member).json()
    assert (shown["time"], shown["days"]) == ("01:30", 30)
