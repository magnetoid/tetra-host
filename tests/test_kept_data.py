"""What a removed app leaves on the server stays its team's, under the app's name."""

import asyncio
import base64
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import KeptData, PreviewEnv, WorkspaceApp
from app.modules.databases.service import DatabasesService
from app.modules.deploys.service import DeploysService
from app.modules.importers.service import CoolifyImporter, ImporterError
from app.services import kept_data, removals
from app.services.app_catalog import AppTemplate
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.stack_names import stack_owner
from tests.deploy_fakes import GIT, host, settled  # noqa: F401 (a fixture)
from tests.kept_fakes import volumes  # noqa: F401 (a fixture)
from tests.plugin_people import team_id
from tests.test_console_projects import API, shop  # noqa: F401 (a fixture)
from tests.test_service_remove import _place


def _rows() -> list[KeptData]:
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(KeptData)))

    return asyncio.run(read())


def _wiki(shop):  # noqa: F811
    """Shop's production with an app from a template. Gives a way to remove it."""
    place = asyncio.run(_place())
    return lambda **more: shop.call("DELETE", f"/services/{place.wiki}", confirm="wiki", **more)


def _told(monkeypatch) -> list[str]:
    told: list[str] = []

    async def forget(session, tenant_id, stack):
        told.append(stack)

    monkeypatch.setattr(removals, "_told", [forget])
    return told


def _environment_of(stack: str) -> str:
    async def read():
        async with session_scope() as session:
            return await session.scalar(
                select(WorkspaceApp.environment_id).where(WorkspaceApp.external_id == stack)
            )

    return asyncio.run(read())


# ── What is remembered ────────────────────────────────────────────


def test_removing_without_data_keeps_the_name(client, shop, volumes):  # noqa: F811
    remove = _wiki(shop)
    environment = _environment_of("wiki")
    volumes.there = {"wiki_data": "wiki", "shop_data": "shop"}
    assert remove().status_code == 204
    [row] = _rows()
    assert (row.tenant_id, row.stack, row.environment_id, row.volumes) == (
        asyncio.run(team_id("acme")), "wiki", environment, ["wiki_data"],
    )

    async def owners():
        async with session_scope() as session:
            return await kept_data.owner(session, "wiki"), await stack_owner(session, "wiki")

    # Nobody runs it, which is what the visitor counter and the routes of domains ask.
    assert asyncio.run(owners()) == (row.tenant_id, None)


def test_nothing_left_keeps_nothing(client, shop, volumes):  # noqa: F811
    assert _wiki(shop)().status_code == 204
    assert _rows() == []


def test_silent_docker_keeps_the_name(client, shop, volumes):  # noqa: F811
    remove = _wiki(shop)
    volumes.there, volumes.silent = {"wiki_data": "wiki"}, True
    assert remove().status_code == 204
    assert [row.volumes for row in _rows()] == [["wiki_data"]]


def test_with_its_data_an_imported_volume_goes_too(client, shop, volumes, monkeypatch):  # noqa: F811
    """The importer makes volumes itself, so Compose doesn't take them for the app's."""
    remove, told = _wiki(shop), _told(monkeypatch)
    volumes.there, volumes.mounted = {"wiki_data": ""}, {"wiki": ["wiki_data"]}
    assert remove(data="1").status_code == 204
    assert volumes.removed == ["wiki_data"] and volumes.there == {}
    assert _rows() == [] and told == ["wiki"]


def test_a_volume_that_stays_is_still_listed(client, shop, volumes, monkeypatch):  # noqa: F811
    remove, told = _wiki(shop), _told(monkeypatch)
    volumes.there = {"wiki_data": "wiki", "wiki_cache": "wiki"}
    volumes.stuck = {"wiki_data"}
    assert remove(data="1").status_code == 204
    assert [row.volumes for row in _rows()] == [["wiki_data"]] and told == []


def test_another_apps_volume_is_never_taken_along(client, shop, volumes):  # noqa: F811
    remove = _wiki(shop)
    volumes.there = {"wiki_data": "wiki", "shop_files": "shop", "wiki_x_data": ""}
    volumes.mounted = {"wiki": ["wiki_data", "shop_files"]}
    assert remove(data="1").status_code == 204
    assert volumes.there == {"shop_files": "shop", "wiki_x_data": ""} and _rows() == []


# ── Nobody else gets the name ─────────────────────────────────────

TAKEN = "The name 'wiki' is taken. Choose another name."
OWN = "The data of a removed app is kept under 'wiki'. Delete that data first, or choose another name."


@pytest.fixture
def kept(client, shop, volumes, monkeypatch):  # noqa: F811
    """Acme removed its app "wiki" and kept the data. The catalog has one template."""

    async def write():
        async with session_scope() as session:
            await kept_data.keep(session, await team_id("acme"), "wiki", "", ["wiki_data"])

    asyncio.run(write())
    volumes.there = {"wiki_data": "wiki"}
    compose = base64.b64encode(b"services:\n  web:\n    image: nginx\n    volumes: [data:/data]\nvolumes:\n  data:\n")

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=compose.decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    shop.host.did.clear()

    def install(who, name="wiki"):
        return client.post("/api/v1/apps/install", headers=who, json={"slug": "wiki", "name": name})

    return SimpleNamespace(shop=shop, install=install, client=client)


def _refused(answer, message: str) -> None:
    assert (answer.status_code, answer.json()["detail"]) == (409, message), answer.text


def test_a_template_cant_take_the_name(kept):
    _refused(kept.install(kept.shop.people.other), TAKEN)
    _refused(kept.install(kept.shop.people.owner), OWN)
    assert kept.shop.host.did == []


def test_an_app_from_git_cant_take_the_name(kept):
    def deploy(who):
        return kept.client.post("/api/v1/deploys/git", headers=who, json={"git_url": GIT, "name": "wiki"})

    _refused(deploy(kept.shop.people.other), TAKEN)
    _refused(deploy(kept.shop.people.owner), OWN)
    assert kept.shop.host.did == []


def test_an_import_cant_take_the_name(kept):
    async def ask(team: str) -> str:
        async with session_scope() as session:
            with pytest.raises(ImporterError) as refused:
                await CoolifyImporter()._ensure_free(session, await team_id(team), "u" * 24, "wiki")
            assert refused.value.status_code == 409
            return refused.value.message

    assert asyncio.run(ask("other")) == TAKEN
    assert asyncio.run(ask("acme")) == OWN


def test_a_new_project_gets_another_name(kept):
    async def write():
        async with session_scope() as session:
            await kept_data.keep(session, await team_id("other"), "bakery", "", ["bakery_data"])

    asyncio.run(write())
    made = kept.client.post(
        API, headers=kept.shop.people.owner, json={"name": "Bakery", "repository": GIT, "branch": "main"}
    )
    assert made.status_code == 201 and made.json()["app"] == "bakery-2"


def test_a_preview_cant_take_the_name(kept):
    """Removing a preview deletes its volumes."""

    async def push(branch: str):
        await DeploysService(None).deploy_preview_for_tenant(
            await team_id("acme"), git_url=GIT, branch=branch, project="shop", port=3000
        )
        await settled()

    async def main():
        await push("menu")
        async with session_scope() as session:
            for name in ("shop-git-menu", "shop-git-old"):
                await kept_data.keep(session, await team_id("other"), name, "", [f"{name}_data"])
        await push("menu")  # One that is there already is refreshed as before.
        with pytest.raises(DockerEngineError) as refused:
            await push("old")
        async with session_scope() as session:
            return refused.value, list(await session.scalars(select(PreviewEnv.branch)))

    error, branches = asyncio.run(main())
    assert (error.code, error.message) == (409, "The name 'shop-git-old' is taken. Choose another name.")
    assert branches == ["menu"]


def test_a_database_may_have_the_same_name(kept):
    """Its own name on the server is made up, so it can't meet the data."""
    service = DatabasesService()

    async def main():
        async with session_scope() as session:
            db = await service.create_for_tenant(session, await team_id("acme"), engine="postgres", name="wiki")
            return db.project

    assert asyncio.run(main()).startswith("tdb-")


def test_volumes_that_nobody_knows_of_refuse_a_template_too(kept, volumes):  # noqa: F811
    """Left by an app that was removed before the panel remembered such things."""
    volumes.there = {"notes_data": "notes"}
    message = "The name 'notes' is taken. Choose another name."
    for who in (kept.shop.people.owner, kept.shop.people.other):
        _refused(kept.install(who, "notes"), message)
    assert kept.shop.host.did == []


def test_a_template_that_doesnt_start_leaves_nothing(kept, volumes, monkeypatch):  # noqa: F811
    """Its passwords were made for this try, so nobody could open what it wrote."""
    volumes.there = {}
    fail = True

    async def up(self, project, compose_yaml, env=None):
        volumes.there[f"{project}_data"] = project
        if fail:
            raise DockerEngineError("no such image", 502)

    monkeypatch.setattr(DockerEngine, "deploy_stack", up)
    assert kept.install(kept.shop.people.owner, "notes").status_code == 502
    assert volumes.down == [("notes", True)] and volumes.there == {}
    fail = False
    assert kept.install(kept.shop.people.owner, "notes").status_code == 200
