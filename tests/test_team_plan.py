"""A platform admin puts a team on another plan."""

import asyncio

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AuditEvent, Plan, Tenant, TenantResource
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED
from app.models.tenant_resource import (
    PROVIDER_DOCKER,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_APP,
    RESOURCE_TYPE_MAIL_DOMAIN,
)
from app.services.quota import QuotaService
from tests.mail_fakes import mailcow  # noqa: F401

SIZES = {"max_domains": 5, "cpu_millicores": 8000, "mem_mb": 8192, "disk_mb": 10240}


async def _seed() -> None:
    async with session_scope() as session:
        free = await session.scalar(select(Plan).where(Plan.key == "free"))
        session.add_all([
            Plan(key="small", name="Small", max_apps=2, max_mailboxes=1, mail_storage_mb=1024, **SIZES),
            Plan(key="large", name="Large", max_apps=9, max_mailboxes=9, mail_storage_mb=9216, **SIZES),
            Plan(key="old", name="Old", max_apps=9, is_archived=True, **SIZES),
        ])
        for slug, status in (
            ("studio", TENANT_ACTIVE), ("waiting", TENANT_PENDING), ("refused", TENANT_REJECTED)
        ):
            session.add(Tenant(name=slug.title(), slug=slug, status=status, plan_id=free.id))


@pytest.fixture
def admin(client) -> dict[str, str]:
    asyncio.run(_seed())
    answer = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "supersecurepassword"},
    )
    return {"Authorization": f"Bearer {answer.json()['token']}"}


def put(client, headers, plan_key: str, slug: str = "studio", **more):
    return client.put(
        f"/api/v1/tenants/{slug}/plan", headers=headers, json={"plan_key": plan_key, **more}
    )


def give(kind: str, provider: str, *names: str) -> None:
    async def go() -> None:
        async with session_scope() as session:
            team = await session.scalar(select(Tenant.id).where(Tenant.slug == "studio"))
            session.add_all(
                TenantResource(
                    tenant_id=team, provider=provider, resource_type=kind,
                    external_id=name, display_name=name,
                )
                for name in names
            )
    asyncio.run(go())


def give_apps(*names: str) -> None:
    give(RESOURCE_TYPE_APP, PROVIDER_DOCKER, *names)


def plan_of(slug: str = "studio") -> str | None:
    async def go() -> str | None:
        async with session_scope() as session:
            return await session.scalar(
                select(Plan.key).join(Tenant, Tenant.plan_id == Plan.id).where(Tenant.slug == slug)
            )
    return asyncio.run(go())


def events() -> list[tuple[str, str, str]]:
    async def go() -> list[tuple[str, str, str]]:
        async with session_scope() as session:
            rows = await session.scalars(
                select(AuditEvent).where(AuditEvent.action == "tenant.plan")
            )
            return [(e.actor_email, e.target, e.details) for e in rows]
    return asyncio.run(go())


def test_the_new_plan_counts_at_once(client, admin):
    answer = put(client, admin, "large")
    assert answer.status_code == 200, answer.text
    assert (answer.json()["slug"], answer.json()["plan_key"]) == ("studio", "large")
    assert events() == [("admin@example.com", "studio", "free to large")]

    async def most_apps() -> int:
        async with session_scope() as session:
            team = await session.scalar(select(Tenant.id).where(Tenant.slug == "studio"))
            return await QuotaService(session, team)._resolve_max_apps()

    assert asyncio.run(most_apps()) == 9


def test_the_same_plan_again_changes_nothing(client, admin):
    assert put(client, admin, "free").status_code == 200
    assert events() == []


def test_a_waiting_team_can_get_its_plan_before_the_yes(client, admin):
    assert put(client, admin, "large", slug="waiting").json()["status"] == TENANT_PENDING


@pytest.mark.parametrize(("slug", "plan_key", "status", "reason"), [
    ("studio", "nope", 422, "There is no plan with the key nope."),
    ("studio", "old", 422, "Old is archived. Choose another plan."),
    ("refused", "large", 422, "This team was rejected, so its plan can't be changed."),
    ("nobody", "large", 404, "Team not found."),
])
def test_what_is_refused(client, admin, slug, plan_key, status, reason):
    answer = put(client, admin, plan_key, slug=slug)
    assert (answer.status_code, answer.json()["detail"]) == (status, reason)
    assert events() == []


def test_a_plan_smaller_than_the_apps_asks_first(client, admin):
    give_apps("one", "two", "three")
    answer = put(client, admin, "small")
    assert answer.status_code == 409
    assert answer.json()["detail"] == (
        "Studio has more than Small allows: 3 apps (2 allowed). "
        "It would keep them, but couldn't add more."
    )
    assert plan_of() == "free"

    assert put(client, admin, "small", even_if_over=True).status_code == 200
    assert plan_of() == "small"
    assert events() == [("admin@example.com", "studio", "free to small, over its limits")]


def test_mail_counts_too(client, admin, mailcow):  # noqa: F811
    give(RESOURCE_TYPE_MAIL_DOMAIN, PROVIDER_MAILCOW, "studio.example")
    mailcow.add_domain("studio.example")
    mailcow.add_mailbox("ana@studio.example", quota_mb=1024)
    mailcow.add_mailbox("ivo@studio.example", quota_mb=512)
    mailcow.add_domain("other.example")
    mailcow.add_mailbox("not@other.example", quota_mb=9999)
    assert put(client, admin, "large").status_code == 200
    assert put(client, admin, "small").json()["detail"] == (
        "Studio has more than Small allows: 2 mailboxes (1 allowed), 1.5 GB of mail (1 GB allowed). "
        "It would keep them, but couldn't add more."
    )


def test_a_silent_mail_server_is_said_only_for_a_team_with_mail(client, admin, mailcow):  # noqa: F811
    mailcow.silent = True
    assert put(client, admin, "large").status_code == 200
    give(RESOURCE_TYPE_MAIL_DOMAIN, PROVIDER_MAILCOW, "studio.example")
    answer = put(client, admin, "small")
    assert answer.status_code == 409
    assert answer.json()["detail"] == (
        "The mail server didn't answer, so Studio's mailboxes couldn't be counted."
    )
    assert put(client, admin, "small", even_if_over=True).status_code == 200


def test_a_larger_plan_doesnt_wait_for_a_silent_mail_server(client, admin, mailcow):  # noqa: F811
    give(RESOURCE_TYPE_MAIL_DOMAIN, PROVIDER_MAILCOW, "studio.example")
    mailcow.silent = True
    assert put(client, admin, "large").status_code == 200


def test_only_platform_admins(client, admin):
    client.post("/api/v1/auth/signup", json={
        "email": "own@er.test", "password": "longenough1", "org_name": "Own",
    })
    token = client.post(
        "/api/v1/auth/login", json={"email": "own@er.test", "password": "longenough1"}
    ).json()["token"]
    client.cookies.clear()
    answer = put(client, {"Authorization": f"Bearer {token}"}, "large", slug="own")
    assert answer.status_code == 403
    assert plan_of("own") == "free"


def test_the_platforms_own_team_has_no_limits_to_go_over(client, admin):
    give_apps("one", "two", "three")

    async def make_it_the_platforms() -> None:
        async with session_scope() as session:
            team = await session.scalar(select(Tenant).where(Tenant.slug == "studio"))
            team.is_platform_scope = True

    asyncio.run(make_it_the_platforms())
    assert put(client, admin, "small").status_code == 200
