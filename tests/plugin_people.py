"""Two teams with every role, for the tests of plugins that are on or off."""

import asyncio
import os
from types import SimpleNamespace

from sqlalchemy import select

from app.db import session_scope
from app.models import AdminUser, Tenant
from app.modules.auth.service import AuthService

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


def sign_in(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    answer = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert answer.status_code == 200, answer.text
    return {"Authorization": f"Bearer {answer.json()['token']}"}


def seed_people(client) -> SimpleNamespace:
    """Request headers for everybody. ``platform`` is the bootstrap platform admin."""
    asyncio.run(_seed())
    return SimpleNamespace(
        owner=sign_in(client, "owner@acme.example"),
        admin=sign_in(client, "admin@acme.example"),
        member=sign_in(client, "member@acme.example"),
        other=sign_in(client, "owner@other.example"),
        platform=sign_in(
            client, os.environ["ADMIN_BOOTSTRAP_EMAIL"], os.environ["ADMIN_BOOTSTRAP_PASSWORD"]
        ),
    )
