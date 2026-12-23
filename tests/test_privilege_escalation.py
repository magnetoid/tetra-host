"""Regression tests for privilege escalation via the startup schema backfill.

`init_db()` runs `_backfill_task14` on EVERY application start. Two of its
statements are unsafe on a deployment that has no seeded platform admin:

  1. "if no platform_admin exists, promote the oldest admin_user" — on a panel
     where `ADMIN_BOOTSTRAP_PASSWORD` is unset (or the seed account was removed),
     the oldest admin_user is the FIRST SELF-SERVE SIGNUP. A restart hands that
     unvetted account the platform_admin role.
  2. "mark every platform admin's tenant is_platform_scope=1" — which makes
     `TenantResourceFilter._fall_open()` return True for that tenant, i.e. it
     sees every other tenant's sites, DNS, mail, databases and servers.

Neither promotion may ever select a self-serve tenant.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import init_db, session_scope
from app.models import AdminUser, Tenant, TenantInvite, TenantSSOConfig
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.modules.sso.service import SSOError, SSOService
from app.modules.team.service import TeamError, TeamService, _hash_token
from tests.plugin_people import PASSWORD, seed_people


def _signup(client, email: str, org: str) -> None:
    response = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": "correct-horse-battery", "org_name": org},
    )
    assert response.status_code == 200, response.text
    assert response.json()["admin"]["id"], "signup should have created an admin"


async def _drop_seeded_platform_admins() -> None:
    """Simulate a deployment with no seeded platform admin (ADMIN_BOOTSTRAP_PASSWORD
    unset, or the seed account since removed)."""
    async with session_scope() as session:
        seeded = (
            await session.scalars(
                select(AdminUser).where(AdminUser.role == ROLE_PLATFORM_ADMIN)
            )
        ).all()
        for admin in seeded:
            await session.delete(admin)


async def _reload(email: str) -> tuple[AdminUser, Tenant]:
    async with session_scope() as session:
        admin = (
            await session.scalars(select(AdminUser).where(AdminUser.email == email))
        ).one()
        tenant = (
            await session.scalars(select(Tenant).where(Tenant.id == admin.tenant_id))
        ).one()
        return admin, tenant


def test_restart_does_not_promote_self_serve_signup_to_platform_admin(client):
    """A self-serve signup must not gain platform_admin on the next restart."""

    _signup(client, "attacker@evil.example", "Evil Corp")

    async def go():
        await _drop_seeded_platform_admins()

        # A restart: lifespan calls init_db(), which re-runs the backfills.
        await init_db()

        admin, tenant = await _reload("attacker@evil.example")
        assert admin.role != ROLE_PLATFORM_ADMIN, (
            "PRIVILEGE ESCALATION: the first self-serve signup was promoted to "
            "platform_admin by the startup backfill"
        )
        assert tenant.is_platform_scope is False, (
            "TENANT ISOLATION BREAK: the self-serve tenant was marked platform-scope, "
            "so TenantResourceFilter falls open and it can read every other tenant"
        )

    asyncio.run(go())


def test_restart_does_not_platform_scope_a_self_serve_tenant(client):
    """Even with several signups, no self-serve tenant may become platform-scope."""

    _signup(client, "first@evil.example", "First Corp")
    _signup(client, "second@evil.example", "Second Corp")

    async def go():
        await _drop_seeded_platform_admins()
        await init_db()

        for email in ("first@evil.example", "second@evil.example"):
            admin, tenant = await _reload(email)
            assert admin.role != ROLE_PLATFORM_ADMIN, f"{email} was promoted"
            assert tenant.is_platform_scope is False, f"{email}'s tenant fell open"

    asyncio.run(go())


def test_signup_cannot_claim_the_reserved_bootstrap_admin_email(client):
    """The configured ADMIN_BOOTSTRAP_EMAIL is a reserved platform identity.

    `_backfill_task14` unconditionally runs
        UPDATE admin_users SET role='platform_admin' WHERE lower(email)=<bootstrap email>
    on every start. `admin_bootstrap_email` has a well-known default
    ("admin@cloud-industry.com", app/config.py). On any panel where that account
    does not already exist — i.e. ADMIN_BOOTSTRAP_PASSWORD is unset, so
    `ensure_bootstrap_admin` never seeds it — an attacker simply SIGNS UP with
    that email and is handed platform_admin on the next restart.

    `ensure_bootstrap_admin` does not help: it returns an existing row untouched,
    so the attacker keeps their own password.
    """
    from app.config import get_settings

    reserved = get_settings().admin_bootstrap_email

    async def clear_seeded():
        await _drop_seeded_platform_admins()

    asyncio.run(clear_seeded())

    response = client.post(
        "/api/v1/auth/signup",
        json={
            "email": reserved,
            "password": "correct-horse-battery",
            "org_name": "Evil Corp",
        },
    )
    assert response.status_code == 200, response.text
    assert not response.json()["admin"]["id"], (
        "RESERVED IDENTITY TAKEOVER: self-serve signup was allowed to register the "
        "configured ADMIN_BOOTSTRAP_EMAIL, which the startup backfill elevates to "
        "platform_admin"
    )

    async def go():
        # A restart re-runs the email-keyed role backfill.
        await init_db()
        async with session_scope() as session:
            admin = (
                await session.scalars(select(AdminUser).where(AdminUser.email == reserved))
            ).first()
            if admin is not None:
                assert admin.role != ROLE_PLATFORM_ADMIN, (
                    "PRIVILEGE ESCALATION: a self-serve signup holding the bootstrap "
                    "email was promoted to platform_admin"
                )

    asyncio.run(go())


# ── A customer team can't become the platform ──────────────────────────────


def _bootstrap_email() -> str:
    return get_settings().admin_bootstrap_email


async def _everybody_at(email: str) -> list[AdminUser]:
    async with session_scope() as session:
        return list(await session.scalars(select(AdminUser).where(AdminUser.email == email)))


def test_the_admins_address_cannot_be_taken_over(client):
    """Also where nobody holds it, as after `scripts/bootstrap-admin.sh` with another address."""
    people = seed_people(client)

    async def free_it():
        async with session_scope() as session:
            for admin in await session.scalars(select(AdminUser).where(AdminUser.email == _bootstrap_email())):
                admin.email = "moved@example.com"

    asyncio.run(free_it())
    renamed = client.patch(
        "/api/v1/account", headers=people.member,
        json={"full_name": "Me", "email": _bootstrap_email().upper(), "current_password": PASSWORD},
    )
    assert renamed.status_code in (400, 409, 422), renamed.text
    invited = client.post(
        "/api/v1/team/invites", headers=people.owner,
        json={"email": _bootstrap_email(), "role": "member"},
    )
    assert invited.status_code in (400, 409, 422), invited.text

    async def other_ways():
        async with session_scope() as session:
            acme = await session.scalar(select(Tenant).where(Tenant.slug == "acme"))
            # One that was sent before the address was refused.
            session.add(
                TenantInvite(
                    tenant_id=acme.id, email=_bootstrap_email(), role="member",
                    token_hash=_hash_token("old"), status="pending",
                )
            )
            await session.flush()
            with pytest.raises(TeamError):
                await TeamService(session).accept_invite("old", "Me", "a-long-test-password")
            with pytest.raises(SSOError):
                await SSOService(session)._provision(
                    acme, TenantSSOConfig(tenant_id=acme.id, default_role="member"), _bootstrap_email(), "Me"
                )

    asyncio.run(other_ways())
    assert asyncio.run(_everybody_at(_bootstrap_email())) == []


def test_the_platform_admin_can_take_their_address_back(client):
    people = seed_people(client)
    for email in ("moved@example.com", _bootstrap_email()):
        answer = client.patch(
            "/api/v1/account", headers=people.platform,
            json={"full_name": "Admin", "email": email, "current_password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"]},
        )
        assert answer.status_code == 200, answer.text


def test_holding_the_address_promotes_nobody_once_there_is_an_admin(client):
    seed_people(client)

    async def run():
        async with session_scope() as session:
            for admin in await session.scalars(select(AdminUser).where(AdminUser.email == _bootstrap_email())):
                admin.email = "moved@example.com"
            await session.flush()
            owner = await session.scalar(select(AdminUser).where(AdminUser.email == "owner@acme.example"))
            owner.email = _bootstrap_email()
        await init_db()
        return await _reload(_bootstrap_email())

    admin, tenant = asyncio.run(run())
    assert admin.role == "owner"
    assert tenant.is_platform_scope is False


@pytest.mark.parametrize("org", ["Default", "-", " default "])
def test_a_team_called_default_is_a_customer(client, org):
    """Where the platform's team has another name, the slug `default` is free."""

    async def rename():
        async with session_scope() as session:
            (await session.scalar(select(Tenant).where(Tenant.slug == "default"))).slug = "house"

    asyncio.run(rename())
    _signup(client, "first@evil.example", org)
    asyncio.run(init_db())
    _, tenant = asyncio.run(_reload("first@evil.example"))
    assert tenant.slug != "default"
    assert tenant.is_platform_scope is False


@pytest.mark.parametrize("signup_ip", [None, "192.0.2.1"])
def test_a_team_that_has_the_name_already_stays_a_customer(client, signup_ip):
    async def run():
        async with session_scope() as session:
            (await session.scalar(select(Tenant).where(Tenant.slug == "default"))).slug = "house"
            await session.flush()
            session.add(Tenant(name="Default", slug="default", status="active", signup_ip=signup_ip))
        await init_db()
        async with session_scope() as session:
            return list(await session.scalars(select(Tenant.slug).where(Tenant.is_platform_scope.is_(True))))

    assert asyncio.run(run()) == ["house"]


def test_an_old_database_still_gets_its_platform_admin(client):
    """From before roles and the platform team were recorded."""

    async def run():
        async with session_scope() as session:
            for tenant in await session.scalars(select(Tenant)):
                tenant.is_platform_scope = False
            for admin in await session.scalars(select(AdminUser)):
                admin.role = "owner"
        await init_db()
        return await _reload(_bootstrap_email())

    admin, tenant = asyncio.run(run())
    assert admin.role == ROLE_PLATFORM_ADMIN
    assert tenant.is_platform_scope is True
