"""Move a service to another environment, here or in another project of the team. Variables that
refer to it, or that it holds, only work inside one environment, so they are changed first."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AppEnvVar, Environment, ManagedDatabase, WorkspaceApp, WorkspaceProject
from app.models.workspace import KIND_DATABASE
from app.services.secrets import encrypt
from tests.deploy_fakes import host  # noqa: F401 (a fixture)
from tests.plugin_people import team_id
from tests.test_console_projects import API, shop  # noqa: F401 (a fixture)


async def _place(*, references: bool = False) -> SimpleNamespace:
    """In Shop: a staging environment, a preview and a database in production. A second project."""
    team = await team_id("acme")
    async with session_scope() as session:
        project = await session.scalar(select(WorkspaceProject).where(WorkspaceProject.slug == "shop"))
        production = await session.scalar(
            select(Environment).where(Environment.project_id == project.id, Environment.slug == "production")
        )
        staging = Environment(tenant_id=team, project_id=project.id, slug="staging", name="Staging", kind="staging")
        preview = Environment(tenant_id=team, project_id=project.id, slug="preview-x", name="x", kind="preview")
        blog = WorkspaceProject(tenant_id=team, slug="blog", name="Blog")
        session.add_all([staging, preview, blog])
        await session.flush()
        blog_production = Environment(tenant_id=team, project_id=blog.id, slug="production", name="Production", kind="production")
        session.add(blog_production)
        await session.flush()
        db = ManagedDatabase(
            tenant_id=team, name="shop-db", engine="postgres", version="16", project="tdb-shop",
            environment_id=production.id,
        )
        session.add(db)
        await session.flush()
        row = WorkspaceApp(
            tenant_id=team, environment_id=production.id, kind=KIND_DATABASE, name="shop-db",
            external_id="tdb-shop", driver="engine",
        )
        session.add(row)
        if references:
            session.add(AppEnvVar(tenant_id=team, project="shop", key="DATABASE_URL", value=encrypt("${{shop-db.url}}")))
        await session.flush()
        app = await session.scalar(select(WorkspaceApp).where(WorkspaceApp.external_id == "shop"))
        return SimpleNamespace(
            db=row.id, database_id=db.id, app=app.id, staging=staging.id, preview=preview.id,
            blog=blog_production.id, production=production.id,
        )


def _environment_of(service_id: str) -> str:
    async def read():
        async with session_scope() as session:
            return (await session.get(WorkspaceApp, service_id)).environment_id

    return asyncio.run(read())


def test_moves_a_database_and_its_record(client, shop):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("POST", f"/services/{place.db}/move", {"environment": place.staging})
    assert answer.status_code == 200, answer.text
    assert (answer.json()["name"], answer.json()["ref"]) == ("shop-db", place.database_id)
    assert _environment_of(place.db) == place.staging

    async def record():
        async with session_scope() as session:
            return (await session.get(ManagedDatabase, place.database_id)).environment_id

    assert asyncio.run(record()) == place.staging
    staging = shop.call("GET", env="staging").json()
    assert [s["name"] for s in staging["services"]] == ["shop-db"]


def test_moves_to_another_project(client, shop):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("POST", f"/services/{place.db}/move", {"environment": place.blog}).status_code == 200
    blog = client.get(f"{API}/blog", headers=shop.people.owner).json()
    assert [s["name"] for s in blog["services"]] == ["shop-db"]
    assert [s["name"] for s in shop.call("GET").json()["services"]] == ["shop"]


def test_refuses_with_references_listed(client, shop):  # noqa: F811
    place = asyncio.run(_place(references=True))
    for service in (place.db, place.app):
        answer = shop.call("POST", f"/services/{service}/move", {"environment": place.staging})
        assert answer.status_code == 409
        assert answer.json() == {
            "detail": "Change these variables first: they only work inside one environment.",
            "variables": ["shop DATABASE_URL"],
        }
    assert _environment_of(place.db) == place.production


def test_preview_is_not_a_target(client, shop):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("POST", f"/services/{place.db}/move", {"environment": place.preview})
    assert (answer.status_code, answer.json()["detail"]) == (422, "A service can't be moved into a preview.")


def test_other_team_target_is_404(client, shop):  # noqa: F811
    place = asyncio.run(_place())

    async def theirs():
        other = await team_id("other")
        async with session_scope() as session:
            project = WorkspaceProject(tenant_id=other, slug="theirs", name="Theirs")
            session.add(project)
            await session.flush()
            env = Environment(tenant_id=other, project_id=project.id, slug="production", name="Production", kind="production")
            session.add(env)
            await session.flush()
            return env.id

    answer = shop.call("POST", f"/services/{place.db}/move", {"environment": asyncio.run(theirs())})
    assert (answer.status_code, answer.json()["detail"]) == (404, "Environment not found.")
    other = shop.call("POST", f"/services/{place.db}/move", {"environment": place.staging}, who=shop.people.other)
    assert other.status_code == 404


@pytest.mark.parametrize("who", ["member"])
def test_members_cannot_move(client, shop, who):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("POST", f"/services/{place.db}/move", {"environment": place.staging}, who=getattr(shop.people, who))
    assert answer.status_code == 403
