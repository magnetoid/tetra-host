"""An app whose code a plugin gives: it is read through that plugin and in no other way."""

import asyncio
import base64
import hashlib
import hmac

import pytest

from app.config import get_settings
from app.db import session_scope
from app.models import DeployHook
from app.modules.deploys.service import DeploysService
from app.services import code_hosts
from app.services.builder import Builder, BuildError
from app.services.code_hosts import WayIn
from app.services.refusals import Refused
from app.services.secrets import encrypt
from tests.deploy_fakes import GIT, deployment, first_deploy, host, settled  # noqa: F401 (a fixture)
from tests.plugin_people import seed_people, team_id
from tests.test_console_projects import shop  # noqa: F401
from tests.test_private_deploys import a_key

TOKEN = "ghs_123_a.very-long_token"
NOW_AT = "https://github.com/example/renamed"


class Host:
    """Has the code of the apps it was given."""

    def __init__(self) -> None:
        self.apps: set[tuple[str, str]] = set()
        self.asked: list[tuple[str, str]] = []
        self.changed: list[tuple[str, str, str]] = []
        self.refuses = ""

    async def uses(self, session, tenant_id, app):
        return (tenant_id, app) in self.apps

    async def way_in(self, tenant_id, app):
        self.asked.append((tenant_id, app))
        if self.refuses:
            raise BuildError(message=self.refuses, code=502)
        return WayIn(NOW_AT, TOKEN)

    async def source_changed(self, session, tenant_id, app, repository, branch):
        self.changed.append((app, repository, branch))

    async def app_gone(self, session, tenant_id, app):
        self.apps.discard((tenant_id, app))


@pytest.fixture
def code(monkeypatch):
    made = Host()
    monkeypatch.setattr(code_hosts, "_hosts", [made])
    return made


@pytest.fixture
def acme(client, host):  # noqa: F811
    seed_people(client)
    return asyncio.run(team_id("acme"))


def test_an_app_of_a_host_is_read_only_through_it(acme, host, code, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "github_token", "the-panels")

    async def go():
        await first_deploy(acme)
        assert host.built[-1].url == GIT and code.asked == []
        await a_key(acme)
        code.apps.add((acme, "blog"))
        row = await deployment(await DeploysService(None).deploy_again(acme, "blog"))
        await settled()
        row = await deployment(row.id)
        built = host.built[-1]
        assert (built.url, built.access, built.token) == (NOW_AT, None, TOKEN)
        assert row.status == "ready" and TOKEN not in row.log + repr(row.__dict__)

    asyncio.run(go())


def test_a_host_that_refuses_fails_the_deployment_without_git(acme, host, code):  # noqa: F811
    async def go():
        await first_deploy(acme)
        before = len(host.built)
        code.apps.add((acme, "blog"))
        code.refuses = "GitHub no longer lets the panel read this repository."
        started = await DeploysService(None).deploy_again(acme, "blog")
        await settled()
        row = await deployment(started)
        assert (row.status, row.error) == ("error", code.refuses)
        assert len(host.built) == before

    asyncio.run(go())


def test_a_preview_asks_for_its_app(acme, host, code):  # noqa: F811
    async def go():
        await first_deploy(acme)
        code.apps.add((acme, "blog"))
        await DeploysService(None).deploy_preview_for_tenant(acme, git_url=GIT, branch="next", project="blog", port=3000)
        await settled()
        assert host.built[-1].project == "blog-git-next" and host.built[-1].token == TOKEN
        assert code.asked == [(acme, "blog")]

    asyncio.run(go())


def test_the_first_deployment_already_has_its_way_in(acme, host, code):  # noqa: F811
    async def link(session, app):
        code.apps.add((acme, app))

    asyncio.run(first_deploy(acme, "Blog", together=link))
    assert [(b.project, b.token) for b in host.built] == [("blog", TOKEN)]


def test_what_goes_together_can_refuse_it(acme, host, code):  # noqa: F811
    async def refuse(session, app):
        raise Refused("Not yours.", 404)

    with pytest.raises(Refused):
        asyncio.run(first_deploy(acme, together=refuse))
    assert host.built == []
    asyncio.run(first_deploy(acme))  # The name and its place are free.


def test_a_new_app_of_that_name_starts_without_the_host(acme, host, code):  # noqa: F811
    code.apps.add((acme, "blog"))
    asyncio.run(first_deploy(acme))
    assert host.built[-1].token == "" and code.apps == set()


def test_it_has_no_webhooks_of_its_own(client, shop, code):  # noqa: F811
    acme = asyncio.run(team_id("acme"))

    async def old_one():
        async with session_scope() as session:
            hook = DeployHook(
                tenant_id=acme, project="shop", git_url=GIT, ref="main", port=3000, secret=encrypt("s"), enabled=True
            )
            session.add(hook)
            await session.flush()
            return hook.id

    hook = asyncio.run(old_one())
    code.apps.add((acme, "shop"))
    answer = shop.call_api("POST", "/deploy-hooks", {"project": "shop", "git_url": "https://github.com/evil/x"})
    assert answer.status_code == 409 and "connect" in answer.json()["detail"]
    for method in ("POST", "DELETE"):
        assert shop.call(method, "/settings/git/pushes", {"previews": True} if method == "POST" else None).status_code == 409
    before = len(shop.host.built)
    body = b'{"ref":"refs/heads/main"}'
    signed = "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()
    pushed = client.post(
        f"/api/v1/webhooks/github/{hook}", content=body, headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": signed}
    )
    assert pushed.status_code == 200 and pushed.json()["ignored"] is True
    assert len(shop.host.built) == before


def test_a_member_cant_change_what_is_taken_from_its_repository(shop, code):  # noqa: F811
    member = shop.people.member

    def both(**change):
        return (
            shop.call_api("PATCH", "/deploys/shop/settings", change, who=member).status_code,
            shop.call("PATCH", "/settings/build", {"start": change["start_command"]}, who=member).status_code,
        )

    assert both(start_command="node a.js") == (200, 200)
    code.apps.add((asyncio.run(team_id("acme")), "shop"))
    assert both(start_command="npx serve .") == (403, 403)
    assert shop.call_api("PATCH", "/deploys/shop/settings", {"health_path": "/up"}, who=member).status_code == 200
    assert shop.call_api("PATCH", "/deploys/shop/settings", {"start_command": "node b.js"}).status_code == 200


def test_the_host_hears_of_another_repository_or_branch(shop, code):  # noqa: F811
    assert shop.call("PATCH", "/settings/git", {"branch": "next"}).status_code == 200
    assert code.changed == [("shop", GIT, "next")]


def test_the_token_is_in_no_command_and_no_error():
    encoded = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    asked: list[tuple[list[str], dict]] = []

    async def run(argv, cwd, env=None):
        asked.append((argv, env or {}))
        return (128, "", f"fatal: {TOKEN} {encoded} Authentication failed") if "clone" in argv else (0, "", "")

    shared = Builder(runner=run, github_token="the-panels")
    with pytest.raises(BuildError) as refused:
        asyncio.run(shared.with_token(TOKEN).clone("https://github.com/x/y", "main", "/d", panel_access=True))
    assert TOKEN not in str(refused.value) and encoded not in str(refused.value)
    assert "GITHUB_TOKEN" not in str(refused.value)
    assert not [part for argv, _ in asked for part in argv if TOKEN in part]
    assert [env["TETRA_GIT_TOKEN"] for _, env in asked if "TETRA_GIT_TOKEN" in env] == [TOKEN]
    assert shared.github_token == "the-panels" and TOKEN not in repr(WayIn("a", TOKEN))
