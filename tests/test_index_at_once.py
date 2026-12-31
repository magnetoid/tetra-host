"""The listing of services, while somebody puts something into a project or takes it away."""

import asyncio

import pytest
from sqlalchemy import delete, select
from two import at_once

from app.db import close_db, session_scope
from app.models import Environment, Tenant, TenantResource, WorkspaceApp, WorkspaceProject
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.workspaces.service import WorkspaceService

pytestmark = pytest.mark.needs_postgres


def run(work):
    async def go():
        try:
            return await work()
        finally:
            await close_db()

    return asyncio.run(go())


def app(name: str) -> TenantResource:
    return TenantResource(
        tenant_id="t1", provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
        external_id=name, display_name=name,
    )


async def seed() -> str:
    """A team with the project `shop` and an app `old` that no listing has seen yet."""
    async with session_scope() as session:
        session.add(Tenant(id="t1", name="Us", slug="us"))
        await session.flush()
        session.add(app("old"))
        await WorkspaceService(session).create_project("t1", name="Shop", slug="shop", actor="x")
        return await session.scalar(select(Environment.id))


async def project_of(name: str) -> str | None:
    async with session_scope() as session:
        return await session.scalar(
            select(WorkspaceProject.slug)
            .join(Environment, Environment.project_id == WorkspaceProject.id)
            .join(WorkspaceApp, WorkspaceApp.environment_id == Environment.id)
            .where(WorkspaceApp.external_id == name)
        )


def meanwhile(monkeypatch, work) -> None:
    """``work`` happens once, after the listing has read which apps there are."""
    original, done = WorkspaceService._app, []

    async def _app(self, *asked):
        if not done:
            done.append(True)
            await work()
        return await original(self, *asked)

    monkeypatch.setattr(WorkspaceService, "_app", _app)


async def listing() -> None:
    async with session_scope() as session:
        await WorkspaceService(session).refresh()


def test_an_app_placed_meanwhile_keeps_its_place(monkeypatch):
    async def work():
        environment = await seed()

        async def placed():
            async with session_scope() as session:
                session.add(app("new"))
                service = WorkspaceService(session)
                await service.place(
                    await service.require_environment("t1", environment), "new", kind="app", name="new"
                )

        meanwhile(monkeypatch, placed)
        await listing()
        await listing()
        return await project_of("new"), await project_of("old")

    assert run(work) == ("shop", "old")


def test_a_row_that_somebody_else_removed_is_no_error(monkeypatch):
    async def work():
        await seed()
        await listing()

        async def removed():
            async with session_scope() as session:
                await session.execute(delete(TenantResource).where(TenantResource.external_id == "old"))
                await session.execute(delete(WorkspaceApp).where(WorkspaceApp.external_id == "old"))

        async with session_scope() as session:  # So that the listing has something to write there.
            row = await session.scalar(select(WorkspaceApp))
            row.name = "another"
        found = WorkspaceService._app

        async def _app(self, *asked):
            row = await found(self, *asked)
            if row is not None and row.name == "another":
                await removed()
            return row

        monkeypatch.setattr(WorkspaceService, "_app", _app)
        await listing()
        return await project_of("old")

    assert run(work) is None


def test_two_listings_at_once_both_know_every_app():
    async def work():
        await seed()

        async def look(session):
            service = WorkspaceService(session)
            await service.refresh()
            return [row.app.external_id for row in await service.list_apps(tenant_id="t1")]

        return await at_once(look, look, look)

    assert run(work) == [["old"]] * 3


def test_an_app_removed_meanwhile_leaves_no_project(monkeypatch):
    async def work():
        environment = await seed()
        async with session_scope() as session:
            session.add(app("new"))
            service = WorkspaceService(session)
            await service.place(await service.require_environment("t1", environment), "new", kind="app", name="new")
        await listing()

        async def removed():
            async with session_scope() as session:
                await session.execute(delete(TenantResource).where(TenantResource.external_id == "new"))
                await session.execute(delete(WorkspaceApp).where(WorkspaceApp.external_id == "new"))

        meanwhile(monkeypatch, removed)
        await listing()
        await listing()
        async with session_scope() as session:
            return sorted(await session.scalars(select(WorkspaceProject.slug)))

    assert run(work) == ["old", "shop"]
