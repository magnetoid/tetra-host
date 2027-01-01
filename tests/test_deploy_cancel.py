"""Cancelling a deploy: allowed while it clones and builds, refused once the new version starts."""

import asyncio

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, Plan, Tenant, TenantResource
from app.models.deployment import (
    STATUS_BUILDING,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_READY,
    Deployment,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.auth.service import AuthService
from app.modules.console.state import read_histories, words_for
from app.modules.console.view import failure_of
from app.modules.deploys.recovery import close_interrupted_deployments
from app.modules.deploys.service import DeploysService
from app.modules.deploys.steps import StepLog
from app.modules.deploys.variables import AppVariables
from app.modules.deploys.work import DeploymentWork
from app.services.builder import BuildError, BuildResult, Source
from app.services.docker_engine import DockerEngineError

GIT = "https://github.com/example/blog.git"


async def _seed(*, slug: str = "cx", with_app: bool = False) -> str:
    async with session_scope() as session:
        auth = AuthService(session)
        plan = Plan(key=f"plan_{slug}", name="P", max_apps=10)
        session.add(plan)
        await session.flush()
        tenant = Tenant(name=slug, slug=slug, status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()
        session.add(
            AdminUser(
                tenant_id=tenant.id, email=f"o@{slug}.test", full_name="Owner",
                password_hash=auth.hash_password("cx-pass"), is_active=True,
            )
        )
        if with_app:
            session.add(
                TenantResource(
                    tenant_id=tenant.id, provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP, external_id="blog", display_name="blog",
                )
            )
            session.add(
                Deployment(tenant_id=tenant.id, project="blog", git_url=GIT, status=STATUS_READY)
            )
        return tenant.id


async def _app_recorded(tenant_id: str) -> bool:
    async with session_scope() as session:
        row = await session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == tenant_id, TenantResource.external_id == "blog"
            )
        )
        return row is not None


async def _deployment(deployment_id: str) -> Deployment:
    async with session_scope() as session:
        deployment = await session.get(Deployment, deployment_id)
        assert deployment is not None
        return deployment


async def _wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not await predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.01)


@pytest.fixture
def engine_fakes(monkeypatch):
    """A build that waits on ``build_gate``, and a stack start that records calls."""
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    state = {"build_gate": None, "deploy_gate": None, "building": False, "deployed": []}

    async def fake_build(self, git_url, ref, *, project, on_line=None, on_source=None, **_):
        state["building"] = True
        if on_source is not None:
            await on_source(Source("abc", "Ada Lind", "Change 1"))
        if on_line is not None:
            await on_line("step 1/3 : FROM node")
        await state["build_gate"].wait()
        return BuildResult(image=f"tetra-{project}:abc", builder="dockerfile", port=3000)

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        if state["deploy_gate"] is not None:
            await state["deploy_gate"].wait()
        state["deployed"].append(project)
        return {"ok": True, "project": project}

    async def noop(self, *args, **kwargs):
        return None

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", fake_build)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)
    monkeypatch.setattr("app.modules.deploys.work.drop_old_images", noop)
    monkeypatch.setattr("app.services.health.HealthCheck.run", noop)
    return state


def test_cancel_first_deploy_during_build_releases_the_reservation(client, engine_fakes):
    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        tenant_id = await _seed()
        service = DeploysService(None)
        dep_id = await service.start_deploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", name="blog", port=3000
        )
        assert await _app_recorded(tenant_id)  # the reservation is the app record
        await _wait_for(lambda: _is(dep_id, STATUS_BUILDING))

        status = await service.cancel_for_tenant(tenant_id, dep_id)

        assert status == STATUS_CANCELLED
        deployment = await _deployment(dep_id)
        assert deployment.error == "Cancelled by user."
        assert "cancelled" in deployment.log
        assert engine_fakes["deployed"] == []
        assert not await _app_recorded(tenant_id)

    asyncio.run(go())


def test_cancel_redeploy_keeps_the_running_app(client, engine_fakes):
    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        tenant_id = await _seed(with_app=True)
        service = DeploysService(None)
        dep_id = await service.redeploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", project="blog", port=3000
        )
        await _wait_for(lambda: _is(dep_id, STATUS_BUILDING))

        assert await service.cancel_for_tenant(tenant_id, dep_id) == STATUS_CANCELLED
        assert await _app_recorded(tenant_id)

    asyncio.run(go())


@pytest.mark.parametrize("busy_with", ["reading", "saving"])
def test_cancelling_lets_the_database_finish(client, monkeypatch, engine_fakes, busy_with):
    """A read that is broken off can keep SQLite locked, and then what says that it was cancelled can't be saved."""
    seen = {"began": asyncio.Event(), "ended": False}

    def slowly(real):
        async def work(*args, **kwargs):
            if seen["began"].is_set():
                return await real(*args, **kwargs)
            seen["began"].set()
            await asyncio.sleep(0.2)
            answer = await real(*args, **kwargs)
            seen["ended"] = True
            return answer

        return work

    if busy_with == "reading":
        monkeypatch.setattr(AppVariables, "filled_in", slowly(AppVariables.filled_in))
    else:
        monkeypatch.setattr(DeploymentWork, "_set", slowly(DeploymentWork._set))

    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        tenant_id = await _seed(with_app=True)
        service = DeploysService(None)
        dep_id = await service.redeploy_for_tenant(tenant_id, git_url=GIT, ref="main", project="blog", port=3000)
        await asyncio.wait_for(seen["began"].wait(), 5)
        assert await service.cancel_for_tenant(tenant_id, dep_id) == STATUS_CANCELLED
        assert seen["ended"]
        assert "the running version was left as it was" in (await _deployment(dep_id)).log

    asyncio.run(go())


def test_failed_redeploy_keeps_the_running_app(client, monkeypatch, engine_fakes):
    async def failing_build(self, git_url, ref, *, project, on_line=None, **_):
        raise BuildError(message="npm ERR! missing script: build", code=502)

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", failing_build)

    async def go():
        tenant_id = await _seed(with_app=True)
        service = DeploysService(None)
        dep_id = await service.redeploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", project="blog", port=3000
        )
        await _wait_for(lambda: _is(dep_id, STATUS_ERROR))
        assert await _app_recorded(tenant_id)

    asyncio.run(go())


def test_cancel_is_refused_once_the_new_version_is_starting(client, engine_fakes):
    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        engine_fakes["build_gate"].set()
        engine_fakes["deploy_gate"] = asyncio.Event()
        tenant_id = await _seed(with_app=True)
        service = DeploysService(None)
        dep_id = await service.redeploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", project="blog", port=3000
        )
        await _wait_for(lambda: _log_has(dep_id, "sending visitors"))

        with pytest.raises(DockerEngineError) as exc:
            await service.cancel_for_tenant(tenant_id, dep_id)
        assert exc.value.code == 409

        engine_fakes["deploy_gate"].set()
        await _wait_for(lambda: _is(dep_id, STATUS_READY))
        assert engine_fakes["deployed"] == ["blog"]

    asyncio.run(go())


def test_nobody_offers_to_cancel_while_the_image_is_pushed(client, engine_fakes, monkeypatch):
    """The app's menu and the deployment's page read it from the steps."""
    monkeypatch.setattr(get_settings(), "registry_url", "127.0.0.1:5000")

    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        engine_fakes["build_gate"].set()
        pushing, pushed = asyncio.Event(), asyncio.Event()

        async def push(self, image):
            pushing.set()
            await pushed.wait()

        monkeypatch.setattr("app.services.registry.ImageRegistry.push", push)
        tenant_id = await _seed(with_app=True)
        service = DeploysService(None)
        dep_id = await service.redeploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", project="blog", port=3000
        )
        async with asyncio.timeout(5):
            await pushing.wait()
        assert _steps(await _deployment(dep_id)) == ["code", "build"]
        async with session_scope() as session:
            coming = (await read_histories(session, tenant_id, ["blog"]))["blog"].coming
        assert (coming.deployment, coming.can_cancel) == (dep_id, False)
        with pytest.raises(DockerEngineError, match="can no longer be cancelled"):
            await service.cancel_for_tenant(tenant_id, dep_id)

        pushed.set()
        await _wait_for(lambda: _is(dep_id, STATUS_READY))
        deployment = await _deployment(dep_id)
        assert _steps(deployment) == ["code", "build", "health", "live"]
        # A push that fails is said where the build is, and the app goes live all the same.
        lines, check = deployment.log.split("\n"), next(s for s in deployment.steps if s["name"] == "health")
        assert any("registry push failed" in line for line in lines[: check["line"]])

    asyncio.run(go())


def test_a_restart_of_the_panel_while_the_image_is_pushed_is_told_as_one(client):
    """No step runs then."""
    async def go():
        steps = StepLog()
        for name in ("code", "build"):
            steps.start(name)
        steps.finish()
        async with session_scope() as session:
            left = Deployment(
                tenant_id="t", project="blog", git_url=GIT, status=STATUS_BUILDING, steps=steps.view(),
            )
            session.add(left)
            await session.flush()
            dep_id = left.id
        await close_interrupted_deployments()
        return await _deployment(dep_id)

    deployment = asyncio.run(go())
    assert _steps(deployment) == ["code", "build"]
    told = words_for(deployment.steps, deployment.kind, took_over=False)
    assert told == "Interrupted by a restart of the panel"


def test_what_fails_after_the_build_and_before_the_check_is_blamed_on_neither(client, engine_fakes, monkeypatch):
    async def silent(self, tenant_id):
        raise DockerEngineError("Docker didn't answer", 503)

    monkeypatch.setattr("app.modules.deploys.taking_over.TakingOver._tenant_network", silent)

    async def go():
        engine_fakes["build_gate"] = asyncio.Event()
        engine_fakes["build_gate"].set()
        tenant_id = await _seed(with_app=True)
        dep_id = await DeploysService(None).redeploy_for_tenant(
            tenant_id, git_url=GIT, ref="main", project="blog", port=3000
        )
        await _wait_for(lambda: _is(dep_id, STATUS_ERROR))
        return await _deployment(dep_id)

    deployment = asyncio.run(go())
    assert words_for(deployment.steps, deployment.kind, took_over=False) == "Deployment failed"
    assert deployment.error == "Docker didn't answer"
    # The log of an app with a Dockerfile names it also when it was built.
    deployment.log = f"✓ built blog:1 via dockerfile\n{deployment.log}"
    assert failure_of(deployment).title == "Docker didn't answer"
    assert failure_of(deployment).advice == "Try again, or look at the log."


def test_cancel_marks_an_orphaned_deploy_cancelled(client, engine_fakes):
    """A deploy left 'building' by a panel restart has no task; cancel just closes it."""

    async def go():
        tenant_id = await _seed(with_app=True)
        async with session_scope() as session:
            deployment = Deployment(
                tenant_id=tenant_id, project="blog", status=STATUS_BUILDING, log="→ cloning"
            )
            session.add(deployment)
            await session.flush()
            dep_id = deployment.id

        status = await DeploysService(None).cancel_for_tenant(tenant_id, dep_id)

        assert status == STATUS_CANCELLED
        deployment = await _deployment(dep_id)
        assert deployment.status == STATUS_CANCELLED
        assert deployment.log.startswith("→ cloning\n✗ cancelled")
        assert await _app_recorded(tenant_id)

    asyncio.run(go())


def test_cancel_rejects_finished_and_foreign_deploys(client, engine_fakes):
    async def go():
        tenant_id = await _seed(with_app=True)
        other_id = await _seed(slug="other")
        async with session_scope() as session:
            done = Deployment(tenant_id=tenant_id, project="blog", status=STATUS_READY)
            running = Deployment(tenant_id=tenant_id, project="blog", status=STATUS_BUILDING)
            session.add_all([done, running])
            await session.flush()
            done_id, running_id = done.id, running.id

        service = DeploysService(None)
        with pytest.raises(DockerEngineError) as finished:
            await service.cancel_for_tenant(tenant_id, done_id)
        assert finished.value.code == 409
        with pytest.raises(DockerEngineError) as foreign:
            await service.cancel_for_tenant(other_id, running_id)
        assert foreign.value.code == 404
        assert (await _deployment(running_id)).status == STATUS_BUILDING

    asyncio.run(go())


def test_cancel_route_returns_status_and_404(client, engine_fakes):
    tenant_id = asyncio.run(_seed(with_app=True))

    async def orphan() -> str:
        async with session_scope() as session:
            deployment = Deployment(tenant_id=tenant_id, project="blog", status=STATUS_BUILDING)
            session.add(deployment)
            await session.flush()
            return deployment.id

    dep_id = asyncio.run(orphan())
    token = client.post(
        "/api/v1/auth/login", json={"email": "o@cx.test", "password": "cx-pass"}
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(f"/api/v1/deploys/{dep_id}/cancel", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "deployment_id": dep_id, "status": "cancelled"}

    again = client.post(f"/api/v1/deploys/{dep_id}/cancel", headers=headers)
    assert again.status_code == 409
    missing = client.post("/api/v1/deploys/nope/cancel", headers=headers)
    assert missing.status_code == 404


def _steps(deployment: Deployment) -> list[str]:
    """Those that are done."""
    return [step["name"] for step in deployment.steps if step["state"] == "done"]


async def _is(deployment_id: str, status: str) -> bool:
    return (await _deployment(deployment_id)).status == status


async def _log_has(deployment_id: str, text: str) -> bool:
    return text in ((await _deployment(deployment_id)).log or "")
