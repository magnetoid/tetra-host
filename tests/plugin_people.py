"""Two teams with every role, for the tests of plugins that are on or off."""

import asyncio
import os
from types import SimpleNamespace

from sqlalchemy import delete, select

from app.db import session_scope
from app.models import AdminUser, AuditEvent, Tenant
from app.modules.auth.service import AuthService
from app.services.plugin_settings import change_plugin_settings

PASSWORD = "a-long-test-password"


async def _seed() -> None:
    async with session_scope() as session:
        password_hash = AuthService(session).hash_password(PASSWORD)
        for slug, roles in {"acme": ("owner", "admin", "member"), "other": ("owner",)}.items():
            tenant = Tenant(name=slug.title(), slug=slug, status="active")
            session.add(tenant)
            await session.flush()
            session.add_all(
                AdminUser(
                    tenant_id=tenant.id,
                    email=f"{role}@{slug}.example",
                    full_name=f"{slug.title()} {role.title()}",
                    password_hash=password_hash,
                    role=role,
                )
                for role in roles
            )


async def team_id(slug: str) -> str:
    async with session_scope() as session:
        return str(await session.scalar(select(Tenant.id).where(Tenant.slug == slug)))


def set_plugin(slug: str, plugin: str, **changes: str) -> None:
    """What a team has set for a plugin. Only platform admins can, and over the API for their own team."""

    async def save() -> None:
        async with session_scope() as session:
            actor = await session.scalar(select(AdminUser).where(AdminUser.tenant_id == await team_id(slug)))
            assert actor is not None
            await change_plugin_settings(session, actor, plugin, changes)

    asyncio.run(save())


def sign_in(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    answer = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert answer.status_code == 200, answer.text
    return {"Authorization": f"Bearer {answer.json()['token']}"}


def seed_people(client) -> SimpleNamespace:
    """Request headers for everybody. ``platform`` is the bootstrap platform admin. That they signed
    in isn't in the audit log, which begins with what a test does."""
    asyncio.run(_seed())
    people = SimpleNamespace(
        owner=sign_in(client, "owner@acme.example"),
        admin=sign_in(client, "admin@acme.example"),
        member=sign_in(client, "member@acme.example"),
        other=sign_in(client, "owner@other.example"),
        platform=sign_in(
            client, os.environ["ADMIN_BOOTSTRAP_EMAIL"], os.environ["ADMIN_BOOTSTRAP_PASSWORD"]
        ),
    )
    asyncio.run(_forget_events())
    return people


async def _forget_events() -> None:
    async with session_scope() as session:
        await session.execute(delete(AuditEvent))
