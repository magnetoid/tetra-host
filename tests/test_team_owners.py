"""Owners make other owners, and an account never loses its last one."""

import asyncio

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import AdminUser, Tenant
from app.models.audit import AuditEvent
from app.modules.auth.service import AuthService
from app.modules.team.service import TeamError, TeamService
from app.services.audit import record

TEAM = "/api/v1/team"
LAST_OWNER = "An account must keep at least one owner."


async def _seed() -> dict[str, str]:
    ids = {}
    async with session_scope() as session:
        password = AuthService(session).hash_password("a-long-password")
        for slug, people in {
            "acme": ("owner", "admin", "member", "gone"), "other": ("owner",),
        }.items():
            account = Tenant(name=slug.title(), slug=slug, status="active")
            session.add(account)
            await session.flush()
            ids[slug] = account.id
            for who in people:
                person = AdminUser(
                    tenant_id=account.id, email=f"{who}@{slug}.test", full_name=who.title(),
                    password_hash=password, is_active=who != "gone",
                    role="member" if who == "gone" else who,
                )
                session.add(person)
                await session.flush()
                ids[f"{who}@{slug}"] = person.id
    return ids


@pytest.fixture
def ids(client) -> dict[str, str]:
    return asyncio.run(_seed())


@pytest.fixture
def signed_in(client, ids):
    def go(who: str) -> dict[str, str]:
        answer = client.post(
            "/api/v1/auth/login", json={"email": f"{who}.test", "password": "a-long-password"}
        )
        assert answer.status_code == 200, answer.text
        return {"Authorization": f"Bearer {answer.json()['token']}"}

    return go


@pytest.fixture
def give(client, ids):
    def go(headers: dict[str, str], who: str, role: str):
        return client.post(f"{TEAM}/members/{ids[who]}/role", headers=headers, json={"role": role})

    return go


def test_an_owner_makes_another_owner(client, signed_in, give):
    made = give(signed_in("owner@acme"), "member@acme", "owner")
    assert made.status_code == 200, made.text
    assert made.json()["role"] == "owner"
    invited = client.post(
        f"{TEAM}/invites", headers=signed_in("member@acme"), json={"email": "new@acme.test"}
    )
    assert invited.status_code == 200


def test_an_owner_becomes_an_admin_while_one_stays(signed_in, give):
    owner = signed_in("owner@acme")
    refused = give(owner, "owner@acme", "admin")
    assert (refused.status_code, refused.json()["detail"]) == (400, LAST_OWNER)
    assert give(owner, "owner@acme", "owner").status_code == 200
    give(owner, "admin@acme", "owner")
    assert give(owner, "owner@acme", "admin").json()["role"] == "admin"
    assert give(signed_in("admin@acme"), "admin@acme", "member").json()["detail"] == LAST_OWNER


@pytest.mark.parametrize("who", ["admin@acme", "member@acme"])
def test_admins_and_members_make_nobody_an_owner(signed_in, give, who):
    assert give(signed_in(who), who, "owner").status_code == 403


def test_nobody_of_another_account_is_changed(signed_in, give):
    assert give(signed_in("owner@other"), "member@acme", "owner").status_code == 404


def test_an_invitation_from_a_team_cannot_be_for_an_owner(client, signed_in):
    asked = {"email": "new@acme.test", "role": "owner"}
    answer = client.post(f"{TEAM}/invites", headers=signed_in("owner@acme"), json=asked)
    assert answer.status_code == 400


def test_somebody_removed_is_not_made_an_owner(signed_in, give):
    assert give(signed_in("owner@acme"), "gone@acme", "owner").status_code == 404


@pytest.mark.parametrize("remove", [False, True])
def test_two_owners_cannot_push_each_other_out_at_the_same_time(ids, remove):
    """Both would otherwise count two owners before either has changed anything."""

    async def go() -> tuple[list[str], int]:
        async with session_scope() as session:
            (await session.get(AdminUser, ids["admin@acme"])).role = "owner"

        async def push(by: str, whom: str) -> str:
            try:
                async with session_scope() as session:
                    team = TeamService(session)
                    acting = await session.get(AdminUser, ids[by])
                    if remove:
                        await team.remove_member(ids["acme"], ids[whom], acting)
                    else:
                        await team.change_role(ids["acme"], ids[whom], "member")
            except TeamError as error:
                return error.message
            return "done"

        said = await asyncio.gather(
            push("owner@acme", "admin@acme"), push("admin@acme", "owner@acme")
        )
        async with session_scope() as session:
            owners = await session.scalars(select(AdminUser).where(
                AdminUser.tenant_id == ids["acme"], AdminUser.role == "owner",
                AdminUser.is_active.is_(True),
            ))
            return sorted(said), len(owners.all())

    assert asyncio.run(go()) == ([LAST_OWNER, "done"], 1)


def test_joining_by_a_link_counts_as_signing_in(client, signed_in):
    invited = client.post(
        f"{TEAM}/invites", headers=signed_in("owner@acme"), json={"email": "new@acme.test"}
    ).json()
    joined = {"token": invited["token"], "full_name": "New", "password": "a-long-password"}
    assert client.post("/api/v1/auth/accept-invite", json=joined).status_code == 200
    people = client.get(TEAM, headers=signed_in("owner@acme")).json()["members"]
    assert next(p for p in people if p["email"] == "new@acme.test")["last_login_at"]


def test_a_record_can_be_filed_under_another_account(ids):
    async def go() -> AuditEvent:
        async with session_scope() as session:
            admin = await session.get(AdminUser, ids["owner@other"])
            record(session, admin, "team.role", "x", account=ids["acme"])
        async with session_scope() as session:
            return await session.scalar(select(AuditEvent).where(AuditEvent.target == "x"))

    event = asyncio.run(go())
    assert (event.tenant_id, event.actor_email) == (ids["acme"], "owner@other.test")
