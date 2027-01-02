"""The name of a stack is one for the whole server. Nobody gets one under which something runs that
isn't theirs, also when the panel has no record of it."""

import asyncio
import base64
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from app.db import session_scope
from app.models import Deployment, PreviewEnv, TenantResource
from app.modules.apps.service import AppsService
from app.modules.deploys import running
from app.modules.deploys.records import previews_of
from app.modules.deploys.recovery import close_interrupted_deployments
from app.modules.deploys.service import DeploysService
from app.modules.deploys.steps import StepLog
from app.modules.domains.service import DomainsService
from app.services.app_catalog import AppTemplate
from app.services.app_turns import one_at_a_time
from app.services.deployment_history import forget_app
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.quota import QuotaService
from tests.deploy_fakes import FIRST, GIT, SECOND, deployment, first_deploy, host, settled  # noqa: F401
from tests.installs import installs_are_quick  # noqa: F401
from tests.other_writer import somebody_else_saves
from tests.plugin_people import seed_people, team_id

TAKEN = "The name 'blog' is taken. Choose another name."
SILENT = "The server didn't answer. Try again in a minute."


def run(client, scenario):
    seed_people(client)

    async def go():
        await scenario(await team_id("acme"))

    asyncio.run(go())


async def refused(work) -> tuple[int, str]:
    with pytest.raises(DockerEngineError) as said:
        await work
    await settled()
    return said.value.code, str(said.value)


async def count(model) -> int:
    async with session_scope() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


def compose_of(image: str) -> str:
    return f"services:\n  app:\n    image: {image}\n"


# ── A new app from Git ───────────────────────────────────────────────────


def test_a_git_app_cant_take_a_stack_nobody_has_on_record(client, host):  # noqa: F811
    async def scenario(team):
        host.strangers = {"blog", "wiki"}
        assert await refused(first_deploy(team)) == (409, TAKEN)
        assert (host.did, host.built) == ([], [])
        assert (await count(Deployment), await count(TenantResource)) == (0, 0)
        host.strangers = {"wiki"}
        assert (await deployment(await first_deploy(team))).status == "ready"

    run(client, scenario)


def test_a_server_that_doesnt_answer_is_no_free_name(client, host):  # noqa: F811
    async def scenario(team):
        host.down = True
        assert await refused(first_deploy(team)) == (503, SILENT)
        assert (await count(Deployment), await count(TenantResource)) == (0, 0)

    run(client, scenario)


def test_somebody_else_can_save_while_the_server_is_asked(client, host, monkeypatch):  # noqa: F811
    ask = DockerEngine.names_in_use

    async def slowly(self):
        await somebody_else_saves()
        return await ask(self)

    monkeypatch.setattr(DockerEngine, "names_in_use", slowly)

    async def scenario(team):
        host.unbuildable = {FIRST}
        await first_deploy(team)
        assert (await deployment(await DeploysService(None).deploy_again(team, "blog"))).status == "queued"
        await settled()

    run(client, scenario)


@pytest.mark.parametrize("removed", [False, True])
def test_a_team_can_go_on_from_what_its_own_app_left(client, host, removed):  # noqa: F811
    """A first version that couldn't take over may have left a container."""
    async def scenario(team):
        host.broken = {FIRST}
        row = await deployment(await first_deploy(team))
        assert row.status == "error" and row.image
        host.images["blog"] = compose_of(row.image)
        host.next = SECOND
        if removed:
            async with session_scope() as session:
                await forget_app(session, team, "blog")
            assert (await deployment(await first_deploy(team))).status == "ready"
        else:
            again = await DeploysService(None).deploy_again(team, "blog")
            await settled()
            assert (await deployment(again)).status == "ready"

    run(client, scenario)


def test_what_one_team_left_is_not_another_teams(client, host):  # noqa: F811
    async def scenario(team):
        host.broken = {FIRST}
        row = await deployment(await first_deploy(team))
        host.images["blog"] = compose_of(row.image)
        async with session_scope() as session:
            await forget_app(session, team, "blog")
        other = await team_id("other")
        assert await refused(first_deploy(other)) == (409, TAKEN)

    run(client, scenario)


def test_an_app_that_never_ran_doesnt_take_over_a_stranger(client, host):  # noqa: F811
    """Its name was free again when the first deployment failed, and somebody started a stack."""
    async def scenario(team):
        host.unbuildable = {FIRST}
        await first_deploy(team)
        host.next, host.strangers = SECOND, {"blog"}
        assert await refused(DeploysService(None).deploy_again(team, "blog")) == (409, TAKEN)
        assert await count(TenantResource) == 0 and host.did == []
        host.strangers = set()
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert (await deployment(again)).status == "ready"

    run(client, scenario)


async def building(host) -> str:  # noqa: F811
    """A first deployment that is in the middle of its build."""
    host.gate = asyncio.Event()
    deployment_id = await DeploysService(None).start_deploy_for_tenant(
        await team_id("acme"), git_url=GIT, ref="main", name="blog", port=3000
    )
    # What it builds is on record then, and nothing else is written until the build ends.
    while not (await deployment(deployment_id)).commit:
        await asyncio.sleep(0)
    return deployment_id


def test_a_stack_that_was_started_during_the_build_is_left_alone(client, host):  # noqa: F811
    async def scenario(team):
        deployment_id = await building(host)
        host.strangers = {"blog"}
        host.gate.set()
        await settled()
        row = await deployment(deployment_id)
        assert (row.status, row.error) == ("error", TAKEN)
        # It isn't the health check that failed.
        assert [s["state"] for s in row.steps] == ["done", "done", "done", "waiting"]
        assert not {("up", "blog"), ("down", "blog")} & set(host.did)
        assert await count(TenantResource) == 0

    run(client, scenario)


def test_a_failed_build_touches_nothing_under_the_name(client, host):  # noqa: F811
    async def scenario(team):
        host.unbuildable = {FIRST}
        await building(host)
        host.strangers = {"blog"}
        host.gate.set()
        await settled()
        assert host.did == []

    run(client, scenario)


def test_the_next_version_of_a_live_app_needs_no_answer(client, host, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)

        async def silent(self):
            raise DockerEngineError(message="Docker didn't answer in time.", code=504)

        monkeypatch.setattr(DockerEngine, "names_in_use", silent)
        host.next = SECOND
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert (await deployment(again)).status == "ready"

    run(client, scenario)


# ── A first version that couldn't be started ─────────────────────────────


def test_a_name_is_given_back_when_nothing_is_left_under_it(client, host):  # noqa: F811
    async def scenario(team):
        host.fall_over = {"blog"}
        row = await deployment(await first_deploy(team))
        assert (row.status, row.error) == ("error", "no such network")
        assert host.did[-2:] == [("up", "blog"), ("down", "blog")]
        assert host.images == {} and await count(TenantResource) == 0

    run(client, scenario)


def test_a_name_stays_while_docker_keeps_what_is_under_it(client, host):  # noqa: F811
    async def scenario(team):
        host.fall_over, host.stay = {"blog"}, {"blog"}
        assert (await deployment(await first_deploy(team))).error == "no such network"
        assert await count(TenantResource) == 1
        assert await refused(first_deploy(await team_id("other"))) == (409, TAKEN)
        # The team can go on from there.
        host.fall_over, host.stay, host.next = set(), set(), SECOND
        again = await DeploysService(None).deploy_again(team, "blog")
        await settled()
        assert (await deployment(again)).status == "ready"

    run(client, scenario)


@pytest.mark.parametrize("then", ["fails", "is cancelled", "is cut off", "is lost"])
def test_what_an_earlier_version_left_keeps_the_name(client, host, monkeypatch, then):  # noqa: F811
    """The one that ends now started nothing, but the first one did, and Docker kept it."""
    async def scenario(team):
        host.fall_over, host.stay = {"blog"}, {"blog"}
        await first_deploy(team)
        host.fall_over, host.next = set(), SECOND
        if then == "fails":
            host.unbuildable = {SECOND}
        else:
            host.gate = asyncio.Event()
        service = DeploysService(None)
        again = await service.deploy_again(team, "blog")
        if then == "fails":
            await settled()
        else:
            while len(host.built) < 2:
                await asyncio.sleep(0)
        if then == "is cancelled":
            await service.cancel_for_tenant(team, again)
        elif then in ("is cut off", "is lost"):
            await running.leave_deployments()
            running.accept_deployments()
            if then == "is cut off":
                await close_interrupted_deployments()
            else:
                await service.cancel_for_tenant(team, again)
        assert (await deployment(again)).status in ("error", "cancelled")
        assert await count(TenantResource) == 1 and "blog" in host.images
        assert await refused(first_deploy(await team_id("other"))) == (409, TAKEN)
        # Docker answers again, and the next one that fails takes it along.
        host.stay, host.gate, host.unbuildable = set(), None, {SECOND}
        await service.deploy_again(team, "blog")
        await settled()
        assert host.images == {} and await count(TenantResource) == 0

    run(client, scenario)


def test_what_was_taken_away_once_isnt_looked_for_again(client, host):  # noqa: F811
    async def scenario(team):
        host.fall_over = {"blog"}
        await first_deploy(team)
        host.fall_over, host.next, host.unbuildable = set(), SECOND, {SECOND}
        host.gate, host.did = asyncio.Event(), []
        await DeploysService(None).deploy_again(team, "blog")
        host.strangers = {"blog"}
        host.gate.set()
        await settled()
        assert host.did == [] and await count(TenantResource) == 0

    run(client, scenario)


def test_cancelling_a_version_of_a_live_app_waits_for_nobody(client, host):  # noqa: F811
    """Another one is being built, and nothing of an app that stays has to be looked for."""
    async def scenario(team):
        await first_deploy(team)
        host.gate, service = asyncio.Event(), DeploysService(None)
        pushed = {"git_url": GIT, "ref": "main", "project": "blog", "port": 3000}
        await service.redeploy_for_tenant(team, **pushed)
        waits = await service.redeploy_for_tenant(team, **pushed)
        while len(host.built) < 2:
            await asyncio.sleep(0)
        task = running.task_of(waits)
        assert await service.cancel_for_tenant(team, waits, wait_seconds=2) == "cancelled"
        assert task.done()
        host.gate.set()
        await settled()

    run(client, scenario)


def test_a_version_that_waits_takes_along_what_the_first_one_left(client, host):  # noqa: F811
    """Two pushes, one after the other. The first can't be started and the second can't be built."""
    async def scenario(team):
        host.fall_over, host.gate = {"blog"}, asyncio.Event()
        service = DeploysService(None)
        await service.start_deploy_for_tenant(team, git_url=GIT, ref="main", name="blog", port=3000)
        while not host.built:
            await asyncio.sleep(0)
        host.next, host.unbuildable = SECOND, {SECOND}
        await service.redeploy_for_tenant(team, git_url=GIT, ref="main", project="blog", port=3000)
        host.gate.set()
        await settled()
        assert host.images == {} and await count(TenantResource) == 0

    run(client, scenario)


def test_a_restart_while_a_first_version_took_over_keeps_the_name(client, host, monkeypatch):  # noqa: F811
    """It may have started. Only when the deployment goes on, or the app is removed, is that known."""
    async def scenario(team):
        host.unbuildable = {FIRST}
        await building(host)
        steps = StepLog()
        steps.start("live")
        async with session_scope() as session:
            [row] = await session.scalars(select(Deployment))
            row.steps, row.image = steps.view(), ""
        monkeypatch.setattr(running, "_background_tasks", set())
        await close_interrupted_deployments()
        assert (await deployment(row.id)).status == "error"
        assert await count(TenantResource) == 1

    run(client, scenario)


# ── A template ───────────────────────────────────────────────────────────


@pytest.fixture
def templates(monkeypatch):
    compose = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Notes", compose_b64=compose)

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)


def test_a_template_cant_take_a_stack_nobody_has_on_record(client, host, templates):  # noqa: F811
    """Its volumes were looked for already. A stack can also have none."""
    people = seed_people(client)
    notes = {"slug": "notes", "name": "notes"}

    def install() -> tuple[int, str]:
        said = client.post("/api/v1/apps/install", json=notes, headers=people.owner)
        return said.status_code, said.json().get("detail", "")

    host.strangers = {"notes"}
    assert install() == (409, "The name 'notes' is taken. Choose another name.")
    host.strangers, host.down = set(), True
    assert install() == (503, SILENT)
    assert host.did == [] and asyncio.run(count(TenantResource)) == 0
    host.down = False
    assert install()[0] == 200 and host.did == [("up", "notes")]


# ── A preview ────────────────────────────────────────────────────────────

NOT_DEPLOYED = "App 'blog' is not deployed; deploy it first."


async def push(team, branch: str = "dev") -> str:
    deployment_id, _ = await DeploysService(None).deploy_preview_for_tenant(
        team, git_url=GIT, branch=branch, project="blog", port=3000
    )
    await settled()
    return deployment_id


async def drop_preview(team) -> None:
    async with session_scope() as session:
        [preview] = await previews_of(session, team)
    assert await DeploysService(None).delete_preview_for_tenant(team, preview.id)


def test_a_new_preview_needs_the_teams_own_app(client, host):  # noqa: F811
    async def scenario(team):
        assert await refused(push(team)) == (404, NOT_DEPLOYED)
        await first_deploy(team)
        assert await refused(push(await team_id("other"))) == (404, NOT_DEPLOYED)
        assert await count(PreviewEnv) == 0 and await count(Deployment) == 1
        assert (await deployment(await push(team))).status == "ready"
        # One that is there gets every push.
        assert (await deployment(await push(team))).status == "ready"

    run(client, scenario)


def test_a_preview_cant_take_a_stack_nobody_has_on_record(client, host, monkeypatch):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.strangers, host.did = {"blog-git-dev"}, []
        taken = "The name 'blog-git-dev' is taken. Choose another name."
        assert await refused(push(team)) == (409, taken)
        host.down = True
        assert await refused(push(team)) == (503, SILENT)
        assert await count(PreviewEnv) == 0 and host.did == []
        host.down, host.strangers = False, set()
        ask = DockerEngine.names_in_use

        async def slowly(self):
            await somebody_else_saves()
            return await ask(self)

        monkeypatch.setattr(DockerEngine, "names_in_use", slowly)
        assert (await deployment(await push(team))).status == "ready"

    run(client, scenario)


def test_a_preview_that_never_ran_goes_without_what_isnt_its_own(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.next, host.unbuildable = SECOND, {SECOND}
        await push(team)
        host.strangers, host.did = {"blog-git-dev"}, []
        await drop_preview(team)
        assert await count(PreviewEnv) == 0 and host.did == []

    run(client, scenario)


def test_a_preview_that_couldnt_be_started_leaves_no_volume(client, host):  # noqa: F811
    """What it keeps was made for it and is empty. Left behind it would look like a stranger's."""
    async def scenario(team):
        await first_deploy(team)
        host.next, host.fall_over = SECOND, {"blog-git-dev"}
        assert (await deployment(await push(team))).status == "error"
        assert {"blog-git-dev", "blog"} & host.emptied == {"blog-git-dev"}

    run(client, scenario)


def test_what_a_preview_left_goes_with_it(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.next, host.fall_over, host.stay = SECOND, {"blog-git-dev"}, {"blog-git-dev"}
        assert (await deployment(await push(team))).status == "error"
        assert "blog-git-dev" in host.images
        host.stay = set()
        await drop_preview(team)
        assert set(host.images) == {"blog"}

    run(client, scenario)


# ── Removing ─────────────────────────────────────────────────────────────


async def remove(team) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(cache=None, http_client=None)))
    async with session_scope() as session:
        await AppsService(request).remove_for_tenant(session, team, "blog")


def when_it_goes(monkeypatch, stack: str, work) -> None:
    """``work`` happens while Docker takes ``stack`` off the server."""
    down = DockerEngine.remove_stack

    async def slowly(self, project, *, volumes=False):
        if project == stack:
            await work()
        return await down(self, project, volumes=volumes)

    monkeypatch.setattr(DockerEngine, "remove_stack", slowly)


def test_a_preview_that_docker_cant_remove_keeps_its_name(client, host):  # noqa: F811
    people = seed_people(client)

    async def two() -> str:
        await first_deploy(await team_id("acme"))
        await push(await team_id("acme"))
        async with session_scope() as session:
            return (await session.scalars(select(PreviewEnv.id))).one()

    preview = asyncio.run(two())
    host.stay = {"blog-git-dev"}
    said = client.delete(f"/api/v1/previews/{preview}", headers=people.owner)
    assert (said.status_code, said.json()["detail"]) == (502, "the server is busy")
    assert asyncio.run(count(PreviewEnv)) == 1 and "blog-git-dev" in host.images
    host.stay = set()
    assert client.delete(f"/api/v1/previews/{preview}", headers=people.owner).status_code == 200
    assert asyncio.run(count(PreviewEnv)) == 0 and set(host.images) == {"blog"}


def test_an_app_stays_while_one_of_its_previews_does(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        for branch in ("one", "two"):
            await push(team, branch)
        host.stay = {"blog-git-one"}
        assert await refused(remove(team)) == (502, "the server is busy")
        assert "blog" in host.images and await count(TenantResource) == 1
        host.stay = set()
        await remove(team)
        assert host.images == {} and await count(PreviewEnv) == await count(TenantResource) == 0

    run(client, scenario)


@pytest.mark.parametrize("what", ["app", "a new branch", "preview"])
def test_a_push_during_the_removal_starts_nothing(client, host, monkeypatch, what):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        await push(team)
        came: list[str] = []

        async def pushed():
            service = DeploysService(None)
            if what == "app":
                came.append(await service.redeploy_for_tenant(
                    team, git_url=GIT, ref="main", project="blog", port=3000
                ))
            else:
                came.append((await service.deploy_preview_for_tenant(
                    team, git_url=GIT, branch="dev" if what == "preview" else "new", project="blog", port=3000
                ))[0])
            await asyncio.sleep(0.05)

        when_it_goes(monkeypatch, "blog-git-dev" if what == "preview" else "blog", pushed)
        await (drop_preview(team) if what == "preview" else remove(team))
        await settled()
        row = await deployment(came[0])
        assert row.removed_at is not None
        if what != "a new branch":  # That one may have been ready before the removal came to it.
            assert (row.status, row.error) == ("cancelled", "The app was removed.")
        assert set(host.images) == ({"blog"} if what == "preview" else set())
        assert await count(PreviewEnv) == 0

    run(client, scenario)


async def shown(team) -> list[str]:
    async with session_scope() as session:
        return list(await session.scalars(
            select(Deployment.project).where(Deployment.tenant_id == team, Deployment.removed_at.is_(None))
        ))


def test_an_app_can_be_removed_during_its_first_build(client, host):  # noqa: F811
    async def scenario(team):
        deployment_id = await building(host)
        await remove(team)
        await settled()
        assert (await deployment(deployment_id)).status == "cancelled"
        assert await shown(team) == [] and await count(TenantResource) == 0

    run(client, scenario)


def test_an_app_that_gives_its_place_back_meanwhile_can_be_removed(client, host, monkeypatch):  # noqa: F811
    """Its first version couldn't be started and is taken off the server, which takes a while."""
    async def scenario(team):
        host.fall_over, asked = {"blog"}, []

        async def pressed():
            if not asked:
                asked.append(asyncio.create_task(remove(team)))
                await asyncio.sleep(0.1)

        when_it_goes(monkeypatch, "blog", pressed)
        await first_deploy(team)
        await asked[0]
        assert await shown(team) == [] and await count(TenantResource) == 0

    run(client, scenario)


def test_an_app_that_never_ran_goes_without_what_isnt_its_own(client, host):  # noqa: F811
    """Docker kept what its first version left. Somebody cleared that by hand, and has a stack there."""
    async def scenario(team):
        host.fall_over, host.stay = {"blog"}, {"blog"}
        await first_deploy(team)
        host.images, host.stay, host.strangers, host.did = {}, set(), {"blog"}, []
        await remove(team)
        assert host.did == [] and await count(TenantResource) == 0
        assert await shown(team) == []

    run(client, scenario)


def test_a_stack_that_was_given_to_the_team_goes_with_the_app(client, host):  # noqa: F811
    """Its own first deployment of that name had failed before. The stack isn't from that."""
    async def scenario(team):
        host.unbuildable = {FIRST}
        await first_deploy(team)
        host.strangers = {"blog"}
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=team, provider="docker", resource_type="app", external_id="blog", display_name="blog",
            ))
        await remove(team)
        assert ("down", "blog") in host.did and await count(TenantResource) == 0

    run(client, scenario)


def test_a_deployment_that_comes_while_an_app_is_forgotten_goes_with_it(client, host, monkeypatch):  # noqa: F811
    """The app had given its place back, so the new one takes a place of its own."""
    async def scenario(team):
        host.fall_over, host.stay, came = {"blog"}, {"blog"}, []
        await first_deploy(team)
        host.stay = set()
        off = DomainsService.remove_app

        async def slowly(self, session, tenant_id, project):
            came.append(await DeploysService(None).deploy_again(team, "blog"))
            await off(self, session, tenant_id, project)

        monkeypatch.setattr(DomainsService, "remove_app", slowly)
        async with one_at_a_time("blog"):
            asked = asyncio.create_task(remove(team))
            await asyncio.sleep(0.1)
            await DockerEngine().remove_stack("blog")
            async with session_scope() as session:
                await QuotaService(session, team).release("blog")
        await asked
        await settled()
        assert (await deployment(came[0])).status == "cancelled"
        assert await count(TenantResource) == 0 and host.images == {}

    run(client, scenario)


def test_a_name_with_capitals_opens_nobody_elses_app(client, host):  # noqa: F811
    """One that was given to an account as it was typed. Docker's own is in small letters."""
    people = seed_people(client)

    async def two():
        await first_deploy(await team_id("acme"))
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=await team_id("other"), provider="docker", resource_type="app",
                external_id="Blog", display_name="Blog",
            ))

    asyncio.run(two())
    for work in ("stop", "logs"):
        ask = client.get if work == "logs" else client.post
        assert ask(f"/api/v1/apps/Blog/{work}", headers=people.other).status_code == 403


def test_a_second_removal_leaves_the_next_teams_app_alone(client, host):  # noqa: F811
    async def scenario(team):
        await first_deploy(team)
        host.did = []
        async with one_at_a_time("blog"):
            second = asyncio.create_task(remove(team))
            await asyncio.sleep(0.1)
            other = await team_id("other")
            async with session_scope() as session:
                await session.execute(update(TenantResource).values(tenant_id=other))
                await session.execute(update(Deployment).values(tenant_id=other))
        code, _ = await refused(second)
        assert code == 404 and host.did == [] and "blog" in host.images
        assert await count(TenantResource) == 1

    run(client, scenario)
