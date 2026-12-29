"""What is kept about a deployment, and how one ends."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AppEnvVar, Deployment, TenantResource
from app.modules.apps.service import AppsService
from app.modules.console.state import words_for
from app.modules.console.view import FailureOut, failure_of
from app.modules.deploys import running
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.deploys.hooks import DeployHooks
from app.modules.deploys.records import page_of_deployments
from app.modules.deploys.recovery import close_interrupted_deployments
from app.modules.deploys.running import leave_deployments
from app.modules.deploys.service import DeploysService
from app.modules.deploys.steps import StepLog
from app.modules.deploys.taking_over import health_copy_name
from app.modules.deploys.variables import AppVariables
from app.services.builder import Builder
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.secrets import encrypt
from tests.deploy_fakes import FIRST, GIT, SECOND, deployment, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id

BUILD_FROM_GIT = Builder.build_from_git  # before ``host`` puts its own in place


def steps_of(row) -> list[tuple[str, str]]:
    return [(s["name"], s["state"]) for s in row.steps]


def run(client, scenario):
    seed_people(client)

    async def go():
        await scenario(await team_id("acme"))

    asyncio.run(go())


def test_the_step_log_counts_time():
    now = {"t": 100.0}
    log: list[str] = []
    steps = StepLog(log=log, clock=lambda: now["t"])
    steps.start("code")
    now["t"] += 2.04
    log += ["cloning", "an error\nin two lines"]
    steps.start("build")
    now["t"] += 40
    steps.fail()
    assert steps.view() == [
        {"name": "code", "state": "done", "seconds": 2.0, "line": 0},
        {"name": "build", "state": "failed", "seconds": 40.0, "line": 3},
        {"name": "health", "state": "waiting", "seconds": None, "line": None},
        {"name": "live", "state": "waiting", "seconds": None, "line": None},
    ]


def test_a_step_says_why_it_failed_when_its_name_does_not():
    steps = StepLog()
    steps.start("code")
    steps.fail("variables")
    assert steps.view()[0]["why"] == "variables"
    assert all("why" not in step for step in steps.view()[1:])


def test_a_variable_that_cannot_be_filled_in_is_told_apart(client, host):  # noqa: F811
    async def scenario(team):
        async with session_scope() as session:
            session.add(AppEnvVar(
                tenant_id=team, project="blog", key="DATABASE_URL", value=encrypt("${{gone.url}}"),
            ))
        row = await deployment(await first_deploy(team))
        assert row.status == "error"
        assert [(s["name"], s["why"]) for s in row.steps if s["state"] == "failed"] == [("code", "variables")]

    run(client, scenario)


def test_a_deployment_remembers_its_commit_and_steps(client, host):  # noqa: F811
    async def scenario(team):
        row = await deployment(await first_deploy(team, started_by="Olive Owner"))
        assert (row.status, row.kind, row.started_by) == ("ready", "deployment", "Olive Owner")
        assert (row.commit, row.commit_message, row.commit_author) == (FIRST, "Change 1", "Ada Lind")
        assert steps_of(row) == [(n, "done") for n in ("code", "build", "health", "live")]
        assert row.live_at is not None
        # The copy was checked and removed around the real one.
        copy = health_copy_name("blog", row.id)
        assert host.did == [("up", copy), ("down", copy), ("up", "blog")]
        assert "tetra.reverse_proxy" not in host.images["blog"]  # no edge in tests

    run(client, scenario)


def test_a_broken_version_never_replaces_the_old_one(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.next, host.broken = SECOND, {SECOND}
        row = await deployment(await DeploysService(None).deploy_again(team, "blog"))
        await settled()
        row = await deployment(row.id)
        assert row.status == "error" and row.live_at is None
        assert steps_of(row) == [("code", "done"), ("build", "done"), ("health", "failed"), ("live", "waiting")]
        assert "Error: no such table" in row.log
        assert FIRST[:12] in host.images["blog"]
        assert [name for what, name in host.did if what == "up"].count("blog") == 1

    run(client, scenario)


def test_a_rollback_is_checked_and_says_what_it_is(client, host):  # noqa: F811
    async def scenario(team):
        first = await first_deploy(team)
        host.next = SECOND
        service = DeploysService(None)
        await service.deploy_again(team, "blog")
        await settled()
        back = await service.rollback_for_tenant(team, first, started_by="Olive Owner")
        await settled()
        row = await deployment(back)
        assert (row.kind, row.status, row.commit_message, row.started_by) == (
            "rollback", "ready", "Change 1", "Olive Owner",
        )
        assert steps_of(row) == [("health", "done"), ("live", "done")]
        assert ("up", health_copy_name("blog", back)) in host.did
        assert FIRST[:12] in host.images["blog"]

    run(client, scenario)


@pytest.fixture
def real_builder(monkeypatch, host):  # noqa: F811
    """The panel's own builder, whose commands do nothing. ``exposed`` are the ports of its images."""
    state = SimpleNamespace(exposed=["3000/tcp"])

    async def run_command(argv, cwd, env=None):
        if "rev-parse" in argv:
            return 0, f"{host.next}\n", ""
        if "inspect" in argv:
            return 0, json.dumps({port: {} for port in state.exposed}), ""
        return 0, "", ""

    async def stream(argv, cwd, sink):
        return 0, ""

    monkeypatch.setattr(Builder, "build_from_git", BUILD_FROM_GIT)
    monkeypatch.setattr("app.services.builder._default_runner", run_command)
    monkeypatch.setattr("app.services.builder._default_stream_runner", stream)
    return state


def test_a_rollback_starts_what_was_built_then(client, host, real_builder):  # noqa: F811
    """Also when the same commit was built again since, with other settings."""

    async def scenario(team):
        first = await first_deploy(team)
        service = DeploysService(None)
        second = await service.deploy_again(team, "blog")
        await settled()
        good, other = (await deployment(first)).image, (await deployment(second)).image
        assert good != other
        assert good.startswith(f"tetra-blog:{FIRST[:12]}")
        assert other in host.images["blog"]
        await service.rollback_for_tenant(team, first)
        await settled()
        assert good in host.images["blog"]

    run(client, scenario)


def test_an_app_stays_on_its_port(client, host, real_builder):  # noqa: F811
    """A push only knows the port its hook was made with."""

    async def scenario(team):
        real_builder.exposed = ["80/tcp", "8080/tcp", "9000/tcp"]
        service = DeploysService(None)
        first = await service.start_deploy_for_tenant(team, git_url=GIT, ref="main", name="blog", port=9000)
        await settled()
        pushed = await service.redeploy_for_tenant(team, git_url=GIT, ref="main", project="blog", port=8080)
        await settled()
        assert [(await deployment(i)).port for i in (first, pushed)] == [9000, 9000]

    run(client, scenario)


def test_the_build_gets_only_what_is_marked_for_it(client, host):  # noqa: F811
    async def scenario(team):
        service = DeploysService(None)
        async with session_scope() as session:
            for key, value, more in (
                ("NEXT_PUBLIC_API_URL", "https://api.example", {"is_build_time": True}),
                ("LOG_LEVEL", "a-runtime-value", {}),
                ("NPM_TOKEN", "a-secret-value", {"is_build_time": True, "is_secret": True}),
                ("NIXPACKS_CONFIG_FILE", "/opt/tetra-host/.env", {"is_build_time": True}),
            ):
                await AppVariables(session, team, "blog").set(key, value, **more)
        row = await deployment(await first_deploy(team))
        await service.deploy_preview_for_tenant(team, git_url=GIT, branch="menu", project="blog", port=3000)
        await settled()
        assert [b.options.variables for b in host.built] == [{"NEXT_PUBLIC_API_URL": "https://api.example"}] * 2
        assert "the build gets NEXT_PUBLIC_API_URL" in row.log
        assert "the build doesn't get NIXPACKS_CONFIG_FILE, NPM_TOKEN" in row.log
        assert not [v for v in ("api.example", "a-runtime-value", "a-secret-value", "/opt") if v in row.log]
        # The app itself has all of them, as before.
        assert "a-secret-value" in host.images["blog"]

        async with session_scope() as session:
            session.add(
                AppEnvVar(
                    tenant_id=team, project="shop", key="DATABASE_URL",
                    value=encrypt("${{shop-db.url}}"), is_build_time=True,
                )
            )
        filled_in = {"DATABASE_URL": "postgres://shop:a-password@shop-db/shop"}
        async with session_scope() as session:
            for_build = await AppVariables(session, team, "shop").for_build(filled_in)
        assert for_build == ({}, ["DATABASE_URL"])

    run(client, scenario)


def test_deploying_again(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        service = DeploysService(None)
        async with session_scope() as session:
            await AppSettingsService(session).update(
                team, "blog", {"repository": "github.com/example/new", "branch": "live", "folder": "/web/"}
            )
        host.next = SECOND
        await service.deploy_again(team, "blog")
        await settled()
        newest = host.built[-1]
        assert (newest.url, newest.ref, newest.commit) == ("https://github.com/example/new", "live", SECOND)
        assert newest.options.folder == "web"
        await service.deploy_again(team, "blog", commit=FIRST)
        await settled()
        assert (host.built[-1].ref, host.built[-1].commit) == ("main", FIRST)
        for project, commit, reason in (("blog", "3" * 40, "Commit not found."), ("shop", "", "App not found.")):
            with pytest.raises(DockerEngineError, match=reason) as refused:
                await service.deploy_again(team, project, commit=commit)
            assert refused.value.code == 404
        with pytest.raises(DockerEngineError, match="App not found."):
            await service.deploy_again(await team_id("other"), "blog")

    run(client, scenario)


def test_one_deployment_at_a_time(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.gate = asyncio.Event()
        service = DeploysService(None)
        push = {"git_url": GIT, "ref": "main", "project": "blog", "port": 3000}
        one = await service.redeploy_for_tenant(team, **push)
        two = await service.redeploy_for_tenant(team, **push)  # a second push
        with pytest.raises(DockerEngineError, match="already running") as refused:
            await service.deploy_again(team, "blog")
        assert refused.value.code == 409
        for _ in range(200):
            await asyncio.sleep(0.01)
            if len(host.built) == 2:
                break
        assert (await deployment(one)).status == "building"
        assert (await deployment(two)).status == "queued"
        assert len(host.built) == 2  # the first deployment and the first push
        host.gate.set()
        await settled()
        done = [await deployment(i) for i in (one, two)]
        assert [d.status for d in done] == ["ready", "ready"]
        assert done[0].live_at < done[1].live_at

    run(client, scenario)


def test_a_failed_first_deployment_can_be_tried_again(client, host):  # noqa: F811
    async def scenario(team):
        host.unbuildable = {FIRST}
        row = await deployment(await first_deploy(team))
        assert (row.status, row.commit_message) == ("error", "Change 1")
        assert steps_of(row)[:2] == [("code", "done"), ("build", "failed")]
        host.next = SECOND
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert (await deployment(again)).status == "ready"
        async with session_scope() as session:
            from sqlalchemy import select

            apps = (await session.scalars(select(TenantResource.external_id))).all()
            assert apps == ["blog"]

    run(client, scenario)


def test_a_name_too_long_for_an_address_is_refused(client, host):  # noqa: F811
    async def scenario(team):
        with pytest.raises(DockerEngineError, match="at most 63 characters") as refused:
            await first_deploy(team, "a" * 64)
        assert refused.value.code == 422 and await apps_on_record() == []
        await first_deploy(team, "a" * 63)
        assert await apps_on_record() == ["a" * 63]

    run(client, scenario)


async def apps_on_record() -> list[str]:
    async with session_scope() as session:
        return list(await session.scalars(select(TenantResource.external_id)))


async def pushed_while_the_first_one_builds(host, team) -> tuple[str, str]:  # noqa: F811
    """The first deployment of an app, which won't build, and a second one that waits for it."""
    host.unbuildable, host.gate = {FIRST}, asyncio.Event()
    service = DeploysService(None)
    began = asyncio.create_task(building(host))
    await asyncio.sleep(0)
    one = await service.start_deploy_for_tenant(team, git_url=GIT, ref="main", name="blog", port=3000)
    await began
    host.next = SECOND
    two = await service.redeploy_for_tenant(team, git_url=GIT, ref="main", project="blog", port=3000)
    return one, two


@pytest.mark.parametrize("both_fail", [False, True])
def test_a_push_while_the_first_deployment_fails(client, host, both_fail):  # noqa: F811
    async def scenario(team):
        one, two = await pushed_while_the_first_one_builds(host, team)
        if both_fail:
            host.unbuildable.add(SECOND)
        host.gate.set()
        await settled()
        assert (await deployment(one)).status == "error"
        assert (await deployment(two)).status == ("error" if both_fail else "ready")
        # Without its record a running app is out of its team's reach, and its name is free.
        assert await apps_on_record() == ([] if both_fail else ["blog"])

    run(client, scenario)


def test_the_last_of_several_first_deployments_gives_the_place_back(client, host):  # noqa: F811
    async def scenario(team):
        one, two = await pushed_while_the_first_one_builds(host, team)
        service = DeploysService(None)
        assert await service.cancel_for_tenant(team, two) == "cancelled"
        assert await apps_on_record() == ["blog"]
        assert await service.cancel_for_tenant(team, one) == "cancelled"
        assert await apps_on_record() == []

    run(client, scenario)


def test_a_deployment_cancelled_before_its_first_step_gives_the_place_back(client, host):  # noqa: F811
    async def scenario(team):
        service = DeploysService(None)
        deployment_id = await service.start_deploy_for_tenant(
            team, git_url=GIT, ref="main", name="blog", port=3000
        )
        running._deploy_tasks[deployment_id].cancel()
        assert await service.cancel_for_tenant(team, deployment_id) == "cancelled"
        assert host.built == [] and await apps_on_record() == []

    run(client, scenario)


def test_make_live_builds_the_previews_commit_for_its_app(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        service = DeploysService(None)
        host.next = SECOND
        await service.deploy_preview_for_tenant(team, git_url=GIT, branch="new-menu", project="blog", port=3000)
        await settled()
        made = await service.make_live(team, "blog-git-new-menu", started_by="Olive Owner")
        await settled()
        row = await deployment(made)
        assert (row.project, row.kind, row.ref, row.commit, row.status) == (
            "blog", "made_live", "new-menu", SECOND, "ready",
        )
        # The next ordinary deployment is from the app's own branch again.
        await service.deploy_again(team, "blog")
        await settled()
        assert host.built[-1].ref == "main"
        for project in ("blog", "nothing"):
            with pytest.raises(DockerEngineError, match="Nothing to make live."):
                await service.make_live(team, project)
        with pytest.raises(DockerEngineError, match="Nothing to make live."):
            await service.make_live(await team_id("other"), "blog-git-new-menu")

    run(client, scenario)


def test_a_restart_of_the_panel_closes_what_was_running(client, host):  # noqa: F811
    async def scenario(team):
        ready = await first_deploy(team)
        async with session_scope() as session:
            steps = StepLog()
            steps.start("code")
            steps.start("health")
            left = Deployment(
                tenant_id=team, project="blog", git_url=GIT, status="building", log="→ cloning",
                steps=steps.view(),
            )
            session.add(left)
            await session.flush()
            left_id = left.id
        host.did.clear()
        await close_interrupted_deployments()
        row = await deployment(left_id)
        assert (row.status, row.error) == ("error", "The panel restarted during this deployment.")
        assert ("health", "failed") in steps_of(row)
        assert [s["why"] for s in row.steps if s["state"] == "failed"] == ["restart"]
        assert host.did == [("down", health_copy_name("blog", left_id))]
        assert (await deployment(ready)).status == "ready"
        await DeploysService(None).deploy_again(team, "blog")  # nothing stands in the way
        await settled()

    run(client, scenario)


def test_a_restart_of_the_panel_is_told_of_what_still_waited(client, host):  # noqa: F811
    """It had no steps yet: those are written down when it has its turn."""
    async def scenario(team):
        await first_deploy(team)
        kinds = {"deployment": ("code", "build", "health", "live"), "rollback": ("health", "live")}
        async with session_scope() as session:
            rows = [Deployment(tenant_id=team, project="blog", git_url=GIT, status="queued", kind=kind) for kind in kinds]
            session.add_all(rows)
            await session.flush()
            left = {row.kind: row.id for row in rows}
        await close_interrupted_deployments()
        for kind, names in kinds.items():
            row = await deployment(left[kind])
            assert steps_of(row) == [(names[0], "failed"), *((name, "waiting") for name in names[1:])]
            assert words_for(row.steps, row.kind, took_over=False) == "Interrupted by a restart of the panel"

    run(client, scenario)


@pytest.mark.parametrize("at", ["code", "build", "health", "live"])
def test_what_to_do_after_a_restart_of_the_panel(at):
    """The app isn't to blame, so there is no word about how it is built or its port."""
    steps = StepLog()
    steps.start(at)
    steps.fail("restart")
    error = "The panel restarted during this deployment."
    cut_off = Deployment(status="error", error=error, log=f"npm err! gone\n✗ {error}", steps=steps.view())
    assert failure_of(cut_off) == FailureOut(title=error, advice="Try again, or look at the log.")


def test_a_new_app_doesnt_inherit_the_history_of_a_removed_one(client, host):  # noqa: F811
    async def scenario(team):
        old = await first_deploy(team)
        async with session_scope() as session:
            await AppSettingsService(session).update(team, "blog", {"folder": "old"})
            await AppsService(_request()).remove_for_tenant(session, team, "blog")
        assert (await deployment(old)).removed_at is not None
        new = await first_deploy(team)
        assert host.built[-1].options.folder == ""
        service = DeploysService(None)
        async with session_scope() as session:
            rows, total = await page_of_deployments(session, team)
            assert ([d.id for d in rows], total) == ([new], 1)
        with pytest.raises(DockerEngineError, match="Deployment not found."):
            await service.rollback_for_tenant(team, old)

    run(client, scenario)


def test_a_new_app_takes_nothing_from_a_removed_one(client, host):  # noqa: F811
    """Not its variables either, which can be secrets, nor what a push to its repository did."""
    async def scenario(team):
        await first_deploy(team)
        service = DeploysService(None)
        async with session_scope() as session:
            await AppVariables(session, team, "blog").set("TOKEN", "old", is_secret=True)
            await DeployHooks(session, team).create("blog", git_url=GIT, ref="old")
        async with session_scope() as session:
            await AppsService(_request()).remove_for_tenant(session, team, "blog")
        async with session_scope() as session:
            assert await DeployHooks(session, team).all() == []
        # One from before removing took hooks along, and one that was made ahead for the new app.
        async with session_scope() as session:
            await DeployHooks(session, team).create("blog", git_url=GIT, ref="old")
            new = "https://github.com/example/new"
            await DeployHooks(session, team).create("blog", git_url=f"{new}.git", ref="main")
        await service.start_deploy_for_tenant(team, git_url=new, ref="main", name="blog", port=3000)
        await settled()
        async with session_scope() as session:
            assert await AppVariables(session, team, "blog").all() == []
            assert [h.git_url for h in await DeployHooks(session, team).all()] == [f"{new}.git"]
        await service.deploy_again(team, "blog")
        await settled()
        assert "example/new" in host.built[-1].url

    run(client, scenario)


async def building(host):  # noqa: F811
    """Wait until the build that ``host.gate`` holds up has begun."""
    before = len(host.built)
    for _ in range(300):
        await asyncio.sleep(0.01)
        if len(host.built) > before:
            return
    raise AssertionError("no build began")


def test_a_preview_removed_while_it_builds_never_starts(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.gate = asyncio.Event()
        service = DeploysService(None)
        began = asyncio.create_task(building(host))
        await asyncio.sleep(0)
        preview, _ = await service.deploy_preview_for_tenant(
            team, git_url=GIT, branch="menu", project="blog", port=3000
        )
        await began
        assert await service.teardown_preview_for_branch(team, "blog", "menu")
        host.gate.set()
        await settled()
        assert list(host.images) == ["blog"]
        assert (await deployment(preview)).status == "cancelled"

    run(client, scenario)


@pytest.mark.parametrize("moment", ["build", "check", "replace"])
def test_an_app_removed_during_a_deployment_stays_removed(client, host, monkeypatch, moment):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        reached, go = asyncio.Event(), asyncio.Event()
        start = DockerEngine.deploy_stack

        async def slow(self, project, compose, env=None):
            if (moment == "check" and project != "blog") or (moment == "replace" and project == "blog"):
                reached.set()
                await go.wait()
            await start(self, project, compose, env)

        monkeypatch.setattr(DockerEngine, "deploy_stack", slow)
        if moment == "build":
            host.gate = go
            began = asyncio.create_task(building(host))
            await asyncio.sleep(0)
        row = await DeploysService(None).deploy_again(team, "blog")
        await (began if moment == "build" else reached.wait())

        async def remove():
            async with session_scope() as session:
                await AppsService(_request()).remove_for_tenant(session, team, "blog")

        removing = asyncio.create_task(remove())
        while row not in running._removed and not removing.done():
            await asyncio.sleep(0)  # until it waits for the deployment
        go.set()
        await removing
        assert host.images == {}
        assert (await deployment(row)).status == "cancelled"

    run(client, scenario)


async def interrupted(team, at: str, *, image: str = "", project: str = "blog") -> str:
    """A deployment as a panel leaves it that stops in the step ``at``."""
    steps = StepLog()
    for name in ("code", "build", "health", "live"):
        steps.start(name)
        if name == at:
            break
    async with session_scope() as session:
        left = Deployment(
            tenant_id=team, project=project, git_url=GIT, status="building", log="→ cloning",
            steps=steps.view(), image=image, commit=SECOND, port=3000,
        )
        session.add(left)
        await session.flush()
        return left.id


def test_a_restart_while_visitors_are_moved_finishes_that(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.images.clear()  # the old one was already stopped
        left = await interrupted(team, "live", image=f"tetra-blog:{SECOND[:12]}")
        await close_interrupted_deployments()
        await settled()
        row = await deployment(left)
        assert (row.status, row.domain) == ("ready", "blog.apps.example") and row.live_at is not None
        assert steps_of(row)[-1] == ("live", "done")
        assert row.log.startswith("→ cloning\n")
        assert SECOND[:12] in host.images["blog"]

    run(client, scenario)


def test_a_first_deployment_cut_off_by_a_restart_gives_its_place_back(client, host):  # noqa: F811
    async def scenario(team):
        async def apps():
            async with session_scope() as session:
                return list(await session.scalars(select(TenantResource.external_id)))

        await first_deploy(team, "shop")
        async with session_scope() as session:
            session.add(
                TenantResource(
                    tenant_id=team, provider="docker", resource_type="app", external_id="blog", display_name="blog"
                )
            )
        await interrupted(team, "build")
        await interrupted(team, "build", project="shop")  # this one is online
        await close_interrupted_deployments()
        assert await apps() == ["shop"]

    run(client, scenario)


def test_stopping_the_panel_is_not_cancelling(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.gate = asyncio.Event()
        began = asyncio.create_task(building(host))
        await asyncio.sleep(0)
        left = await DeploysService(None).deploy_again(team, "blog")
        await began
        await leave_deployments()
        assert not running._background_tasks
        assert (await deployment(left)).status == "building"
        await close_interrupted_deployments()
        assert (await deployment(left)).error == "The panel restarted during this deployment."
        host.gate.set()
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert (await deployment(again)).status == "ready"

    run(client, scenario)


def _request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(cache=None, http_client=None)))


@pytest.mark.parametrize("label", ["tetra", "tetra_1", "tetra_1.reverse_proxy", "com.docker.compose.project"])
def test_an_image_cant_say_how_it_is_reached(client, host, label):  # noqa: F811
    """A container gets the labels of its image. The router and Compose go by some of them."""
    async def scenario(team):
        host.labels = {"maintainer": "Ada", "org.opencontainers.image.title": "Blog"}
        first = await deployment(await first_deploy(team))
        assert first.status == "ready"
        host.next, host.did, host.labels = SECOND, [], host.labels | {label: "x"}
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        row = await deployment(again)
        assert row.status == "error" and f"'{label}'" in row.error
        assert host.did == []
        back = await DeploysService(None).rollback_for_tenant(team, first.id)
        await settled()
        assert (await deployment(back)).status == "error" and host.did == []

    run(client, scenario)
