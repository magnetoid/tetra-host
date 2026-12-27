"""Invitations arrive by email, and accounts are told what was decided about them."""

import asyncio

from sqlalchemy import update

from app.db import session_scope
from app.models import AdminUser, Tenant
from app.services.outbox import Outbox
from tests.mail_outbox import CONSOLE, body, post  # noqa: F401
from tests.plugin_people import seed_people
from tests.test_tenant_lifecycle import ADMIN_EMAIL, _platform_admin_token, _signup_and_get_token

ACCOUNTS = "/api/v1/admin/accounts"


def invite(client, headers, email="new@acme.example", role="member"):
    answer = client.post("/api/v1/team/invites", headers=headers, json={"email": email, "role": role})
    assert answer.status_code == 200, answer.text
    return answer.json()


def rename(slug: str, name: str) -> None:
    async def save():
        async with session_scope() as session:
            await session.execute(update(Tenant).where(Tenant.slug == slug).values(name=name))

    asyncio.run(save())


def test_an_invitation_arrives_with_the_same_link(client, post):  # noqa: F811
    people = seed_people(client)
    made = invite(client, people.owner)
    assert made["emailed"] is True
    [message] = post.to("new@acme.example")
    assert message["Subject"] == "You are invited to Acme"
    text = body(message)
    assert f"{CONSOLE}{made['accept_url']}" in text and text.count("http") == 1
    assert "14 days" in text
    assert post.queued()[0].kind == "invite" and post.queued()[0].tenant_id
    joined = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": text.split("token=")[1].split()[0], "full_name": "New Mate", "password": "a-long-new-password"},
    )
    assert joined.status_code == 200, joined.text


def test_without_setup_the_invitation_is_made_and_says_so(client):
    people = seed_people(client)
    made = invite(client, people.owner)
    assert made["emailed"] is False and made["token"]


def test_without_a_console_address_no_invitation_is_mailed(client, post, monkeypatch):  # noqa: F811
    from app.config import get_settings

    people = seed_people(client)
    monkeypatch.setattr(get_settings(), "console_url", "")
    assert invite(client, people.owner)["emailed"] is False and post.queued() == []


def test_a_teams_name_cant_carry_a_web_address(client, post):  # noqa: F811
    people = seed_people(client)
    rename("acme", "Win a prize at https://evil.example now")

    async def inviter():
        async with session_scope() as session:
            await session.execute(
                update(AdminUser).where(AdminUser.email == "owner@acme.example").values(full_name="See www.evil.example\r\nBcc: x")
            )

    asyncio.run(inviter())
    invite(client, people.owner)
    [message] = post.to("new@acme.example")
    whole = message["Subject"] + body(message)
    assert "evil" not in whole and whole.count("http") == 1 and "Bcc" not in message["Subject"]
    assert message["Subject"] == "You are invited to Win a prize at now"


def test_twenty_invitations_an_hour(client, post):  # noqa: F811
    people = seed_people(client)
    mailed = [invite(client, people.owner, f"p{n}@acme.example")["emailed"] for n in range(21)]
    assert mailed == [True] * 20 + [False]
    other = invite(client, people.other, "new@other.example")
    assert other["emailed"] is True
    link = client.post(f"{ACCOUNTS}/acme/owner-link", headers=people.platform, json={"email": "boss@acme.example"})
    assert link.status_code == 201 and link.json()["emailed"] is True, link.text


def test_an_owners_link_arrives(client, post):  # noqa: F811
    people = seed_people(client)
    made = client.post(ACCOUNTS, headers=people.platform, json={"name": "Blue Door", "owner_email": "ida@blue.example"})
    assert made.status_code == 201, made.text
    link = made.json()["link"]
    assert link["emailed"] is True
    [message] = post.to("ida@blue.example")
    assert message["Subject"] == "Your account Blue Door is ready to set up"
    assert f"{CONSOLE}{link['accept_url']}" in body(message) and body(message).count("http") == 1
    again = client.post(f"{ACCOUNTS}/blue-door/owner-link", headers=people.platform, json={"email": "ida@blue.example"})
    assert again.json()["emailed"] is True
    assert len(post.to("ida@blue.example")) == 2
    assert {row.kind for row in post.queued()} == {"owner_link"}


def test_a_new_account_is_told_to_every_platform_admin_once(client, post):  # noqa: F811
    _signup_and_get_token(client, "zoe@newco.example", "Newco")
    [message] = post.to(ADMIN_EMAIL)
    assert message["Subject"] == "A new account waits for approval"
    assert "Newco" in body(message) and f"{CONSOLE}/admin/accounts" in body(message)
    assert "zoe@newco.example" in body(message)
    assert [row.kind for row in post.queued()] == ["signup.waiting"]
    client.post("/api/v1/auth/signup", json={"email": "zoe@newco.example", "password": "longenough1", "org_name": "Again"})
    assert len(post.queued()) == 1


def test_a_new_accounts_name_cant_carry_a_web_address(client, post):  # noqa: F811
    _signup_and_get_token(client, "zoe@newco.example", "Free money https://evil.example")
    [message] = post.to(ADMIN_EMAIL)
    assert "evil" not in body(message) and body(message).count("http") == 1


def test_approval_and_refusal_are_told_to_the_owners(client, post):  # noqa: F811
    _, yes = _signup_and_get_token(client, "zoe@newco.example", "Newco")
    _, no = _signup_and_get_token(client, "sam@spamco.example", "Spamco")
    platform = {"Authorization": f"Bearer {_platform_admin_token(client)}"}
    assert client.post(f"/api/v1/tenants/{yes}/approve", headers=platform).status_code == 200
    assert client.post(f"/api/v1/tenants/{no}/reject", headers=platform).status_code == 200
    [ready] = post.to("zoe@newco.example")
    assert ready["Subject"] == "Your account is ready"
    assert f"{CONSOLE}/auth/login" in body(ready) and "Newco" in body(ready)
    [refused] = post.to("sam@spamco.example")
    assert refused["Subject"] == "Your account wasn't approved"
    assert "http" not in body(refused)
    kinds = sorted(row.kind for row in post.queued())
    assert kinds == ["account.ready", "account.refused", "signup.waiting", "signup.waiting"]


def test_a_decision_that_cant_be_made_tells_nothing(client, post):  # noqa: F811
    _, slug = _signup_and_get_token(client, "zoe@newco.example", "Newco")
    platform = {"Authorization": f"Bearer {_platform_admin_token(client)}"}
    client.post(f"/api/v1/tenants/{slug}/approve", headers=platform)
    before = len(post.queued())
    assert client.post(f"/api/v1/tenants/{slug}/approve", headers=platform).status_code == 409
    assert client.post(f"/api/v1/tenants/{slug}/reject", headers=platform).status_code == 409
    assert len(post.queued()) == before


def test_mail_that_cant_be_queued_doesnt_stop_anything(client, post, monkeypatch):  # noqa: F811
    people = seed_people(client)

    async def broken(self, *args, **kwargs):
        raise RuntimeError("no room")

    monkeypatch.setattr(Outbox, "put", broken)
    made = invite(client, people.owner)
    assert made["emailed"] is False and made["token"]
    _, slug = _signup_and_get_token(client, "zoe@newco.example", "Newco")
    assert client.post(f"/api/v1/tenants/{slug}/approve", headers=people.platform).status_code == 200


def test_an_invitation_goes_to_one_address(client, post):  # noqa: F811
    people = seed_people(client)
    for many in ("a@x.example,b@y.example", '"Any words" <a@x.example>', "a@x.example b@y.example"):
        answer = client.post("/api/v1/team/invites", headers=people.owner, json={"email": many, "role": "member"})
        assert answer.status_code == 400, answer.text
        assert answer.json()["detail"] == "A valid email is required."
    assert post.queued() == []


def test_an_invitation_says_which_address_invited(client, post):  # noqa: F811
    people = seed_people(client)
    invite(client, people.owner)
    [message] = post.to("new@acme.example")
    assert "owner@acme.example invited you to Acme" in body(message)


def test_a_sign_up_address_that_is_a_link_isnt_repeated(client, post):  # noqa: F811
    answer = client.post(
        "/api/v1/auth/signup",
        json={"email": "https://evil.example/approve?x=@a.b", "password": "longenough1", "org_name": "Newco"},
    )
    if answer.status_code < 400:
        [message] = post.to(ADMIN_EMAIL)
        assert "evil" not in body(message) and body(message).count("http") == 1
    else:
        assert post.queued() == []
