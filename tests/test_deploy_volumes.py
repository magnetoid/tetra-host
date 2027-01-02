"""An app from Git keeps the files of its volumes through every deployment."""

import asyncio
from types import SimpleNamespace

import pytest
import yaml
from sqlalchemy import select

from app.db import session_scope
from app.models import Deployment, KeptData, PreviewEnv, TenantResource
from app.modules.apps.service import AppsService
from app.modules.console.state import judge, read_histories
from app.modules.deploys import running
from app.modules.deploys.recovery import close_interrupted_deployments
from app.modules.deploys.service import DeploysService
from app.modules.deploys.steps import StepLog
from app.modules.deploys.taking_over import STAYS_UP, WENT_BACK, health_copy_name
from app.modules.deploys.variables import AppVariables
from app.modules.deploys.variables_seen import waiting
from app.modules.deploys.version import compose_for_image
from app.services.app_turns import one_at_a_time
from app.services.app_volumes import AppVolumes, Volume
from app.services.docker_engine import (
    ContainerState,
    DockerEngine,
    DockerEngineError,
    StackContainer,
)
from app.services.registry import ImageRegistry
from tests.deploy_fakes import FIRST, GIT, SECOND, deployment, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tests.volume_fakes import Server

BY_SERVER = (
    "newest_container", "started_with", "_all_volumes", "owners_of", "make_volume", "unnamed_volume", "is_empty", "clear",
    "give_to", "image_user", "declared_folders", "has_folder", "size_to_bring", "bring_files",
    "bring_from_image", "stop_stack", "start_stack", "remove_volumes",
)


@pytest.fixture
def disks(host, monkeypatch):  # noqa: F811
    """The volumes of the server that ``host`` starts apps on."""
    server = Server()
    server.did, server.containers = host.did, {}
    for name in BY_SERVER:
        def as_method(work):
            return lambda self, *args, **more: work(*args, **more)

        monkeypatch.setattr(DockerEngine, name, as_method(getattr(server, name)))
    up, down = DockerEngine.deploy_stack, DockerEngine.remove_stack

    async def start(self, project, compose, env=None, **_):
        await up(self, project, compose, env)
        if refused := server.broken.get(("up", project)):
            raise refused
        doc = yaml.safe_load(compose)
        app, mounts = doc["services"]["app"], {}
        for mount in app.get("volumes", []):
            named = doc["volumes"][mount["source"]].get("name") or f"{project}_{mount['source']}"
            assert named in server.volumes, "the panel makes a volume before Compose does"
            mounts[mount["target"]] = named
        server.containers[project] = StackContainer(app["image"], "running", mounts)
        given = [one.replace("$$", "$").split("=", 1) for one in app["environment"]]
        server.started[project] = (app["image"], dict(given))

    async def stop(self, project, *, volumes=False):
        await down(self, project, volumes=volumes)
        server.containers.pop(project, None)
        if volumes:
            await server.remove_volumes([v for v, owner in list(server.owner.items()) if owner == project])

    async def one_removed(self, prefix):
        host.did.append(("fillers", prefix))
        return 0

    async def room(engine):
        return lambda: server.free

    monkeypatch.setattr(DockerEngine, "deploy_stack", start)
    monkeypatch.setattr(DockerEngine, "remove_stack", stop)
    monkeypatch.setattr(DockerEngine, "remove_named", one_removed)
    monkeypatch.setattr("app.modules.deploys.taking_over.room_for_volumes", room)
    return server


def run(client, scenario):
    seed_people(client)

    async def go():
        await scenario(await team_id("acme"))

    asyncio.run(go())


async def keep(team, name="uploads", path="/app/uploads", project="blog"):
    async with session_scope() as session:
        await AppVolumes(session).add(team, project, name, path)


async def deploy(team, sha, host):  # noqa: F811
    host.next = sha
    row = await deployment(await DeploysService(None).deploy_again(team, "blog"))
    await settled()
    return await deployment(row.id)


def mounted(host, stack="blog"):  # noqa: F811
    return {m["source"]: m["target"] for m in yaml.safe_load(host.images[stack])["services"]["app"].get("volumes", [])}


async def apps() -> list[str]:
    async with session_scope() as session:
        return list(await session.scalars(select(TenantResource.external_id)))


async def interrupted(team, project="blog", sha=SECOND) -> str:
    steps = StepLog()
    steps.start("live")
    async with session_scope() as session:
        left = Deployment(
            tenant_id=team, project=project, git_url=GIT, status="building", log="→ cloning",
            steps=steps.view(), image=f"tetra-blog:{sha[:12]}", commit=sha, port=3000,
        )
        session.add(left)
        await session.flush()
        return left.id


def test_a_deploy_mounts_the_attached_volumes_only(client, host, disks):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        await keep(team, "old", "/old")
        async with session_scope() as session:
            await AppVolumes(session).detach(team, "blog", "old")
        row = await deploy(team, SECOND, host)
        assert (row.status, row.error) == ("ready", "")
        assert mounted(host) == {"uploads": "/app/uploads"}
        assert disks.volumes == {"blog_uploads": {"a.png"}}
        async with session_scope() as session:
            assert [(v.name, v.used) for v in await AppVolumes(session).all(team, "blog")] == [
                ("old", False), ("uploads", True),
            ]

    run(client, scenario)


def test_an_app_without_volumes_is_started_as_before(client, host, disks):  # noqa: F811
    async def scenario(team):
        row = await deployment(await first_deploy(team))
        assert "volumes" not in host.images["blog"] and "stop" not in host.did
        assert row.log.count("answered") == 1

    run(client, scenario)


def test_the_copy_gets_empty_volumes_of_its_own_and_they_go(client, host, disks, monkeypatch):  # noqa: F811
    seen = []
    look = DockerEngine.container_state

    async def looking(self, project):
        seen.append((project, {name: set(files) for name, files in disks.volumes.items()}))
        return await look(self, project)

    monkeypatch.setattr(DockerEngine, "container_state", looking)

    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        seen.clear()
        row = await deploy(team, SECOND, host)
        copy = health_copy_name("blog", row.id)
        assert seen == [(copy, {f"{copy}_uploads": set()}), ("blog", {"blog_uploads": {"a.png"}})]

    run(client, scenario)


def test_a_rollback_keeps_todays_volumes(client, host, disks):  # noqa: F811
    async def scenario(team):
        first = await first_deploy(team)
        await keep(team)
        await deploy(team, SECOND, host)
        disks.volumes["blog_uploads"].add("b.png")
        await DeploysService(None).rollback_for_tenant(team, first)
        await settled()
        assert FIRST[:12] in host.images["blog"] and mounted(host) == {"uploads": "/app/uploads"}
        assert disks.volumes == {"blog_uploads": {"a.png", "b.png"}}

    run(client, scenario)


@pytest.mark.parametrize("fails", [False, True])
def test_going_on_after_a_restart_does_the_step_again(client, host, disks, fails):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        # The panel stopped halfway through the copy, with the app stopped.
        disks.containers["blog"] = StackContainer("old", "exited", {})
        await disks.make_volume("blog", "uploads")
        disks.volumes["blog_uploads"] = {"half"}
        if fails:
            disks.broken["copy"] = DockerEngineError("no space left")
        left = await interrupted(team)
        host.did.clear()
        await close_interrupted_deployments()
        await settled()
        row = await deployment(left)
        assert host.did[0] == ("fillers", "tetra-fill-")
        if fails:
            assert (row.status, row.error) == ("error", "no space left") and host.did[-1] == "start"
        else:
            assert row.status == "ready" and disks.volumes == {"blog_uploads": {"a.png"}}

    run(client, scenario)


@pytest.mark.parametrize("first", [True, False])
def test_a_restart_during_the_second_check_checks_again(client, host, disks, first):  # noqa: F811
    async def scenario(team):
        earlier = await first_deploy(team)
        await keep(team)
        if first:
            async with session_scope() as session:
                (await session.get(Deployment, earlier)).status = "error"
        host.dies = {SECOND}
        left = await interrupted(team)
        await close_interrupted_deployments()
        await settled()
        row = await deployment(left)
        assert (row.status, row.error) == ("error", STAYS_UP if first else WENT_BACK)
        assert [s["state"] for s in row.steps if s["name"] == "live"] == ["failed"]
        assert (SECOND if first else FIRST)[:12] in host.images["blog"]
        assert await apps() == ["blog"]

    run(client, scenario)


def test_a_preview_has_its_own_and_brings_no_files(client, host, disks):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        await deploy(team, SECOND, host)
        service = DeploysService(None)
        for _ in range(2):
            made, _ = await service.deploy_preview_for_tenant(
                team, git_url=GIT, branch="next", project="blog", port=3000
            )
            await settled()
            assert (await deployment(made)).status == "ready"
            assert mounted(host, "blog-git-next") == {"uploads": "/app/uploads"}
            assert disks.volumes["blog-git-next_uploads"] in (set(), {"written"})
            disks.volumes["blog-git-next_uploads"].add("written")
        assert disks.volumes["blog-git-next_uploads"] == {"written"}
        assert host.did.count("stop") == 1  # by the app itself
        async with session_scope() as session:
            await AppVolumes(session).detach(team, "blog", "uploads")
            await AppVolumes(session).forget(team, "blog", "uploads")
        await service.deploy_again(team, "blog-git-next")
        await settled()
        assert mounted(host, "blog-git-next") == {}

    run(client, scenario)


def test_strangers_volumes_stop_it_before_the_build(client, host, disks):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        disks.owner["blog_uploads"], disks.volumes["blog_uploads"] = "other", {"theirs"}
        host.built.clear()
        row = await deploy(team, SECOND, host)
        assert row.status == "error" and "Use another name" in row.error
        assert host.built == [] and disks.volumes == {"blog_uploads": {"theirs"}}

    run(client, scenario)


def test_a_version_that_dies_after_the_swap_is_replaced_by_the_last_one(client, host, disks):  # noqa: F811
    async def scenario(team):
        first = await first_deploy(team)
        was = (await deployment(first)).live_at
        await keep(team)
        host.dies = {SECOND}
        row = await deploy(team, SECOND, host)
        assert (row.status, row.error, row.live_at) == ("error", WENT_BACK, None)
        assert [s["state"] for s in row.steps] == ["done", "done", "done", "failed"]
        assert FIRST[:12] in host.images["blog"]
        assert mounted(host) == {"uploads": "/app/uploads"} and disks.volumes == {"blog_uploads": {"a.png"}}
        assert (await deployment(first)).live_at > was

    run(client, scenario)


async def with_mode(team, mode):
    async with session_scope() as session:
        await AppVariables(session, team, "blog").set("MODE", mode)


async def changes_wait(team) -> bool | None:
    async with session_scope() as session:
        return (await waiting(session, team, "blog")).changes


def mode(host) -> list[str]:  # noqa: F811
    return [e for e in yaml.safe_load(host.images["blog"])["services"]["app"]["environment"] if e.startswith("MODE")]


def test_the_version_that_is_put_back_has_the_variables_it_had(client, host, disks):  # noqa: F811
    """The new ones may be what broke the new version."""
    async def scenario(team):
        await with_mode(team, "ab$HOME c")
        first = await first_deploy(team)
        had = (await deployment(first)).variables_seen
        await keep(team)
        await with_mode(team, "broken")
        host.dies = {SECOND}
        row = await deploy(team, SECOND, host)
        assert row.error == WENT_BACK and FIRST[:12] in host.images["blog"]
        assert mode(host) == ["MODE=ab$$HOME c"]
        assert "HOME c" not in row.log and "broken" not in row.log and "aren't known" not in row.log
        assert (await deployment(first)).variables_seen == had and await changes_wait(team) is True

    run(client, scenario)


@pytest.mark.parametrize("found", ["new", "none", "silent"])
def test_when_its_own_variables_are_lost_it_gets_the_saved_ones_and_the_log_says_so(
    client, host, disks, monkeypatch, found  # noqa: F811
):
    """The panel stopped after the new version had taken the old one's place."""
    async def scenario(team):
        await with_mode(team, "old")
        await first_deploy(team)
        await keep(team)
        await with_mode(team, "new")
        row = await interrupted(team)
        disks.started["blog"] = (f"tetra-blog:{SECOND[:12]}", {"MODE": "new"}) if found == "new" else None
        if found == "silent":
            async def silent(self, stack):
                raise DockerEngineError("docker not available", 503)

            monkeypatch.setattr(DockerEngine, "started_with", silent)
        host.dies = {SECOND}
        DeploysService(None).work.go_on(row)
        await settled()
        ended = await deployment(row)
        assert ended.error == WENT_BACK and FIRST[:12] in host.images["blog"]
        assert mode(host) == ["MODE=new"]
        assert "! the variables that version had aren't known any more, so it gets the ones that are saved" in ended.log
        assert await changes_wait(team) is False

    run(client, scenario)


def _without_images(monkeypatch):
    async def gone(self, image):
        return False

    monkeypatch.setattr(ImageRegistry, "image_exists", gone)


def test_an_earlier_version_whose_image_is_gone_counts_as_none(client, host, disks, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        _without_images(monkeypatch)
        host.dies = {SECOND}
        row = await deploy(team, SECOND, host)
        assert (row.status, row.error) == ("error", STAYS_UP) and row.live_at is not None
        assert SECOND[:12] in host.images["blog"] and await apps() == ["blog"]

    run(client, scenario)


def test_without_an_earlier_version_it_stays_up_and_keeps_its_name(client, host, disks):  # noqa: F811
    async def scenario(team):
        host.unbuildable = {FIRST}
        await first_deploy(team)
        assert await apps() == []
        await keep(team)
        host.dies = {SECOND}
        row = await deploy(team, SECOND, host)
        assert (row.status, row.error) == ("error", STAYS_UP) and row.live_at is not None
        assert SECOND[:12] in host.images["blog"] and await apps() == ["blog"]
        assert disks.volumes == {"blog_uploads": set()}

    run(client, scenario)


def test_when_going_back_fails_too_both_reasons_are_in_the_log(client, host, disks, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        host.dies = {SECOND}
        start = DockerEngine.deploy_stack

        async def refuses(self, project, compose, env=None, **_):
            if project == "blog" and FIRST[:12] in compose:
                raise DockerEngineError("the port is taken")
            await start(self, project, compose, env)

        monkeypatch.setattr(DockerEngine, "deploy_stack", refuses)
        row = await deploy(team, SECOND, host)
        assert row.status == "error" and "couldn't be started: the port is taken" in row.error
        assert "stopped right after it started" in row.log and "the port is taken" in row.log
        # The container is still that of the new version, so nobody may say that the old one runs.
        async with session_scope() as session:
            history = (await read_histories(session, team, ["blog"]))["blog"]
        [problem] = judge("running(1)", None, history).problems
        assert (problem.what, problem.still) == ("Didn't answer after it went live", None)
        assert row.live_at is not None and history.live_since is not None

    run(client, scenario)


def test_when_docker_is_silent_after_that_nobody_says_that_the_old_version_runs(client, host, disks, monkeypatch):  # noqa: F811
    """The new one was the last that was seen to run."""
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        host.dies = {SECOND}
        start, silent = DockerEngine.deploy_stack, []

        async def refuses(self, project, compose, env=None, **_):
            if project == "blog" and FIRST[:12] in compose:
                silent.append(True)
                raise DockerEngineError("Docker didn't answer in time")
            await start(self, project, compose, env)

        what_runs = DockerEngine.started_with

        async def started_with(self, project):
            if silent:
                raise DockerEngineError("Docker didn't answer in time")
            return await what_runs(self, project)

        monkeypatch.setattr(DockerEngine, "deploy_stack", refuses)
        monkeypatch.setattr(DockerEngine, "started_with", started_with)
        row = await deploy(team, SECOND, host)
        assert silent and row.status == "error"
        async with session_scope() as session:
            history = (await read_histories(session, team, ["blog"]))["blog"]
        assert judge("running(1)", None, history).problems[0].still is None

    run(client, scenario)


def test_an_old_version_that_is_there_again_is_told_as_running(client, host, disks, monkeypatch):  # noqa: F811
    """Docker complained although it had put the last working version back."""
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        host.dies = {SECOND}
        start = DockerEngine.deploy_stack

        async def complains(self, project, compose, env=None, **_):
            await start(self, project, compose, env)
            if project == "blog" and FIRST[:12] in compose:
                raise DockerEngineError("Docker didn't answer in time")

        monkeypatch.setattr(DockerEngine, "deploy_stack", complains)
        row = await deploy(team, SECOND, host)
        assert (row.status, row.live_at) == ("error", None)
        async with session_scope() as session:
            history = (await read_histories(session, team, ["blog"]))["blog"]
        [problem] = judge("running(1)", None, history).problems
        assert problem.what == "Couldn't go live" and problem.still is not None

    run(client, scenario)


@pytest.mark.parametrize("used", [False, True])
def test_a_first_deploy_that_fails_leaves_no_volume_behind(client, host, disks, used):  # noqa: F811
    async def scenario(team):
        host.unbuildable = {FIRST}
        await first_deploy(team)
        await keep(team)
        if used:
            async with session_scope() as session:
                await AppVolumes(session).mark_used(team, "blog", ["uploads"])
        disks.broken["up", "blog"] = DockerEngineError("no such network")
        row = await deploy(team, SECOND, host)
        assert row.error == "no such network" and await apps() == []
        async with session_scope() as session:
            kept = [(k.stack, k.volumes) for k in await session.scalars(select(KeptData))]
        assert kept == ([("blog", ["blog_uploads"])] if used else [])
        assert list(disks.volumes) == (["blog_uploads"] if used else [])

    run(client, scenario)


# ── An app that is removed while it is deployed ──────────────────────────


def _request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(cache=None, http_client=None)))


async def remove(team, *, data=False):
    async with session_scope() as session:
        await AppsService(_request()).remove_for_tenant(session, team, "blog", volumes=data)


async def kept() -> list[tuple[str, list[str]]]:
    async with session_scope() as session:
        return [(k.stack, k.volumes) for k in await session.scalars(select(KeptData))]


async def removal_waits():
    """Until a removal has told the deployment to end."""
    async with asyncio.timeout(30):
        while not running._removed:
            await asyncio.sleep(0)


class Held:
    """Holds up one thing that Docker does, until ``go``."""

    def __init__(self, monkeypatch, name, only=lambda *args: True):
        self.reached, self.go, work = asyncio.Event(), asyncio.Event(), getattr(DockerEngine, name)

        async def slow(engine, *args, **more):
            if only(*args) and not self.reached.is_set():
                self.reached.set()
                await self.go.wait()
            return await work(engine, *args, **more)

        monkeypatch.setattr(DockerEngine, name, slow)

    async def let_go(self):
        await removal_waits()
        self.go.set()


@pytest.fixture
def sees_volumes(monkeypatch):
    async def mounts(self, stack):
        app = await self.newest_container(stack)
        return [{"type": "volume", "name": name, "path": path} for path, name in (app.mounts if app else {}).items()]

    monkeypatch.setattr(DockerEngine, "stack_mounts", mounts)


@pytest.mark.parametrize("data", [False, True])
def test_a_removal_during_the_swap_has_the_last_word_on_the_data(
    client, host, disks, sees_volumes, monkeypatch, data  # noqa: F811
):
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        held = Held(monkeypatch, "deploy_stack", lambda project, *_: project == "blog")
        host.next = SECOND
        row = await DeploysService(None).deploy_again(team, "blog")
        await held.reached.wait()
        removing = asyncio.create_task(remove(team, data=data))
        await held.let_go()
        await removing
        assert (await deployment(row)).status == "cancelled" and host.images == {}
        assert disks.volumes == ({} if data else {"blog_uploads": {"a.png"}})
        assert await kept() == ([] if data else [("blog", ["blog_uploads"])])

    run(client, scenario)


def test_a_removal_during_the_copy_starts_nothing_and_keeps_the_files(client, host, disks, sees_volumes, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        held = Held(monkeypatch, "bring_files")
        host.next = SECOND
        row = await DeploysService(None).deploy_again(team, "blog")
        await held.reached.wait()
        removing = asyncio.create_task(remove(team))
        await held.let_go()
        await removing
        assert (await deployment(row)).status == "cancelled"
        assert host.did.count(("up", "blog")) == 1 and host.images == {}
        assert await kept() == [("blog", ["blog_uploads"])]
        async with session_scope() as session:
            assert await session.scalar(select(KeptData.environment_id))

    run(client, scenario)


def test_a_removal_during_the_second_check_ends_it_and_puts_nothing_back(client, host, disks, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        look, checking = DockerEngine.container_state, asyncio.Event()

        async def starting(self, project):
            if project != "blog":
                return await look(self, project)
            checking.set()
            return ContainerState("restarting", "")

        monkeypatch.setattr(DockerEngine, "container_state", starting)
        host.next = SECOND
        row = await DeploysService(None).deploy_again(team, "blog")
        await checking.wait()
        await asyncio.wait_for(remove(team), 10)
        assert (await deployment(row)).status == "cancelled"
        assert host.did.count(("up", "blog")) == 2 and host.images == {}

    run(client, scenario)


def test_a_deployment_that_doesnt_end_stops_the_removal(client, host, disks, sees_volumes, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        held = Held(monkeypatch, "deploy_stack", lambda project, *_: project == "blog")
        monkeypatch.setattr(running, "END_SECONDS", 0.2)
        host.next = SECOND
        row = await DeploysService(None).deploy_again(team, "blog")
        await held.reached.wait()
        with pytest.raises(DockerEngineError) as problem:
            await remove(team)
        assert (problem.value.code, str(problem.value)) == (
            409, "blog is still being deployed. Try again in a minute."
        )
        # Nothing was removed, the name is still taken, and the deployment goes on.
        assert await apps() == ["blog"] and ("down", "blog") not in host.did
        held.go.set()
        await settled()
        assert (await deployment(row)).status == "ready" and disks.volumes == {"blog_uploads": {"a.png"}}

    run(client, scenario)


def test_a_rollback_that_waits_for_its_turn_ends_too(client, host, disks, monkeypatch):  # noqa: F811
    async def scenario(team):
        first = await first_deploy(team)
        async with one_at_a_time("blog"):
            row = await DeploysService(None).rollback_for_tenant(team, first)
            await asyncio.sleep(0)
            removing = asyncio.create_task(remove(team))
            async with asyncio.timeout(10):
                while (await deployment(row)).status != "cancelled":
                    await asyncio.sleep(0.01)
        await asyncio.wait_for(removing, 10)
        await settled()
        assert (await deployment(row)).status == "cancelled" and host.images == {}

    run(client, scenario)


def test_a_preview_removed_while_it_starts_leaves_nothing(client, host, disks, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await keep(team)
        held = Held(monkeypatch, "deploy_stack", lambda project, *_: project == "blog-git-next")
        service = DeploysService(None)
        await service.deploy_preview_for_tenant(team, git_url=GIT, branch="next", project="blog", port=3000)
        await held.reached.wait()
        removing = asyncio.create_task(service.teardown_preview_for_branch(team, "blog", "next"))
        await removal_waits()
        async with session_scope() as session:  # its name isn't free yet
            assert await session.scalar(select(PreviewEnv.preview_project)) == "blog-git-next"
        held.go.set()
        assert await removing
        assert list(host.images) == ["blog"] and not [v for v in disks.volumes if "next" in v]

    run(client, scenario)


def test_docker_fills_only_the_volumes_that_the_panel_doesnt():
    """In a folder that the image declares, a volume without a name is as the image has it."""
    doc = yaml.safe_load(compose_for_image(
        "blog:1", 3000, volumes=[Volume("uploads", "/app/uploads")], fresh={"/data": "e" * 64}
    ))
    assert [m.get("volume", {}).get("nocopy", False) for m in doc["services"]["app"]["volumes"]] == [True, False]
