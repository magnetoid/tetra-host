import asyncio
import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AdminUser,
    Deployment,
    Environment,
    Plan,
    Tenant,
    TenantResource,
    UnfinishedInstall,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.apps.service import AppsService
from app.modules.apps.unfinished import take_back_unfinished, unfinished_installs
from app.modules.apps.upkeep import keep_installed_templates_up
from app.modules.auth.service import AuthService
from app.modules.deploys.recovery import close_interrupted_deployments
from app.modules.workspaces.service import WorkspaceService
from app.services.app_catalog import AppTemplate
from app.services.app_turns import is_being_installed
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.installs import installs_are_quick  # noqa: F401
from tests.other_writer import somebody_else_saves


@pytest.fixture(autouse=True)
def no_volumes(monkeypatch):
    """Nothing is left on the server from before."""

    async def none(self):
        return {}

    monkeypatch.setattr("app.services.docker_engine.DockerEngine._all_volumes", none)


async def _seed_apps_tenant() -> None:
    async with session_scope() as session:
        auth_service = AuthService(session)
        # Seed a plan with max_apps=10 so existing apps tests are not quota-blocked.
        plan = Plan(
            key="apps_test_plan",
            name="Apps Test Plan",
            max_apps=10,
            max_domains=0,
            cpu_millicores=500,
            mem_mb=512,
            disk_mb=2048,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Apps Tenant", slug="appst", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()
        session.add(
            AdminUser(
                tenant_id=tenant.id,
                email="owner@apps.test",
                full_name="Apps Owner",
                password_hash=auth_service.hash_password("apps-password"),
                is_active=True,
            )
        )
        session.add(
            TenantResource(
                tenant_id=tenant.id,
                provider=PROVIDER_DOCKER,
                resource_type=RESOURCE_TYPE_APP,
                external_id="app-writer",
                display_name="Writer App",
            )
        )


def _login(client) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@apps.test", "password": "apps-password"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_catalog_lists_templates(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())

    async def fake_list_templates(self, refresh=False):
        return [
            AppTemplate(
                slug="wordpress-with-mysql", name="WordPress", description="Blog",
                category="cms", tags=["blog"], logo="svgs/wordpress.svg", port="80",
            )
        ]

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.list_templates", fake_list_templates)

    headers = _login(client)
    response = client.get("/api/v1/apps/catalog", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body[0]["slug"] == "wordpress-with-mysql"
    assert body[0]["category"] == "cms"


def test_control_is_tenant_scoped(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    started: list[str] = []

    async def fake_start(self, project):
        started.append(project)
        return {"ok": True, "project": project}

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.start_stack", fake_start)

    headers = _login(client)

    allowed = client.post("/api/v1/apps/app-writer/start", headers=headers)
    assert allowed.status_code == 200

    denied = client.post("/api/v1/apps/app-foreign/start", headers=headers)
    assert denied.status_code == 403

    assert started == ["app-writer"]


def test_install_deploys_and_records_resource(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    compose_b64 = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def fake_get_template(self, slug):
        return AppTemplate(slug=slug, name="WordPress", compose_b64=compose_b64)

    deployed: list[tuple[str, dict]] = []

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        deployed.append((project, env or {}))
        return {"ok": True, "project": project}

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", fake_get_template)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)

    headers = _login(client)
    response = client.post(
        "/api/v1/apps/install", headers=headers, json={"slug": "wordpress-with-mysql", "name": "my-blog"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["project"] == "my-blog"
    assert deployed and deployed[0][0] == "my-blog"

    # Installed app is now visible to the tenant.
    listed = client.get("/api/v1/apps", headers=headers)
    assert listed.status_code == 200
    assert any(app["project"] == "my-blog" for app in listed.json())

    # ...and it also shows in the deployments history, marked as an app install.
    deploys = client.get("/api/v1/deploys", headers=headers)
    assert deploys.status_code == 200
    app_dep = next((d for d in deploys.json() if d["project"] == "my-blog"), None)
    assert app_dep is not None and app_dep["builder"] == "app" and app_dep["status"] == "ready"


def test_a_template_that_would_reach_the_server_is_not_offered_and_not_installed(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    deployed: list[str] = []

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        deployed.append(project)
        return {"ok": True, "project": project}

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)
    headers = _login(client)

    offered = {t["slug"] for t in client.get("/api/v1/apps/catalog", headers=headers).json()}
    assert "portainer" not in offered and "uptime-kuma" in offered

    refused = client.post("/api/v1/apps/install", headers=headers, json={"slug": "portainer", "name": "p"})
    assert refused.status_code == 422
    assert "control over Docker" in refused.text
    assert deployed == []
    # No place of the plan is taken by it.
    assert "p" not in {a["project"] for a in client.get("/api/v1/apps", headers=headers).json()}


def test_a_template_never_gets_a_folder_of_the_panel(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    started: list[str] = []

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        started.append(compose_yaml)
        return {"ok": True, "project": project}

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)
    response = client.post(
        "/api/v1/apps/install", headers=_login(client), json={"slug": "navidrome", "name": "music"}
    )
    assert response.status_code == 200, response.text
    assert "files-data:/data" in started[0]
    assert "./" not in started[0]


def test_install_blocked_when_actions_disabled(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)

    headers = _login(client)
    response = client.post("/api/v1/apps/install", headers=headers, json={"slug": "whatever"})
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Quota enforcement tests (Task 3.3 + 3.4)
# ---------------------------------------------------------------------------

async def _seed_quota_tenant(max_apps: int = 1, already_installed: int = 0) -> None:
    """Seed a tenant on a plan with max_apps=<max_apps> and optionally some installed apps."""
    async with session_scope() as session:
        auth_service = AuthService(session)
        plan = Plan(
            key=f"quota_plan_{max_apps}",
            name=f"Quota Plan {max_apps}",
            max_apps=max_apps,
            max_domains=0,
            cpu_millicores=500,
            mem_mb=512,
            disk_mb=2048,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Quota Tenant", slug="quota-t", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()

        session.add(
            AdminUser(
                tenant_id=tenant.id,
                email="owner@quota.test",
                full_name="Quota Owner",
                password_hash=auth_service.hash_password("quota-pass"),
                is_active=True,
            )
        )
        for i in range(already_installed):
            session.add(
                TenantResource(
                    tenant_id=tenant.id,
                    provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP,
                    external_id=f"existing-app-{i}",
                    display_name=f"Existing App {i}",
                )
            )


def _login_quota(client) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@quota.test", "password": "quota-pass"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_install_over_quota_returns_402(client, monkeypatch):
    """POST /api/v1/apps/install on a max_apps=1 tenant that already has 1 app → 402."""
    asyncio.run(_seed_quota_tenant(max_apps=1, already_installed=1))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    compose_b64 = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def fake_get_template(self, slug):
        return AppTemplate(slug=slug, name="Test App", compose_b64=compose_b64)

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        return {"ok": True, "project": project}

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", fake_get_template)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)

    headers = _login_quota(client)
    response = client.post(
        "/api/v1/apps/install", headers=headers, json={"slug": "test-app", "name": "new-app"}
    )
    assert response.status_code == 402, response.text
    body = response.json()
    assert body["error"] == "quota_exceeded"
    assert body["reason"] == "apps"
    assert body["limit"] == 1
    assert body["used"] == 1


async def _cleared(self, project, *, volumes=False):
    return {"ok": True}


def test_install_failure_releases_reservation(client, monkeypatch):
    """If engine.deploy_stack raises DockerEngineError, the quota reservation is released (no orphan)."""
    asyncio.run(_seed_quota_tenant(max_apps=2, already_installed=0))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    compose_b64 = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def fake_get_template(self, slug):
        return AppTemplate(slug=slug, name="Test App", compose_b64=compose_b64)

    from app.services.docker_engine import DockerEngineError as _DockerEngineError

    async def failing_deploy(self, project, compose_yaml, env=None, **_):
        raise _DockerEngineError(message="simulated engine failure", code=500)

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", fake_get_template)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", failing_deploy)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.remove_stack", _cleared)

    headers = _login_quota(client)
    response = client.post(
        "/api/v1/apps/install", headers=headers, json={"slug": "test-app", "name": "failed-app"}
    )
    # Engine failure → 500 (mapped from DockerEngineError code=500)
    assert response.status_code in (500, 503), response.text

    # Tightened assertion: directly count TenantResource rows (resource_type=app) for
    # this tenant — avoids masking a silently-failed release via the usage() composite count.
    async def check_resource_rows():
        from sqlalchemy import func, select
        async with session_scope() as session:
            from app.models import Tenant
            tenant = (await session.scalars(select(Tenant).where(Tenant.slug == "quota-t"))).first()
            count = await session.scalar(
                select(func.count()).where(
                    TenantResource.tenant_id == tenant.id,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                )
            )
            return count or 0

    row_count = asyncio.run(check_resource_rows())
    assert row_count == 0, f"Expected 0 TenantResource app rows after failure, got {row_count}"


def test_install_non_docker_error_releases_reservation(client, monkeypatch):
    """If engine.deploy_stack raises a NON-DockerEngineError (e.g. RuntimeError, TimeoutError),
    the quota reservation must still be released — no orphan quota slot.

    RED before Fix 1 (narrow except DockerEngineError): RuntimeError propagates without release,
    TenantResource count stays 1.
    GREEN after Fix 1 (broad except Exception): reservation released, count back to 0.

    The RuntimeError propagates through the FastAPI route (which catches only DockerEngineError)
    and is re-raised by TestClient. We catch it here and then verify the row count.
    """
    import pytest

    asyncio.run(_seed_quota_tenant(max_apps=2, already_installed=0))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    compose_b64 = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def fake_get_template(self, slug):
        return AppTemplate(slug=slug, name="Test App", compose_b64=compose_b64)

    async def crashing_deploy(self, project, compose_yaml, env=None, **_):
        raise RuntimeError("boom — unexpected non-engine error")

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", fake_get_template)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", crashing_deploy)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.remove_stack", _cleared)

    headers = _login_quota(client)

    # The RuntimeError is not caught by the route handler, so TestClient re-raises it.
    # This proves (a) the install fails — it does not silently swallow the error.
    with pytest.raises(RuntimeError, match="boom"):
        client.post(
            "/api/v1/apps/install", headers=headers, json={"slug": "test-app", "name": "crash-app"}
        )

    # (b) Direct TenantResource row count must be 0 — reservation released despite non-DockerEngineError.
    async def check_resource_rows():
        from sqlalchemy import func, select
        async with session_scope() as session:
            from app.models import Tenant
            tenant = (await session.scalars(select(Tenant).where(Tenant.slug == "quota-t"))).first()
            count = await session.scalar(
                select(func.count()).where(
                    TenantResource.tenant_id == tenant.id,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                )
            )
            return count or 0

    row_count = asyncio.run(check_resource_rows())
    assert row_count == 0, (
        f"Expected 0 TenantResource app rows after RuntimeError, got {row_count} — "
        "reservation leaked (Fix 1 not applied)"
    )


@pytest.fixture
def notes(client, monkeypatch):
    """Installs "Notes" as "notes" into an environment. ``up`` is what Docker does meanwhile."""
    asyncio.run(_seed_quota_tenant(max_apps=2))
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    compose = base64.b64encode(b"services:\n  web:\n    image: nginx\n").decode()

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Notes", compose_b64=compose)

    async def nothing(self, *_, **__):
        return []

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    monkeypatch.setattr(DockerEngine, "list_stacks", nothing)
    state = SimpleNamespace(up=None, down=[], during=[])

    async def deploy_stack(self, project, compose_yaml, env=None, **_):
        await state.up()

    async def remove_stack(self, project, *, volumes=False):
        # Its name must not be free while something is left under it.
        state.down.append((project, volumes, (await state.rows())["reserved"]))

    monkeypatch.setattr(DockerEngine, "deploy_stack", deploy_stack)
    monkeypatch.setattr(DockerEngine, "remove_stack", remove_stack)

    async def rows() -> dict[str, int]:
        async with session_scope() as session:
            return {
                "reserved": len(list(await session.scalars(select(TenantResource)))),
                "placed": len(list(await session.scalars(select(WorkspaceApp)))),
                "deployments": len(list(await session.scalars(select(Deployment)))),
            }

    async def newest() -> Deployment:
        async with session_scope() as session:
            return await session.scalar(
                select(Deployment).where(Deployment.removed_at.is_(None)).order_by(Deployment.created_at.desc()).limit(1)
            )

    async def environment() -> tuple[str, str]:
        async with session_scope() as session:
            team = await session.scalar(select(Tenant.id).where(Tenant.slug == "quota-t"))
            project = WorkspaceProject(tenant_id=team, slug="desk", name="Desk")
            session.add(project)
            await session.flush()
            env = Environment(tenant_id=team, project_id=project.id, slug="production", name="Production", kind="production")
            session.add(env)
            await session.flush()
            return team, env.id

    state.rows, state.newest = rows, newest
    state.team, state.env = asyncio.run(environment())
    state.apps = AppsService(SimpleNamespace(app=client.app))

    async def install():
        async with session_scope() as session:
            return await state.apps.install_for_tenant(
                session, state.team, slug="notes", environment_id=state.env
            )

    state.install = install
    return state


async def _nothing() -> None:
    pass


def test_others_can_save_while_an_app_is_installed(notes):
    async def up():
        await somebody_else_saves()
        async with session_scope() as session:
            notes.during.append([a.status for a in await notes.apps.list_installed_for_tenant(session, notes.team)])
            for refused in (
                notes.apps.remove_for_tenant(session, notes.team, "notes"),
                notes.apps.control_for_tenant(session, notes.team, "notes", "stop"),
                notes.apps.install_for_tenant(session, notes.team, slug="notes"),
            ):
                with pytest.raises(DockerEngineError) as error:
                    await refused
                notes.during.append((error.value.code, error.value.message))

    notes.up = up
    assert asyncio.run(notes.install())["project"] == "notes"
    busy = "notes is being installed. Try again when that is done."
    assert notes.during == [
        ["starting"], (409, busy), (409, busy), (409, busy),
    ]
    assert notes.down == []
    assert asyncio.run(notes.rows()) == {"reserved": 1, "placed": 1, "deployments": 1}


@pytest.mark.parametrize("how", ["fails", "nobody waits for it"])
def test_an_install_that_fails_leaves_only_its_log(notes, how):
    async def go():
        began, goes_on = asyncio.Event(), asyncio.Event()

        async def up():
            began.set()
            await goes_on.wait()
            raise DockerEngineError("no such image", 502)

        notes.up = up
        task = asyncio.create_task(notes.install())
        await asyncio.wait_for(began.wait(), 5)
        if how != "fails":
            task.cancel()
            await asyncio.wait({task})
        goes_on.set()
        with pytest.raises((DockerEngineError, asyncio.CancelledError)):
            await task
        async with asyncio.timeout(5):
            while is_being_installed("notes") or (await notes.newest()).status == "building":
                await asyncio.sleep(0.01)
        return await notes.rows(), await notes.newest()

    rows, newest = asyncio.run(go())
    assert rows == {"reserved": 0, "placed": 1, "deployments": 1}
    assert (newest.status, newest.error) == ("error", "no such image")
    assert notes.down == [("notes", True, 1)]


def test_an_install_docker_cant_clear_keeps_its_name(notes, monkeypatch):
    """Until it is gone: whoever got the name meanwhile would get what is left under it."""
    clear, tries = DockerEngine.remove_stack, []

    async def no_docker(self, project, *, volumes=False):
        tries.append(project)
        raise DockerEngineError("Docker is not available", 503)

    async def up():
        raise DockerEngineError("no such image", 502)

    async def go():
        with pytest.raises(DockerEngineError, match="no such image"):
            await notes.install()
        assert (await notes.rows())["reserved"] == 1 and is_being_installed("notes")
        while len(tries) < 3:
            await asyncio.sleep(0.01)
        with pytest.raises(DockerEngineError) as again:
            await notes.install()
        busy = "notes is being installed. Try again when that is done."
        assert (again.value.code, again.value.message) == (409, busy)
        monkeypatch.setattr(DockerEngine, "remove_stack", clear)
        async with asyncio.timeout(5):
            while is_being_installed("notes"):
                await asyncio.sleep(0.01)
        return await notes.rows(), await unfinished_installs()

    notes.up = up
    monkeypatch.setattr(DockerEngine, "remove_stack", no_docker)
    monkeypatch.setattr("app.services.undo.AGAIN_SECONDS", 0.01)
    assert asyncio.run(go()) == ({"reserved": 0, "placed": 1, "deployments": 1}, set())


async def _restarted(app) -> None:
    cut_off = await unfinished_installs()
    await close_interrupted_deployments()
    await take_back_unfinished(app, cut_off)


async def _killed(*_) -> None:
    """The panel is killed, so nothing is taken back."""


def _cut_off(notes, monkeypatch) -> None:
    async def up():
        raise asyncio.CancelledError

    notes.up = up
    monkeypatch.setattr("app.modules.apps.installing.undo", _killed)

    async def go():
        with pytest.raises(asyncio.CancelledError):
            await notes.install()

    with monkeypatch.context() as m:
        m.setattr("app.modules.deploys.running._leaving", True)
        asyncio.run(go())
    assert asyncio.run(notes.rows()) == {"reserved": 1, "placed": 1, "deployments": 1}


def test_an_install_cut_off_by_a_restart_is_taken_back(client, notes, monkeypatch):
    _cut_off(notes, monkeypatch)
    asyncio.run(_restarted(client.app))
    assert asyncio.run(notes.rows()) == {"reserved": 0, "placed": 1, "deployments": 1}
    assert ("notes", True, 1) in notes.down
    cut_off = asyncio.run(notes.newest())
    assert (cut_off.status, cut_off.error) == ("error", "The panel restarted during this installation.")
    assert [(s["name"], s["state"]) for s in cut_off.steps if s["state"] != "done"] == [
        # Within its first second, so nothing of the others was saved.
        ("prepare", "failed"), ("download", "waiting"), ("start", "waiting"), ("check", "waiting"),
    ]
    # Once is enough, and what is installed later under the name is left alone.
    notes.down.clear()
    notes.up = _nothing
    asyncio.run(notes.install())
    asyncio.run(_restarted(client.app))
    # The one that was cut off isn't the history of this one, but it is kept.
    assert asyncio.run(notes.rows()) == {"reserved": 1, "placed": 1, "deployments": 2} and notes.down == []


def test_an_install_begun_after_the_start_is_left_alone(client, notes, monkeypatch):
    before = asyncio.run(unfinished_installs())
    _cut_off(notes, monkeypatch)  # Still being installed, as far as the database says.
    notes.down.clear()
    asyncio.run(take_back_unfinished(client.app, before))
    assert asyncio.run(notes.rows())["reserved"] == 1 and notes.down == []


def test_an_app_somebody_removed_and_added_again_is_left_alone(client, notes, monkeypatch):
    _cut_off(notes, monkeypatch)

    async def another():
        async with session_scope() as session:
            old = await session.scalar(select(TenantResource))
            await session.delete(old)
            session.add(TenantResource(
                tenant_id=notes.team, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id="notes", display_name="from Git",
            ))
        await _restarted(client.app)
        return await notes.rows()

    assert asyncio.run(another())["reserved"] == 1
    assert notes.down == []


def test_nobody_can_use_what_docker_couldnt_clear_yet(client, notes, monkeypatch):
    """Otherwise it would go, with what people put into it, at the next restart."""
    _cut_off(notes, monkeypatch)
    clear, tries = DockerEngine.remove_stack, []

    async def no_docker(self, project, *, volumes=False):
        tries.append(project)
        raise DockerEngineError("Docker is not available", 503)

    async def go():
        work = asyncio.create_task(_restarted(client.app))
        while len(tries) < 3:
            await asyncio.sleep(0.01)
        assert is_being_installed("notes") and (await notes.rows())["reserved"] == 1
        monkeypatch.setattr(DockerEngine, "remove_stack", clear)
        await asyncio.wait_for(work, 5)
        assert not is_being_installed("notes")
        return await notes.rows()

    monkeypatch.setattr(DockerEngine, "remove_stack", no_docker)
    monkeypatch.setattr("app.services.undo.AGAIN_SECONDS", 0.01)
    assert asyncio.run(go())["reserved"] == 0


def test_an_install_cut_off_long_ago_is_kept(client, notes, monkeypatch):
    """A panel of before ran meanwhile, and doesn't know the mark: somebody may use the app."""
    _cut_off(notes, monkeypatch)
    notes.down.clear()

    async def go():
        async with session_scope() as session:
            await session.execute(
                update(UnfinishedInstall).values(created_at=datetime.now(UTC) - timedelta(days=2))
            )
        await _restarted(client.app)
        return await notes.rows(), await unfinished_installs()

    rows, marked = asyncio.run(go())
    assert rows["reserved"] == 1 and notes.down == [] and marked == set()


def test_an_install_that_cant_be_recorded_is_taken_back(notes, monkeypatch):
    async def full(*_):
        raise OSError("disk full")

    notes.up = _nothing
    monkeypatch.setattr("app.modules.apps.installing.Installation._is_ready", full)
    with pytest.raises(OSError):
        asyncio.run(notes.install())
    assert asyncio.run(notes.rows()) == {"reserved": 0, "placed": 1, "deployments": 1}


def test_an_install_gets_no_project_before_it_runs(notes):
    """Anybody who opens the console meanwhile would make one, and it would stay after a failure."""
    notes.env = None

    async def up():
        async with session_scope() as session:
            await WorkspaceService(session).sync()
        raise DockerEngineError("no such image", 502)

    async def projects() -> list[str]:
        with pytest.raises(DockerEngineError):
            await notes.install()
        async with session_scope() as session:
            await WorkspaceService(session).sync()
            return list(await session.scalars(select(WorkspaceProject.slug)))

    notes.up = up
    assert asyncio.run(projects()) == ["desk"]


def test_git_deploy_duplicate_name_returns_409(client, monkeypatch):
    """POST /api/v1/deploys/git with a name matching an existing TenantResource → 409.

    D4: start_deploy_for_tenant must pre-check for an existing app with the same
    project name (external_id) for the tenant before reserving quota or starting
    a build. This prevents two TenantResource rows for the same project.
    """
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    # app-writer is already seeded as a TenantResource in _seed_apps_tenant().
    async def fake_build(self, git_url, ref, *, project, on_line=None, **_):
        raise AssertionError("build should not be reached when duplicate is detected")

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        raise AssertionError("deploy should not be reached when duplicate is detected")

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", fake_build)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)

    headers = _login(client)
    response = client.post(
        "/api/v1/deploys/git",
        headers=headers,
        json={"git_url": "https://github.com/example/repo.git", "ref": "main", "name": "app-writer", "port": 3000},
    )
    assert response.status_code == 409, response.text

    # Confirm no extra TenantResource row was created.
    async def count_rows():
        from sqlalchemy import func
        from sqlalchemy import select as sa_select
        async with session_scope() as session:
            from app.models import Tenant
            tenant = (await session.scalars(sa_select(Tenant).where(Tenant.slug == "appst"))).first()
            return await session.scalar(
                sa_select(func.count()).where(
                    TenantResource.tenant_id == tenant.id,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                )
            ) or 0

    assert asyncio.run(count_rows()) == 1, "Expected exactly 1 TenantResource row (no duplicate created)"


def test_pending_tenant_gets_403_not_402(client, monkeypatch):
    """A pending (non-active) tenant hitting install must get 403 from the status gate,
    NOT 402 from quota enforcement — gate precedence is locked."""

    async def _seed_pending_tenant():
        async with session_scope() as session:
            auth_service = AuthService(session)
            tenant = Tenant(name="Pending Corp", slug="pending-corp", status="pending")
            session.add(tenant)
            await session.flush()
            session.add(
                AdminUser(
                    tenant_id=tenant.id,
                    email="owner@pending.test",
                    full_name="Pending Owner",
                    password_hash=auth_service.hash_password("pend-pass"),
                    is_active=True,
                )
            )

    asyncio.run(_seed_pending_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@pending.test", "password": "pend-pass"}
    )
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['token']}"}

    response = client.post(
        "/api/v1/apps/install", headers=headers, json={"slug": "test-app", "name": "blocked-app"}
    )
    assert response.status_code == 403, (
        f"Expected 403 from status gate, got {response.status_code}: {response.text}"
    )


def test_restart_and_volumes_are_tenant_scoped(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    restarted: list[str] = []

    async def fake_restart(self, project):
        restarted.append(project)
        return {"ok": True, "project": project}

    async def fake_mounts(self, project):
        return [{"service": "web", "type": "volume", "name": f"{project}_data",
                 "destination": "/data", "read_only": False}]

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.restart_stack", fake_restart)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.stack_mounts", fake_mounts)
    headers = _login(client)

    assert client.post("/api/v1/apps/app-writer/restart", headers=headers).status_code == 200
    assert client.post("/api/v1/apps/app-foreign/restart", headers=headers).status_code == 403
    assert restarted == ["app-writer"]

    volumes = client.get("/api/v1/apps/app-writer/volumes", headers=headers)
    assert volumes.status_code == 200
    assert volumes.json() == {
        "project": "app-writer",
        # Only an app from Git has volumes that a team chooses.
        "can_change": False, "volumes": [],
        "mounts": [{"service": "web", "type": "volume", "name": "app-writer_data",
                    "destination": "/data", "read_only": False}],
    }
    assert client.get("/api/v1/apps/app-foreign/volumes", headers=headers).status_code == 403


def test_restart_blocked_when_actions_disabled(client, monkeypatch):
    asyncio.run(_seed_apps_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    headers = _login(client)
    assert client.post("/api/v1/apps/app-writer/restart", headers=headers).status_code == 403


def test_installed_templates_get_a_restart_rule_when_the_panel_starts(client, monkeypatch):
    """Those from before 2026-12-23 have none. An app from Git, and one that was removed, are left alone."""
    async def seed():
        await _seed_apps_tenant()
        async with session_scope() as session:
            tenant = await session.scalar(select(Tenant.id).where(Tenant.slug == "appst"))
            session.add_all([
                TenantResource(
                    tenant_id=tenant, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                    external_id="shop", display_name="shop",
                ),
                Deployment(tenant_id=tenant, project="app-writer", builder="app", image="hatchet", status="ready"),
                Deployment(tenant_id=tenant, project="shop", builder="dockerfile", image="shop:1", status="ready"),
                Deployment(tenant_id=tenant, project="gone", builder="app", image="hatchet", status="ready"),
            ])

    asked = []

    async def keep_up(self, stacks):
        asked.append(stacks)
        return []

    monkeypatch.setattr("app.services.docker_engine.DockerEngine.keep_up", keep_up)
    asyncio.run(seed())
    asyncio.run(keep_installed_templates_up())
    assert asked == []  # The panel may not change anything on this server.

    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    asyncio.run(keep_installed_templates_up())
    assert list(asked[0]) == ["app-writer"]
    assert "hatchet-engine" in asked[0]["app-writer"] and "migration" not in asked[0]["app-writer"]
