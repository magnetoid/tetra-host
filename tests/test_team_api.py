import asyncio

from app.db import session_scope
from app.models import AdminUser, Tenant
from app.modules.auth.service import AuthService


async def _seed() -> str:
    async with session_scope() as session:
        auth = AuthService(session)
        tenant = Tenant(name="Acme", slug="acme", status="active")
        session.add(tenant)
        await session.flush()
        # role defaults to ROLE_OWNER.
        session.add(AdminUser(
            tenant_id=tenant.id, email="owner@acme.test", full_name="Acme Owner",
            password_hash=auth.hash_password("owner-password"), is_active=True,
        ))
        # A second, isolated tenant to prove scoping.
        other = Tenant(name="Other", slug="other", status="active")
        session.add(other)
        await session.flush()
        session.add(AdminUser(
            tenant_id=other.id, email="owner@other.test", full_name="Other Owner",
            password_hash=auth.hash_password("other-password"), is_active=True,
        ))
        return tenant.id


def _login(client, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_invite_accept_flow(client):
    asyncio.run(_seed())
    owner = _login(client, "owner@acme.test", "owner-password")

    # Owner mints an invite → gets a one-time token + share URL.
    created = client.post("/api/v1/team/invites", headers=owner,
                          json={"email": "mate@acme.test", "role": "member"})
    assert created.status_code == 200, created.text
    body = created.json()
    token = body["token"]
    assert token and body["accept_url"].endswith(token)
    assert body["invite"]["status"] == "pending"

    # Team now shows the owner + a pending invite.
    team = client.get("/api/v1/team", headers=owner).json()
    assert len(team["members"]) == 1
    assert len(team["invites"]) == 1

    # Public preview resolves who/what the invite is for.
    preview = client.get("/api/v1/auth/invite", params={"token": token})
    assert preview.status_code == 200
    assert preview.json() == {"tenant_name": "Acme", "email": "mate@acme.test", "role": "member"}

    # Redeem it → a member login is created and signed in.
    accepted = client.post("/api/v1/auth/accept-invite",
                           json={"token": token, "full_name": "Team Mate", "password": "mate-password"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["admin"]["role"] == "member"
    assert accepted.json()["token"]

    # Owner now sees two members and no pending invites.
    team = client.get("/api/v1/team", headers=owner).json()
    assert len(team["members"]) == 2
    assert len(team["invites"]) == 0

    # Single-use: the same token can't be redeemed twice.
    reuse = client.post("/api/v1/auth/accept-invite",
                        json={"token": token, "full_name": "x", "password": "xxxxxxxxxx"})
    assert reuse.status_code == 404


def test_rbac_and_guardrails(client):
    asyncio.run(_seed())
    owner = _login(client, "owner@acme.test", "owner-password")

    # Invalid role rejected.
    assert client.post("/api/v1/team/invites", headers=owner,
                       json={"email": "x@acme.test", "role": "owner"}).status_code == 400

    # Create a member via invite.
    token = client.post("/api/v1/team/invites", headers=owner,
                        json={"email": "mate@acme.test", "role": "member"}).json()["token"]
    client.post("/api/v1/auth/accept-invite",
                json={"token": token, "full_name": "Mate", "password": "mate-password"})
    mate = _login(client, "mate@acme.test", "mate-password")
    member_id = client.get("/api/v1/auth/me", headers=mate).json()["id"]

    # Members cannot manage the team.
    assert client.post("/api/v1/team/invites", headers=mate,
                       json={"email": "z@acme.test", "role": "member"}).status_code == 403

    # Owner can promote the member to admin.
    promoted = client.post(f"/api/v1/team/members/{member_id}/role", headers=owner,
                           json={"role": "admin"})
    assert promoted.status_code == 200 and promoted.json()["role"] == "admin"

    # Owner cannot remove themselves.
    owner_id = client.get("/api/v1/auth/me", headers=owner).json()["id"]
    assert client.delete(f"/api/v1/team/members/{owner_id}", headers=owner).status_code == 400

    # A tenant cannot reach across into another tenant's member.
    other_owner = _login(client, "owner@other.test", "other-password")
    assert client.post(f"/api/v1/team/members/{member_id}/role", headers=other_owner,
                       json={"role": "member"}).status_code == 404

    # Removing a member deactivates them → they can no longer sign in.
    removed = client.delete(f"/api/v1/team/members/{member_id}", headers=owner)
    assert removed.status_code == 200 and removed.json()["is_active"] is False
    assert client.post("/api/v1/auth/login",
                       json={"email": "mate@acme.test", "password": "mate-password"}).status_code == 401


def test_invalid_token_preview_and_accept(client):
    asyncio.run(_seed())
    assert client.get("/api/v1/auth/invite", params={"token": "nope"}).status_code == 404
    assert client.post("/api/v1/auth/accept-invite",
                       json={"token": "nope", "full_name": "x", "password": "xxxxxxxxxx"}).status_code == 404


def _invited(client, owner, email: str, role: str) -> str:
    made = client.post("/api/v1/team/invites", headers=owner, json={"email": email, "role": role})
    assert made.status_code == 200, made.text
    return made.json()["token"]


def _accept(client, token: str, password: str):
    return client.post("/api/v1/auth/accept-invite",
                       json={"token": token, "full_name": "Mate Again", "password": password})


def _removed_mate(client, owner) -> tuple[str, dict[str, str], dict[str, str]]:
    """Somebody who was in the team: their id, their sign-in and their API key."""
    joined = _accept(client, _invited(client, owner, "mate@acme.test", "admin"), "first-password").json()
    signed_in = {"Authorization": f"Bearer {joined['token']}"}
    key = client.post("/api/v1/account/tokens", headers=signed_in, json={"name": "ci"}).json()["token"]
    mate = joined["admin"]["id"]
    assert client.delete(f"/api/v1/team/members/{mate}", headers=owner).status_code == 200
    return mate, signed_in, {"Authorization": f"Bearer {key}"}


def test_somebody_who_was_removed_comes_back_with_an_invitation(client):
    asyncio.run(_seed())
    owner = _login(client, "owner@acme.test", "owner-password")
    mate, signed_in, key = _removed_mate(client, owner)

    link = _invited(client, owner, "mate@acme.test", "member")
    # A password that is refused changes nothing.
    assert _accept(client, link, "short").status_code == 422
    assert client.post("/api/v1/auth/login",
                       json={"email": "mate@acme.test", "password": "first-password"}).status_code == 401
    back = _accept(client, link, "second-password")
    assert back.status_code == 200, back.text
    assert (back.json()["admin"]["id"], back.json()["admin"]["role"]) == (mate, "member")
    now = {"Authorization": f"Bearer {back.json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=now).json()["full_name"] == "Mate Again"
    _login(client, "mate@acme.test", "second-password")

    # Nothing from before works again: not the password, not a sign-in, not a key, not the link.
    assert client.post("/api/v1/auth/login",
                       json={"email": "mate@acme.test", "password": "first-password"}).status_code == 401
    for before in (signed_in, key):
        assert client.get("/api/v1/auth/me", headers=before).status_code == 401
    assert _accept(client, link, "third-password").status_code == 404


def test_coming_back_does_not_go_round_the_second_step(client):
    asyncio.run(_seed())
    owner = _login(client, "owner@acme.test", "owner-password")
    mate, _, _ = _removed_mate(client, owner)

    async def with_second_step():
        async with session_scope() as session:
            person = await session.get(AdminUser, mate)
            person.totp_secret, person.totp_enabled = "JBSWY3DPEHPK3PXP", True

    asyncio.run(with_second_step())
    back = _accept(client, _invited(client, owner, "mate@acme.test", "member"), "second-password")
    assert (back.status_code, back.json()["token"]) == (200, "")
    asked = client.post("/api/v1/auth/login", json={"email": "mate@acme.test", "password": "second-password"})
    assert (asked.status_code, asked.json()["detail"]) == (401, "2fa_required")


def test_a_link_changes_no_account_that_works_or_runs_the_panel(client):
    asyncio.run(_seed())
    owner = _login(client, "owner@acme.test", "owner-password")
    mate, _, _ = _removed_mate(client, owner)
    link = _invited(client, owner, "mate@acme.test", "member")

    def change(**fields):
        async def run():
            async with session_scope() as session:
                person = await session.get(AdminUser, mate)
                for name, value in fields.items():
                    setattr(person, name, value)
        asyncio.run(run())

    change(is_active=True)
    assert _accept(client, link, "second-password").status_code == 409
    change(is_active=False, role="platform_admin")
    assert _accept(client, link, "second-password").status_code == 409
    refused = client.post("/api/v1/team/invites", headers=owner,
                          json={"email": "mate@acme.test", "role": "member"})
    assert refused.status_code == 400
