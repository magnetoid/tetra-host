"""A team with two projects, Shop and Blog, each with an app and mail. A member is given one of them."""

import asyncio
from types import SimpleNamespace

from sqlalchemy import delete, select, update

from app.db import session_scope
from app.models import AdminUser, Deployment, ProjectAccess, TenantResource, WorkspaceProject
from app.models.tenant_resource import PROVIDER_MAILCOW, RESOURCE_TYPE_MAIL_DOMAIN
from tests.deploy_fakes import GIT
from tests.plugin_people import team_id
from tests.test_mail_limits import _plan

MEMBER = "member@acme.example"
SHOP_MAIL, BLOG_MAIL, NOWHERE = "shop.example", "blog.example", "nowhere.example"


def run(coroutine):
    return asyncio.run(coroutine)


def give(*, look=(), mail=(), email: str = MEMBER, team: str = "acme") -> None:
    """The person has these projects from now on, and nothing else."""

    async def go():
        async with session_scope() as session:
            person = await session.scalar(select(AdminUser).where(AdminUser.email == email))
            person.reach = "chosen"
            await session.execute(delete(ProjectAccess).where(ProjectAccess.person_id == person.id))
            projects = await session.scalars(
                select(WorkspaceProject).where(WorkspaceProject.tenant_id == await team_id(team))
            )
            session.add_all(
                ProjectAccess(
                    tenant_id=person.tenant_id, person_id=person.id, project_id=p.id,
                    project="look" if p.slug in look else "none", mail=p.slug in mail,
                )
                for p in projects.all() if p.slug in {*look, *mail}
            )

    run(go())


def two_projects(client, shop, mailcow) -> SimpleNamespace:
    """``shop`` is the fixture of ``test_console_projects``, ``mailcow`` the one of ``mail_fakes``."""
    from tests.test_console_projects import API, wait

    made = client.post(API, headers=shop.people.owner, json={"name": "Blog", "repository": GIT, "branch": "main"})
    assert made.status_code == 201, made.text
    blog = made.json()
    wait(client, shop.people.owner, "blog", blog["deploymentId"])

    async def go():
        async with session_scope() as session:
            team = await team_id("acme")
            ids = dict((await session.execute(
                select(WorkspaceProject.slug, WorkspaceProject.id).where(WorkspaceProject.tenant_id == team)
            )).all())
            for domain, project in ((SHOP_MAIL, "shop"), (BLOG_MAIL, "blog"), (NOWHERE, None)):
                session.add(TenantResource(
                    tenant_id=team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN,
                    external_id=domain, display_name=domain, project_id=ids.get(project),
                ))
            return ids

    ids = run(go())
    run(_plan("acme", mailboxes=25, storage_mb=25600))
    aliases, held = {}, {}
    from app.services.mailcow import MailcowAlias

    for number, domain in enumerate((SHOP_MAIL, BLOG_MAIL, NOWHERE), 1):
        mailcow.add_domain(domain)
        mailcow.add_mailbox(f"ann@{domain}")
        mailcow.aliases[number] = MailcowAlias(
            id=number, address=f"sales@{domain}", goto=f"ann@{domain}", domain=domain, active=True
        )
        aliases[domain], held[domain] = number, mailcow.hold(f"ann@{domain}")
    return SimpleNamespace(people=shop.people, shop=shop.made, blog=blog, ids=ids, aliases=aliases, held=held, mailcow=mailcow)


async def _still(deployment_id: str) -> None:
    async with session_scope() as session:
        await session.execute(
            update(Deployment).where(Deployment.id == deployment_id).values(status="building")
        )
