"""Deployments read a private repository with the key of their own team, and keys go with their apps."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import DeployKey, Deployment, Tenant
from app.models.deploy_key import IN_USE
from app.models.deployment import utc_now
from app.modules.deploys.service import DeploysService
from app.services import deploy_keys, secrets
from app.services.deploy_keys import DeployKeys, drop_unused
from app.services.deployment_history import remove_app_data
from tests.deploy_fakes import GIT, deployment, first_deploy, host, settled  # noqa: F401 (a fixture)
from tests.plugin_people import seed_people, team_id

BLOG = "github.com/example/blog"


@pytest.fixture
def teams(client, host):  # noqa: F811
    seed_people(client)
    return asyncio.run(team_id("acme")), asyncio.run(team_id("other"))


async def a_key(team: str, address: str = GIT, *, in_use: bool = True, age: timedelta = timedelta(0)) -> None:
    async with session_scope() as session:
        await DeployKeys(session, None).make(team, address)
        values = {"made_at": utc_now() - age, **({"state": IN_USE} if in_use else {})}
        made = (await DeployKeys(session, None).get(team, address)).repository
        await session.execute(
            update(DeployKey).where(DeployKey.tenant_id == team, DeployKey.repository == made).values(**values)
        )


async def keys() -> list[tuple[str, str]]:
    async with session_scope() as session:
        return [(row.tenant_id, row.repository) for row in await session.scalars(select(DeployKey))]


def test_a_deploy_gets_the_key_of_its_team(teams, host):  # noqa: F811
    acme, _ = teams

    async def go():
        await a_key(acme)
        row = await deployment(await first_deploy(acme))
        (built,) = host.built
        assert built.access.repository.key == BLOG and "OPENSSH PRIVATE KEY" in built.access.private_key
        assert row.status == "ready" and "PRIVATE KEY" not in row.log

    asyncio.run(go())


def test_a_later_deploy_and_a_preview_use_it_too(teams, host):  # noqa: F811
    acme, _ = teams

    async def go():
        await first_deploy(acme)
        assert host.built[-1].access is None
        await a_key(acme, "git@github.com:Example/Blog.git")
        service = DeploysService(None)
        await service.deploy_again(acme, "blog")
        await settled()
        assert host.built[-1].access.repository.key == BLOG
        await service.redeploy_for_tenant(acme, git_url=GIT, ref="main", project="blog", port=3000)
        await settled()
        assert host.built[-1].access.repository.key == BLOG
        await service.deploy_preview_for_tenant(acme, git_url=GIT, branch="next", project="blog", port=3000)
        await settled()
        assert (host.built[-1].project, host.built[-1].access.repository.key) == ("blog-git-next", BLOG)

    asyncio.run(go())


def test_another_team_deploying_the_same_repository_gets_none(teams, host):  # noqa: F811
    acme, other = teams

    async def go():
        await a_key(acme)
        await first_deploy(other, "theirs")
        assert host.built[-1].access is None

    asyncio.run(go())


def test_the_key_goes_before_the_panels_own_access(teams, host):  # noqa: F811
    acme, _ = teams

    async def go():
        async with session_scope() as session:
            await session.execute(update(Tenant).where(Tenant.id == acme).values(is_platform_scope=True))
        await first_deploy(acme, "open")
        assert (host.built[-1].access, host.built[-1].panel_access) == (None, True)
        await a_key(acme)
        await first_deploy(acme)
        assert host.built[-1].access is not None and host.built[-1].panel_access is False

    asyncio.run(go())


def test_a_key_that_waits_isnt_used(teams, host):  # noqa: F811
    acme, _ = teams

    async def go():
        await a_key(acme, in_use=False)
        await first_deploy(acme)
        assert host.built[-1].access is None

    asyncio.run(go())


def test_a_key_that_cant_be_read_fails_the_deploy_in_plain_words(teams, host, monkeypatch):  # noqa: F811
    acme, _ = teams

    async def go():
        await a_key(acme)
        monkeypatch.setattr(secrets, "decrypt", lambda token: "")
        row = await deployment(await first_deploy(acme))
        assert row.status == "error" and row.error == "The key can't be read any more. Make a new one."
        assert host.built == []

    asyncio.run(go())


def test_removing_the_last_app_of_a_repository_removes_its_key(teams, host):  # noqa: F811
    acme, other = teams

    async def go():
        await a_key(acme)
        await a_key(other)
        await a_key(acme, "git@github.com:example/else.git")
        await first_deploy(acme)
        async with session_scope() as session:
            session.add(Deployment(tenant_id=acme, project="blog-two", git_url="git@github.com:example/blog", ref="main"))
        async with session_scope() as session:
            await remove_app_data(session, acme, "blog")
        assert sorted(await keys()) == sorted([(acme, BLOG), (other, BLOG), (acme, "github.com/example/else")])
        async with session_scope() as session:
            await remove_app_data(session, acme, "blog-two")
        assert sorted(await keys()) == sorted([(other, BLOG), (acme, "github.com/example/else")])

    asyncio.run(go())


def test_a_key_that_nobody_used_for_seven_days_goes(teams, host):  # noqa: F811
    acme, other = teams

    async def go():
        await a_key(acme, age=timedelta(days=8))
        await a_key(acme, "git@github.com:example/new.git", in_use=False)
        async with session_scope() as session:
            await session.execute(
                update(DeployKey).where(DeployKey.repository == "github.com/example/new")
                .values(made_at=utc_now() - timedelta(days=6))
            )
        await a_key(other, age=timedelta(days=8))
        await first_deploy(other, "theirs")
        assert await drop_unused(utc_now()) == 1
        assert sorted(await keys()) == sorted([(acme, "github.com/example/new"), (other, BLOG)])

    asyncio.run(go())


def test_a_key_checked_lately_stays(teams):
    acme, _ = teams

    async def go():
        await a_key(acme, age=timedelta(days=30))
        async with session_scope() as session:
            await session.execute(update(DeployKey).values(checked_at=utc_now() - timedelta(days=2)))
        assert await drop_unused(utc_now()) == 0 and deploy_keys.UNUSED_DAYS == 7

    asyncio.run(go())
