"""Who signed in, from where, and who may see that."""

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import AdminUser
from app.models.audit import AuditEvent
from app.modules.auth import service as auth_service
from app.services import totp
from app.services.audit import forget_addresses
from tests import test_sso_api as sso
from tests.plugin_people import PASSWORD, seed_people, team_id

OWNER = "owner@acme.example"
MEMBER = "member@acme.example"
HERE = "203.0.113.7"


@pytest.fixture
def people(client):
    people = seed_people(client)
    come_from(client, HERE)
    return people


def come_from(client, address: str) -> None:
    client._transport.client = (address, 50000)


def events(*actions: str) -> list[tuple[str, str, str, str]]:
    async def read():
        async with session_scope() as session:
            rows = await session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
            return [(e.actor_email, e.action, e.target, e.details) for e in rows if not actions or e.action in actions]

    return asyncio.run(read())


def soon(*actions: str, count: int = 1):
    """What is written after the answer has gone out."""
    for _ in range(100):
        if len(events(*actions)) >= count:
            break
        time.sleep(0.02)
    return events(*actions)


def sign_in(client, password: str = PASSWORD, email: str = OWNER, **more):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password, **more})


def second_step(client, headers) -> str:
    secret = client.post("/api/v1/account/2fa/setup", headers=headers).json()["secret"]
    code = totp._hotp(secret, int(time.time() // totp.PERIOD))
    assert client.post("/api/v1/account/2fa/enable", headers=headers, json={"code": code}).status_code == 200
    return secret


def test_signing_in_with_a_password(client, people):
    assert sign_in(client).status_code == 200
    assert events() == [(OWNER, "auth.sign_in", OWNER, f"password, {HERE}")]


def test_with_a_code_too(client, people):
    secret = second_step(client, people.owner)
    assert sign_in(client).status_code == 401  # It asks for the code, which is no sign-in yet.
    assert events("auth.sign_in") == []
    code = totp._hotp(secret, int(time.time() // totp.PERIOD) + 1)
    assert sign_in(client, code=code).status_code == 200
    assert events("auth.sign_in") == [(OWNER, "auth.sign_in", OWNER, f"password and code, {HERE}")]


def test_an_address_of_version_six_is_kept_as_its_network(client, people):
    come_from(client, "2001:db8:1:2:3:4:5:6")
    sign_in(client)
    assert events()[0][3] == "password, 2001:db8:1:2::/64"


def test_the_old_page(client, people):
    def token(path: str) -> str:
        return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text)[1]

    form = {"email": OWNER, "password": PASSWORD, "csrf_token": token("/auth/login")}
    assert client.post("/auth/login", data=form, follow_redirects=False).status_code == 303
    client.post("/auth/logout", data={"csrf_token": token("/account")}, follow_redirects=False)
    assert events() == [
        (OWNER, "auth.sign_in", OWNER, f"password, {HERE}"), (OWNER, "auth.sign_out", OWNER, HERE),
    ]


def test_signing_out_of_a_stopped_account(client, people):
    """The old page lets such a person do nothing else, and once not even this."""
    def token(path: str) -> str:
        return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text)[1]

    form = {"email": OWNER, "password": PASSWORD, "csrf_token": token("/auth/login")}
    client.post("/auth/login", data=form, follow_redirects=False)
    client.post("/api/v1/tenants/acme/suspend", headers=people.platform)
    out = client.post("/auth/logout", data={"csrf_token": token("/dashboard")}, follow_redirects=False)
    assert out.headers["location"] == "/auth/login"
    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    assert events()[-1] == (OWNER, "auth.sign_out", OWNER, HERE)


def test_signing_out(client, people):
    assert client.post("/api/v1/auth/logout", headers=people.member).status_code == 200
    assert events() == [(MEMBER, "auth.sign_out", MEMBER, HERE)]


def test_a_key_cant_sign_out(client, people):
    """It isn't a sign-in, and it goes on working."""
    key = client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"}).json()["token"]
    client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {key}"})
    assert events("auth.sign_out") == []


def test_signing_in_through_the_teams_own_provider(client, monkeypatch):
    asyncio.run(sso._seed())
    owner = sso._login(client, "owner@acme.test", "owner-password")
    monkeypatch.setattr(sso.sso_module, "request_json", sso._fake_idp())
    sso._configure_sso(client, owner)
    come_from(client, HERE)
    for _ in range(2):
        body = {"code": "abc", "state": sso._state_from_authorize(client), "redirect_uri": sso.REDIRECT_URI}
        assert client.post("/api/v1/auth/sso/callback", json=body).status_code == 200
    assert client.delete("/api/v1/sso", headers=owner).status_code == 200
    who, boss = "sso-user@acme.com", "owner@acme.test"
    assert events()[1:] == [
        (boss, "sso.update", "Acme SSO", "on, https://idp.test"),
        (who, "team.join", who, "member, team sign-in"),
        (who, "auth.sign_in", who, f"team sign-in, {HERE}"),
        (who, "auth.sign_in", who, f"team sign-in, {HERE}"),
        (boss, "sso.delete", "Acme SSO", ""),
    ]
    assert "shhh-secret" not in str(events())


def test_joining_with_an_invitation(client, people):
    invite = {"email": "new@acme.example", "role": "member"}
    token = client.post("/api/v1/team/invites", headers=people.owner, json=invite).json()["token"]
    body = {"token": token, "full_name": "New Person", "password": "another-long-password"}
    assert client.post("/api/v1/auth/accept-invite", json=body).status_code == 200
    assert events()[1:] == [("new@acme.example", "team.join", "new@acme.example", "member")]


def test_wrong_passwords_leave_one_event_when_they_are_stopped(client, people):
    for _ in range(4):
        sign_in(client, "wrong")
    assert events() == []
    for _ in range(6):
        sign_in(client, "wrong")
    assert soon() == [(OWNER, "auth.sign_in_blocked", OWNER, f"wrong passwords, {HERE}")]
    time.sleep(0.2)
    assert len(events()) == 1


def test_wrong_codes_say_so(client, people):
    """Whoever gets there knows the password."""
    second_step(client, people.owner)
    for _ in range(6):
        sign_in(client, code="000000")
    assert soon("auth.sign_in_blocked")[0][3] == f"wrong codes, {HERE}"


def test_guessing_the_password_while_signed_in_counts_too(client, people):
    body = {"current_password": "wrong", "new_password": "another-long-password"}
    for _ in range(6):
        client.post("/api/v1/account/password", headers=people.owner, json=body)
    assert soon() == [(OWNER, "auth.sign_in_blocked", OWNER, f"wrong passwords, {HERE}")]


def test_nobody_is_told_whether_there_is_an_account(client, people, monkeypatch):
    """No event for an address without one, and the answer doesn't wait for the event of another."""
    asked, let_go = [], asyncio.Event()

    async def never(*about):
        asked.append(about)
        await let_go.wait()

    monkeypatch.setattr(auth_service, "_write_blocked", never)
    nobody = [sign_in(client, "wrong", "nobody@acme.example").json() for _ in range(6)]
    come_from(client, "203.0.113.8")
    assert [sign_in(client, "wrong").json() for _ in range(6)] == nobody
    assert len(asked) == 2  # As much work before the answer for both.
    client.portal.call(let_go.set)


def test_an_address_without_an_account_leaves_nothing(client, people):
    for _ in range(6):
        sign_in(client, "wrong", "nobody@acme.example")
    time.sleep(0.3)
    assert events() == []


def test_changes_of_ones_own_account(client, people):
    def patch(**body):
        answer = client.patch("/api/v1/account", headers=people.owner, json=body)
        assert answer.status_code == 200, answer.text

    patch(full_name="Acme Owner", email=OWNER)  # As it was.
    assert events() == []
    patch(full_name="Olive", email=OWNER)
    client.put("/api/v1/account/photo", headers=people.owner, json={"photo": ""})
    patch(full_name="Olive", email="olive@acme.example", current_password=PASSWORD)
    body = {"current_password": PASSWORD, "new_password": "another-long-password"}
    assert client.post("/api/v1/account/password", headers=people.owner, json=body).status_code == 200
    olive = "olive@acme.example"
    assert events() == [
        (OWNER, "account.update", OWNER, "name"),
        (OWNER, "account.update", OWNER, "photo"),
        (OWNER, "account.email_change", olive, f"was {OWNER}"),
        (olive, "auth.password_change", olive, HERE),
    ]


def test_a_refused_change_leaves_nothing(client, people):
    client.patch("/api/v1/account", headers=people.owner, json={
        "full_name": "Olive", "email": MEMBER, "current_password": PASSWORD,
    })
    client.post("/api/v1/account/password", headers=people.owner, json={
        "current_password": PASSWORD, "new_password": "short",
    })
    assert events() == []


def test_events_of_ones_account_carry_the_team(client, people):
    """So that the team still finds them after the person's address changes."""
    second_step(client, people.owner)
    client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"})
    url = {"name": "ops", "url": "https://hooks.example/x", "events": "deploy.error"}
    assert client.post("/api/v1/account/notifications", headers=people.owner, json=url).status_code == 201

    async def teams():
        async with session_scope() as session:
            return set(await session.scalars(select(AuditEvent.tenant_id)))

    assert asyncio.run(teams()) == {asyncio.run(team_id("acme"))}


def test_who_sees_the_sign_ins(client, people):
    second_step(client, people.admin)
    for email in (OWNER, MEMBER):
        sign_in(client, email=email)

    def seen(headers) -> set[tuple[str, str]]:
        found = client.get("/api/v1/console/activity", headers=headers).json()["events"]
        return {(e["actor"], e["action"]) for e in found}

    everything = {
        ("admin@acme.example", "account.2fa_enable"), (OWNER, "auth.sign_in"), (MEMBER, "auth.sign_in"),
    }
    assert seen(people.owner) == seen(people.admin) == everything
    assert seen(people.member) == {(MEMBER, "auth.sign_in")}
    assert seen(people.other) == set()
    log = client.get("/api/v1/audit", headers=people.platform).json()["events"]
    assert everything <= {(e["actor_email"], e["action"]) for e in log}


def test_a_member_still_sees_their_new_address(client, people):
    client.patch("/api/v1/account", headers=people.member, json={
        "full_name": "Acme Member", "email": "mia@acme.example", "current_password": PASSWORD,
    })
    seen = client.get("/api/v1/console/activity", headers=people.member).json()["events"]
    assert [e["action"] for e in seen] == ["account.email_change"]


def test_addresses_are_forgotten_after_90_days(client, people):
    now = datetime.now(UTC)

    async def scenario() -> dict[str, str]:
        async with session_scope() as session:
            for name, action, days in (
                ("old", "auth.sign_in", 91), ("new", "auth.sign_in", 89), ("other", "domain.add", 91),
            ):
                session.add(AuditEvent(
                    actor_email=OWNER, action=action, target=name, details=f"password, {HERE}",
                    created_at=now - timedelta(days=days),
                ))
        assert await forget_addresses(now) == 1
        assert await forget_addresses(now) == 0
        async with session_scope() as session:
            return {e.target: e.details for e in await session.scalars(select(AuditEvent))}

    kept = f"password, {HERE}"
    assert asyncio.run(scenario()) == {"old": "", "new": kept, "other": kept}


def test_a_closed_account_is_still_somebodys(client, people):
    async def close():
        async with session_scope() as session:
            await session.execute(update(AdminUser).where(AdminUser.email == MEMBER).values(is_active=False))

    asyncio.run(close())
    for _ in range(6):
        sign_in(client, email=MEMBER)
    assert soon()[0][:2] == (MEMBER, "auth.sign_in_blocked")
