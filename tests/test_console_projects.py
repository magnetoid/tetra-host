"""`/api/v1/console/projects`: what the new console shows about projects, and who may change it."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AuditEvent,
    Deployment,
    Domain,
    ManagedDatabase,
    Plan,
    PreviewEnv,
    Tenant,
    TenantResource,
)
from app.modules.apps.service import AppsService
from app.modules.console.service import ConsoleService
from app.modules.deploys import running
from app.modules.deploys.service import DeploysService
from app.modules.domains.service import DomainsService
from app.services.deployment_history import remove_app_data
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.deploy_fakes import FIRST, GIT, SECOND, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tests.test_plugin_guards import switch_off

API = "/api/v1/console/projects"


def wait(client, headers, project: str, deployment_id: str) -> dict:
    """The deployment once it has ended. It runs in the app's own event loop."""
    for _ in range(300):
        d = client.get(f"{API}/{project}/deployments/{deployment_id}", headers=headers).json()
        if d["status"] not in ("queued", "building"):
            return d
    raise AssertionError(f"still {d['status']}")


async def _allow(apps: int) -> None:
    """Teams without a plan may have one app."""
    async with session_scope() as session:
        plan = Plan(
            key=f"up-to-{apps}", name=f"Up to {apps}", max_apps=apps, max_domains=1,
            cpu_millicores=500, mem_mb=512, disk_mb=2048,
        )
        session.add(plan)
        await session.flush()
        await session.execute(update(Tenant).where(Tenant.slug == "acme").values(plan_id=plan.id))


@pytest.fixture
def shop(client, host):  # noqa: F811
    """The project "Shop" of the team Acme, with one app that is live."""
    people = seed_people(client)
    asyncio.run(_allow(3))
    answer = client.post(
        API, headers=people.owner, json={"name": "Shop", "repository": GIT, "branch": "main"}
    )
    assert answer.status_code == 201, answer.text
    made = answer.json()
    wait(client, people.owner, "shop", made["deploymentId"])

    def call(method, path="", body=None, who=people.owner, **params):
        return client.request(method, f"{API}/shop{path}", headers=who, json=body, params=params)

    def call_api(method, path, body=None, who=people.owner):
        """Any other ``/api/v1`` endpoint."""
        return client.request(method, f"/api/v1{path}", headers=who, json=body)

    return SimpleNamespace(people=people, call=call, call_api=call_api, made=made, host=host)


def test_a_project_from_git_goes_live(client, shop):
    assert shop.made["slug"] == "shop" and shop.made["app"] == "shop"
    detail = shop.call("GET").json()
    live = detail.pop("live")
    assert [s.pop("id") != "" for s in detail["services"]] == [True]
    assert [e.pop("id") != "" for e in [*detail["environments"], detail["environment"]]] == [True, True]
    assert detail == {
        "slug": "shop", "name": "Shop", "access": "all",
        "environments": [{"slug": "production", "name": "Production", "kind": "production"}],
        "environment": {"slug": "production", "name": "Production", "kind": "production"},
        "address": "shop.apps.example", "mainApp": "shop", "keptData": [],
        "services": [
            {"kind": "app", "name": "shop", "ref": "shop", "detail": "App from Git", "state": "running",
             "address": "shop.apps.example", "origin": "git", "everRan": True, "deploying": False, "coming": None, "crashing": False,
             "busy": None, "problems": [], "liveSince": live["liveAt"]}
        ],
    }
    assert {k: live[k] for k in ("id", "app", "kind", "status", "message", "author", "branch", "commit")} == {
        "id": shop.made["deploymentId"], "app": "shop", "kind": "deployment", "status": "ready",
        "message": "Change 1", "author": "Acme Owner", "branch": "main", "commit": FIRST,
    }
    assert [s["name"] for s in live["steps"]] == ["code", "build", "health", "live"]
    assert live["createdAt"].endswith("Z") and live["liveAt"].endswith("Z")
    assert live["seconds"] is not None and live["canRollBack"] is False
    assert live["log"] == ""  # only the deployment itself carries it
    listed = client.get(API, headers=shop.people.owner).json()
    assert [(p["slug"], p["state"], p["address"], len(p["deployments"])) for p in listed] == [
        ("shop", "live", "shop.apps.example", 1)
    ]


def test_deploy_fail_and_roll_back(client, shop):
    shop.host.next = SECOND
    answer = shop.call("POST", "/deploy", {"env": "production", "app": "shop"})
    assert answer.status_code == 201 and answer.json()["status"] == "queued"
    assert wait(client, shop.people.owner, "shop", answer.json()["id"])["status"] == "ready"

    shop.host.next, shop.host.broken = "3" * 40, {"3" * 40}
    broken = wait(client, shop.people.owner, "shop", shop.call("POST", "/deploy", {}).json()["id"])
    assert broken["status"] == "error" and broken["liveAt"] is None
    assert broken["failure"]["title"] == "The new version stopped right after it started."
    assert "no such table" in broken["log"]

    rows = shop.call("GET", "/deployments").json()
    assert [(d["commit"][0], d["status"], d["canRollBack"]) for d in rows] == [
        ("3", "error", False), ("2", "ready", False), ("1", "ready", True),
    ]
    back = shop.call("POST", f"/deployments/{rows[2]['id']}/rollback")
    assert back.status_code == 201 and back.json()["kind"] == "rollback"
    wait(client, shop.people.owner, "shop", back.json()["id"])
    detail = shop.call("GET").json()
    assert (detail["live"]["commit"], detail["live"]["kind"]) == (FIRST, "rollback")
    # Try again what failed: that commit, not the newest.
    again = shop.call("POST", "/deploy", {"commit": "3" * 40}).json()
    assert wait(client, shop.people.owner, "shop", again["id"])["commit"] == "3" * 40


def test_a_build_that_fails_says_why(client, shop):
    shop.host.next, shop.host.unbuildable = SECOND, {SECOND}
    failed = wait(client, shop.people.owner, "shop", shop.call("POST", "/deploy", {}).json()["id"])
    assert [s["state"] for s in failed["steps"]] == ["done", "failed", "waiting", "waiting"]
    # Where each step begins in the log.
    assert [s["line"] for s in failed["steps"]] == [0, 1, None, None]
    assert failed["log"].split("\n")[1:] == ["✗ npm err! missing module"]
    assert failed["failure"]["title"] and failed["failure"]["advice"]


def test_previews(client, shop):
    team = asyncio.run(team_id("acme"))
    shop.host.next = SECOND

    async def preview():
        await DeploysService(None).deploy_preview_for_tenant(
            team, git_url=GIT, branch="new-menu", project="shop", port=3000
        )
        await settled()

    asyncio.run(preview())
    detail = shop.call("GET", env="preview-new-menu").json()
    assert {k: v for k, v in detail["environment"].items() if k != "id"} == {"slug": "preview-new-menu", "name": "new-menu", "kind": "preview"}
    assert (detail["mainApp"], detail["live"]["commit"]) == ("shop-git-new-menu", SECOND)
    assert [e["kind"] for e in detail["environments"]] == ["production", "preview"]

    assert shop.call("PUT", "/variables", {"variables": [{"key": "A", "value": "1", "secret": False}]}).status_code == 200
    seen = shop.call("GET", "/variables", env="preview-new-menu").json()
    assert seen["readOnly"] is True and [v["key"] for v in seen["variables"]] == ["A"]
    refused = shop.call("PUT", "/variables", {"variables": []}, env="preview-new-menu")
    assert refused.status_code == 409

    left = shop.call("DELETE")
    assert (left.status_code, sorted(left.json()["left"])) == (409, ["shop", "shop-git-new-menu"])
    made = shop.call("POST", "/make-live", {"env": "preview-new-menu"})
    assert made.status_code == 201
    live = wait(client, shop.people.owner, "shop", made.json()["id"])
    assert (live["kind"], live["app"], live["branch"], live["commit"]) == ("made_live", "shop", "new-menu", SECOND)
    assert shop.call("POST", "/make-live", {"env": "production"}).status_code == 404


def test_settings(client, shop):
    expected = {
        "general": {"name": "Shop", "mainApp": "shop"},
        "git": {"repository": GIT, "branch": "main", "pushes": "no", "pushUrl": ""},
        "build": {"folder": "", "build": "", "start": ""},
        "health-check": {"path": "", "seconds": "60"},
    }
    for section, values in expected.items():
        assert shop.call("GET", f"/settings/{section}").json() == values
    assert shop.call("PATCH", "/settings/build", {"folder": "web", "build": "make"}).json() == {
        "folder": "web", "build": "make", "start": "",
    }
    assert shop.call("PATCH", "/settings/health-check", {"path": "/ok", "seconds": "5"}).json() == {
        "path": "/ok", "seconds": "5",
    }
    refused = shop.call("PATCH", "/settings/health-check", {"seconds": "soon"})
    assert refused.status_code == 422 and refused.json()["detail"].startswith("Enter a whole number")
    assert shop.call("PATCH", "/settings/git", {"branch": "live"}).json()["branch"] == "live"
    client.post("/api/v1/deploy-hooks", headers=shop.people.owner, json={"project": "shop", "git_url": GIT})
    assert shop.call("GET", "/settings/git").json()["pushes"] == "previews"
    assert shop.call("PATCH", "/settings/general", {"name": " The shop "}).json()["name"] == "The shop"
    assert shop.call("PATCH", "/settings/general", {"name": " "}).status_code == 422
    assert shop.call("GET", "/settings/alerts").status_code == 404


def test_variables(client, shop):
    values = [{"key": "PLAIN", "value": "a$b", "secret": False}, {"key": "KEY", "value": "hush", "secret": True}]
    saved = shop.call("PUT", "/variables", {"variables": values})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "variables": [
            {"key": "KEY", "value": None, "secret": True}, {"key": "PLAIN", "value": "a$b", "secret": False},
        ],
        "readOnly": False, "references": [], "waiting": True, "applies": FIRST, "unreadable": [],
    }
    assert shop.call("GET", "/apps/shop").json()["waiting"] is True
    assert "hush" not in shop.call("GET", "/variables").text
    for bad in ("1A", "A-B", "", "A B"):
        # One bad name stops all of them.
        body = {"variables": [{"key": "GOOD", "value": "", "secret": False}, {"key": bad, "value": "x", "secret": False}]}
        assert shop.call("PUT", "/variables", body).status_code == 422
    assert len(shop.call("GET", "/variables").json()["variables"]) == 2
    assert [v["key"] for v in shop.call("DELETE", "/variables/KEY").json()["variables"]] == ["PLAIN"]
    assert shop.call("DELETE", "/variables/KEY").status_code == 404
    taken_back = shop.call("DELETE", "/variables/PLAIN").json()
    assert (taken_back["waiting"], taken_back["applies"]) == (False, "")
    assert shop.call("GET", "/apps/shop").json()["waiting"] is False


def test_logs_and_a_silent_docker(client, shop):
    assert shop.call("GET", "/logs").json() == {"more": False, "lines": [
        {"time": "2026-12-23T10:00:00.120000Z", "container": "", "level": "info", "text": "started", "follows": False},
        {"time": "2026-12-23T10:00:01Z", "container": "", "level": "error", "text": "Error: no such table",
         "follows": False},
    ]}
    assert shop.host.asked == ("shop", 500, "")
    shop.host.down = True
    assert shop.call("GET").json()["services"][0]["state"] == "unknown"
    assert client.get(API, headers=shop.people.owner).json()[0]["state"] == "unknown"
    shop.host.down = False
    shop.host.images.clear()
    assert shop.call("GET").json()["services"][0]["state"] == "stopped"
    assert client.get(API, headers=shop.people.owner).json()[0]["state"] == "stopped"


def test_older_lines_and_a_period(shop):
    assert shop.call("GET", "/logs", lines=1).json()["more"] is True
    assert [n["text"] for n in shop.call("GET", "/logs", lines=1).json()["lines"]] == ["Error: no such table"]
    shop.host.writes.append("worker-1  | 2026-12-23T10:00:00.500000000Z busy")
    seen = shop.call("GET", "/logs", lines=5000, period="15m").json()
    assert [(n["container"], n["text"]) for n in seen["lines"]] == [
        ("app-1", "started"), ("worker-1", "busy"), ("app-1", "Error: no such table"),
    ]
    assert seen["more"] is False and shop.host.asked == ("shop", 5000, "15m")
    for wrong in ({"lines": 0}, {"lines": 5001}, {"period": "2m; ls"}):
        assert shop.call("GET", "/logs", **wrong).status_code == 422


def test_the_newest_lines_on_overview(client, shop):
    at = "app-1  | 2026-12-23T10:00:0{}Z "
    said = ["Error: old", "one", "two", "Error: new", "    at a.js", "three"]
    shop.host.writes[:] = [at.format(i) + text for i, text in enumerate(said)]
    card = shop.call("GET", "/cards/logs").json()
    assert [n["text"] for n in card.pop("lines")] == said[1:]
    # The line of the stack trace isn't an error of its own.
    assert card == {"app": "shop", "note": "", "errors": 2, "checked": 6}
    shop.host.writes.clear()
    assert shop.call("GET", "/cards/logs").json()["note"] == "The app hasn't written anything yet."
    shop.host.down = True
    down = shop.call("GET", "/cards/logs")
    assert (down.status_code, down.json()["lines"]) == (200, [])
    assert down.json()["note"] == "The server couldn't be asked for the logs just now."
    shop.host.down = False
    slug = never_live(client, shop)
    new = client.get(f"{API}/{slug}/cards/logs", headers=shop.people.owner).json()
    assert (new["app"], new["note"]) == (slug, "The app hasn't been live yet.")
    assert shop.call("GET", "/cards/logs", who=shop.people.other).status_code == 404


def test_more_than_one_app(client, shop):
    added = shop.call("POST", "/apps", {"name": "API server", "repository": GIT, "branch": "main"})
    assert added.status_code == 201, added.text
    assert added.json()["app"] == "api-server"
    wait(client, shop.people.owner, "shop", added.json()["deploymentId"])
    detail = shop.call("GET").json()
    assert ([s["name"] for s in detail["services"]], detail["mainApp"]) == (["shop", "api-server"], "shop")
    assert [d["app"] for d in shop.call("GET", "/deployments", app="api-server").json()] == ["api-server"]
    assert shop.call("PATCH", "/settings/general", {"mainApp": "api-server"}).json()["mainApp"] == "api-server"
    assert shop.call("GET").json()["mainApp"] == "api-server"
    assert shop.call("PATCH", "/settings/general", {"mainApp": "nothing"}).status_code == 422
    assert shop.call("GET", "/deployments", app="nothing").status_code == 404
    # The name is taken on this server, so the app gets another one.
    same = client.post(API, headers=shop.people.other, json={"name": "Shop", "repository": GIT, "branch": "main"})
    assert (same.status_code, same.json()["slug"], same.json()["app"]) == (201, "shop", "shop-2")
    wait(client, shop.people.other, "shop", same.json()["deploymentId"])
    for who in (shop.people.owner, shop.people.other):
        assert [p["slug"] for p in client.get(API, headers=who).json()] == ["shop"]
    again = client.post(API, headers=shop.people.owner, json={"name": "shop", "repository": GIT, "branch": "main"})
    assert again.status_code == 409


def test_a_name_on_the_server_gets_a_number(client, shop, monkeypatch):
    """Something runs under it that no team has on record."""
    asked, look = [], DockerEngine.names_in_use

    async def names_in_use(self):
        asked.append(1)
        return await look(self)

    monkeypatch.setattr(DockerEngine, "names_in_use", names_in_use)
    shop.host.strangers = {"wiki", "wiki-2"}
    new = {"name": "Wiki", "repository": GIT, "branch": "main"}
    made = client.post(API, headers=shop.people.owner, json=new)
    assert (made.status_code, made.json()["app"]) == (201, "wiki-3")
    assert len(asked) == 2  # once for all the names, and once before it is reserved
    wait(client, shop.people.owner, "wiki", made.json()["deploymentId"])


def test_names_without_latin_letters(client, shop):
    slugs = []
    for name in ("Кафа", "Пекара"):
        made = client.post(API, headers=shop.people.owner, json={"name": name, "repository": GIT, "branch": "main"})
        assert made.status_code == 201, made.text
        slugs.append(made.json()["slug"])
        wait(client, shop.people.owner, made.json()["slug"], made.json()["deploymentId"])
    assert slugs == ["project", "project-2"]


def never_live(client, shop) -> str:
    """The project "New", whose only deployment failed. Its app has no record on the server yet."""
    shop.host.next, shop.host.unbuildable = SECOND, {SECOND}
    made = client.post(API, headers=shop.people.owner, json={"name": "New", "repository": GIT, "branch": "main"}).json()
    wait(client, shop.people.owner, "new", made["deploymentId"])
    # It is said to have failed a moment before its place is given back.
    for _ in range(100):
        if "new" not in asyncio.run(_on_record())[0]:
            return "new"
        time.sleep(0.05)
    raise AssertionError("its place wasn't given back")


def test_a_project_whose_first_deployment_failed(client, shop):
    never_live(client, shop)
    detail = client.get(f"{API}/new", headers=shop.people.owner).json()
    assert (detail["mainApp"], detail["live"], detail["address"]) == ("new", None, None)
    assert detail["services"][0]["everRan"] is False
    # Nothing of it ever ran, so nothing stands in the way of deleting it.
    assert client.delete(f"{API}/new", headers=shop.people.owner).status_code == 204
    assert [p["slug"] for p in client.get(API, headers=shop.people.owner).json()] == ["shop"]


def _removal_of_what_never_ran(client, shop, what: str):
    """Looks for it now, and removes it when called."""
    page = f"{API}/new"
    if what == "the service":
        (service,) = client.get(page, headers=shop.people.owner).json()["services"]
        page += f"/services/{service['id']}"
    asked = {"env": "production", "confirm": "new"}
    return lambda: client.delete(page, headers=shop.people.owner, params=asked)


async def _on_record() -> tuple[list[str], set[str]]:
    """The team's apps that have a place, and how the deployments of "new" ended."""
    async with session_scope() as session:
        places = await session.scalars(select(TenantResource.external_id).order_by(TenantResource.external_id))
        ended = await session.scalars(select(Deployment.status).where(Deployment.project == "new"))
        return list(places), set(ended)


@pytest.mark.parametrize("what", ["the service", "the project"])
def test_a_deployment_that_comes_during_the_removal_goes_with_the_app(client, shop, monkeypatch, what):
    """Taking its addresses off the server can take a while."""
    never_live(client, shop)
    remove = _removal_of_what_never_ran(client, shop, what)
    shop.host.unbuildable, off = set(), DomainsService.remove_app

    async def slowly(self, session, tenant_id, project):
        await DeploysService(None).deploy_again(tenant_id, project)
        await asyncio.sleep(0.3)
        await off(self, session, tenant_id, project)

    monkeypatch.setattr(DomainsService, "remove_app", slowly)
    answer = remove()
    assert answer.status_code == 204, answer.text
    for _ in range(100):
        places, ended = asyncio.run(_on_record())
        if ended == {"error", "cancelled"}:
            break
        time.sleep(0.05)
    assert (places, ended) == (["shop"], {"error", "cancelled"})
    assert "new" not in shop.host.images


@pytest.mark.parametrize("what", ["the service", "the project"])
def test_an_app_that_never_ran_goes_also_when_another_team_has_an_app_of_its_name(client, shop, what):
    """Names were given like that once. The other team's app has nothing to do with it."""
    never_live(client, shop)

    async def another_teams() -> None:
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=await team_id("other"), provider="docker", resource_type="app",
                external_id="new", display_name="new",
            ))

    asyncio.run(another_teams())
    answer = _removal_of_what_never_ran(client, shop, what)()
    assert answer.status_code == 204, answer.text
    assert ("down", "new") not in shop.host.did
    assert asyncio.run(_on_record()) == (["new", "shop"], {"error"})


AGAIN = (409, "new was deployed again meanwhile. Reload the page and look first.")


@pytest.mark.parametrize("builds", [True, False])
@pytest.mark.parametrize("what", ["the service", "the project"])
def test_an_app_deployed_again_meanwhile_isnt_taken_for_one_that_never_ran(client, shop, monkeypatch, what, builds):
    """The page is from before that. Whether it is live by now or still builds, nothing ends it."""
    never_live(client, shop)
    remove = _removal_of_what_never_ran(client, shop, what)
    shop.host.unbuildable, look, pressed = set(), ConsoleService.never_ran, []

    async def never_ran(self, service):
        found = await look(self, service)
        if found and not pressed:
            shop.host.gate = asyncio.Event() if builds else None
            pressed.append(await DeploysService(None).deploy_again(self.team, service.external_id))
            pressed.append(asyncio.get_running_loop())
            while running.task_of(pressed[0]) is not None and not builds:
                await asyncio.sleep(0.01)
        return found

    monkeypatch.setattr(ConsoleService, "never_ran", never_ran)
    answer = remove()
    assert (answer.status_code, answer.json()["detail"]) == AGAIN
    if builds:
        pressed[1].call_soon_threadsafe(shop.host.gate.set)
    assert wait(client, shop.people.owner, "new", pressed[0])["status"] == "ready"
    assert asyncio.run(_on_record()) == (["new", "shop"], {"error", "ready"})
    assert "new" in shop.host.images


@pytest.mark.parametrize("what", ["the service", "the project"])
def test_what_takes_the_name_during_the_removal_keeps_it(client, shop, monkeypatch, what):
    """The team installs a template under it, which has a place before it has a deployment."""
    never_live(client, shop)
    remove, off = _removal_of_what_never_ran(client, shop, what), DomainsService.remove_app

    async def slowly(self, session, tenant_id, project):
        async with session_scope() as other:
            other.add(TenantResource(
                tenant_id=tenant_id, provider="docker", resource_type="app", external_id=project,
                display_name=project,
            ))
        await off(self, session, tenant_id, project)

    monkeypatch.setattr(DomainsService, "remove_app", slowly)
    answer = remove()
    assert (answer.status_code, answer.json()["detail"]) == AGAIN
    assert asyncio.run(_on_record())[0] == ["new", "shop"]


@pytest.mark.parametrize("what", ["the service", "the project"])
def test_a_preview_that_comes_during_the_removal_goes_too(client, shop, monkeypatch, what):
    never_live(client, shop)
    remove, off = _removal_of_what_never_ran(client, shop, what), DomainsService.remove_app

    async def slowly(self, session, tenant_id, project):
        async with session_scope() as other:
            other.add(PreviewEnv(
                tenant_id=tenant_id, project=project, branch="next", preview_project="new-git-next",
            ))
        await off(self, session, tenant_id, project)

    monkeypatch.setattr(DomainsService, "remove_app", slowly)
    assert remove().status_code == 204

    async def previews() -> list[str]:
        async with session_scope() as session:
            return list(await session.scalars(select(PreviewEnv.preview_project)))

    assert asyncio.run(previews()) == []


def test_an_app_isnt_deployed_again_once_it_was_removed(client, shop, monkeypatch):
    """Its removal ended while Docker was asked about the name."""
    never_live(client, shop)
    remove = _removal_of_what_never_ran(client, shop, "the project")
    shop.host.unbuildable = set()

    async def removed_meanwhile(engine, tenant_id, project):
        async with session_scope() as session:
            await remove_app_data(session, tenant_id, project)

    monkeypatch.setattr("app.modules.deploys.service.ensure_nothing_there", removed_meanwhile)
    answer = shop.call_api("POST", "/deploys/new/redeploy", {})
    assert (answer.status_code, answer.json()["detail"]) == (404, "App not found.")
    assert asyncio.run(_on_record()) == (["shop"], {"error"})
    assert remove().status_code == 204


@pytest.mark.parametrize("second", ["goes too", "was deployed again"])
def test_each_app_of_a_deleted_project_is_removed_for_itself(client, shop, monkeypatch, second):
    never_live(client, shop)
    page = f"{API}/new"
    made = client.post(f"{page}/apps", headers=shop.people.owner, json={
        "name": "API", "repository": GIT, "branch": "main",
    }).json()
    wait(client, shop.people.owner, "new", made["deploymentId"])
    forget = AppsService.forget_never_ran

    async def forgets(self, session, tenant_id, project):
        assert not session.new and not session.dirty and not session.deleted
        if project == made["app"] and second != "goes too":
            raise DockerEngineError(message="deployed again", code=409)
        await forget(self, session, tenant_id, project)

    monkeypatch.setattr(AppsService, "forget_never_ran", forgets)
    answer = client.delete(page, headers=shop.people.owner)

    async def told() -> list[str]:
        async with session_scope() as session:
            return list(await session.scalars(
                select(AuditEvent.target).where(AuditEvent.action == "app.remove").order_by(AuditEvent.created_at)
            ))

    if second == "goes too":
        assert answer.status_code == 204, answer.text
        assert asyncio.run(told()) == ["new", made["app"]]
    else:
        assert answer.status_code == 409
        assert asyncio.run(told()) == ["new"]
        left = client.get(page, headers=shop.people.owner).json()["services"]
        assert [s["name"] for s in left] == [made["app"]]


def test_a_project_that_cannot_start_leaves_nothing_behind(client, shop, monkeypatch):
    body = {"name": "Next", "repository": GIT, "branch": "main"}
    for change in ({"repository": "nonsense"}, {"branch": "a b"}, {"name": "  "}):
        assert client.post(API, headers=shop.people.owner, json={**body, **change}).status_code == 422
    asyncio.run(_allow(1))
    full = client.post(API, headers=shop.people.owner, json=body)
    assert (full.status_code, full.json()["detail"]) == (
        402, "Your plan allows 1 app. Remove one, or ask for a larger plan.",
    )
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    assert client.post(API, headers=shop.people.owner, json=body).status_code == 403
    assert [p["slug"] for p in client.get(API, headers=shop.people.owner).json()] == ["shop"]


def test_roles(client, shop):
    member = shop.people.member
    for method, path, body in (
        ("DELETE", "", None), ("PATCH", "/settings/general", {"name": "x"}),
        ("POST", "/apps", {"name": "x", "repository": GIT, "branch": "main"}),
    ):
        assert shop.call(method, path, body, who=member).status_code == 403, path
    new = {"name": "Mine", "repository": GIT, "branch": "main"}
    assert client.post(API, headers=member, json=new).status_code == 403
    assert shop.call("GET", who=member).status_code == 200
    assert shop.call("POST", "/deploy", {}, who=member).status_code == 201


def test_another_team_sees_nothing(client, shop):
    deployment = shop.made["deploymentId"]
    assert client.get(API, headers=shop.people.other).json() == []
    for method, path, body in (
        ("GET", "", None), ("DELETE", "", None), ("GET", "/deployments", None),
        ("GET", f"/deployments/{deployment}", None), ("POST", f"/deployments/{deployment}/cancel", None),
        ("POST", f"/deployments/{deployment}/rollback", None), ("POST", "/deploy", {}),
        ("POST", "/make-live", {"env": "x"}), ("GET", "/logs", None), ("GET", "/variables", None),
        ("PUT", "/variables", {"variables": []}), ("DELETE", "/variables/A", None),
        ("GET", "/settings/git", None), ("PATCH", "/settings/git", {"branch": "x"}),
        ("POST", "/apps", {"name": "x", "repository": GIT, "branch": "main"}),
    ):
        assert shop.call(method, path, body, who=shop.people.other).status_code == 404, (method, path)
        assert client.request(method, f"{API}/shop{path}", json=body).status_code == 401, (method, path)
    # The same project name of one's own doesn't open another team's deployment.
    made = client.post(API, headers=shop.people.other, json={"name": "Shop", "repository": GIT, "branch": "main"})
    assert made.status_code == 201
    assert shop.call("GET", f"/deployments/{deployment}", who=shop.people.other).status_code == 404


def test_old_rows_imports_databases_and_domains(client, shop):
    """What was there before this console."""
    long_ago = datetime.now(UTC) - timedelta(days=90)

    async def seed():
        team = await team_id("acme")
        async with session_scope() as session:
            session.add_all([
                TenantResource(tenant_id=team, provider="docker", resource_type="app", external_id="wiki", display_name="wiki"),
                Deployment(tenant_id=team, project="wiki", builder="import", status="ready", domain="wiki.example", created_at=long_ago, updated_at=long_ago),
                ManagedDatabase(tenant_id=team, name="data", engine="postgres", version="16", project="db-data"),
                Domain(tenant_id=team, project="wiki", hostname="www.wiki.example", status="verified"),
                Domain(tenant_id=team, project="wiki", hostname="later.wiki.example", status="pending"),
            ])
            await session.flush()
            await session.execute(update(Deployment).where(Deployment.project == "shop").values(created_at=long_ago, live_at=long_ago))

    asyncio.run(seed())
    listed = {p["slug"]: p for p in client.get(API, headers=shop.people.owner).json()}
    # The version that was live when the 30 days began is still part of them.
    assert [len(listed[s]["deployments"]) for s in ("shop", "wiki", "databases")] == [1, 1, 0]
    assert listed["wiki"]["address"] == "www.wiki.example"
    wiki = client.get(f"{API}/wiki", headers=shop.people.owner).json()
    assert wiki["services"][0]["origin"] == "imported"
    assert wiki["live"]["message"] is None and wiki["live"]["liveAt"] is not None
    refused = client.post(f"{API}/wiki/deploy", headers=shop.people.owner, json={})
    assert (refused.status_code, refused.json()["detail"]) == (409, "Deploying from Git isn't available for this app.")
    assert client.get(f"{API}/wiki/settings/git", headers=shop.people.owner).status_code == 404
    variable = {"variables": [{"key": "A", "value": "1"}]}
    assert client.put(f"{API}/wiki/variables", headers=shop.people.owner, json=variable).status_code == 409
    data = client.get(f"{API}/databases", headers=shop.people.owner).json()
    assert (data["mainApp"], data["services"][0]["detail"]) == (None, "Postgres 16")
    switch_off("databases", team="acme")
    assert client.get(f"{API}/databases", headers=shop.people.owner).json()["services"] == []
    # Switched off isn't gone.
    assert client.delete(f"{API}/databases", headers=shop.people.owner).json()["left"] == ["data"]


def test_cancel(client, shop):
    team = asyncio.run(team_id("acme"))

    async def waiting():
        async with session_scope() as session:
            row = Deployment(tenant_id=team, project="shop", git_url=GIT, status="queued")
            session.add(row)
            await session.flush()
            return row.id

    row = asyncio.run(waiting())
    assert shop.call("POST", "/deploy", {}).status_code == 409
    assert shop.call("POST", f"/deployments/{row}/cancel").json()["status"] == "cancelled"
    assert shop.call("POST", f"/deployments/{shop.made['deploymentId']}/cancel").status_code == 409

    async def status():
        async with session_scope() as session:
            return await session.scalar(select(Deployment.status).where(Deployment.id == row))

    assert asyncio.run(status()) == "cancelled"


def test_environment_has_its_id(client, shop):
    """New services are placed by it."""
    from app.models import Environment, WorkspaceProject

    async def ids():
        async with session_scope() as session:
            project = await session.scalar(select(WorkspaceProject).where(WorkspaceProject.slug == "shop"))
            return {e.slug: e.id for e in await session.scalars(select(Environment).where(Environment.project_id == project.id))}

    production = asyncio.run(ids())["production"]
    detail = shop.call("GET").json()
    assert detail["environment"]["id"] == production
    assert [e["id"] for e in detail["environments"]] == [production]


def test_database_service_has_its_id(client, shop):
    """A database's page is found by the database's own id, an app's by its name."""
    async def seed():
        async with session_scope() as session:
            db = ManagedDatabase(tenant_id=await team_id("acme"), name="data", engine="postgres", version="16", project="db-data")
            session.add(db)
            await session.flush()
            return db.id

    database_id = asyncio.run(seed())
    client.get(API, headers=shop.people.owner)  # files the database
    data = client.get(f"{API}/databases", headers=shop.people.owner).json()
    assert [(s["kind"], s["ref"]) for s in data["services"]] == [("database", database_id)]
    assert [s["ref"] for s in shop.call("GET").json()["services"]] == ["shop"]
