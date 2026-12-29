"""Only an app that came from Git may be deployed from Git.

A Git deploy replaces the whole stack with one container without volumes, so running it on an
imported or template app would cut that app off from its data.
"""

import asyncio
import json

import pytest

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, TenantResource
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.deploys.service import DeploysService
from app.modules.deploys.work import DeploymentWork
from app.services.app_origin import app_origin
from app.services.docker_engine import DockerEngineError
from app.services.github_webhook import sign
from tests.plugin_people import seed_people, team_id

GIT = "https://github.com/example/blog.git"
REASON = "Deploying from Git isn't available for this app."


async def _app(tenant_id: str, name: str, builder: str, *, git_url: str = "") -> str:
    async with session_scope() as session:
        session.add(
            TenantResource(
                tenant_id=tenant_id, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id=name, display_name=name,
            )
        )
        deployment = Deployment(
            tenant_id=tenant_id, project=name, status="ready", builder=builder, git_url=git_url,
            image=f"image-{name}", port=3000,
        )
        session.add(deployment)
        await session.flush()
        return deployment.id


@pytest.fixture
def started(monkeypatch):
    """Provider actions are on; what would be deployed is only written down."""
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    runs: list[str] = []

    async def run(self, deployment_id, tenant_id, **kwargs):
        runs.append(kwargs["project"])

    monkeypatch.setattr(DeploymentWork, "deploy", run)
    monkeypatch.setattr(DeploymentWork, "roll_back", run)
    return runs


def test_origin_of_an_app(client):
    async def go():
        seeded = await team_id("acme")
        await _app(seeded, "blog", "nixpacks", git_url=GIT)
        await _app(seeded, "journal", "import")
        await _app(seeded, "wiki", "app")
        async with session_scope() as session:
            assert await app_origin(session, seeded, "blog") == "git"
            assert await app_origin(session, seeded, "journal") == "imported"
            assert await app_origin(session, seeded, "wiki") == "template"
            assert await app_origin(session, seeded, "nothing") is None
            # Another team's app is not known.
            assert await app_origin(session, await team_id("other"), "blog") is None

    seed_people(client)
    asyncio.run(go())


@pytest.mark.parametrize("builder", ["import", "app"])
def test_every_way_in_is_refused(client, started, builder):
    people = seed_people(client)

    async def go():
        tenant_id = await team_id("acme")
        deployment_id = await _app(tenant_id, "journal", builder)
        service = DeploysService(None)
        ways = [
            service.redeploy_for_tenant(tenant_id, git_url=GIT, ref="main", project="journal", port=3000),
            service.rollback_for_tenant(tenant_id, deployment_id),
            service.deploy_preview_for_tenant(
                tenant_id, git_url=GIT, branch="try", project="journal", port=3000
            ),
        ]
        for way in ways:
            with pytest.raises(DockerEngineError) as refused:
                await way
            assert (refused.value.code, refused.value.message) == (409, REASON)

    asyncio.run(go())
    hook = client.post(
        "/api/v1/deploy-hooks", headers=people.owner, json={"project": "journal", "git_url": GIT}
    )
    assert (hook.status_code, hook.json()["detail"]) == (409, REASON)
    assert started == []


def test_a_hook_made_before_this_rule_is_refused_too(client, started):
    people = seed_people(client)
    hook = client.post(
        "/api/v1/deploy-hooks", headers=people.owner, json={"project": "journal", "git_url": GIT}
    ).json()

    async def imported():
        await _app(await team_id("acme"), "journal", "import")

    asyncio.run(imported())
    for branch in ("main", "try"):
        body = json.dumps({"ref": f"refs/heads/{branch}"}).encode()
        answer = client.post(
            f"/api/v1/webhooks/github/{hook['id']}", content=body,
            headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": sign(hook["secret"], body)},
        )
        assert answer.status_code == 409, answer.text
    assert started == []


def test_an_app_of_unknown_origin_is_refused(client, started):
    seed_people(client)

    async def go():
        tenant_id = await team_id("acme")
        async with session_scope() as session:
            session.add(
                TenantResource(
                    tenant_id=tenant_id, provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP, external_id="legacy", display_name="legacy",
                )
            )
        with pytest.raises(DockerEngineError) as refused:
            await DeploysService(None).redeploy_for_tenant(
                tenant_id, git_url=GIT, ref="main", project="legacy", port=3000
            )
        assert refused.value.code == 409

    asyncio.run(go())
    assert started == []


def test_a_git_app_still_deploys(client, started):
    seed_people(client)

    async def go():
        tenant_id = await team_id("acme")
        deployment_id = await _app(tenant_id, "blog", "nixpacks", git_url=GIT)
        service = DeploysService(None)
        await service.redeploy_for_tenant(tenant_id, git_url=GIT, ref="main", project="blog", port=3000)
        await service.rollback_for_tenant(tenant_id, deployment_id)
        await asyncio.sleep(0)

    asyncio.run(go())
    assert started == ["blog", "blog"]
