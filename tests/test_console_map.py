"""`/api/v1/console/projects/{slug}/map`: what a project's map shows beside its services."""

import asyncio

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import (
    AppEnvVar,
    Deployment,
    Environment,
    ManagedDatabase,
    MapPlace,
    PluginSwitch,
    WorkspaceApp,
)
from app.modules.console.map import save_places
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.secrets import encrypt
from tests.deploy_fakes import GIT, host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import API, shop, wait  # noqa: F401


@pytest.fixture(autouse=True)
def volumes(monkeypatch):
    """What Docker says each stack keeps data in. ``asked`` counts the questions."""
    found: dict = {"stacks": {}, "asked": 0}

    async def mounted(self):
        found["asked"] += 1
        if found["stacks"] is None:
            raise DockerEngineError(message="docker not available", code=503)
        return found["stacks"]

    monkeypatch.setattr(DockerEngine, "mounted_volumes", mounted)
    return found


async def _add(*rows) -> None:
    async with session_scope() as session:
        session.add_all(rows)


def _database(name: str = "main-db") -> str:
    """In production of the project "Shop". Returns the id its card goes by."""
    async def add() -> str:
        async with session_scope() as session:
            team = await team_id("acme")
            env = await session.scalar(
                select(WorkspaceApp.environment_id).where(WorkspaceApp.external_id == "shop")
            )
            session.add(ManagedDatabase(
                tenant_id=team, project=f"db-{name}", name=name, engine="postgres", version="17",
                environment_id=env,
            ))
            row = WorkspaceApp(
                tenant_id=team, environment_id=env, name=name, driver="engine",
                external_id=f"db-{name}", kind="database",
            )
            session.add(row)
            await session.flush()
            return row.id

    return asyncio.run(add())


def _variables(**values: str) -> None:
    async def add() -> None:
        team = await team_id("acme")
        await _add(*(
            AppEnvVar(tenant_id=team, project="shop", key=key, value=encrypt(value), is_secret="SECRET" in key)
            for key, value in values.items()
        ))

    asyncio.run(add())


def _deployed(status: str, *steps: tuple[str, str], kind: str = "deployment") -> str:
    async def add() -> str:
        async with session_scope() as session:
            row = Deployment(
                tenant_id=await team_id("acme"), project="shop", status=status, builder="dockerfile", port=3000, kind=kind,
                steps=[{"name": name, "state": state, "seconds": 1, "line": 0} for name, state in steps],
            )
            session.add(row)
            await session.flush()
            return row.id

    return asyncio.run(add())


def _app_id(shop) -> str:  # noqa: F811
    return shop.call("GET").json()["services"][0]["id"]


def _places() -> list[tuple[str, int, int]]:
    async def read():
        async with session_scope() as session:
            return [(p.card, p.x, p.y) for p in await session.scalars(select(MapPlace).order_by(MapPlace.card))]

    return asyncio.run(read())


def test_a_quiet_project(shop):  # noqa: F811
    seen = shop.call("GET", "/map", who=shop.people.member)
    assert seen.status_code == 200, seen.text
    assert seen.json() == {"problems": [], "data": [], "dataNote": "", "arrows": [], "places": []}


def test_arrows_come_from_references(shop):  # noqa: F811
    database = _database()
    _variables(
        DATABASE_URL="${{main-db.url}}", DB_HOST="${{ main-db.host }}",
        COPIED="postgres://u:p@tetra-db-main-db:5432/x", LOST="${{gone-db.url}}",
    )
    assert shop.call("GET", "/map").json()["arrows"] == [
        {"source": _app_id(shop), "target": database, "variables": ["DATABASE_URL", "DB_HOST"]}
    ]


def test_no_value_leaves_the_server(shop):  # noqa: F811
    _database()
    _variables(A_SECRET="x-${{main-db.password}}-hush")
    seen = shop.call("GET", "/map")
    assert seen.json()["arrows"][0]["variables"] == ["A_SECRET"]
    assert "hush" not in seen.text and "${{" not in seen.text


def test_a_plugin_that_is_off(shop, volumes):  # noqa: F811
    database = _database()
    _variables(DATABASE_URL="${{main-db.url}}")
    volumes["stacks"] = {"db-main-db": ["db-main-db_data"]}
    shop.call("PUT", "/map/places", {"places": [{"card": f"service:{database}", "x": 400, "y": 0}]})

    async def off() -> None:
        await _add(PluginSwitch(plugin_key="databases", tenant_id=await team_id("acme"), enabled=False))

    asyncio.run(off())
    seen = shop.call("GET", "/map").json()
    assert (seen["arrows"], seen["data"], seen["places"]) == ([], [], [])
    shop.call("PUT", "/map/places", {"places": [{"card": f"service:{_app_id(shop)}", "x": 0, "y": 0}]})
    assert (f"service:{database}", 400, 0) in _places()


@pytest.mark.parametrize(("failed", "words"), [
    ("code", "Couldn't get the code"), ("build", "Build failed"), ("health", "Didn't start"),
    ("live", "Couldn't go live"), (None, "Deployment failed"),
])
def test_what_failed(shop, failed, words):  # noqa: F811
    made = _deployed("error", *([(failed, "failed")] if failed else []))
    assert shop.call("GET", "/map").json()["problems"] == [
        {"service": _app_id(shop), "what": words, "deployment": made}
    ]


@pytest.mark.parametrize("newer", ["ready", "building"])
def test_a_failure_ends_with_the_next_deployment(shop, newer):  # noqa: F811
    _deployed("error", ("build", "failed"))
    _deployed(newer)
    assert shop.call("GET", "/map").json()["problems"] == []


def test_a_crashing_app(shop, monkeypatch):  # noqa: F811
    async def stacks(self):
        return [{"Name": "shop", "Status": "restarting(1)"}]

    monkeypatch.setattr(DockerEngine, "list_stacks", stacks)
    [service] = shop.call("GET").json()["services"]
    assert (service["crashing"], service["state"]) == (True, "stopped")


def test_data_of_each_service(shop, volumes):  # noqa: F811
    volumes["stacks"] = {
        "shop": ["shop_uploads", "f" * 64, "shared"], "somebody-else": ["somebody-else_private"],
    }
    seen = shop.call("GET", "/map")
    assert seen.json()["data"] == [
        {"service": _app_id(shop), "names": ["uploads", "Unnamed data", "shared"]}
    ]
    assert "private" not in seen.text and volumes["asked"] == 1


def test_a_silent_docker(shop, volumes):  # noqa: F811
    volumes["stacks"] = None
    seen = shop.call("GET", "/map")
    assert seen.status_code == 200
    assert seen.json()["dataNote"] == "The server couldn't be asked about data just now."


def test_places_are_shared_and_apart_for_each_environment(shop):  # noqa: F811
    card = f"service:{_app_id(shop)}"
    places = [{"card": "mail.mail:shop.example", "x": -40, "y": 20}, {"card": card, "x": 100, "y": 200}]
    assert shop.call("PUT", "/map/places", {"places": places}, who=shop.people.admin).status_code == 204
    assert shop.call("GET", "/map", who=shop.people.member).json()["places"] == places
    shop.call("POST", "/environments", {"name": "Staging"})
    assert shop.call("GET", "/map", env="staging").json()["places"] == []
    # An id of another environment isn't kept there.
    assert shop.call("PUT", "/map/places", {"places": places}, env="staging").status_code == 204
    assert [p["card"] for p in shop.call("GET", "/map", env="staging").json()["places"]] == ["mail.mail:shop.example"]


def test_saving_some_places_keeps_the_others(shop):  # noqa: F811
    card = f"service:{_app_id(shop)}"
    shop.call("PUT", "/map/places", {"places": [{"card": card, "x": 1, "y": 2}]})
    shop.call("PUT", "/map/places", {"places": [{"card": "storage.storage:files", "x": 3, "y": 4}]})
    shop.call("PUT", "/map/places", {"places": [{"card": card, "x": 5, "y": 6}]})
    assert _places() == [(card, 5, 6), ("storage.storage:files", 3, 4)]
    assert shop.call("DELETE", "/map/places").status_code == 204
    assert _places() == []


def test_two_savers_at_once(shop):  # noqa: F811
    async def both() -> None:
        async with session_scope() as session:
            env = await session.scalar(select(Environment).where(Environment.slug == "production"))
        async with session_scope() as first:
            assert list(await first.scalars(select(MapPlace))) == []
            async with session_scope() as second:
                await save_places(second, env, {"mail.mail:a": (1, 1), "mail.mail:b": (1, 1)})
            await save_places(first, env, {"mail.mail:a": (2, 2)})

    asyncio.run(both())
    assert _places() == [("mail.mail:a", 2, 2), ("mail.mail:b", 1, 1)]


def test_the_other_cards_stay_where_they_are_shown(shop):  # noqa: F811
    """The first card somebody moves must not make the rest arrange itself anew. Two may be first at once."""
    def body(moved: str, x: int, *others: str) -> dict:
        return {"places": [{"card": moved, "x": x, "y": 0}], "others": [{"card": o, "x": 1, "y": 1} for o in others]}

    assert shop.call("PUT", "/map/places", body("mail.mail:a", 40, "mail.mail:b", "mail.mail:c")).status_code == 204
    assert shop.call("PUT", "/map/places", body("mail.mail:b", 60, "mail.mail:a", "mail.mail:c")).status_code == 204
    assert _places() == [("mail.mail:a", 40, 0), ("mail.mail:b", 60, 0), ("mail.mail:c", 1, 1)]


def test_who_may(shop):  # noqa: F811
    body = {"places": [{"card": "mail.mail:a", "x": 1, "y": 1}]}
    for who, status in ((shop.people.member, 403), (shop.people.other, 404)):
        assert shop.call("PUT", "/map/places", body, who=who).status_code == status
        assert shop.call("DELETE", "/map/places", who=who).status_code == status
    assert shop.call("GET", "/map", who=shop.people.other).status_code == 404
    assert _places() == []


@pytest.mark.parametrize("places", [
    [{"card": f"mail.mail:{n}", "x": 0, "y": 0} for n in range(501)],
    [{"card": "mail.mail:a", "x": 100_001, "y": 0}],
    [{"card": "mail.mail:" + "a" * 191, "x": 0, "y": 0}],
    [{"card": "anything", "x": 0, "y": 0}],
])
def test_places_are_checked(shop, places):  # noqa: F811
    assert shop.call("PUT", "/map/places", {"places": places}).status_code == 422


def test_no_more_than_500_in_all(shop, older_sqlite):  # noqa: F811
    many = [{"card": f"mail.mail:{n}", "x": 0, "y": 0} for n in range(500)]
    assert shop.call("PUT", "/map/places", {"places": many}).status_code == 204
    more = shop.call("PUT", "/map/places", {"places": [{"card": "mail.mail:one-more", "x": 0, "y": 0}]})
    assert more.status_code == 422
    assert shop.call("PUT", "/map/places", {"places": many[:3]}).status_code == 204


def test_places_go_with_their_environment(client, shop):  # noqa: F811
    body = {"places": [{"card": "mail.mail:a", "x": 1, "y": 1}]}
    shop.call("POST", "/environments", {"name": "Staging"})
    shop.call("PUT", "/map/places", body, env="staging")
    assert shop.call("DELETE", "/environments/staging").status_code == 204
    assert _places() == []
    shop.call("PUT", "/map/places", body)
    shop.host.unbuildable = {shop.host.next}
    made = client.post(API, headers=shop.people.owner, json={"name": "New", "repository": GIT, "branch": "main"}).json()
    wait(client, shop.people.owner, "new", made["deploymentId"])
    client.put(f"{API}/new/map/places", headers=shop.people.owner, json=body)
    assert len(_places()) == 2
    assert client.delete(f"{API}/new", headers=shop.people.owner).status_code == 204
    assert len(_places()) == 1


def test_volumes_are_read_with_one_question():
    asked = []

    async def runner(argv, stdin, env):
        asked.append(argv)
        return 0, "shop\tshop_uploads,/srv/secret/place\nshop\tshop_uploads,shop_more\n\tloose\nblog\t\n", ""

    # The fixture above replaces the method for every other test.
    found = asyncio.run(REAL_MOUNTED(DockerEngine(runner=runner)))
    assert found == {"shop": ["shop_uploads", "shop_more"]}
    assert len(asked) == 1 and "--no-trunc" in asked[0]


REAL_MOUNTED = DockerEngine.mounted_volumes
