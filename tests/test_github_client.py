"""What is asked of GitHub, and what an answer means."""

import asyncio
import base64
import json
import time

import pytest

from app.services.github_app import (
    AccessGone,
    AppKeys,
    GitHubApp,
    NotNow,
    SetupBroken,
    Suspended,
    convert,
)
from tests.github_fakes import PEM, FakeGitHub

KEYS = AppKeys("Iv1.abc", "client-secret", PEM)


@pytest.fixture
def github():
    made = FakeGitHub()
    made.repo(1, "acme/shop", people={"ada": "admin", "ben": "push"}, branches={"main": "a" * 40, "feat/x y": "b" * 40})
    made.repo(2, "acme/wiki", people={"ada": "pull"})
    made.install(50, "acme", 1, 2)
    return made


def run(github, work):
    return asyncio.run(work(GitHubApp(KEYS, github.transport)))


def test_it_says_who_it_is(github):
    run(github, lambda app: app.token(50, 1))
    (asked,) = github.asked
    _, claims, _ = asked.headers["authorization"].removeprefix("Bearer ").split(".")
    said = json.loads(base64.urlsafe_b64decode(claims + "=="))
    now = time.time()
    assert said["iss"] == "Iv1.abc" and now - 65 <= said["iat"] <= now - 55 and now + 400 < said["exp"] <= now + 540


def test_a_token_is_for_one_repository_and_only_reads(github):
    github.repos[1].name = "acme/store"
    assert run(github, lambda app: app.token(50, 1)) == ("ghs_50_1", "acme/store")
    assert json.loads(github.asked[0].content) == {"repository_ids": [1], "permissions": {"contents": "read"}}


@pytest.mark.parametrize(("answer", "problem"), [
    ((401, "Bad credentials"), SetupBroken), ((404, "Not Found"), AccessGone), ((422, "no such repository"), AccessGone),
    ((403, "Resource not accessible"), AccessGone), ((403, "API rate limit exceeded"), NotNow),
    ((429, "You have exceeded a secondary rate limit"), NotNow), ((500, "oops"), NotNow),
    ((403, "This installation has been suspended"), Suspended),
])
def test_what_a_refusal_means(github, answer, problem):
    github.answers["/app/installations/50"] = answer
    with pytest.raises(problem) as said:
        run(github, lambda app: app.token(50, 1))
    assert answer[1] not in str(said.value)
    assert len(github.asked) == 1


@pytest.mark.parametrize("repositories", [None, [], [{"id": 9, "full_name": "evil/shop"}]])
def test_a_token_for_something_else_is_none(github, repositories, monkeypatch):
    async def made(*_, **__):
        return {"token": "ghs_x", "repositories": repositories}

    monkeypatch.setattr(GitHubApp, "_token", made)
    with pytest.raises(AccessGone):
        run(github, lambda app: app.token(50, 1))


def test_the_newest_commit_of_a_branch(github):
    async def heads(app):
        return [await app.head(50, 1, branch) for branch in ("main", "feat/x y", "gone", "../../2/git/ref/heads/main")]

    assert run(github, heads) == ["a" * 40, "b" * 40, None, None]


def theirs(github, login="ada", code="good"):
    github.signed_in = login

    async def look(app):
        async with app.person(code, "verifier") as person:
            return await person.login(), await person.installations()

    return run(github, look)


def test_only_what_somebody_administers_counts(github):
    login, (acme,) = theirs(github)
    assert (login, acme.id, acme.account, [r.full_name for r in acme.repositories], acme.left_out) == (
        "ada", 50, "acme", ["acme/shop"], 1
    )
    _, (acme,) = theirs(github, "ben")
    assert acme.repositories == () and acme.left_out == 1


def test_a_missing_field_gives_nothing(github, monkeypatch):
    monkeypatch.setattr(FakeGitHub, "_shown", lambda self, repo, login="": {"id": repo.id, "full_name": repo.name})
    _, (acme,) = theirs(github)
    assert acme.repositories == ()


def test_many_pages_are_all_read_or_none(github):
    for number in range(100, 350):
        github.repo(number, f"acme/r{number}", people={"ada": "admin"})
    github.install(50, "acme", 1, *range(100, 350))
    _, (acme,) = theirs(github)
    assert len(acme.repositories) == 251
    github.answers["/user/installations/50/repositories"] = (502, "bad gateway")
    with pytest.raises(NotNow):
        theirs(github)
    assert github.given_back == ["ghu_ada", "ghu_ada"]


def test_a_code_that_is_no_good(github):
    with pytest.raises(NotNow):
        theirs(github, code="bad")
    assert github.given_back == []


def test_what_is_given_to_the_repositories_of_an_account(github):
    assert run(github, lambda app: app.readable(50)) == {1, 2}


@pytest.mark.parametrize("code", ["../../user", "", "a b", "x" * 300])
def test_a_made_up_code_leads_nowhere(github, code):
    with pytest.raises(NotNow):
        asyncio.run(convert(code, github.transport))
    assert github.asked == []


def test_nothing_secret_is_in_what_can_be_printed():
    assert "client-secret" not in repr(KEYS) and "PRIVATE" not in repr(KEYS)
