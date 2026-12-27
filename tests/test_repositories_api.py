"""`/api/v1/repositories/*`: a team's deploy keys, for the console, the CLI and AI apps."""

import asyncio

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, DeployKey
from tests.plugin_people import seed_people
from tests.test_deploy_keys import ONE, TWO, Host

API = "/api/v1/repositories"
SHOP = "https://github.com/acme/shop"
OWN = "git@git.example.com:acme/shop.git"


@pytest.fixture
def git(client, monkeypatch):
    host = Host()

    async def readable(self, git_url, **more):
        return await host.readable(git_url, **more)

    monkeypatch.setattr("app.services.builder.Builder.readable", readable)
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    return host


@pytest.fixture
def people(client):
    return seed_people(client)


def stored() -> list[DeployKey]:
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(DeployKey)))

    return asyncio.run(read())


def test_make_paste_and_check(client, people, git):
    made = client.post(f"{API}/key", json={"repository": SHOP}, headers=people.owner)
    assert made.status_code == 201, made.text
    key = made.json()
    assert key["in_use"] is None and key["waiting"]["public_key"].startswith("ssh-ed25519 ")
    assert (key["repository"], key["address"]) == ("github.com/acme/shop", "git@github.com:acme/shop.git")
    assert key["add_url"] == "https://github.com/acme/shop/settings/keys/new"

    first = client.post(f"{API}/check", json={"repository": SHOP}, headers=people.owner).json()
    assert (first["readable"], first["reason"]) == (False, "no_access")
    assert first["message"] == "This repository doesn't know the panel's key."

    git.knows.add(key["waiting"]["public_key"])
    second = client.post(f"{API}/check", json={"repository": "github.com/acme/shop"}, headers=people.admin).json()
    assert (second["readable"], second["message"]) == (True, "The panel can read it.")
    assert second["key"]["waiting"] is None and second["key"]["in_use"]["fingerprint"] == key["waiting"]["fingerprint"]
    shown = client.get(f"{API}/key", params={"repository": "git@github.com:acme/shop.git"}, headers=people.member)
    assert shown.json() == second["key"]


def test_a_member_may_look_and_check_but_not_change(client, people, git):
    client.post(f"{API}/key", json={"repository": OWN}, headers=people.owner)
    assert client.get(f"{API}/key", params={"repository": OWN}, headers=people.member).status_code == 200
    assert client.post(f"{API}/check", json={"repository": OWN}, headers=people.member).status_code == 200
    for refused in (
        client.post(f"{API}/key", json={"repository": OWN}, headers=people.member),
        client.delete(f"{API}/key", params={"repository": OWN}, headers=people.member),
        client.post(f"{API}/host", json={"repository": OWN, "fingerprint": "SHA256:x"}, headers=people.member),
    ):
        assert refused.status_code == 403
    assert len(stored()) == 1


def test_no_answer_holds_the_private_half(client, people, git):
    answers = [client.post(f"{API}/key", json={"repository": OWN}, headers=people.owner)]
    git.knows.add(answers[0].json()["waiting"]["public_key"])
    answers.append(client.post(f"{API}/check", json={"repository": OWN}, headers=people.owner))
    git.identity = TWO
    answers.append(client.post(f"{API}/check", json={"repository": OWN}, headers=people.owner))
    changed = answers[-1].json()
    assert changed["reason"] == "host_changed" and changed["key"]["offered_host_fingerprint"]
    answers.append(client.post(
        f"{API}/host", json={"repository": OWN, "fingerprint": changed["key"]["offered_host_fingerprint"]},
        headers=people.owner,
    ))
    assert answers[-1].status_code == 200 and answers[-1].json()["offered_host_fingerprint"] == ""
    answers.append(client.get(f"{API}/key", params={"repository": OWN}, headers=people.owner))
    (row,) = stored()
    for answer in answers:
        assert "PRIVATE" not in answer.text and row.private_key not in answer.text and "private" not in answer.text
    assert ONE.split()[1] not in answers[-1].text


def test_another_team_sees_and_changes_nothing(client, people, git):
    mine = client.post(f"{API}/key", json={"repository": SHOP}, headers=people.owner).json()
    theirs = client.get(f"{API}/key", params={"repository": SHOP}, headers=people.other).json()
    assert (theirs["in_use"], theirs["waiting"]) == (None, None)
    assert client.delete(f"{API}/key", params={"repository": SHOP}, headers=people.other).status_code == 204
    assert client.get(f"{API}/key", params={"repository": SHOP}, headers=people.owner).json() == mine


def test_making_removing_and_accepting_are_in_the_audit_log(client, people, git):
    key = client.post(f"{API}/key", json={"repository": OWN}, headers=people.owner).json()
    git.knows.add(key["waiting"]["public_key"])
    client.post(f"{API}/check", json={"repository": OWN}, headers=people.owner)
    git.identity = TWO
    offered = client.post(f"{API}/check", json={"repository": OWN}, headers=people.owner).json()["key"]
    client.post(f"{API}/host", json={"repository": OWN, "fingerprint": offered["offered_host_fingerprint"]},
                headers=people.owner)
    assert client.delete(f"{API}/key", params={"repository": OWN}, headers=people.owner).status_code == 204

    async def read():
        async with session_scope() as session:
            found = await session.scalars(select(AuditEvent).where(AuditEvent.action.like("deploy_key.%")))
            return [(event.action, event.target, event.details, event.actor_email) for event in found]

    events = asyncio.run(read())
    assert [event[:2] for event in events] == [
        ("deploy_key.make", "git@git.example.com:acme/shop"), ("deploy_key.host", "git@git.example.com:acme/shop"),
        ("deploy_key.remove", "git@git.example.com:acme/shop"),
    ]
    assert events[0][2] == key["waiting"]["fingerprint"] and events[0][3] == "owner@acme.example"
    assert stored() == []


@pytest.mark.parametrize(("address", "words"), [
    ("https://me:word@github.com/a/b", "Leave the user name and password out"),
    ("nothing", "Enter the address of the repository"),
    ("https://git.example.com/acme/shop", "enter the SSH address"),
])
def test_an_address_that_wont_do(client, people, git, address, words):
    refused = client.post(f"{API}/key", json={"repository": address}, headers=people.owner)
    assert refused.status_code == 422 and words in refused.json()["detail"]
    assert stored() == []


def test_a_wrong_fingerprint_accepts_nothing(client, people, git):
    client.post(f"{API}/key", json={"repository": OWN}, headers=people.owner)
    refused = client.post(f"{API}/host", json={"repository": OWN, "fingerprint": "SHA256:other"}, headers=people.owner)
    assert refused.status_code == 409


def test_nothing_is_asked_while_provider_actions_are_off(client, people, git, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", False)
    assert client.post(f"{API}/key", json={"repository": SHOP}, headers=people.owner).status_code == 201
    assert client.post(f"{API}/check", json={"repository": SHOP}, headers=people.owner).status_code == 403
    assert git.asked == []


def test_signed_out(client):
    assert client.get(f"{API}/key", params={"repository": SHOP}).status_code == 401
