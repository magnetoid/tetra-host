"""How a project and its services are: the same in Projects, its details, its map and an app's page."""

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import (
    DatabaseBackup,
    Deployment,
    ManagedDatabase,
    PluginSwitch,
    PreviewEnv,
    TenantResource,
    WorkspaceApp,
)
from app.modules.apps.service import AppsService
from app.modules.workspaces.service import WorkspaceService
from app.services import app_turns
from app.services.app_catalog import AppTemplate
from app.services.docker_engine import DockerEngine, DockerEngineError, StackPart
from tests.deploy_fakes import GIT, host  # noqa: F401
from tests.installs import installs_are_quick  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_map import _database, _deployed
from tests.test_console_projects import API, never_live, shop  # noqa: F401

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def docker(shop, monkeypatch):  # noqa: F811
    """What Docker says. ``asked`` counts the questions about parts."""
    says = SimpleNamespace(stacks={"shop": "running(1)"}, parts={}, asked=0)

    async def stacks(self):
        if says.stacks is None:
            raise DockerEngineError(message="docker not available", code=503)
        return [{"Name": name, "Status": status} for name, status in says.stacks.items()]

    async def parts(self):
        says.asked += 1
        if says.parts is None:
            raise DockerEngineError(message="Docker didn't answer in time.", code=504)
        return {
            stack: [StackPart(stack, name, *how) for name, how in of.items()] for stack, of in says.parts.items()
        }

    monkeypatch.setattr(DockerEngine, "list_stacks", stacks)
    monkeypatch.setattr(DockerEngine, "parts_of_stacks", parts)
    return says


def _second_app(name: str = "worker", *, status: str = "error", days: int = 0) -> str:
    """Another app in production, with one deployment."""
    async def add() -> str:
        async with session_scope() as session:
            team = await team_id("acme")
            env = await session.scalar(select(WorkspaceApp.environment_id).where(WorkspaceApp.external_id == "shop"))
            at = NOW - timedelta(days=days)
            session.add_all([
                WorkspaceApp(tenant_id=team, environment_id=env, name=name, driver="engine", external_id=name, kind="app"),
                TenantResource(
                    tenant_id=team, provider="docker", resource_type="app", external_id=name, display_name=name,
                ),
            ])
            row = Deployment(
                tenant_id=team, project=name, status=status, builder="dockerfile", git_url="https://github.com/example/w.git",
                created_at=at, updated_at=at, steps=[{"name": "build", "state": "failed", "seconds": 1, "line": 0}],
            )
            session.add(row)
            await session.flush()
            return row.id

    return asyncio.run(add())


def _said(shop):  # noqa: F811
    """The one service of the project, and the project in Projects."""
    [service] = shop.call("GET").json()["services"]
    [project] = shop.call_api("GET", "/console/projects").json()
    return service, project


def _whats(problems) -> list[str]:
    return [p["what"] for p in problems]


def test_a_helper_that_ended_well_is_no_problem(shop, docker):  # noqa: F811
    docker.stacks = {"shop": "exited(1), running(9)"}
    docker.parts = {"shop": {"app": ("running", None), "migrate": ("exited", 0)}}
    service, project = _said(shop)
    assert (service["state"], service["busy"], service["problems"], service["crashing"]) == ("running", None, [], False)
    assert (project["state"], project["busy"], project["problems"], project["mainApp"]) == ("live", None, [], "shop")
    assert docker.asked == 2  # once for each page


def test_a_part_that_stopped_with_an_error(shop, docker):  # noqa: F811
    docker.stacks = {"shop": "exited(1), running(9)"}
    docker.parts = {"shop": {"app": ("running", None), "mailer": ("exited", 1)}}
    service, project = _said(shop)
    problem = {"what": "mailer stopped with an error", "at": None, "deployment": "", "still": None}
    assert (service["state"], service["problems"]) == ("running", [problem])
    assert (project["state"], project["problems"]) == (
        "live", [{"service": "shop", "kind": "app", "ref": "shop", "main": True, **problem}],
    )


def test_the_parts_are_only_asked_for_when_that_helps(shop, docker):  # noqa: F811
    docker.stacks = {"shop": "running(2)", "strangers": "exited(1), running(1)"}
    docker.parts = {"strangers": {"secret-thing": ("exited", 1)}}
    assert _said(shop)[1]["problems"] == [] and docker.asked == 0
    # The second question may stay without an answer.
    docker.stacks["shop"], docker.parts = "exited(1), running(1)", None
    service, project = _said(shop)
    assert (service["state"], service["problems"], project["state"], project["problems"]) == ("running", [], "live", [])


def test_problems_of_other_services_are_in_projects_too(shop, docker):  # noqa: F811
    failed = _second_app(days=40)
    _database("main-db")
    docker.stacks |= {"worker": "", "db-main-db": "restarting(1)"}
    _, project = shop.call("GET"), shop.call_api("GET", "/console/projects").json()[0]
    assert project["state"] == "live"
    assert [(p["service"], p["kind"], p["main"], p["what"], p["deployment"]) for p in project["problems"]] == [
        ("worker", "app", False, "Build failed", failed), ("main-db", "database", False, "Keeps crashing", ""),
    ]

    async def off() -> None:
        async with session_scope() as session:
            session.add(PluginSwitch(plugin_key="databases", tenant_id=await team_id("acme"), enabled=False))

    asyncio.run(off())
    assert _whats(shop.call_api("GET", "/console/projects").json()[0]["problems"]) == ["Build failed"]


@pytest.mark.parametrize("newer", [None, "cancelled"])
def test_a_failure_stays_until_something_later_succeeds(shop, docker, newer):  # noqa: F811
    failed = _deployed("error", ("build", "failed"))
    if newer:
        _deployed(newer)
    service, project = _said(shop)
    [problem] = service["problems"]
    live = shop.call("GET").json()["live"]
    assert (problem["what"], problem["deployment"], problem["still"]) == ("Build failed", failed, live["createdAt"])
    assert _whats(project["problems"]) == ["Build failed"] and project["state"] == "live"
    assert shop.call("GET", "/map").json()["problems"] == [
        {"service": service["id"], "what": "Build failed", "deployment": failed}
    ]
    docker.stacks = None
    service, project = _said(shop)
    assert (service["state"], _whats(service["problems"]), service["problems"][0]["still"]) == ("unknown", ["Build failed"], None)
    assert (project["state"], _whats(project["problems"])) == ("unknown", ["Build failed"])
    docker.stacks = {"shop": "running(1)"}
    _deployed("ready")
    assert _said(shop)[0]["problems"] == []


def test_what_was_never_live(shop, docker):  # noqa: F811
    _second_app("worker")
    worker = next(s for s in shop.call("GET").json()["services"] if s["name"] == "worker")
    assert (worker["liveSince"], worker["state"], _whats(worker["problems"])) == (None, "stopped", ["Build failed"])
    assert worker["problems"][0]["still"] is None


def _add(*rows) -> None:
    async def add() -> None:
        async with session_scope() as session:
            session.add_all(rows)

    asyncio.run(add())


def _record(name: str, team: str) -> TenantResource:
    """What says that the team has an app of this name on the server."""
    return TenantResource(
        tenant_id=asyncio.run(team_id(team)), provider="docker", resource_type="app", external_id=name, display_name=name,
    )


@pytest.mark.parametrize(("ended", "whats"), [("error", ["Build failed"]), ("cancelled", [])])
def test_another_team_has_the_name_by_now(client, shop, docker, monkeypatch, ended, whats):  # noqa: F811
    """The first deployment failed and gave the name back, so what Docker says is about their app."""
    name = never_live(client, shop)

    async def end() -> None:
        async with session_scope() as session:
            await session.execute(update(Deployment).where(Deployment.project == name).values(status=ended))

    asyncio.run(end())
    _add(_record(name, "other"))
    docker.stacks[name] = "exited(1), running(2)"
    docker.parts = {name: {"payroll": ("exited", 1), "web": ("running", None)}}
    monkeypatch.setattr(app_turns, "_installed", {name})
    monkeypatch.setattr(app_turns, "_restored", {name})

    async def volumes(self):
        return {name: ["payroll-files"]}

    async def theirs(self, project, **_):
        raise AssertionError("nobody should ask")

    monkeypatch.setattr(DockerEngine, "mounted_volumes", volumes)
    monkeypatch.setattr(DockerEngine, "stack_ps", theirs)
    monkeypatch.setattr(DockerEngine, "logs", theirs)

    def read(path: str = "", **params) -> dict:
        return client.get(f"{API}/{name}{path}", headers=shop.people.owner, params=params).json()

    [service] = read()["services"]
    assert (service["state"], service["busy"], service["everRan"], _whats(service["problems"])) == (
        "stopped", None, False, whats,
    )
    project = next(p for p in shop.call_api("GET", "/console/projects").json() if p["slug"] == name)
    assert (project["state"], project["busy"], _whats(project["problems"])) == ("stopped", None, whats)
    assert docker.asked == 0
    assert read(f"/apps/{name}")["parts"] == []
    assert read("/map")["data"] == []
    assert read("/logs", app=name) == {"lines": [], "more": False}


def test_a_preview_that_never_went_live_has_no_address(client, shop, docker):  # noqa: F811
    """While its first version is on its way it has, so people can wait there."""
    async def add() -> None:
        async with session_scope() as session:
            team = await team_id("acme")
            session.add(PreviewEnv(
                tenant_id=team, project="shop", branch="feat", preview_project="shop-git-feat", domain="shop-git-feat.apps.example",
            ))
            session.add(Deployment(tenant_id=team, project="shop-git-feat", status="queued", git_url=GIT, ref="feat"))

    asyncio.run(add())

    def address() -> str | None:
        [preview] = shop.call("GET", env="preview-feat").json()["services"]
        return preview["address"]

    assert address() == "shop-git-feat.apps.example"

    async def fail() -> None:
        async with session_scope() as session:
            await session.execute(update(Deployment).where(Deployment.ref == "feat").values(status="error"))

    asyncio.run(fail())
    assert address() is None


def test_a_template_that_is_installed_for_the_first_time(client, shop, docker, monkeypatch):  # noqa: F811
    """The team that installs it sees that. One whose own app of this name failed doesn't: from the
    time when such a name was free for others."""
    async def nobody(*_):
        return False

    for asks in ("placement", "quota"):
        monkeypatch.setattr(f"app.services.{asks}.another_waits", nobody)
    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(b"services: {web: {image: nginx}}").decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    _add(Deployment(
        tenant_id=asyncio.run(team_id("other")), project="wiki", status="error", builder="dockerfile", git_url=GIT,
        steps=[{"name": "build", "state": "failed", "seconds": 1, "line": 0}],
    ))
    production = shop.call("GET").json()["environment"]["id"]
    seen: dict[str, dict] = {}

    def look() -> None:
        docker.stacks["wiki"] = "running(1)"
        for who, project in ((shop.people.owner, "shop"), (shop.people.other, "wiki")):
            client.get(API, headers=who)
            services = client.get(f"{API}/{project}", headers=who).json()["services"]
            seen[project] = next(s for s in services if s["name"] == "wiki")

    async def up(self, project, compose, env=None, **_):
        await asyncio.to_thread(look)

    monkeypatch.setattr(DockerEngine, "deploy_stack", up)

    async def install() -> None:
        async with session_scope() as session:
            await AppsService(SimpleNamespace(app=client.app)).install_for_tenant(
                session, await team_id("acme"), slug="wiki", environment_id=production
            )

    asyncio.run(install())
    assert (seen["shop"]["busy"], seen["shop"]["everRan"]) == ("deploying", True)
    assert (seen["wiki"]["busy"], seen["wiki"]["state"], _whats(seen["wiki"]["problems"])) == (None, "stopped", ["Build failed"])


def test_while_a_backup_reads_its_files(shop, docker):  # noqa: F811
    docker.stacks = {"shop": "paused(1)"}
    service, project = _said(shop)
    assert (service["state"], _whats(service["problems"])) == ("stopped", ["Stands still since its backup"])
    assert project["state"] == "stopped"
    lock = app_turns._still["shop"] = asyncio.Lock()
    asyncio.run(lock.acquire())
    service, project = _said(shop)
    assert (service["state"], service["problems"], project["state"]) == ("running", [], "live")


def test_what_is_being_done_with_it(shop, docker, monkeypatch):  # noqa: F811
    docker.stacks = {"shop": "exited(1)"}
    _deployed("error", ("build", "failed"))
    monkeypatch.setattr(app_turns, "_restored", {"shop"})
    service, project = _said(shop)
    assert (service["busy"], service["problems"], project["busy"]) == ("restoring", [], "restoring")
    monkeypatch.setattr(app_turns, "_restored", set())
    _deployed("queued")
    service, project = _said(shop)
    assert (service["busy"], service["deploying"], service["problems"], project["busy"]) == ("deploying", True, [], "deploying")


def test_what_is_coming_can_be_cancelled_until_its_image_is_built(shop, docker):  # noqa: F811
    assert _said(shop)[0]["coming"] is None
    _deployed("queued")
    assert _said(shop)[0]["coming"]["canCancel"] is True
    _deployed("building", ("code", "done"), ("build", "running"), ("health", "waiting"))
    assert _said(shop)[0]["coming"]["canCancel"] is True
    _deployed("building", ("code", "done"), ("build", "done"), ("health", "running"))
    coming = _said(shop)[0]["coming"]
    newest = shop.call("GET", "/deployments", app="shop").json()[0]
    assert coming == {"deployment": newest["id"], "canCancel": False}


def test_a_rollback_builds_nothing_and_cant_be_cancelled(shop, docker):  # noqa: F811
    _deployed("queued", kind="rollback")
    assert _said(shop)[0]["coming"]["canCancel"] is False


def test_a_database_that_is_made_or_restored(shop, docker, monkeypatch):  # noqa: F811
    _database("main-db")

    def database() -> dict:
        return next(s for s in shop.call("GET").json()["services"] if s["kind"] == "database")

    docker.stacks["db-main-db"] = "running(1)"
    assert (database()["busy"], database()["state"]) == (None, "running")
    monkeypatch.setattr(app_turns, "_installed", {"db-main-db"})
    assert (database()["busy"], database()["state"]) == ("starting", "unknown")
    monkeypatch.setattr(app_turns, "_installed", set())

    async def restoring() -> None:
        async with session_scope() as session:
            db = await session.scalar(select(ManagedDatabase).where(ManagedDatabase.name == "main-db"))
            session.add(DatabaseBackup(
                tenant_id=db.tenant_id, database_id=db.id, filename="a.gz", status="ok", restore_status="running",
            ))

    asyncio.run(restoring())
    assert database()["busy"] == "restoring"


def test_a_project_without_an_app(shop, docker):  # noqa: F811
    async def without() -> None:
        async with session_scope() as session:
            await WorkspaceService(session).create_project(await team_id("acme"), name="Quiet", slug="quiet", actor="")

    asyncio.run(without())
    quiet = next(p for p in shop.call_api("GET", "/console/projects").json() if p["slug"] == "quiet")
    assert (quiet["state"], quiet["mainApp"], quiet["busy"], quiet["problems"]) == ("empty", None, None, [])


def test_the_parts_on_the_page_of_an_app(shop, docker, monkeypatch):  # noqa: F811
    async def containers(self, project):
        return [
            {"Service": "app", "State": "running", "Image": "shop:1", "ExitCode": 0},
            {"Service": "migrate", "State": "exited", "Image": "shop:1", "ExitCode": 0},
            {"Service": "mailer", "State": "exited", "Image": "mail:1", "ExitCode": 137},
            {"Service": "queue", "State": "restarting", "Image": "queue:1", "ExitCode": 1},
        ]

    monkeypatch.setattr(DockerEngine, "stack_ps", containers)
    docker.stacks = {"shop": "exited(2), restarting(1), running(1)"}
    seen = shop.call("GET", "/apps/shop").json()["parts"]
    assert {p["name"]: p["state"] for p in seen} == {
        "app": "running", "mailer": "failed", "migrate": "finished", "queue": "crashing",
    }
    # Stopped as a whole: how each one took that says nothing.
    docker.stacks = {"shop": "exited(4)"}
    seen = shop.call("GET", "/apps/shop").json()["parts"]
    assert next(p["state"] for p in seen if p["name"] == "mailer") == "stopped"


def test_another_team_and_a_team_seen_by_the_platform(shop, docker):  # noqa: F811
    _deployed("error", ("build", "failed"))
    assert shop.call_api("GET", "/console/projects", who=shop.people.other).json() == []
    seen = shop.call_api("GET", "/admin/accounts/acme", who=shop.people.platform).json()
    assert _whats(seen["project_list"][0]["problems"]) == ["Build failed"]
