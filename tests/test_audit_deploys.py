"""Deployments, variables and settings of an app leave one event each, the same one whether they were
changed on a page of the console, through the API and the CLI, or by an AI app."""

import asyncio

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AuditEvent, Deployment, PreviewEnv
from app.modules.deploys.service import DeploysService
from tests.deploy_fakes import FIRST, GIT, SECOND, host, settled  # noqa: F401
from tests.plugin_people import team_id
from tests.test_ai_apps import call as ask_ai
from tests.test_ai_apps import connect
from tests.test_console_projects import shop, wait  # noqa: F401


@pytest.fixture
def ways(client, shop):  # noqa: F811
    """The shop, with an AI app of its owner, and what was written down since the last look."""
    shop.key = connect(client, shop.people.owner, "Claude", changes=True)["secret"]
    seen: set[str] = set()

    def events() -> list[tuple]:
        async def read():
            async with session_scope() as session:
                rows = list(await session.scalars(select(AuditEvent).order_by(AuditEvent.created_at)))
                new = [row for row in rows if row.id not in seen]
                seen.update(row.id for row in new)
                return [(e.action, e.target, e.details, e.through) for e in new if e.actor_email == "owner@acme.example"]

        return asyncio.run(read())

    def ai(tool, **arguments):
        worked, said = ask_ai(client, shop.key, tool, confirm=True, **arguments)
        assert worked, said

    def api(method, path, body=None):
        answer = shop.call_api(method, path, body)
        assert answer.status_code < 300, answer.text
        return answer.json()

    def page(method, path, body=None, **params):
        answer = shop.call(method, path, body, **params)
        assert answer.status_code < 300, answer.text
        return answer.json() if answer.content else None

    def ended():
        """Every deployment that was asked for has ended."""
        for d in client.get("/api/v1/deploys", headers=shop.people.owner).json():
            for _ in range(300):
                if client.get(f"/api/v1/deploys/{d['id']}", headers=shop.people.owner).json()["status"] in (
                    "ready", "error", "cancelled"
                ):
                    break
            else:
                raise AssertionError(d)

    shop.events, shop.ai, shop.api, shop.page, shop.ended = events, ai, api, page, ended
    return shop


def test_a_first_deployment(ways):
    started = [e for e in ways.events() if e[0].startswith("deploy.")]
    assert started == [("deploy.start", "shop", f"{GIT}, main", "")]
    ways.api("POST", "/deploys/git", {"git_url": GIT, "ref": "main", "name": "two"})
    ways.ai("deploy_git", git_url=GIT, name="three")
    assert ways.events() == [
        ("deploy.start", "two", f"{GIT}, main", ""), ("deploy.start", "three", f"{GIT}, main", "Claude"),
    ]


def test_deploying_again_and_rolling_back(ways):
    ways.host.next = SECOND
    ways.events()
    ways.page("POST", "/deploy", {"env": "production", "app": "shop"})
    ways.ended()
    ways.api("POST", "/deploys/shop/redeploy", {})
    ways.ended()
    ways.ai("redeploy_app", project="shop", commit=FIRST)
    ways.ended()
    assert ways.events() == [
        ("deploy.again", "shop", "main", ""), ("deploy.again", "shop", "main", ""),
        ("deploy.again", "shop", f"main, {FIRST[:7]}", "Claude"),
    ]
    rows = ways.page("GET", "/deployments")
    other = next(d["id"] for d in rows if d["commit"] == SECOND)
    first = ways.made["deploymentId"]
    ways.page("POST", f"/deployments/{other}/rollback")
    ways.ended()
    ways.api("POST", f"/deploys/{first}/rollback")
    ways.ended()
    ways.ai("rollback_deployment", deployment_id=other)
    ways.ended()  # The work in the background writes nothing more.
    assert ways.events() == [
        ("deploy.rollback", "shop", SECOND[:7], ""), ("deploy.rollback", "shop", FIRST[:7], ""),
        ("deploy.rollback", "shop", SECOND[:7], "Claude"),
    ]


def test_cancelling(ways):
    def running() -> str:
        ways.host.gate = asyncio.Event()
        return ways.page("POST", "/deploy", {})["id"]

    ways.events()
    ways.page("POST", f"/deployments/{running()}/cancel")
    ways.api("POST", f"/deploys/{running()}/cancel")
    ways.ai("cancel_deployment", deployment_id=running())
    cancelled = [e for e in ways.events() if e[0] == "deploy.cancel"]
    assert cancelled == [
        ("deploy.cancel", "shop", "main", ""), ("deploy.cancel", "shop", "main", ""),
        ("deploy.cancel", "shop", "main", "Claude"),
    ]


def test_previews(client, ways):
    team = asyncio.run(team_id("acme"))
    ways.host.next = SECOND

    async def three():
        for branch in ("one", "two", "three"):
            await DeploysService(None).deploy_preview_for_tenant(
                team, git_url=GIT, branch=branch, project="shop", port=3000
            )
            await settled()
        async with session_scope() as session:
            return {p.branch: p.id for p in await session.scalars(select(PreviewEnv))}

    ids = asyncio.run(three())
    assert not [e for e in ways.events() if "git-one" in e[1]]  # Nobody of the team did that.
    ways.page("POST", "/make-live", {"env": "preview-one"})
    ways.ended()
    ways.page("POST", "/deploy", {"env": "preview-one"})
    ways.ended()
    ways.api("DELETE", f"/previews/{ids['one']}")
    ways.ai("teardown_preview", preview_id=ids["two"])
    assert ways.events() == [
        ("deploy.make_live", "shop", f"one, {SECOND[:7]}", ""), ("deploy.again", "shop-git-one", "one", ""),
        ("preview.delete", "shop-git-one", "", ""), ("preview.delete", "shop-git-two", "", "Claude"),
    ]
    # On its page the preview is an environment, and says so once.
    ways.page("DELETE", "/environments/preview-three")
    assert [e[0] for e in ways.events()] == ["environment.delete"]


def test_variables(ways):
    ways.events()
    ways.page("PUT", "/variables", {"variables": [
        {"key": "A", "value": "hush-1", "secret": True}, {"key": "B", "value": "2", "secret": False},
    ]})
    ways.api("POST", "/deploys/shop/env", {"key": "A", "value": "hush-2", "is_secret": True})
    ways.ai("set_env_var", project="shop", key="A", value="hush-3", is_secret=True)
    ways.page("DELETE", "/variables/A")
    ways.api("DELETE", "/deploys/shop/env/B")
    assert ways.events() == [
        ("app.variables.set", "shop", "A, B", ""), ("app.variables.set", "shop", "A", ""),
        ("app.variables.set", "shop", "A", "Claude"),
        ("app.variables.remove", "shop", "A", ""), ("app.variables.remove", "shop", "B", ""),
    ]


def test_what_was_saved_as_it_was_is_no_change(ways):
    same = {"variables": [{"key": "A", "value": "1", "secret": False}]}
    ways.page("PUT", "/variables", same)
    ways.page("PATCH", "/settings/build", {"folder": "web"})
    ways.events()
    ways.page("PUT", "/variables", same)
    ways.api("POST", "/deploys/shop/env", {"key": "A", "value": "1"})
    ways.page("PATCH", "/settings/build", {"folder": "web"})
    assert ways.events() == []
    ways.page("PUT", "/variables", {"variables": [*same["variables"], {"key": "B", "value": "1", "secret": False}]})
    ways.api("POST", "/deploys/shop/env", {"key": "A", "value": "1", "is_secret": True})
    assert ways.events() == [("app.variables.set", "shop", "B", ""), ("app.variables.set", "shop", "A", "")]


def test_settings_and_pushes(ways):
    ways.events()
    ways.page("PATCH", "/settings/build", {"folder": "web", "build": "make"})
    ways.api("PATCH", "/deploys/shop/settings", {"folder": "app", "branch": "main"})
    ways.page("POST", "/settings/git/pushes", {"previews": True})
    ways.page("DELETE", "/settings/git/pushes")
    hook = ways.api("POST", "/deploy-hooks", {"project": "shop", "git_url": GIT})
    ways.api("DELETE", f"/deploy-hooks/{hook['id']}")
    assert ways.events() == [
        ("app.settings", "shop", "build_command, folder", ""), ("app.settings", "shop", "folder", ""),
        ("app.pushes.on", "shop", "previews", ""), ("app.pushes.off", "shop", "", ""),
        ("deploy_hook.create", "shop", "main", ""), ("deploy_hook.delete", "shop", "main", ""),
    ]


def test_what_is_refused_leaves_nothing(ways):
    ways.host.gate = asyncio.Event()
    going = ways.page("POST", "/deploy", {})
    ways.events()
    assert ways.call("POST", "/deploy", {}).status_code == 409
    assert ways.call_api("POST", "/deploys/shop/redeploy", {}).status_code == 409
    assert ways.call_api("POST", f"/deploys/{going['id']}/rollback").status_code == 409
    assert ways.call_api("POST", f"/deploys/{ways.made['deploymentId']}/cancel").status_code == 409
    assert ways.events() == []
    ways.page("POST", f"/deployments/{going['id']}/cancel")
    ways.host.gate = None
    for name in ("two", "three"):
        ways.api("POST", "/deploys/git", {"git_url": GIT, "name": name})
    ways.events()
    full = ways.call_api("POST", "/deploys/git", {"git_url": GIT, "name": "four"})
    assert full.status_code == 402, full.text
    assert ways.events() == []


def test_a_password_in_a_git_address_is_left_out(ways):
    ways.events()
    ways.api("POST", "/deploys/git", {"git_url": "https://user:hush@git.example/x", "name": "two"})
    assert ways.events() == [("deploy.start", "two", "https://git.example/x, main", "")]


def test_a_project_shows_its_deployments(client, ways):
    ways.api("POST", "/deploys/git", {"git_url": GIT, "name": "two"})
    shown = client.get("/api/v1/console/activity", headers=ways.people.member, params={"project": "shop"}).json()
    assert [(e["action"], e["target"]) for e in shown["events"] if e["action"].startswith("deploy.")] == [
        ("deploy.start", "shop")
    ]


def test_a_push_is_nobodys_change(ways):
    ways.events()
    team = asyncio.run(team_id("acme"))

    async def push():
        await DeploysService(None).redeploy_for_tenant(team, git_url=GIT, ref="main", project="shop", port=3000)
        await settled()
        async with session_scope() as session:
            return len(list(await session.scalars(select(Deployment.id))))

    assert asyncio.run(push()) == 2
    assert ways.events() == []


def test_a_projects_name_and_main_app(ways):
    ways.api("POST", "/deploys/git", {"git_url": GIT, "name": "two"})
    added = ways.page("POST", "/apps", {"name": "Second", "repository": GIT, "branch": "main"})["app"]
    ways.ended()
    ways.events()
    for body in ({"name": "Shop"}, {"mainApp": "shop"}):
        ways.page("PATCH", "/settings/general", body)
    assert ways.events() == []  # As it was.
    ways.page("PATCH", "/settings/general", {"name": "Store", "mainApp": added})
    assert [(e[0], e[2]) for e in ways.events()] == [("project.rename", "Store"), ("project.main_app", added)]


def test_a_new_project_that_is_refused_leaves_nothing(client, ways):
    for name in ("two", "three"):
        ways.api("POST", "/deploys/git", {"git_url": GIT, "name": name})
    ways.events()
    body = {"name": "Fourth", "repository": GIT, "branch": "main"}
    assert client.post("/api/v1/console/projects", headers=ways.people.owner, json=body).status_code == 402
    assert ways.events() == []


def test_a_key_in_a_git_address_is_left_out(ways):
    ways.events()
    ways.api("POST", "/deploys/git", {"git_url": "https://git.example/x?private_token=hush", "name": "two"})
    assert ways.events() == [("deploy.start", "two", "https://git.example/x, main", "")]
