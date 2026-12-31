"""Only the platform's own team deploys with the panel's access to GitHub."""

import asyncio

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Tenant
from app.modules.deploys.service import DeploysService
from tests.deploy_fakes import GIT, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id


async def _platform_team() -> str:
    async with session_scope() as session:
        return str(await session.scalar(select(Tenant.id).where(Tenant.is_platform_scope.is_(True))))


async def _every_way(team: str | None) -> None:
    """First deployment, deploying again, a push, a preview."""
    await first_deploy(team)
    service = DeploysService(None)
    await service.deploy_again(team, "blog")
    await settled()
    await service.redeploy_for_tenant(team, git_url=GIT, ref="main", project="blog", port=3000)
    await settled()
    await service.deploy_preview_for_tenant(team, git_url=GIT, branch="idea", project="blog", port=3000)
    await settled()


def test_the_platform_team_has_it(client, host):  # noqa: F811
    async def run():
        await _every_way(await _platform_team())

    asyncio.run(run())
    assert [build.panel_access for build in host.built] == [True] * 4


# PostgreSQL holds no app without a team.
@pytest.mark.parametrize("team", ["acme", pytest.param(None, marks=pytest.mark.needs_sqlite)])
def test_nobody_else_has_it(client, host, team):  # noqa: F811
    seed_people(client)

    async def run():
        await _every_way(await team_id(team) if team else None)

    asyncio.run(run())
    assert [build.panel_access for build in host.built] == [False] * 4


def test_not_even_when_a_platform_admin_starts_it(client, host):  # noqa: F811
    """What counts is whose app it is: its team reads what is built."""
    seed_people(client)
    asyncio.run(_started_by_admin())
    assert [build.panel_access for build in host.built] == [False]


async def _started_by_admin() -> None:
    await first_deploy(await team_id("acme"), started_by="admin@example.com")
