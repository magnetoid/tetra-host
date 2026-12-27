"""People are told by email when something about their own account changes."""

import asyncio
import re

from sqlalchemy import select

from app.db import session_scope
from app.models import AdminUser
from app.services import totp
from tests.mail_outbox import body, post, set_up  # noqa: F401
from tests.plugin_people import PASSWORD, seed_people, sign_in
from tests.test_team_api import _accept, _invited

OWNER = "owner@acme.example"
NEW = "a-brand-new-password"


def test_a_changed_password_is_told(client, post):  # noqa: F811
    people = seed_people(client)
    answer = client.post(
        "/api/v1/account/password", headers=people.owner, json={"current_password": PASSWORD, "new_password": NEW}
    )
    assert answer.status_code == 200, answer.text
    [told] = post.to(OWNER)
    assert told["Subject"] == "Your password was changed"
    assert "http" not in body(told) and NEW not in body(told) and "API keys" not in body(told)
    assert post.queued()[0].kind == "notice.password"


def test_a_wrong_password_changes_and_tells_nothing(client, post):  # noqa: F811
    people = seed_people(client)
    answer = client.post(
        "/api/v1/account/password", headers=people.owner, json={"current_password": "wrong-password", "new_password": NEW}
    )
    assert answer.status_code == 400 and post.queued() == []


def test_a_changed_address_is_told_to_the_old_and_the_new_one(client, post):  # noqa: F811
    people = seed_people(client)
    answer = client.patch(
        "/api/v1/account", headers=people.owner,
        json={"full_name": "Olive Owner", "email": "olive@acme.example", "current_password": PASSWORD},
    )
    assert answer.status_code == 200, answer.text
    post.run()
    assert sorted(m["To"] for m in post.sent) == ["olive@acme.example", OWNER]
    for message in post.sent:
        assert message["Subject"] == "The email address of your account was changed"
        assert "olive@acme.example" in body(message) and "http" not in body(message)


def test_a_changed_name_tells_nothing(client, post):  # noqa: F811
    people = seed_people(client)
    answer = client.patch("/api/v1/account", headers=people.owner, json={"full_name": "Olive Owner", "email": OWNER})
    assert answer.status_code == 200 and post.queued() == []


def test_the_second_step_switched_on_and_off_is_told(client, post):  # noqa: F811
    people = seed_people(client)
    secret = client.post("/api/v1/account/2fa/setup", headers=people.owner).json()["secret"]
    assert post.queued() == []
    code = totp._hotp(secret, int(totp.time.time() // totp.PERIOD))
    assert client.post("/api/v1/account/2fa/enable", headers=people.owner, json={"code": code}).status_code == 200
    [on] = post.to(OWNER)
    assert on["Subject"] == "A second step was added to your sign-in"
    off = client.post("/api/v1/account/2fa/disable", headers=people.owner, json={"password": PASSWORD})
    assert off.status_code == 204, off.text
    assert post.to(OWNER)[-1]["Subject"] == "The second step of your sign-in was switched off"
    assert {row.kind for row in post.queued()} == {"notice.second_step"}


def test_the_classic_panel_tells_too(client, post):  # noqa: F811
    seed_people(client)
    page = client.get("/auth/login").text
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    signed = client.post(
        "/auth/login", data={"email": OWNER, "password": PASSWORD, "csrf_token": csrf, "next_url": "/account"},
        follow_redirects=False,
    )
    assert signed.status_code == 303, signed.text
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/account").text).group(1)
    changed = client.post(
        "/account/password", follow_redirects=False,
        data={"current_password": PASSWORD, "new_password": NEW, "confirm_password": NEW, "csrf_token": csrf},
    )
    assert "password=changed" in changed.headers["location"]
    assert [m["Subject"] for m in post.to(OWNER)] == ["Your password was changed"]


def test_accepting_an_invitation_tells_nothing(client, post):  # noqa: F811
    people = seed_people(client)
    token = _invited(client, people.owner, "new@acme.example", "member")
    before = len(post.queued())
    assert _accept(client, token, "a-long-new-password").status_code == 200
    assert len(post.queued()) == before
    assert not [row for row in post.queued() if row.kind.startswith("notice.")]


def test_a_person_who_accepts_an_invitation_has_a_password(client, post):  # noqa: F811
    people = seed_people(client)
    token = _invited(client, people.owner, "new@acme.example", "member")
    _accept(client, token, "a-long-new-password")

    async def has():
        async with session_scope() as session:
            return await session.scalar(select(AdminUser.has_password).where(AdminUser.email == "new@acme.example"))

    assert asyncio.run(has()) is True


def test_nothing_is_told_while_email_isnt_set_up_and_the_change_is_made(client):
    people = seed_people(client)
    answer = client.post(
        "/api/v1/account/password", headers=people.owner, json={"current_password": PASSWORD, "new_password": NEW}
    )
    assert answer.status_code == 200
    assert sign_in(client, OWNER, NEW)


def test_a_notice_needs_no_console_address(client, post, monkeypatch):  # noqa: F811
    from app.config import get_settings

    people = seed_people(client)
    monkeypatch.setattr(get_settings(), "console_url", "")
    client.post(
        "/api/v1/account/password", headers=people.owner, json={"current_password": PASSWORD, "new_password": NEW}
    )
    assert len(post.to(OWNER)) == 1
