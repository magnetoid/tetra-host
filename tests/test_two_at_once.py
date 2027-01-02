"""Of two who want the same thing at the same moment, one gets it and the other an answer in words.

SQLite lets one write at a time, which hid most of this. So these run on PostgreSQL.
"""

import asyncio
import json
import time
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import func, select
from two import at_once

from app.config import get_settings
from app.db import close_db, session_scope
from app.models import (
    AdminUser,
    Domain,
    Environment,
    ManagedDatabase,
    MapPlace,
    Plan,
    Tenant,
    TenantInvite,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.billing import CreditTransaction, TenantCredit
from app.models.job import JobRun, ScheduledJob
from app.models.tenant_resource import (
    PROVIDER_DOCKER,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_APP,
    RESOURCE_TYPE_MAILBOX,
)
from app.modules.auth.service import AuthService
from app.modules.billing.credits import CreditService
from app.modules.databases.service import DatabasesService
from app.modules.domains.service import DomainsService
from app.modules.mail.service import MailService
from app.modules.team.service import LAST_OWNER, TeamError, TeamService
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services import totp
from app.services.docker_engine import DockerEngineError
from app.services.quota import QuotaExceeded, QuotaService
from app.services.scheduler import run_due_jobs
from app.services.stack_names import taken

on_postgres = pytest.mark.needs_postgres


def run(work):
    async def go():
        try:
            return await work()
        finally:
            await close_db()

    return asyncio.run(go())


async def teams(max_apps: int = 5) -> None:
    async with session_scope() as session:
        session.add(Plan(id="p1", key="p1", name="P", max_apps=max_apps))
        await session.flush()
        for team in ("t1", "t2"):
            session.add(Tenant(id=team, name=team, slug=team, plan_id="p1"))


async def a_project() -> str:
    """The project `shop` of the first team. Answers its environment."""
    async with session_scope() as session:
        await WorkspaceService(session).create_project("t1", name="Shop", slug="shop", actor="x")
        return await session.scalar(select(Environment.id))


async def count(model) -> int:
    async with session_scope() as session:
        return await session.scalar(select(func.count()).select_from(model))


def told(answers) -> list[tuple[str, int]]:
    """What those who didn't get it were told. Anything but a refusal in words is an error of ours."""
    refused = [a for a in answers if isinstance(a, BaseException)]
    for problem in refused:
        if not isinstance(problem, (WorkspaceError, DockerEngineError, TeamError)):
            raise problem
    return [(p.message, getattr(p, "status_code", None) or p.code) for p in refused]


# ── Names and places ─────────────────────────────────────────────


@on_postgres
def test_one_project_name_for_two():
    async def work():
        await teams()

        async def make(session):
            await WorkspaceService(session).create_project("t1", name="Shop", slug=None, actor="x")

        return await at_once(make, make), await count(WorkspaceProject), await count(Environment)

    answers, projects, environments = run(work)
    assert told(answers) == [("A project named 'shop' already exists.", 409)]
    assert (projects, environments) == (1, 1)


@on_postgres
def test_one_environment_name_for_two():
    async def work():
        await teams()
        await a_project()

        async def make(session):
            service = WorkspaceService(session)
            project = await service.get_project("t1", "shop")
            await service.create_environment(project, name="Staging", kind="staging", slug=None, actor="x")

        return await at_once(make, make), await count(Environment)

    answers, environments = run(work)
    assert told(answers) == [("An environment named 'staging' already exists.", 409)]
    assert environments == 2


@on_postgres
@pytest.mark.parametrize("deletes_first", [True, False])
def test_a_project_isnt_deleted_under_an_app_that_arrives(deletes_first):
    async def work():
        await teams()
        environment = await a_project()

        async def goes(session):
            service = WorkspaceService(session)
            await service.delete_project(await service.get_project("t1", "shop"), actor="x")

        async def arrives(session):
            service = WorkspaceService(session)
            env = await service.require_environment("t1", environment)
            session.add(TenantResource(
                tenant_id="t1", provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id="blog", display_name="blog",
            ))
            await service.place(env, "blog", kind="app", name="blog")

        answers = await at_once(*((goes, arrives) if deletes_first else (arrives, goes)))
        return answers, await count(WorkspaceProject), await count(WorkspaceApp), await count(TenantResource)

    answers, projects, placed, apps = run(work)
    assert (told(answers), projects, placed, apps) in (
        ([("Move or remove the project's apps before deleting it.", 409)], 1, 1, 1),
        ([("Environment not found.", 404)], 0, 0, 0),
    )


@on_postgres
@pytest.mark.parametrize("deletes_first", [True, False])
def test_an_environment_isnt_deleted_under_an_app_that_moves_in(deletes_first):
    async def work():
        await teams()
        production = await a_project()
        async with session_scope() as session:
            service = WorkspaceService(session)
            app = await service.place(
                await service.require_environment("t1", production), "blog", kind="app", name="blog"
            )
            staging = await service.create_environment(
                await service.get_project("t1", "shop"), name="Staging", kind="staging", slug=None, actor="x"
            )
            app_id, staging_id = app.id, staging.id

        async def goes(session):
            service = WorkspaceService(session)
            await service.delete_environment(await service.require_environment("t1", staging_id), actor="x")

        async def moves(session):
            await WorkspaceService(session).move_app("t1", app_id, environment_id=staging_id, actor="x")

        answers = await at_once(*((goes, moves) if deletes_first else (moves, goes)))
        return answers, await count(Environment), await count(WorkspaceApp)

    answers, environments, placed = run(work)
    assert (told(answers), environments, placed) in (
        ([("Move the environment's apps before deleting it.", 409)], 2, 1),
        ([("Environment not found.", 404)], 1, 1),
    )


def test_a_project_goes_with_its_environments():
    """PostgreSQL refuses to delete a project before what is in it."""
    async def work():
        await teams()
        production = await a_project()
        async with session_scope() as session:
            service = WorkspaceService(session)
            project = await service.get_project("t1", "shop")
            await service.create_environment(project, name="Staging", kind="staging", slug=None, actor="x")
            session.add(MapPlace(tenant_id="t1", environment_id=production, card="app:blog", x=1, y=2))
        async with session_scope() as session:
            service = WorkspaceService(session)
            await service.delete_project(await service.get_project("t1", "shop"), actor="x")
        return [await count(model) for model in (WorkspaceProject, Environment, MapPlace)]

    assert run(work) == [0, 0, 0]


# ── Databases, domains and mail ──────────────────────────────────


class Docker:
    async def ensure_network(self, *_, **__): ...
    async def deploy_stack(self, *_, **__): ...


def make_database(name: str, team: str = "t1"):
    async def make(session):
        await DatabasesService(Docker()).create_for_tenant(session, team, name=name, engine="postgres")

    return make


@pytest.fixture
def one_database(monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    monkeypatch.setattr(get_settings(), "max_databases_per_tenant", 1)


@on_postgres
def test_the_last_free_database_goes_to_one(one_database):
    async def work():
        await teams()
        return await at_once(make_database("one"), make_database("two")), await count(ManagedDatabase)

    answers, databases = run(work)
    assert told(answers) == [("Database limit reached (1). Remove one before creating another.", 402)]
    assert databases == 1


@on_postgres
def test_one_database_name_for_two(one_database):
    async def work():
        await teams()
        return await at_once(make_database("main"), make_database("main")), await count(ManagedDatabase)

    answers, databases = run(work)
    assert told(answers) == [("A database named 'main' already exists.", 409)]
    assert databases == 1


@on_postgres
def test_one_address_for_two_teams():
    async def work():
        await teams()
        async with session_scope() as session:
            for team in ("t1", "t2"):
                session.add(TenantResource(
                    tenant_id=team, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                    external_id=f"app-{team}", display_name=team,
                ))

        def claim(team):
            async def add(session):
                await DomainsService().add_for_tenant(
                    session, team, project=f"app-{team}", hostname="www.shop.example"
                )
            return add

        return await at_once(claim("t1"), claim("t2")), await count(Domain)

    answers, domains = run(work)
    assert told(answers) == [("This domain is already claimed.", 409)]
    assert domains == 1


class Mailcow:
    async def list_mailboxes(self, **_):
        return []

    async def delete_domain(self, _domain): ...


class Mail(MailService):
    def __init__(self):
        self.client, self.actions_enabled, self.request = Mailcow(), True, None


def test_mailboxes_of_a_domain_go_whatever_their_letters():
    """SQLite's `like` takes `Shop` for `shop`, and `_` for any letter in both."""
    async def work():
        await teams()
        async with session_scope() as session:
            (await session.get(Tenant, "t1")).is_platform_scope = True
            for address in ("Ana@Shop_1.example", "bo@shop_1.example", "cy@eshop_1.example", "di@shopx1.example"):
                session.add(TenantResource(
                    tenant_id="t1", provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAILBOX,
                    external_id=address, display_name=address,
                ))
        async with session_scope() as session:
            await Mail().delete_domain_for_tenant(session, "t1", "shop_1.example")
        async with session_scope() as session:
            return sorted(await session.scalars(select(TenantResource.external_id)))

    assert run(work) == ["cy@eshop_1.example", "di@shopx1.example"]


# ── Invitations and new accounts ─────────────────────────────────

FIRST, SECOND = "the-first-long-password", "the-second-long-password"
USED_UP = ("This invite link is invalid or has expired.", 404)


async def an_invitation() -> tuple[str, str]:
    """For somebody who was in the team and was removed. Answers the invitation's id and what its link holds."""
    await teams()
    async with session_scope() as session:
        owner = AdminUser(tenant_id="t1", email="ana@us.example", full_name="Ana", password_hash="x", role="owner")
        session.add_all([owner, AdminUser(
            tenant_id="t1", email="bo@us.example", full_name="Bo", password_hash="x", role="member", is_active=False
        )])
        await session.flush()
        invite, raw = await TeamService(session).create_invite("t1", owner, "bo@us.example", "member")
        return invite.id, raw


async def the_removed_one() -> AdminUser:
    async with session_scope() as session:
        return await session.scalar(select(AdminUser).where(AdminUser.email == "bo@us.example"))


@on_postgres
def test_an_invitation_is_used_once():
    async def work():
        _, raw = await an_invitation()

        def accept(password):
            async def join(session):
                await TeamService(session).accept_invite(raw, "Bo", password)
                return password
            return join

        return await at_once(accept(FIRST), accept(SECOND)), await the_removed_one()

    answers, person = run(work)
    assert told(answers) == [USED_UP]
    winner = next(a for a in answers if isinstance(a, str))
    assert AuthService(None).verify_password(winner, person.password_hash)


@on_postgres
@pytest.mark.parametrize("revokes_first", [True, False])
def test_an_invitation_taken_back_meanwhile_lets_nobody_in(revokes_first):
    async def work():
        invite, raw = await an_invitation()

        async def join(session):
            await TeamService(session).accept_invite(raw, "Bo", FIRST)

        async def take_back(session):
            await TeamService(session).revoke_invite("t1", invite)

        answers = await at_once(*((take_back, join) if revokes_first else (join, take_back)))
        async with session_scope() as session:
            status = await session.scalar(select(TenantInvite.status))
        return told(answers), status, (await the_removed_one()).is_active

    assert run(work) in (
        ([USED_UP], "revoked", False),
        ([("Invite is no longer pending.", 400)], "accepted", True),
    )


def sign_up(email: str):
    async def work(session):
        person = await AuthService(session).signup(email, FIRST, "Acme")
        return person and person.email

    return work


async def slugs() -> list[str]:
    async with session_scope() as session:
        return sorted(await session.scalars(select(Tenant.slug)))


@on_postgres
def test_two_new_accounts_of_one_name():
    async def work():
        return await at_once(sign_up("ana@acme.example"), sign_up("bo@acme.example")), await slugs()

    answers, there = run(work)
    assert answers == ["ana@acme.example", "bo@acme.example"]
    assert there == ["acme", "acme-2"]


@on_postgres
def test_two_new_accounts_of_one_address():
    async def work():
        return await at_once(sign_up("ana@acme.example"), sign_up("ana@acme.example")), await slugs()

    answers, there = run(work)
    assert sorted(answers, key=str) == [None, "ana@acme.example"]
    assert len(there) == 1


# ── What was guarded already ─────────────────────────────────────
# A waiting message that two rounds want to send: see test_two_rounds_at_once_send_each_message_once.


def reserve(name: str, team: str = "t1"):
    async def work(session):
        quota = QuotaService(session, team)
        await quota.check_and_reserve(name, await quota.plan_allocation(), name)

    return work


@on_postgres
def test_the_last_free_app_goes_to_one():
    async def work():
        await teams(max_apps=1)
        return await at_once(reserve("one"), reserve("two")), await count(TenantResource)

    answers, apps = run(work)
    refused = [a for a in answers if a is not None]
    assert [(type(a), a.limit, a.used) for a in refused] == [(QuotaExceeded, 1, 1)]
    assert apps == 1


@on_postgres
def test_one_app_name_for_two_teams():
    async def work():
        await teams()
        return await at_once(reserve("shop"), reserve("shop", "t2")), await count(TenantResource)

    answers, apps = run(work)
    assert told(answers) == [(taken("shop"), 409)]
    assert apps == 1


@on_postgres
def test_a_team_keeps_an_owner():
    async def work():
        await teams()
        async with session_scope() as session:
            session.add_all(
                AdminUser(id=name, tenant_id="t1", email=f"{name}@us.example", full_name=name, password_hash="x", role="owner")
                for name in ("ana", "bo")
            )

        def push_out(other):
            async def change(session):
                await TeamService(session).change_role("t1", other, "member")
            return change

        answers = await at_once(push_out("bo"), push_out("ana"))
        async with session_scope() as session:
            return answers, sorted(await session.scalars(select(AdminUser.role).where(AdminUser.tenant_id == "t1")))

    answers, roles = run(work)
    assert [message for message, _ in told(answers)] == [LAST_OWNER]
    assert roles == ["member", "owner"]


@on_postgres
@pytest.mark.parametrize("spare", [False, True])
def test_a_sign_in_code_works_once(spare):
    secret = totp.generate_secret()

    async def work():
        await teams()
        async with session_scope() as session:
            session.add(AdminUser(
                id="ana", tenant_id="t1", email="ana@us.example", full_name="Ana", password_hash="x", role="owner",
                totp_secret=secret, totp_enabled=True,
                totp_backup_codes=json.dumps([totp.hash_backup_code("spare-code"), "another"]),
            ))
        code = "spare-code" if spare else totp._hotp(secret, int(time.time() // 30))

        async def use(session):
            return await AuthService(session).verify_totp_login(await session.get(AdminUser, "ana"), code)

        answers = await at_once(use, use)
        async with session_scope() as session:
            return answers, len(json.loads((await session.get(AdminUser, "ana")).totp_backup_codes))

    answers, left = run(work)
    assert sorted(answers) == [False, True]
    assert left == (1 if spare else 2)


@on_postgres
def test_credit_counts_both():
    async def work():
        await teams()
        async with session_scope() as session:  # Making it would already put one after the other.
            session.add(TenantCredit(tenant_id="t1", balance_micro_usd=0))

        async def add(session):
            await CreditService(session).topup("t1", 500)

        async def spend(session):
            await CreditService(session).debit("t1", 200)

        answers = await at_once(add, spend)
        async with session_scope() as session:
            return answers, await CreditService(session).balance("t1"), await count(CreditTransaction)

    assert run(work) == ([None, None], 300, 2)


@on_postgres
def test_a_job_that_still_runs_isnt_started_again():
    asked = []

    async def work():
        await teams()
        async with session_scope() as session:
            session.add(ScheduledJob(tenant_id="t1", name="Tidy", cron="* * * * *", url="https://shop.example/tidy"))
        answer = asyncio.Event()

        async def slow(request):
            asked.append(str(request.url))
            await answer.wait()
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
            minute = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
            rounds = [asyncio.create_task(run_due_jobs(client, minute)) for _ in range(2)]
            # The one that starts nothing is done first.
            await asyncio.wait(rounds, return_when=asyncio.FIRST_COMPLETED, timeout=5)
            answer.set()
            return sorted(await asyncio.gather(*rounds)), await count(JobRun)

    assert run(work) == ([0, 1], 1)
    assert asked == ["https://shop.example/tidy"]


# ── Nothing is left half done ────────────────────────────────────
# SQLite starts no transaction for a savepoint: one that is the first write would be kept.


def test_a_sign_up_that_fails_leaves_no_team(monkeypatch):
    async def work():
        async with session_scope() as session:
            await AuthService(session).signup("ana@acme.example", FIRST, "Acme")
        # The other one was saved after this one had asked.
        async def nobody(self, email):
            return None

        monkeypatch.setattr(AuthService, "get_admin_by_email", nobody)
        async with session_scope() as session:
            again = await AuthService(session).signup("ana@acme.example", FIRST, "Acme")
        return again, await slugs()

    assert run(work) == (None, ["acme"])


def test_a_project_that_fails_leaves_nothing(monkeypatch):
    async def work():
        await teams()

        def fails(*_):
            raise RuntimeError("the server stops here")

        monkeypatch.setattr(WorkspaceService, "_audit", fails)
        with pytest.raises(RuntimeError):
            async with session_scope() as session:
                await WorkspaceService(session).create_project("t1", name="Shop", slug=None, actor="x")
        return await count(WorkspaceProject), await count(Environment)

    assert run(work) == (0, 0)


def test_a_domain_whose_request_fails_is_not_claimed():
    async def work():
        await teams()
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id="t1", provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id="shop", display_name="shop",
            ))
        with pytest.raises(RuntimeError):
            async with session_scope() as session:
                await DomainsService().add_for_tenant(session, "t1", project="shop", hostname="www.shop.example")
                raise RuntimeError("the audit entry can't be saved")
        return await count(Domain)

    assert run(work) == 0


def test_what_was_put_into_a_deleted_project_is_free_again():
    """A bucket's project is read, the provider asked, and only then the bucket saved."""
    async def work():
        await teams()
        await a_project()
        async with session_scope() as session:
            shop = await session.scalar(select(WorkspaceProject.id))
            session.add_all(
                ScheduledJob(tenant_id="t1", name=name, cron="* * * * *", url="https://shop.example", project_id=project)
                for name, project in (("kept", shop), ("late", "a-deleted-one"), ("free", None))
            )
        async with session_scope() as session:
            await WorkspaceService(session).refresh()
        async with session_scope() as session:
            rows = await session.execute(select(ScheduledJob.name, ScheduledJob.project_id))
            return {name: project == shop if project else None for name, project in rows}

    assert run(work) == {"kept": True, "late": None, "free": None}
