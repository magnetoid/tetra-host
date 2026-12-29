"""`/api/v1/console/projects/{slug}/apps/{app}`: what the page of one app opens with."""

import asyncio
import time

import pytest

from app.db import session_scope
from app.models import Deployment, TenantResource
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.times import utc_now
from tests.deploy_fakes import FIRST, GIT, host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import API, never_live, shop, wait  # noqa: F401

NOT_READ = "The server couldn't be asked for the parts just now."


@pytest.fixture
def containers(monkeypatch):
    """``containers[stack]`` is what `docker compose ps` says. An error is raised."""
    found: dict[str, object] = {}

    async def stack_ps(self, project):
        said = found.get(project, [])
        if isinstance(said, Exception):
            raise said
        return said

    monkeypatch.setattr(DockerEngine, "stack_ps", stack_ps)
    return found


def _imported(name: str, builder: str = "app") -> None:
    async def add():
        async with session_scope() as session:
            team = await team_id("acme")
            session.add(TenantResource(
                tenant_id=team, provider="docker", resource_type="app", external_id=name, display_name=name,
            ))
            session.add(Deployment(
                tenant_id=team, project=name, status="ready", builder=builder, port=80, live_at=utc_now(),
            ))

    asyncio.run(add())


def test_an_app_from_git(shop, containers):  # noqa: F811
    containers["shop"] = [{"Service": "app", "Image": f"tetra-shop:{FIRST[:12]}", "State": "running"}]
    seen = shop.call("GET", "/apps/shop", who=shop.people.member)
    assert seen.status_code == 200, seen.text
    body, project = seen.json(), shop.call("GET").json()
    assert body == {
        "service": project["services"][0], "live": project["live"], "partsNote": "", "waiting": False,
        "parts": [{"name": "app", "image": f"tetra-shop:{FIRST[:12]}", "state": "running"}],
    }


def test_which_app_is_deploying(client, shop, containers):  # noqa: F811
    made = shop.call("POST", "/apps", {"name": "api", "repository": GIT}).json()
    wait(client, shop.people.owner, "shop", made["deploymentId"])

    async def busy():
        async with session_scope() as session:
            session.add(Deployment(
                tenant_id=await team_id("acme"), project="api", status="building", builder="dockerfile", port=3000,
            ))

    asyncio.run(busy())
    services = {s["name"]: s for s in shop.call("GET").json()["services"]}
    assert {name: s["deploying"] for name, s in services.items()} == {"shop": False, "api": True}
    # The version from before goes on meanwhile.
    assert services["api"]["liveSince"] is not None
    assert shop.call("GET", "/apps/api").json()["service"]["deploying"] is True


def test_the_parts_of_an_app(client, shop, containers):  # noqa: F811
    _imported("wiki")
    containers["wiki"] = [
        {"Service": "web", "Image": "someone:secret@registry.example/wiki:2", "State": "running"},
        {"Service": "db", "Image": "postgres:17", "State": "exited"},
        {"Service": "cache", "Image": "redis@sha256:0123", "State": "restarting"},
        {"Service": "web", "Image": "someone:secret@registry.example/wiki:2", "State": "exited"},
        {"Service": "odd", "Image": "", "State": ""},
    ]
    client.get(API, headers=shop.people.owner)
    seen = client.get(f"{API}/wiki/apps/wiki", headers=shop.people.owner)
    assert seen.status_code == 200, seen.text
    assert seen.json()["parts"] == [
        {"name": "cache", "image": "redis@sha256:0123", "state": "crashing"},
        {"name": "db", "image": "postgres:17", "state": "stopped"},
        {"name": "odd", "image": "", "state": "unknown"},
        {"name": "web", "image": "registry.example/wiki:2", "state": "running"},
    ]
    assert "secret" not in seen.text


def test_a_silent_docker(shop, containers):  # noqa: F811
    shop.host.down, containers["shop"] = True, DockerEngineError("Docker didn't answer", 503)
    seen = shop.call("GET", "/apps/shop").json()
    assert (seen["parts"], seen["partsNote"], seen["service"]["state"]) == ([], NOT_READ, "unknown")
    assert seen["live"]["commit"] == FIRST


def test_a_docker_that_never_answers(shop, containers, monkeypatch):  # noqa: F811
    async def hangs(self, project):
        await asyncio.sleep(30)

    monkeypatch.setattr(DockerEngine, "stack_ps", hangs)
    monkeypatch.setattr("app.modules.console.service.LIST_STACKS_SECONDS", 0.05, raising=False)
    started = time.monotonic()
    seen = shop.call("GET", "/apps/shop").json()
    assert (seen["parts"], seen["partsNote"]) == ([], NOT_READ)
    assert time.monotonic() - started < 15


def test_an_app_that_never_ran(client, shop, containers):  # noqa: F811
    slug = never_live(client, shop)
    containers[slug] = DockerEngineError("nobody should ask", 500)
    seen = client.get(f"{API}/{slug}/apps/{slug}", headers=shop.people.owner).json()
    assert (seen["parts"], seen["partsNote"], seen["live"]) == ([], "", None)
    assert (seen["service"]["everRan"], seen["service"]["liveSince"]) == (False, None)


def test_an_app_that_isnt_there(client, shop, containers):  # noqa: F811
    other = client.post(API, headers=shop.people.owner, json={"name": "Blog", "repository": GIT}).json()
    wait(client, shop.people.owner, "blog", other["deploymentId"])
    client.post(
        "/api/v1/teams/acme/projects/shop/environments", headers=shop.people.owner, json={"name": "staging"}
    )
    for path, params in (("/apps/blog", {}), ("/apps/nope", {}), ("/apps/shop", {"env": "staging"})):
        missing = shop.call("GET", path, **params)
        assert (missing.status_code, missing.json()["detail"]) == (404, "App not found."), path
    assert shop.call("GET", "/apps/shop", who=shop.people.other).status_code == 404
    assert shop.call("GET", "/apps/shop", env="gone").json()["detail"] == "This environment no longer exists."


def test_a_version_that_failed_after_it_took_over_is_what_visitors_see(client, shop, containers):  # noqa: F811
    """No earlier one could be put back, so it stays up, and the earlier one can be tried again."""
    from datetime import timedelta

    async def add():
        async with session_scope() as session:
            failed = Deployment(
                tenant_id=await team_id("acme"), project="shop", status="error", builder="nixpacks",
                git_url=GIT, image="tetra-shop:later", commit="b" * 40, port=4000,
                error="The new version didn't answer after it took over.", live_at=utc_now() + timedelta(minutes=1),
            )
            session.add(failed)
            await session.flush()
            return failed.id

    earlier, failed = shop.made["deploymentId"], asyncio.run(add())
    project = shop.call("GET").json()
    assert (project["live"]["id"], project["live"]["status"]) == (failed, "error")
    assert project["services"][0]["liveSince"] == project["live"]["liveAt"]
    listed = {d["id"]: d for d in shop.call("GET", "/deployments").json()}
    assert (listed[failed]["canRollBack"], listed[earlier]["canRollBack"]) == (False, True)

    async def the_only_one():
        from app.modules.deploys.app_settings import AppSettingsService

        async with session_scope() as session:
            await session.delete(await session.get(Deployment, earlier))
        async with session_scope() as session:
            return await AppSettingsService(session).live_port(await team_id("acme"), "shop")

    assert asyncio.run(the_only_one()) == 4000
    [seen] = client.get("/api/v1/console/projects", headers=shop.people.owner).json()
    assert (seen["state"], seen["address"]) == ("live", "shop.apps.example")


def test_its_parts_run_while_a_backup_reads_their_files(shop, containers, monkeypatch):  # noqa: F811
    containers["shop"] = [{"Service": "app", "State": "paused"}, {"Service": "db", "State": "running"}]

    def parts() -> list[str]:
        return [p["state"] for p in shop.call("GET", "/apps/shop").json()["parts"]]

    assert parts() == ["paused", "running"]
    monkeypatch.setattr("app.modules.console.service.all_standing_still", lambda: {"shop"})
    assert parts() == ["running", "running"]
