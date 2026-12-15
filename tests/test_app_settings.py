"""An app's Git, build and health check settings, deploying it again, and listing deployments."""

import asyncio

import pytest

from app.modules.deploys.app_settings import clean_repository, without_password
from app.services.docker_engine import DockerEngineError
from tests.deploy_fakes import GIT, SECOND, first_deploy, host, settled  # noqa: F401
from tests.plugin_people import seed_people, team_id

API = "/api/v1"


@pytest.fixture
def people(client, host):  # noqa: F811
    signed_in = seed_people(client)

    async def deploy():
        await first_deploy(await team_id("acme"))

    asyncio.run(deploy())
    return signed_in


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("github.com/acme/shop", "https://github.com/acme/shop"),
        (" https://git.example/acme/shop.git ", "https://git.example/acme/shop.git"),
        ("git@github.com:acme/shop.git", "git@github.com:acme/shop.git"),
        ("ssh://git@git.example:2222/acme/shop", "ssh://git@git.example:2222/acme/shop"),
    ],
)
def test_repository_addresses(typed, kept):
    assert clean_repository(typed) == kept


@pytest.mark.parametrize(
    "typed",
    [
        "", "shop", "/etc", "file:///etc", "ext::sh -c id", "--upload-pack=x", "https://", "https://github.com",
        "https://git hub.com/a", "ftp://git.example/a", "https://me:secret@github.com/a/b",
        "https://token@github.com/a/b", "http://[::1", "git@github.com:a;b",
    ],
)
def test_other_addresses_are_refused(typed):
    with pytest.raises(DockerEngineError) as refused:
        clean_repository(typed)
    assert refused.value.code == 422
    assert "secret" not in refused.value.message


def test_an_old_address_with_a_password_is_shown_without_it():
    assert without_password("https://me:secret@github.com/a/b") == "https://github.com/a/b"
    assert without_password("git@github.com:a/b") == "git@github.com:a/b"


def test_settings_start_from_the_first_deployment_and_can_change(client, people):
    url = f"{API}/deploys/blog/settings"
    assert client.get(url, headers=people.owner).json() == {
        "repository": GIT, "branch": "main", "folder": "", "build_command": "", "start_command": "",
        "health_path": "", "health_seconds": 60,
    }
    hook = client.post(f"{API}/deploy-hooks", headers=people.owner, json={"project": "blog", "git_url": GIT}).json()
    changed = client.patch(
        url, headers=people.owner,
        json={"branch": "release/2", "folder": "./apps//web/", "build_command": "pnpm build",
              "health_path": "/health?full=1", "health_seconds": 30},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json() == {
        "repository": GIT, "branch": "release/2", "folder": "apps/web", "build_command": "pnpm build",
        "start_command": "", "health_path": "/health?full=1", "health_seconds": 30,
    }
    assert client.get(url, headers=people.owner).json() == changed.json()
    # A push to the new branch is what deploys now.
    hooks = {h["id"]: h for h in client.get(f"{API}/deploy-hooks", headers=people.owner).json()}
    assert hooks[hook["id"]]["ref"] == "release/2"


@pytest.mark.parametrize(
    "change",
    [
        {"branch": ""}, {"branch": "-x"}, {"branch": "a b"}, {"branch": "a..b"}, {"folder": "../x"},
        {"folder": "a/../../b"}, {"build_command": "a\nb"}, {"start_command": "x" * 501},
        {"health_path": "health"}, {"health_path": "/a b"}, {"health_seconds": 0}, {"health_seconds": 601},
        {"repository": "file:///etc"},
    ],
)
def test_settings_that_cannot_work_are_refused(client, people, change):
    url = f"{API}/deploys/blog/settings"
    before = client.get(url, headers=people.owner).json()
    assert client.patch(url, headers=people.owner, json=change).status_code == 422
    assert client.get(url, headers=people.owner).json() == before


def test_only_the_team_itself_gets_in(client, people):
    for method, path, body in (
        ("GET", "/deploys/blog/settings", None),
        ("PATCH", "/deploys/blog/settings", {"branch": "x"}),
        ("POST", "/deploys/blog/redeploy", {}),
    ):
        assert client.request(method, API + path, headers=people.other, json=body).status_code == 404
        assert client.request(method, API + path, json=body).status_code == 401
    assert client.get(f"{API}/deploys?project=blog", headers=people.other).json() == []


def test_redeploy_and_list(client, people, host):  # noqa: F811
    host.next = SECOND
    answer = client.post(f"{API}/deploys/blog/redeploy", headers=people.owner, json={})
    assert answer.status_code == 200, answer.text
    for _ in range(100):
        newest = client.get(f"{API}/deploys?project=blog&limit=1", headers=people.owner)
        if newest.json()[0]["status"] == "ready":
            break
    row = newest.json()[0]
    assert newest.headers["X-Total-Count"] == "2"
    assert (row["id"], row["commit"], row["commit_message"], row["kind"]) == (
        answer.json()["deployment_id"], SECOND, "Change 2", "deployment",
    )
    assert row["started_by"] == "Acme Owner"
    assert [s["name"] for s in row["steps"]] == ["code", "build", "health", "live"]
    every = client.get(f"{API}/deploys", headers=people.owner).json()
    assert len(every) == 2
    assert client.get(f"{API}/deploys?project=shop", headers=people.owner).json() == []
    after = client.get(f"{API}/deploys", params={"since": row["created_at"]}, headers=people.owner).json()
    assert [d["id"] for d in after] == [row["id"]]
    assert client.get(f"{API}/deploys?offset=1", headers=people.owner).json() == every[1:]
