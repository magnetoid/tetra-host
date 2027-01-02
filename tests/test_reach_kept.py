"""What a person can reach, and who made a hook: what the database keeps of it."""

import asyncio

import sqlalchemy as sa
from sqlalchemy import select

from app.db import session_scope
from app.models import (
    AdminUser,
    DeployHook,
    Plan,
    ProjectAccess,
    Tenant,
    TenantInvite,
    TenantSSOConfig,
    WorkspaceProject,
)
from app.modules.workspaces.service import WorkspaceService
from tests.deploy_fakes import GIT, host  # noqa: F401
from tests.plugin_people import seed_people, team_id
from tests.test_console_projects import shop  # noqa: F401


def test_everybody_keeps_everything_after_the_update(tmp_path):
    from alembic import command
    from tests.test_alembic import _alembic_config

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    config = _alembic_config()

    def go(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    def columns(table):
        return {c["name"] for c in sa.inspect(engine).get_columns(table)}

    for model in (Plan, Tenant, AdminUser, WorkspaceProject, TenantInvite, DeployHook, TenantSSOConfig):
        model.__table__.create(engine, checkfirst=True)
    go(command.stamp, "0040_people_reach")
    ProjectAccess.__table__.create(engine)
    go(command.downgrade, "0035_popular_repos")
    assert not {"reach", "looks_after_mail"} & columns("admin_users")
    assert "project_access" not in sa.inspect(engine).get_table_names()
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO admin_users (id, tenant_id, email, full_name, password_hash, is_active, role, created_at, updated_at) "
            "VALUES ('p1', 't', 'member@acme.example', 'M', 'x', 1, 'member', '2026-12-01', '2026-12-01')"
        ))
        connection.execute(sa.text(
            "INSERT INTO tenant_sso_configs (id, tenant_id, provider_label, issuer, client_id, client_secret_enc, allowed_domains, default_role, enabled, created_at, updated_at) "
            "VALUES ('s1', 't', '', '', '', '', '', 'member', 1, '2026-12-01', '2026-12-01')"
        ))
    go(command.upgrade, "0040_people_reach")
    with engine.connect() as connection:
        assert connection.execute(select(AdminUser.reach, AdminUser.looks_after_mail)).one() == ("all", False)
        assert connection.scalar(select(TenantSSOConfig.new_people_reach)) == "all"
    assert "project_access" in sa.inspect(engine).get_table_names()
    go(command.upgrade, "0040_people_reach")


def test_who_sets_up_single_sign_on_now_gives_new_people_nothing(client):
    seed_people(client)

    async def made():
        async with session_scope() as session:
            config = TenantSSOConfig(tenant_id=await team_id("acme"))
            session.add(config)
            await session.flush()
            return config.new_people_reach

    assert asyncio.run(made()) == "chosen"


def test_access_goes_with_the_project(client):
    seed_people(client)

    async def go():
        team = await team_id("acme")
        async with session_scope() as session:
            member = await session.scalar(select(AdminUser).where(AdminUser.email == "member@acme.example"))
            projects = [WorkspaceProject(tenant_id=team, slug=slug, name=slug) for slug in ("one", "two")]
            session.add_all(projects)
            await session.flush()
            session.add_all(
                ProjectAccess(tenant_id=team, person_id=member.id, project_id=p.id, project="look") for p in projects
            )
        async with session_scope() as session:
            one = await session.scalar(select(WorkspaceProject).where(WorkspaceProject.slug == "one"))
            await WorkspaceService(session).delete_project(one, actor="owner@acme.example")
        async with session_scope() as session:
            return (await session.scalars(
                select(WorkspaceProject.slug).join(ProjectAccess, ProjectAccess.project_id == WorkspaceProject.id)
            )).all(), len((await session.scalars(select(ProjectAccess))).all())

    assert asyncio.run(go()) == (["two"], 1)


def test_a_hook_remembers_who_made_it(client, shop):  # noqa: F811
    async def makers():
        async with session_scope() as session:
            return (await session.scalars(
                select(AdminUser.email).join(DeployHook, DeployHook.created_by == AdminUser.id).order_by(AdminUser.email)
            )).all()

    made = shop.call_api("POST", "/deploy-hooks", {"project": "blog", "git_url": GIT, "ref": "main"}, who=shop.people.member)
    assert made.status_code == 200, made.text
    assert asyncio.run(makers()) == ["member@acme.example"]
    on = shop.call("POST", "/settings/git/pushes", {"previews": False}, app=shop.made.get("app"))
    assert on.status_code in (200, 201), on.text
    assert asyncio.run(makers()) == ["member@acme.example", "owner@acme.example"]
