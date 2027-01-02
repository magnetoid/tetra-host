"""Setting GitHub up, and who gets which repository by connecting."""

import asyncio
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser
from app.models.github import (
    GitHubAppSetup,
    GitHubConnection,
    GitHubLink,
    GitHubRepository,
    GitHubTrip,
)
from app.modules.github import trips
from app.modules.github.trips import NO_LONGER, Traveller
from app.services import github_app
from app.services.secrets import decrypt
from app.times import utc_now
from tests.github_fakes import PEM, SECRET, FakeGitHub, connect_by, set_up_by, state_of
from tests.plugin_people import seed_people, sign_in, team_id
from tests.test_audit_sign_in import events

ADMIN, TEAM = "/api/v1/admin/github", "/api/v1/github"


@pytest.fixture
def github(monkeypatch):
    made = FakeGitHub()
    made.repo(1, "acme/shop", people={"ada": "admin", "ben": "push", "eve": "pull"})
    made.repo(2, "acme/docs", private=False, people={"ada": "push", "ben": "admin"})
    made.install(50, "acme", 1, 2)
    monkeypatch.setattr(github_app, "TRANSPORT", made.transport)
    return made


@pytest.fixture
def people(client, github, monkeypatch):
    monkeypatch.setattr(get_settings(), "base_url", "https://panel.example")
    monkeypatch.setattr(get_settings(), "console_url", "https://console.example")
    return seed_people(client)


@pytest.fixture
def ready(client, people):
    set_up_by(client, people.platform)
    return people


def saved(model, *where):
    async def inside():
        async with session_scope() as session:
            return list(await session.scalars(select(model).where(*where)))

    return asyncio.run(inside())


def change(statement) -> None:
    async def inside():
        async with session_scope() as session:
            await session.execute(statement)

    asyncio.run(inside())


def names(client, who, **params) -> list[str]:
    answer = client.get(f"{TEAM}/repositories", headers=who, params=params)
    assert answer.status_code == 200, answer.text
    return [one["name"] for one in answer.json()["repositories"]]


# ── The setup ──────────────────────────────────────────────────────────────


def test_what_github_is_told(client, people):
    went = client.post(f"{ADMIN}/setup", headers=people.platform, json={"organization": "acme-inc"}).json()
    assert went["address"].startswith("https://github.com/organizations/acme-inc/settings/apps/new?state=")
    said = json.loads(went["manifest"])
    assert len(said["name"]) <= 34
    assert said["hook_attributes"] == {"url": "https://panel.example/api/v1/webhooks/github-app", "active": True}
    assert said["redirect_url"] == "https://console.example/auth/github/setup"
    assert said["callback_urls"] == ["https://console.example/auth/github/callback"]
    assert said["request_oauth_on_install"] is True and "setup_url" not in said and said["public"] is True
    assert said["default_events"] == ["push", "repository"]
    assert said["default_permissions"] == {"contents": "read", "metadata": "read", "deployments": "write"}


@pytest.mark.parametrize("name", ["a/b", "-a", "a b", "a?x=1", "a" * 40])
def test_an_organization_is_only_a_name(client, people, name):
    assert client.post(f"{ADMIN}/setup", headers=people.platform, json={"organization": name}).status_code in {400, 422}


@pytest.mark.parametrize("address", ["http://panel.example", "https://localhost", "https://10.0.0.1", "", "https://panel.local"])
@pytest.mark.parametrize("which", ["base_url", "console_url"])
def test_github_must_be_able_to_reach_the_panel(client, people, monkeypatch, which, address):
    monkeypatch.setattr(get_settings(), which, address)
    refused = client.post(f"{ADMIN}/setup", headers=people.platform, json={})
    assert refused.status_code == 409 and which.upper() in refused.json()["detail"]
    assert client.get(ADMIN, headers=people.platform).json()["problem"] == refused.json()["detail"]


def test_its_keys_are_kept_encrypted_and_shown_to_nobody(client, ready):
    (row,) = saved(GitHubAppSetup)
    assert (decrypt(row.private_key_enc), decrypt(row.webhook_secret_enc), decrypt(row.client_secret_enc)) == (
        PEM, SECRET, "client-secret"
    )
    shown = client.get(ADMIN, headers=ready.platform)
    assert shown.json()["ready"] is True and shown.json()["address"] == "https://github.com/apps/tetra-panel-x1"
    for secret in (PEM[40:90], SECRET, "client-secret"):
        assert secret not in shown.text and secret not in row.private_key_enc + row.webhook_secret_enc
    (event,) = events("github_app.setup")
    assert event[2] == "tetra-panel-x1"


def test_a_second_setup_has_to_be_meant(client, ready, github):
    connect_by(client, ready.owner, github)
    assert client.post(f"{ADMIN}/setup", headers=ready.platform, json={}).status_code == 409
    assert len(saved(GitHubRepository)) == 1
    set_up_by(client, ready.platform, replace=True)
    assert saved(GitHubRepository) == saved(GitHubConnection) == [] and len(saved(GitHubAppSetup)) == 1


def test_only_platform_admins_set_it_up(client, people):
    for who in (people.owner, people.admin, people.member):
        assert client.get(ADMIN, headers=who).status_code == 403
        assert client.post(f"{ADMIN}/setup", headers=who, json={}).status_code == 403


# ── Coming back ────────────────────────────────────────────────────────────


def test_only_who_went_can_come_back_and_once(client, ready, github):
    def went(who, path=f"{TEAM}/connect"):
        return state_of(client.post(path, headers=who, json={"replace": True} if path != f"{TEAM}/connect" else {}).json()["address"])

    def back(who, state):
        answer = client.post(f"{TEAM}/connect/finish", headers=who, json={"code": "good", "state": state})
        return answer.status_code, answer.json().get("detail")

    github.asked.clear()
    good = went(ready.owner)
    assert back(ready.admin, good) == back(ready.other, good) == back(ready.owner, "made-up") == (400, NO_LONGER)
    # Of the other kind.
    assert back(ready.platform, went(ready.platform, f"{ADMIN}/setup")) == (400, NO_LONGER)
    late = went(ready.owner)
    change(update(GitHubTrip).values(expires_at=utc_now() - timedelta(seconds=1)))
    assert back(ready.owner, late) == (400, NO_LONGER) and github.asked == []
    good = went(ready.owner)
    assert back(ready.owner, good)[0] == 200
    assert back(ready.owner, good) == (400, NO_LONGER)


def test_it_ends_with_the_sign_in_and_with_the_role(client, ready, github, monkeypatch):
    state = state_of(client.post(f"{TEAM}/connect", headers=ready.owner, json={}).json()["address"])
    import time as clock

    real = clock.time
    monkeypatch.setattr(clock, "time", lambda: real() + 2)  # Two sign-ins of one second look the same.
    again = sign_in(client, "owner@acme.example")
    assert again != ready.owner
    github.asked.clear()
    body = {"code": "good", "state": state}
    assert client.post(f"{TEAM}/connect/finish", headers=again, json=body).json() == {"detail": NO_LONGER}
    change(update(AdminUser).where(AdminUser.email == "owner@acme.example").values(role="member"))
    assert client.post(f"{TEAM}/connect/finish", headers=ready.owner, json=body).status_code == 403
    assert github.asked == [] and saved(GitHubConnection) == []


def test_two_who_come_back_at_once(client, ready):
    async def go():
        async with session_scope() as session:
            person = await session.scalar(select(AdminUser).where(AdminUser.email == "owner@acme.example"))
        who = Traveller.of(person, "Bearer x")
        state = await trips.begin("connect", who)
        found = await asyncio.gather(*(trips.end("connect", who, state) for _ in range(3)), return_exceptions=True)
        return [isinstance(one, GitHubTrip) for one in found]

    assert sorted(asyncio.run(go())) == [False, False, True]


@pytest.mark.parametrize("path", ["https://evil.example", "//evil.example", "/\\evil.example", "x", "/a\nb"])
def test_it_never_leads_to_another_site(client, ready, github, path):
    assert connect_by(client, ready.owner, github, backTo=path).json()["backTo"] == "/"


# ── Connecting ─────────────────────────────────────────────────────────────


def test_signing_in_comes_first(client, ready, github):
    address = client.post(f"{TEAM}/connect", headers=ready.owner, json={"backTo": "/new"}).json()["address"]
    said = {name: value[0] for name, value in parse_qs(urlsplit(address).query).items()}
    assert address.startswith("https://github.com/login/oauth/authorize?")
    assert said["client_id"] == "Iv1.abc" and said["code_challenge_method"] == "S256"
    assert said["redirect_uri"] == "https://console.example/auth/github/callback"
    assert connect_by(client, ready.owner, github, backTo="/new").json() == {"backTo": "/new", "install": "", "nothing": False}
    assert names(client, ready.owner) == ["acme/shop"]
    assert github.given_back == ["ghu_ada"]


def test_without_anything_to_read_people_go_on_to_choose(client, ready, github):
    github.installed.clear()
    went_on = connect_by(client, ready.owner, github, backTo="/new").json()
    assert went_on["install"].startswith("https://github.com/apps/tetra-panel-x1/installations/new?state=")
    github.install(50, "acme", 1)
    # GitHub makes the address of that sign-in itself, so there is no secret of the panel's in it.
    back = client.post(
        f"{TEAM}/connect/finish", headers=ready.owner, json={"code": "good", "state": state_of(went_on["install"])}
    )
    assert back.json() == {"backTo": "/new", "install": "", "nothing": False} and names(client, ready.owner) == ["acme/shop"]
    exchanged = [parse_qs(r.content.decode()) for r in github.asked if r.url.path.endswith("access_token")]
    assert ["code_verifier" in one for one in exchanged] == [True, False]


def test_somebody_who_gives_nothing_isnt_sent_round_and_round(client, ready, github):
    answer = connect_by(client, ready.owner, github, "eve", choose=True)
    assert answer.status_code == 200 and answer.json() == {"backTo": "/", "install": "", "nothing": True}
    assert saved(GitHubConnection) == saved(GitHubRepository) == []


def test_a_helper_of_a_company_gets_none_of_its_code(client, ready, github):
    connect_by(client, ready.other, github, "ben")
    assert names(client, ready.other) == ["acme/docs"]
    (shown,) = client.get(TEAM, headers=ready.other).json()["connections"]
    assert (shown["account"], shown["repositories"], shown["leftOut"], shown["githubLogin"]) == ("acme", 1, 1, "ben")


def test_a_second_person_adds_and_takes_nothing_away(client, ready, github):
    connect_by(client, ready.owner, github, "ada")
    connect_by(client, ready.admin, github, "ben")
    assert sorted(names(client, ready.member)) == ["acme/docs", "acme/shop"]
    (shown,) = client.get(TEAM, headers=ready.member).json()["connections"]
    assert shown["repositories"] == 2 and shown["leftOut"] == 0
    assert [event[3] for event in events("github_app.connect")] == [
        "As ada at GitHub, 1 repository", "As ben at GitHub, 1 repository"
    ]


def test_half_an_answer_changes_nothing(client, ready, github):
    connect_by(client, ready.owner, github)
    github.answers["/user/installations/50"] = (502, "bad gateway")
    assert connect_by(client, ready.owner, github).status_code == 502
    assert names(client, ready.owner) == ["acme/shop"] and github.given_back == ["ghu_ada"] * 2


def test_a_new_name_is_taken_over(client, ready, github):
    connect_by(client, ready.owner, github)
    github.repos[1].name = "acme/store"
    connect_by(client, ready.owner, github)
    assert names(client, ready.owner) == ["acme/store"] and len(saved(GitHubRepository)) == 1


def test_teams_with_the_same_account_see_their_own(client, ready, github):
    connect_by(client, ready.owner, github, "ada")
    connect_by(client, ready.other, github, "ben")
    assert names(client, ready.owner) == ["acme/shop"] and names(client, ready.other) == ["acme/docs"]
    (mine,), (theirs,) = (
        client.get(TEAM, headers=who).json()["connections"] for who in (ready.owner, ready.other)
    )
    assert client.delete(f"{TEAM}/connections/{theirs['id']}", headers=ready.owner).status_code == 404
    assert client.delete(f"{TEAM}/connections/{mine['id']}", headers=ready.owner).status_code == 204
    assert names(client, ready.owner) == [] and names(client, ready.other) == ["acme/docs"]
    # At GitHub nothing is taken away: the other team has the same account.
    assert not [path for path in github.paths("DELETE") if "installations" in path]
    assert [event[2] for event in events("github_app.disconnect")] == ["acme"]


def test_members_look_and_dont_connect(client, ready, github):
    connect_by(client, ready.owner, github)
    (shown,) = client.get(TEAM, headers=ready.member).json()["connections"]
    assert client.post(f"{TEAM}/connect", headers=ready.member, json={}).status_code == 403
    assert client.delete(f"{TEAM}/connections/{shown['id']}", headers=ready.member).status_code == 403


def test_a_key_cant_go_to_github(client, ready):
    key = client.post("/api/v1/account/tokens", headers=ready.owner, json={"name": "x", "scope": "full"}).json()
    who = {"Authorization": f"Bearer {key['token']}"}
    assert client.get(TEAM, headers=who).status_code == 200
    assert client.post(f"{TEAM}/connect", headers=who, json={}).status_code == 403


def test_a_key_can_end_a_connection_as_tetra_does(client, ready, github):
    connect_by(client, ready.owner, github)
    key = client.post("/api/v1/account/tokens", headers=ready.owner, json={"name": "x", "scope": "full"}).json()
    who = {"Authorization": f"Bearer {key['token']}"}
    (shown,) = client.get(TEAM, headers=who).json()["connections"]
    assert client.delete(f"{TEAM}/connections/{shown['id']}", headers=who).status_code == 204
    assert client.get(TEAM, headers=who).json()["connections"] == []


def test_before_the_setup(client, people):
    assert client.get(TEAM, headers=people.owner).json() == {"ready": False, "connections": []}
    assert client.post(f"{TEAM}/connect", headers=people.owner, json={}).status_code == 409


# ── The list ───────────────────────────────────────────────────────────────


def test_the_list_is_searched_and_has_pages(client, ready, github):
    for number in range(100, 140):
        github.repo(number, f"acme/r{number}_x", people={"ada": "admin"})
    github.install(50, "acme", 1, *range(100, 140))
    connect_by(client, ready.owner, github)
    first = client.get(f"{TEAM}/repositories", headers=ready.owner).json()
    assert (first["total"], first["pages"], len(first["repositories"])) == (41, 2, 30)
    assert len(names(client, ready.owner, page=2)) == 11 and len(names(client, ready.owner, page=99)) == 11
    assert names(client, ready.owner, search="SHOP acme") == ["acme/shop"]
    assert names(client, ready.owner, search="r12%") == [] and len(names(client, ready.owner, search="r12")) == 10


def test_an_old_proof_and_a_paused_account(client, ready, github):
    connect_by(client, ready.owner, github)
    listed = lambda: client.get(f"{TEAM}/repositories", headers=ready.owner).json()["repositories"]  # noqa: E731
    assert [one["fresh"] for one in listed()] == [True]
    change(update(GitHubRepository).values(proven_at=utc_now() - timedelta(days=8)))
    assert [one["fresh"] for one in listed()] == [False]
    change(update(GitHubConnection).values(suspended=True))
    assert listed() == []


def test_it_says_which_apps_are_made_from_it(client, ready, github):
    connect_by(client, ready.owner, github)

    async def link():
        async with session_scope() as session:
            for slug, project in (("acme", "shop"), ("other", "theirs")):
                session.add(GitHubLink(
                    tenant_id=await team_id(slug), project=project, repository_id=1, full_name="acme/shop"
                ))

    asyncio.run(link())
    listed = client.get(f"{TEAM}/repositories", headers=ready.owner).json()["repositories"]
    assert [one["apps"] for one in listed] == [["shop"]]
    assert client.get(TEAM, headers=ready.owner).json()["connections"][0]["apps"] == ["shop"]
    assert client.get(ADMIN, headers=ready.platform).json()["apps"] == 2
