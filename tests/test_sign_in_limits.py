"""Nobody can keep guessing a password or a code, on any way in."""

import asyncio
import re
import time

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.rate_limit import InMemoryRateLimiter
from app.services import totp
from app.services.sign_in_limits import (
    ACCOUNT_FAILURES,
    CODE_FAILURES,
    SignInLimits,
    TooManyAttempts,
    WrongSecret,
)
from tests.plugin_people import PASSWORD, seed_people

OWNER = "owner@acme.example"
MEMBER = "member@acme.example"


def csrf_token(client: TestClient, path: str) -> str:
    # Not conftest's own helper: importing that file again makes new settings for every later test.
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text).group(1)


def come_from(client: TestClient, address: str) -> None:
    client._transport.client = (address, 50000)


def sign_in(client: TestClient, password: str = PASSWORD, email: str = OWNER, **more):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password, **more})


def sign_in_on_the_old_page(client: TestClient, password: str = PASSWORD, email: str = OWNER):
    token = csrf_token(client, "/auth/login")
    return client.post(
        "/auth/login",
        data={"email": email, "password": password, "csrf_token": token, "next_url": "/dashboard"},
        follow_redirects=False,
    )


def fail(client: TestClient, times: int, email: str = OWNER) -> None:
    for _ in range(times):
        assert sign_in(client, "wrong", email).status_code == 401


def refused(answer) -> bool:
    return answer.status_code == 429 and 0 < int(answer.headers["Retry-After"]) <= 900


def turn_on_second_step(client: TestClient, headers: dict[str, str]) -> str:
    secret = client.post("/api/v1/account/2fa/setup", headers=headers).json()["secret"]
    code = totp._hotp(secret, int(time.time() // totp.PERIOD))
    answer = client.post("/api/v1/account/2fa/enable", headers=headers, json={"code": code})
    assert answer.status_code == 200, answer.text
    return secret


def test_an_address_gets_five_wrong_passwords(client):
    seed_people(client)
    fail(client, 5)
    answer = sign_in(client)  # Also with the right one, or guessing could go on.
    assert refused(answer)
    assert answer.json()["detail"] == "Too many attempts. Try again in 5 minutes."
    assert refused(sign_in(client, "wrong", MEMBER))
    come_from(client, "203.0.113.7")
    assert sign_in(client).status_code == 200


def test_the_answer_does_not_tell_whether_an_account_exists(client, monkeypatch):
    seed_people(client)
    checked = []
    from app.modules.auth.service import AuthService

    check = AuthService.verify_password
    monkeypatch.setattr(
        AuthService, "verify_password", lambda *args: checked.append(1) or check(*args)
    )
    answers = []
    for address, email in (("203.0.113.1", OWNER), ("203.0.113.2", "nobody@acme.example")):
        come_from(client, address)
        answers.append([
            (a.status_code, a.json()) for a in (sign_in(client, "wrong", email) for _ in range(6))
        ])
    assert answers[0] == answers[1]
    assert answers[0][-1][0] == 429
    assert len(checked) == 10  # As much work for an account that doesn't exist.


@pytest.mark.parametrize("email", [OWNER, "nobody@acme.example"])
def test_an_account_is_held_from_all_addresses_together(client, email):
    seed_people(client)
    for n in range(ACCOUNT_FAILURES):
        come_from(client, f"203.0.113.{n}")
        fail(client, 1, email if n % 2 else email.upper())
    come_from(client, "198.51.100.1")
    assert refused(sign_in(client, PASSWORD, email))
    assert sign_in(client, PASSWORD, MEMBER).status_code == 200


def test_only_failures_count(client):
    seed_people(client)
    for _ in range(3):
        fail(client, 1)
        for _ in range(4):
            assert sign_in(client).status_code == 200
    fail(client, 2)
    assert refused(sign_in(client))


def test_asking_for_the_code_is_not_a_failure_but_a_wrong_code_is(client):
    people = seed_people(client)
    secret = turn_on_second_step(client, people.owner)
    for _ in range(8):
        assert sign_in(client).json() == {"detail": "2fa_required"}
    for n in range(CODE_FAILURES):
        come_from(client, f"203.0.113.{n}")
        assert sign_in(client, code="000000").status_code == 401
    come_from(client, "198.51.100.1")
    right = totp._hotp(secret, int(time.time() // totp.PERIOD) + 1)
    assert refused(sign_in(client, code=right))
    assert sign_in(client).json() == {"detail": "2fa_required"}


def test_the_old_page_shares_the_limit(client):
    seed_people(client)
    fail(client, 3)
    for _ in range(2):
        assert sign_in_on_the_old_page(client, "a-wrong-password").status_code == 401
    answer = sign_in_on_the_old_page(client)
    assert refused(answer)
    assert "Too many attempts. Try again in 5 minutes." in answer.text
    assert refused(sign_in(client))


@pytest.mark.parametrize("what", ["password", "email", "second step"])
def test_confirming_with_the_password_is_limited_too(client, what):
    people = seed_people(client)

    def confirm(password: str, *, mistake: bool = False):
        if what == "password":
            body = {"current_password": password, "new_password": "x" if mistake else "another-long-one"}
            return client.post("/api/v1/account/password", headers=people.owner, json=body)
        if what == "email":
            body = {
                "full_name": "Olive",
                "email": MEMBER if mistake else "new@acme.example",
                "current_password": password,
            }
            return client.patch("/api/v1/account", headers=people.owner, json=body)
        return client.post(
            "/api/v1/account/2fa/disable", headers=people.owner, json={"password": password}
        )

    if what != "second step":
        for _ in range(7):
            assert confirm(PASSWORD, mistake=True).status_code == 400
    for _ in range(5):
        assert confirm("wrong").status_code == 400
    assert refused(confirm(PASSWORD))
    assert refused(sign_in(client))


def test_a_name_can_be_changed_while_the_limit_is_reached(client):
    people = seed_people(client)
    fail(client, 5)
    body = {"full_name": "Olive", "email": OWNER}
    assert client.patch("/api/v1/account", headers=people.owner, json=body).status_code == 200


def test_the_old_profile_says_it_in_place(client):
    seed_people(client)
    assert sign_in_on_the_old_page(client).status_code == 303
    token = csrf_token(client, "/account")
    fail(client, 5, MEMBER)
    for path, data in (
        ("password", {"new_password": "another-long-one", "confirm_password": "another-long-one"}),
        ("profile", {"full_name": "Olive", "email": "new@acme.example"}),
    ):
        answer = client.post(
            f"/account/{path}",
            data={"current_password": PASSWORD, "csrf_token": token, **data},
            follow_redirects=False,
        )
        assert answer.status_code == 303
        assert "Too%20many%20attempts" in answer.headers["location"]


def test_invites_are_limited_by_address(client):
    people = seed_people(client)
    invite = client.post(
        "/api/v1/team/invites", headers=people.owner, json={"email": "new@acme.example", "role": "member"}
    )
    assert invite.status_code in {200, 201}, invite.text
    token = invite.json()["accept_url"].split("token=")[1]

    def accept(token: str, password: str = PASSWORD):
        body = {"token": token, "full_name": "Nia", "password": password}
        return client.post("/api/v1/auth/accept-invite", json=body)

    for _ in range(7):
        assert accept(token, "tooshort").status_code == 422
    for _ in range(5):
        assert accept("made-up").status_code == 404
    assert refused(accept(token))
    come_from(client, "203.0.113.7")
    assert accept(token).status_code == 200


def limits(address: str = "203.0.113.1", limiter: InMemoryRateLimiter | None = None) -> SignInLimits:
    return SignInLimits(limiter or InMemoryRateLimiter(), get_settings(), address)


def test_many_at_the_same_moment_do_not_slip_through():
    looked = 0

    async def guess(on: SignInLimits) -> None:
        nonlocal looked
        async with on.attempt(OWNER):
            looked += 1
            await asyncio.sleep(0.01)
            raise WrongSecret("Invalid credentials.")

    async def run() -> list:
        shared = limits()
        return await asyncio.gather(*(guess(shared) for _ in range(20)), return_exceptions=True)

    outcomes = asyncio.run(run())
    assert looked == 5
    assert sum(isinstance(o, TooManyAttempts) for o in outcomes) == 15


def test_an_attempt_that_is_broken_off_counts():
    """Otherwise hanging up early would be a way to guess for free."""

    async def run() -> None:
        shared = limits()
        for _ in range(5):
            with pytest.raises(asyncio.CancelledError):
                async with shared.attempt(OWNER):
                    raise asyncio.CancelledError
        with pytest.raises(TooManyAttempts):
            async with shared.attempt(OWNER):
                pass

    asyncio.run(run())


@pytest.mark.parametrize(
    ("one", "two", "same"),
    [
        ("2001:db8:1:2::1", "2001:db8:1:2:ffff::9", True),
        ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
        ("::ffff:203.0.113.1", "203.0.113.1", True),
        ("::ffff:203.0.113.1", "::ffff:203.0.113.2", False),
    ],
)
def test_a_whole_ipv6_network_is_one_address(one, two, same):
    async def run() -> bool:
        limiter = InMemoryRateLimiter()
        for n in range(5):
            with pytest.raises(WrongSecret):
                async with limits(one, limiter).attempt(f"{n}@acme.example"):
                    raise WrongSecret("no")
        try:
            async with limits(two, limiter).attempt("6@acme.example"):
                return False
        except TooManyAttempts:
            return True

    assert asyncio.run(run()) is same


def test_no_limit_per_address_when_it_is_set_to_none(monkeypatch):
    monkeypatch.setattr(get_settings(), "login_rate_limit_attempts", 0)

    async def run() -> None:
        shared = limits()
        for n in range(20):
            with pytest.raises(WrongSecret):
                async with shared.attempt(f"{n}@acme.example"):
                    raise WrongSecret("no")

    asyncio.run(run())


def test_the_limiter_forgets_what_is_over(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.rate_limit.monotonic", lambda: now[0])

    async def run() -> int:
        limiter = InMemoryRateLimiter()
        for n in range(500):
            await limiter.check(f"account:{n}", 30, 900)
        now[0] += 901
        await limiter.check("account:new", 30, 900)
        return len(limiter._buckets)

    assert asyncio.run(run()) == 1


def test_giving_one_back_leaves_the_others_as_they_were(monkeypatch):
    """A starts, B is wrong, then A turns out right: B's still counts for as long as it should."""
    now = 1000.0
    monkeypatch.setattr("app.rate_limit.monotonic", lambda: now)

    async def run() -> bool:
        nonlocal now
        limiter = InMemoryRateLimiter()
        first = await limiter.check("key", 1 + 1, 60)
        now += 50
        await limiter.check("key", 1 + 1, 60)
        await limiter.give_back("key", first.counted_at)
        now += 20  # 70 seconds after A, 20 after B
        return (await limiter.check("key", 1, 60)).allowed

    assert asyncio.run(run()) is False
