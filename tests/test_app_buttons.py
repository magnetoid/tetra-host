"""Start, Stop and Restart, and deployments of the same app: never both at once."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AppEnvVar, Deployment, PreviewEnv, Tenant, TenantResource
from app.modules.apps.service import AppsService
from app.modules.deploys.service import DeploysService
from app.services.app_turns import being_read, being_restored, one_at_a_time
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.times import utc_now
from tests.deploy_fakes import GIT, SECOND, deployment, first_deploy, host, settled  # noqa: F401
from tests.test_deploy_volumes import Held, disks, keep, run  # noqa: F401

BUTTONS = ("start", "stop", "restart")
REFUSED = (409, "blog is being deployed. Try again when that is done.")
READ = (409, "A backup of blog is reading its files. Try again when that is done.")
RESTORED = (409, "blog is being restored. Try again when that is done.")


@pytest.fixture
def pressed(host, monkeypatch):  # noqa: F811
    """What Docker was asked for by a button."""
    did = []

    def does(name):
        async def work(self, project):
            did.append(name)
            return {"ok": True, "project": project}

        return work

    for name in BUTTONS:
        monkeypatch.setattr(DockerEngine, f"{name}_stack", does(name))
    return did


async def press(team, action="stop", project="blog"):
    """What the panel answers when it refuses, else None."""
    async with session_scope() as session:
        try:
            await AppsService(None).control_for_tenant(session, team, project, action)
        except DockerEngineError as exc:
            return exc.code, exc.message
    return None


async def remove(team, project="blog"):
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(cache=None, http_client=None)))
    async with session_scope() as session:
        await AppsService(request).remove_for_tenant(session, team, project)


async def until(done):
    async with asyncio.timeout(5):
        while not done():
            await asyncio.sleep(0)


async def reached(held, press):
    """Docker got to it. When the panel refused instead, that is what the test says."""
    await asyncio.wait([press, waiting := asyncio.create_task(held.reached.wait())], timeout=5, return_when="FIRST_COMPLETED")
    waiting.cancel()
    assert held.reached.is_set(), await press


async def redeploy(team, host) -> str:  # noqa: F811
    host.next = SECOND
    return await DeploysService(None).deploy_again(team, "blog")


def test_refused_from_the_moment_a_deployment_waits_until_it_has_ended(client, host, pressed, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.gate = asyncio.Event()
        async with one_at_a_time("blog"):
            row = await redeploy(team, host)
            assert [await press(team, action) for action in BUTTONS] == [REFUSED] * 3
        await until(lambda: len(host.built) == 2)
        assert (await deployment(row)).status == "building"
        assert [await press(team, action) for action in BUTTONS] == [REFUSED] * 3

        takes_over = Held(monkeypatch, "deploy_stack", lambda project, *_: project == "blog")
        host.gate.set()
        await takes_over.reached.wait()
        assert [await press(team, action) for action in BUTTONS] == [REFUSED] * 3
        assert pressed == []

        takes_over.go.set()
        await settled()
        assert (await deployment(row)).status == "ready"
        assert [await press(team, action) for action in BUTTONS] == [None] * 3
        assert pressed == list(BUTTONS)

    run(client, scenario)


async def the_platforms_team() -> str:
    async with session_scope() as session:
        platform = Tenant(name="Platform", slug="the-platform", status="active", is_platform_scope=True)
        session.add(platform)
        await session.flush()
        return platform.id


def test_the_platforms_own_team_is_refused_too(client, host, pressed):  # noqa: F811
    """It may press the buttons of every team, and the deployment is that team's."""
    async def scenario(team):
        await first_deploy(team)
        platform = await the_platforms_team()
        async with one_at_a_time("blog"):
            await redeploy(team, host)
            assert [await press(platform, action) for action in BUTTONS] == [REFUSED] * 3
        assert pressed == []
        await settled()
        assert [await press(platform, action) for action in BUTTONS] == [None] * 3
        assert pressed == list(BUTTONS)

    run(client, scenario)


def test_nobody_can_touch_a_stack_that_isnt_on_record(client, host, pressed):  # noqa: F811
    """The server also has stacks that aren't the panel's."""
    async def scenario(team):
        platform = await the_platforms_team()
        refused = (404, "App not found.")
        assert [await press(platform, action, "mailserver") for action in BUTTONS] == [refused] * 3
        with pytest.raises(DockerEngineError) as said:
            await remove(platform, "mailserver")
        assert (said.value.code, said.value.message) == refused
        assert pressed == host.did == []

    run(client, scenario)


def test_what_the_platform_removes_is_its_owners(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        platform = await the_platforms_team()
        async with session_scope() as session:
            session.add(AppEnvVar(tenant_id=team, project="blog", key="A", value=""))
            session.add(AppEnvVar(tenant_id=platform, project="blog", key="B", value=""))
        await remove(platform)
        assert host.images == {}
        async with session_scope() as session:
            assert list(await session.scalars(select(AppEnvVar.key))) == ["B"]
            assert list(await session.scalars(select(TenantResource))) == []
            assert (await session.scalars(select(Deployment))).one().removed_at is not None

    run(client, scenario)


def test_a_preview_is_removed_like_an_app(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        platform = await the_platforms_team()
        for who in (team, platform):
            await DeploysService(None).deploy_preview_for_tenant(
                team, git_url=GIT, branch="dev", project="blog", port=3000
            )
            await settled()
            await remove(who, "blog-git-dev")
            assert set(host.images) == {"blog"}
            async with session_scope() as session:
                assert list(await session.scalars(select(PreviewEnv))) == []

    run(client, scenario)


def test_a_deployment_that_failed_is_in_nobodys_way(client, host, pressed):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.unbuildable = {SECOND}
        await redeploy(team, host)
        await settled()
        assert await press(team) is None and pressed == ["stop"]

    run(client, scenario)


def test_what_a_removed_app_of_this_name_left_unfinished_doesnt_count(client, host, pressed):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        async with session_scope() as session:
            session.add(Deployment(
                tenant_id=team, project="blog", git_url=GIT, status="building", port=3000, removed_at=utc_now(),
            ))
        assert await press(team) is None and pressed == ["stop"]

    run(client, scenario)


def test_another_teams_deployment_of_that_name_says_nothing_here(client, host, pressed):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        async with session_scope() as session:
            session.add(Deployment(tenant_id="others", project="blog", git_url=GIT, status="building", port=3000))
        assert await press(team) is None

    run(client, scenario)


@pytest.mark.parametrize("keeps_files", [False, True])
def test_a_stop_that_still_works_is_waited_for_before_a_version_takes_over(
    client, host, disks, pressed, monkeypatch, keeps_files  # noqa: F811
):
    """It would stop the version that has just started."""
    async def scenario(team):
        await first_deploy(team)
        if keeps_files:
            await keep(team)
        stopping = Held(monkeypatch, "stop_stack")
        stop = asyncio.create_task(press(team))
        await reached(stopping, stop)
        again = asyncio.create_task(press(team, "start"))
        starts = host.did.count(("up", "blog"))
        row = await redeploy(team, host)
        await until(lambda: any("_next-" in name and done == "down" for done, name in host.did[1:]))
        await asyncio.sleep(0.05)
        assert host.did.count(("up", "blog")) == starts, "the new version waits"
        stopping.go.set()
        assert await stop is None
        assert await again == REFUSED, "asked again once it had its turn"
        await settled()
        assert (await deployment(row)).status == "ready"
        assert host.did.count(("up", "blog")) == starts + 1

    run(client, scenario)


def test_a_stop_of_a_preview_is_waited_for_too(client, host, pressed, monkeypatch):  # noqa: F811
    """Only the platform's own team can press it there."""
    async def theirs(*_):
        pass

    monkeypatch.setattr(AppsService, "_ensure_app_access", theirs)

    async def scenario(team):
        await first_deploy(team)
        deploys = DeploysService(None)
        await deploys.deploy_preview_for_tenant(team, git_url=GIT, branch="photos", project="blog", port=3000)
        name = "blog-git-photos"
        await settled()
        stopping = Held(monkeypatch, "stop_stack")
        stop = asyncio.create_task(press(team, project=name))
        await reached(stopping, stop)
        await deploys.deploy_again(team, name)
        await until(lambda: len(host.built) == 3)
        await asyncio.sleep(0.05)
        assert host.did.count(("up", name)) == 1
        stopping.go.set()
        assert await stop is None
        await settled()
        assert host.did.count(("up", name)) == 2

    run(client, scenario)


def test_refused_while_a_backup_reads_the_apps_files(client, host, pressed):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        with being_read("blog"):
            assert [await press(team, action) for action in BUTTONS] == [READ] * 3
            async with one_at_a_time("blog"):
                await redeploy(team, host)
                assert await press(team) == REFUSED
        await settled()
        assert pressed == []
        assert [await press(team, action) for action in BUTTONS] == [None] * 3

    run(client, scenario)


def test_a_restore_waits_for_a_button_and_stops_the_one_behind_it(client, host, pressed, monkeypatch):  # noqa: F811
    """A start would run the app on half of its data."""
    async def scenario(team):
        await first_deploy(team)
        began = []

        async def restore():
            async with being_restored("blog"):
                began.append(list(pressed))
                assert await press(team, "restart") == RESTORED

        stopping = Held(monkeypatch, "stop_stack")
        stop = asyncio.create_task(press(team))
        await reached(stopping, stop)
        start = asyncio.create_task(press(team, "start"))
        await asyncio.sleep(0.05)
        restoring = asyncio.create_task(restore())
        await asyncio.sleep(0.05)
        assert began == [], "the restore waits"
        stopping.go.set()
        async with asyncio.timeout(5):
            assert await stop is None
            assert await start == RESTORED, "asked again once it had its turn"
            await restoring
        assert began == [["stop"]]
        assert await press(team, "start") is None and pressed == ["stop", "start"]

    run(client, scenario)
