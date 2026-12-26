"""Remove one service of a project, after typing its name. A template or imported app keeps its
data unless asked; a database takes its backups along."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.db import session_scope
from app.models import (
    Deployment,
    Environment,
    ManagedDatabase,
    PreviewEnv,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.database import DatabaseBackup
from app.models.workspace import KIND_APP, KIND_DATABASE
from app.modules.deploys.service import DeploysService
from app.modules.workspaces.service import WorkspaceService
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.deploy_fakes import GIT, host, settled  # noqa: F401 (a fixture)
from tests.other_writer import somebody_else_saves
from tests.plugin_people import team_id
from tests.test_console_projects import API, shop  # noqa: F401 (a fixture)


async def _place() -> SimpleNamespace:
    """In Shop's production: a database with one backup and an app from a template."""
    team = await team_id("acme")
    async with session_scope() as session:
        project = await session.scalar(select(WorkspaceProject).where(WorkspaceProject.slug == "shop"))
        env = await session.scalar(
            select(Environment).where(Environment.project_id == project.id, Environment.slug == "production")
        )
        db = ManagedDatabase(tenant_id=team, name="shop-db", engine="postgres", version="16", project="tdb-shop", environment_id=env.id)
        session.add(db)
        await session.flush()
        session.add(DatabaseBackup(database_id=db.id, tenant_id=team, status="ok"))
        rows = [
            WorkspaceApp(tenant_id=team, environment_id=env.id, kind=KIND_DATABASE, name="shop-db", external_id="tdb-shop", driver="engine"),
            WorkspaceApp(tenant_id=team, environment_id=env.id, kind=KIND_APP, name="wiki", external_id="wiki", driver="engine"),
        ]
        session.add_all(rows)
        session.add_all([
            TenantResource(tenant_id=team, provider="docker", resource_type="app", external_id="wiki", display_name="wiki"),
            Deployment(tenant_id=team, project="wiki", builder="template", status="ready", git_url="template://wikijs"),
        ])
        await session.flush()
        app = await session.scalar(select(WorkspaceApp).where(WorkspaceApp.external_id == "shop"))
        return SimpleNamespace(db=rows[0].id, database_id=db.id, wiki=rows[1].id, shop=app.id)


@pytest.fixture
def removed(monkeypatch):
    """What was taken off the server, and whether its data went too."""
    gone: list[tuple[str, bool]] = []

    async def remove_stack(self, project, *, volumes=False):
        gone.append((project, volumes))
        return {"ok": True}

    monkeypatch.setattr(DockerEngine, "remove_stack", remove_stack)
    return gone


def _count(model, **where) -> int:
    async def read():
        async with session_scope() as session:
            query = select(func.count()).select_from(model)
            for key, value in where.items():
                query = query.where(getattr(model, key) == value)
            return await session.scalar(query)

    return asyncio.run(read())


def test_wrong_name_is_refused(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("DELETE", f"/services/{place.wiki}", confirm="wik")
    assert (answer.status_code, answer.json()["detail"]) == (422, "Type the name of the service to remove it.")
    assert removed == [] and _count(WorkspaceApp, id=place.wiki) == 1


def test_template_app_keeps_volumes_unless_asked(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("DELETE", f"/services/{place.wiki}", confirm="wiki").status_code == 204
    assert removed == [("wiki", False)]
    assert _count(WorkspaceApp, id=place.wiki) == 0
    assert _count(TenantResource, external_id="wiki") == 0
    assert [s["name"] for s in shop.call("GET").json()["services"]] == ["shop", "shop-db"]


def test_template_app_with_its_data(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("DELETE", f"/services/{place.wiki}", confirm="wiki", data="1").status_code == 204
    assert removed == [("wiki", True)]


def test_database_takes_its_backups(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("DELETE", f"/services/{place.db}", confirm="shop-db").status_code == 204
    assert removed == [("tdb-shop", True)]
    assert _count(ManagedDatabase, id=place.database_id) == 0
    assert _count(DatabaseBackup, database_id=place.database_id) == 0
    assert _count(WorkspaceApp, id=place.db) == 0


def test_git_app_is_stopped_and_forgotten(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("DELETE", f"/services/{place.shop}", confirm="shop").status_code == 204
    assert removed == [("shop", False)]
    assert _count(WorkspaceApp, id=place.shop) == 0
    assert _count(Deployment, project="shop", removed_at=None) == 0
    detail = shop.call("GET").json()
    assert (detail["mainApp"], [s["name"] for s in detail["services"]]) == ("wiki", ["shop-db", "wiki"])


async def _push_a_branch() -> None:
    await DeploysService(None).deploy_preview_for_tenant(
        await team_id("acme"), git_url=GIT, branch="menu", project="shop", port=3000
    )
    await settled()


@pytest.mark.parametrize("way", ["console", "api"])
def test_the_previews_of_an_app_go_with_it(client, shop, way):  # noqa: F811
    place = asyncio.run(_place())
    asyncio.run(_push_a_branch())
    assert set(shop.host.images) == {"shop", "shop-git-menu"} and _count(PreviewEnv) == 1
    if way == "console":
        assert shop.call("DELETE", f"/services/{place.shop}", confirm="shop").status_code == 204
    else:
        assert client.delete("/api/v1/apps/shop", headers=shop.people.owner).status_code == 200
    assert shop.host.images == {}
    assert _count(PreviewEnv) == 0 and _count(WorkspaceApp, external_id="shop-git-menu") == 0
    assert [e["kind"] for e in shop.call("GET").json()["environments"]] == ["production"]


@pytest.fixture
def previewed(client, shop, monkeypatch):  # noqa: F811
    """Shop has two previews and is being deployed. Whatever Docker stops, somebody saves meanwhile."""
    gone: list[str] = []

    async def remove_stack(self, project, *, volumes=False):
        await somebody_else_saves()
        gone.append(project)
        return {"ok": True}

    async def add() -> str:
        team = await team_id("acme")
        async with session_scope() as session:
            for branch in ("cart", "login"):
                stack = f"shop-git-{branch}"
                session.add_all([
                    PreviewEnv(tenant_id=team, project="shop", branch=branch, preview_project=stack, domain=""),
                    Deployment(tenant_id=team, project=stack, git_url="https://github.com/a/b", ref=branch, status="ready"),
                ])
            session.add(Deployment(tenant_id=team, project="shop", git_url="https://github.com/a/b", status="building"))
            await session.flush()
            await WorkspaceService(session).sync()
            return await session.scalar(select(WorkspaceApp.id).where(WorkspaceApp.external_id == "shop"))

    monkeypatch.setattr(DockerEngine, "remove_stack", remove_stack)
    return SimpleNamespace(shop=asyncio.run(add()), gone=gone)


def test_an_app_goes_with_its_previews_while_it_is_deployed(client, shop, previewed):  # noqa: F811
    answer = shop.call("DELETE", f"/services/{previewed.shop}", confirm="shop")
    assert answer.status_code == 204, answer.text
    assert sorted(previewed.gone) == ["shop", "shop-git-cart", "shop-git-login"]
    assert _count(PreviewEnv) == 0
    assert _count(Deployment, status="building") == 0


def test_previews_that_are_gone_stay_gone_when_the_app_cant_be_stopped(client, shop, previewed, monkeypatch):  # noqa: F811
    async def stops_no_app(self, project, *, volumes=False):
        if project == "shop":
            raise DockerEngineError("Docker is not available", 503)

    monkeypatch.setattr(DockerEngine, "remove_stack", stops_no_app)
    assert shop.call("DELETE", f"/services/{previewed.shop}", confirm="shop").status_code == 503
    assert _count(PreviewEnv) == 0 and _count(WorkspaceApp, id=previewed.shop) == 1


def test_project_can_be_deleted_afterwards(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    assert shop.call("DELETE").status_code == 409
    for service, name in ((place.shop, "shop"), (place.db, "shop-db"), (place.wiki, "wiki")):
        assert shop.call("DELETE", f"/services/{service}", confirm=name).status_code == 204
    assert shop.call("DELETE").status_code == 204


def test_member_gets_403(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("DELETE", f"/services/{place.wiki}", who=shop.people.member, confirm="wiki")
    assert answer.status_code == 403
    assert removed == []


def test_another_team_gets_404(client, shop, removed):  # noqa: F811
    place = asyncio.run(_place())
    answer = shop.call("DELETE", f"/services/{place.wiki}", who=shop.people.other, confirm="wiki")
    assert answer.status_code == 404
    assert removed == []


def test_an_app_whose_first_deployment_failed_can_be_removed(client, shop, removed):  # noqa: F811
    """Its reservation went with the failed deployment, but the service is still the team's."""
    asyncio.run(_place())

    async def failed() -> str:
        team = await team_id("acme")
        async with session_scope() as session:
            env = await session.scalar(
                select(Environment).join(WorkspaceProject, WorkspaceProject.id == Environment.project_id)
                .where(WorkspaceProject.slug == "shop", Environment.slug == "production")
            )
            row = WorkspaceApp(tenant_id=team, environment_id=env.id, kind=KIND_APP, name="broken", external_id="broken", driver="engine")
            session.add_all([row, Deployment(tenant_id=team, project="broken", status="failed", git_url="https://example.test/broken.git")])
            await session.flush()
            return row.id

    broken = asyncio.run(failed())
    answer = shop.call("DELETE", f"/services/{broken}", confirm="broken")
    assert answer.status_code == 204, answer.text
    assert _count(WorkspaceApp, id=broken) == 0
    assert _count(Deployment, project="broken", removed_at=None) == 0
