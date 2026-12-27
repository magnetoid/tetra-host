"""A way back from a forgotten password: a link by email that works once, for an hour."""

import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.db import session_scope
from app.models import AdminUser, ApiToken, AuditEvent, PasswordReset
from app.models.api_token import KIND_API, KIND_MCP
from app.modules.auth.service import AuthService, LinkGone
from app.services.api_tokens import ApiTokenService
from tests.mail_outbox import CONSOLE, body, post  # noqa: F401
from tests.plugin_people import PASSWORD, seed_people
from tests.test_sign_in_limits import come_from

OWNER = "owner@acme.example"
NEW = "a-brand-new-password"
GONE = "This link doesn't work any more. Ask for a new one."
FORGOT = "/api/v1/auth/forgot"
RESET = "/api/v1/auth/reset"


def forgot(client, email=OWNER):
    answer = client.post(FORGOT, json={"email": email})
    assert (answer.status_code, answer.json()) == (200, {"ok": True}), answer.text
    return answer


def token_of(message) -> str:
    start = f"{CONSOLE}/auth/reset#"
    text = body(message)
    assert text.count(start) == 1 and text.count("http") == 1
    return text.split(start)[1].split()[0]


def link(client, post, email=OWNER) -> str:  # noqa: F811
    forgot(client, email)
    return token_of(post.to(email)[-1])


def signs_in(client, password, email=OWNER) -> int:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code


def change(email=OWNER, **values) -> None:
    async def save():
        async with session_scope() as session:
            await session.execute(update(AdminUser).where(AdminUser.email == email).values(**values))

    asyncio.run(save())


def test_the_answer_is_the_same_whether_or_not_the_address_has_an_account(client, post):  # noqa: F811
    seed_people(client)
    known = forgot(client)
    unknown = forgot(client, "nobody@nowhere.example")
    assert (known.status_code, known.content, known.headers.get("content-type")) == (
        unknown.status_code, unknown.content, unknown.headers.get("content-type"),
    )
    post.run()
    assert [m["To"] for m in post.sent] == [OWNER]
    assert post.queued()[0].kind == "reset"


def test_the_link_sets_a_new_password_once(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)
    answer = client.post(RESET, json={"token": token, "password": NEW})
    assert (answer.status_code, answer.json()) == (200, {"ok": True}), answer.text
    assert signs_in(client, NEW) == 200 and signs_in(client, PASSWORD) == 401
    again = client.post(RESET, json={"token": token, "password": "yet-another-password"})
    assert (again.status_code, again.json()["detail"]) == (400, GONE)
    assert signs_in(client, NEW) == 200


def test_a_link_nobody_made_doesnt_work(client, post):  # noqa: F811
    seed_people(client)
    for token in ("", "nothing", "x" * 200):
        answer = client.post(RESET, json={"token": token, "password": NEW})
        assert (answer.status_code, answer.json()["detail"]) == (400, GONE)


def test_a_link_ends_after_an_hour(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)

    async def age():
        async with session_scope() as session:
            [row] = list(await session.scalars(select(PasswordReset)))
            assert timedelta(minutes=59) < row.expires_at.replace(tzinfo=UTC) - datetime.now(UTC) <= timedelta(hours=1)
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    asyncio.run(age())
    answer = client.post(RESET, json={"token": token, "password": NEW})
    assert (answer.status_code, answer.json()["detail"]) == (400, GONE)
    assert signs_in(client, PASSWORD) == 200


def test_the_message_is_given_up_after_an_hour(client, post):  # noqa: F811
    seed_people(client)
    forgot(client)
    [row] = post.queued()
    assert timedelta(minutes=59) < row.give_up_at - row.created_at <= timedelta(hours=1)


def test_a_password_that_is_too_short_leaves_the_link_working(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)
    short = client.post(RESET, json={"token": token, "password": "short"})
    assert (short.status_code, short.json()["detail"]) == (400, "Password must be at least 10 characters long.")
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200


def test_a_reset_ends_sessions_and_keys(client, post):  # noqa: F811
    people = seed_people(client)
    key = client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"}).json()["token"]

    async def ai_key(email):
        async with session_scope() as session:
            admin = await AuthService(session).get_admin_by_email(email)
            await ApiTokenService(session, KIND_MCP).create(admin=admin, name="an AI app")

    asyncio.run(ai_key(OWNER))
    asyncio.run(ai_key("member@acme.example"))
    token = link(client, post)
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200
    assert client.get("/api/v1/account/tokens", headers=people.owner).status_code == 401
    assert client.get("/api/v1/dashboard", headers={"Authorization": f"Bearer {key}"}).status_code == 401

    async def keys():
        async with session_scope() as session:
            rows = await session.execute(
                select(AdminUser.email, ApiToken.kind, ApiToken.revoked).join(ApiToken, ApiToken.admin_user_id == AdminUser.id)
            )
            return sorted(tuple(row) for row in rows)

    assert keys_now(keys) == [
        ("member@acme.example", KIND_MCP, False), (OWNER, KIND_API, True), (OWNER, KIND_MCP, True),
    ]
    assert client.get("/api/v1/account/tokens", headers=people.member).status_code == 200


def keys_now(read):
    return asyncio.run(read())


def test_capitals_and_spaces_are_the_same_address(client, post):  # noqa: F811
    seed_people(client)
    for _ in range(4):
        forgot(client, "  Owner@ACME.example ")
    post.run()
    assert [m["To"] for m in post.sent] == [OWNER] * 3


def test_three_links_an_hour_for_one_address_whoever_asks(client, post):  # noqa: F811
    seed_people(client)
    for n in range(5):
        come_from(client, f"203.0.113.{n}")
        forgot(client)
    assert len(post.queued()) == 3

    async def age():
        async with session_scope() as session:
            await session.execute(update(PasswordReset).values(created_at=datetime.now(UTC) - timedelta(minutes=61)))

    asyncio.run(age())
    forgot(client)
    assert len(post.queued()) == 4


def test_five_requests_an_hour_from_one_address_of_the_internet(client, post):  # noqa: F811
    seed_people(client)
    come_from(client, "203.0.113.9")
    for n in range(5):
        forgot(client, f"nobody{n}@nowhere.example")
    sixth = forgot(client)
    assert post.queued() == [] and sixth.json() == {"ok": True}
    come_from(client, "203.0.113.10")
    forgot(client)
    assert len(post.queued()) == 1


def test_a_new_request_leaves_the_older_link_working(client, post):  # noqa: F811
    seed_people(client)
    first = link(client, post)
    second = link(client, post)
    assert first != second
    assert client.post(RESET, json={"token": first, "password": NEW}).status_code == 200
    late = client.post(RESET, json={"token": second, "password": "yet-another-password"})
    assert (late.status_code, late.json()["detail"]) == (400, GONE)


def test_one_link_posted_twice_at_once_works_once(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)

    async def one(password):
        try:
            async with session_scope() as session:
                await AuthService(session).reset_password(token, password)
        except LinkGone:
            return "gone"
        return password

    async def both():
        return await asyncio.gather(one("the-first-new-password"), one("the-second-new-password"))

    results = asyncio.run(both())
    assert sorted(results, key=lambda r: r != "gone")[0] == "gone" and results.count("gone") == 1
    [won] = [r for r in results if r != "gone"]
    assert signs_in(client, won) == 200


def test_no_link_for_a_person_without_a_password_or_switched_off(client, post):  # noqa: F811
    seed_people(client)
    change(has_password=False)
    forgot(client)
    change("member@acme.example", is_active=False)
    forgot(client, "member@acme.example")
    assert post.queued() == []


def test_a_link_doesnt_work_for_a_person_switched_off_meanwhile(client, post):  # noqa: F811
    seed_people(client)
    for values in ({"is_active": False}, {"is_active": True, "has_password": False}):
        change(is_active=True, has_password=True)
        token = link(client, post)
        change(**values)
        answer = client.post(RESET, json={"token": token, "password": NEW})
        assert (answer.status_code, answer.json()["detail"]) == (400, GONE), values
    change(has_password=True)
    assert signs_in(client, PASSWORD) == 200


def test_no_link_while_email_isnt_set_up(client, monkeypatch):
    seed_people(client)
    forgot(client)

    async def rows():
        async with session_scope() as session:
            return list(await session.scalars(select(PasswordReset)))

    assert asyncio.run(rows()) == []


def test_the_second_step_stays(client, post):  # noqa: F811
    seed_people(client)
    change(totp_enabled=True, totp_secret="JBSWY3DPEHPK3PXP")
    token = link(client, post)
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200
    answer = client.post("/api/v1/auth/login", json={"email": OWNER, "password": NEW})
    assert (answer.status_code, answer.json()["detail"]) == (401, "2fa_required")


def test_ways_says_whether_forgot_works(client):
    assert client.get("/api/v1/auth/ways").json() == {"forgot": False}


def test_ways_says_that_forgot_works_once_email_is_set_up(client, post):  # noqa: F811
    assert client.get("/api/v1/auth/ways").json() == {"forgot": True}


def test_ten_tries_an_hour_from_one_address_of_the_internet(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)
    come_from(client, "203.0.113.20")
    for _ in range(10):
        assert client.post(RESET, json={"token": "wrong", "password": NEW}).status_code == 400
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 429
    come_from(client, "203.0.113.21")
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200


def test_nothing_secret_is_logged(client, post, caplog):  # noqa: F811
    seed_people(client)
    with caplog.at_level(logging.DEBUG):
        token = link(client, post)
        client.post(RESET, json={"token": token, "password": "short"})
        client.post(RESET, json={"token": token, "password": NEW})
    assert token not in caplog.text and NEW not in caplog.text


def test_the_reset_is_in_the_audit_log_without_the_token(client, post):  # noqa: F811
    people = seed_people(client)
    token = link(client, post)
    client.post(RESET, json={"token": token, "password": NEW})

    async def events():
        async with session_scope() as session:
            return list(await session.scalars(select(AuditEvent).where(AuditEvent.action == "auth.password_reset")))

    [event] = asyncio.run(events())
    assert (event.actor_email, event.target) == (OWNER, OWNER) and event.tenant_id
    assert token not in event.details and NEW not in event.details
    seen = client.get("/api/v1/audit", headers=people.admin)
    assert seen.status_code != 200 or "auth.password_reset" in seen.text


def test_the_owner_is_told_that_the_password_was_changed(client, post):  # noqa: F811
    seed_people(client)
    token = link(client, post)
    client.post(RESET, json={"token": token, "password": NEW})
    told = post.to(OWNER)[-1]
    assert told["Subject"] == "Your password was changed"
    assert "your API keys and the connections of your AI apps" in body(told) and "http" not in body(told) and NEW not in body(told)


def test_the_platform_admin_can_use_it_too(client, post):  # noqa: F811
    email = os.environ["ADMIN_BOOTSTRAP_EMAIL"]
    token = link(client, post, email)
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200
    assert signs_in(client, NEW, email) == 200


def test_a_changed_password_ends_the_links_from_before(client, post):  # noqa: F811
    people = seed_people(client)
    token = link(client, post)
    changed = client.post(
        "/api/v1/account/password", headers=people.owner, json={"current_password": PASSWORD, "new_password": NEW}
    )
    assert changed.status_code < 300, changed.text
    answer = client.post(RESET, json={"token": token, "password": "yet-another-password"})
    assert (answer.status_code, answer.json()["detail"]) == (400, GONE)
    assert signs_in(client, NEW) == 200


def test_a_changed_address_ends_the_links_from_before(client, post):  # noqa: F811
    people = seed_people(client)
    token = link(client, post)
    moved = client.patch(
        "/api/v1/account", headers=people.owner,
        json={"full_name": "Olive Owner", "email": "olive@safe.example", "current_password": PASSWORD},
    )
    assert moved.status_code == 200, moved.text
    answer = client.post(RESET, json={"token": token, "password": NEW})
    assert (answer.status_code, answer.json()["detail"]) == (400, GONE)
    assert signs_in(client, PASSWORD, "olive@safe.example") == 200


def test_a_changed_name_leaves_the_link_working(client, post):  # noqa: F811
    people = seed_people(client)
    token = link(client, post)
    renamed = client.patch("/api/v1/account", headers=people.owner, json={"full_name": "Another Name", "email": OWNER})
    assert renamed.status_code == 200, renamed.text
    assert client.post(RESET, json={"token": token, "password": NEW}).status_code == 200
