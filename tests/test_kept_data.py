"""What a removed app leaves on the server stays its team's, under the app's name."""

import asyncio

from sqlalchemy import select

from app.db import session_scope
from app.models import KeptData, WorkspaceApp
from app.services import kept_data, removals
from app.services.stack_names import stack_owner
from tests.deploy_fakes import host  # noqa: F401 (a fixture)
from tests.kept_fakes import volumes  # noqa: F401 (a fixture)
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401 (a fixture)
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
