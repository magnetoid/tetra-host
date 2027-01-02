"""What GitHub tells the panel, and which app it is about."""

import asyncio

import pytest
from sqlalchemy import func, select, update

from app.models import PreviewEnv, Tenant
from app.models.github import GitHubAppSetup, GitHubConnection, GitHubDelivery, GitHubRepository
from tests.deploy_fakes import host  # noqa: F401 (a fixture)
from tests.github_fakes import connect_by
from tests.github_shop import A, B, C, Shop, do, one

GIVEN = select(func.count()).select_from(GitHubRepository)
CLAIMS = select(func.count()).select_from(GitHubDelivery)


@pytest.fixture
def shop(client, host, monkeypatch):  # noqa: F811
    made = Shop(client, host, monkeypatch)
    assert made.make().status_code == 201
    return made


def test_a_push_is_deployed(shop):
    assert shop.push(B) == 202
    assert shop.commits() == ["a", "b"] and shop.link().head_seen == B
    assert shop.rows()[-1].started_by == ""


def test_only_github_is_believed(shop):
    assert shop.push(B, secret="wrong") == 401
    answer = shop.client.post("/api/v1/webhooks/github-app", content=b"not json", headers={"X-GitHub-Event": "push"})
    assert answer.status_code == 401  # Not 400: nothing of it was read.
    assert shop.commits() == ["a"] and one(CLAIMS) == 0


@pytest.mark.parametrize("other", [
    {"repository": 7}, {"installation": 51}, {"branch": "feature"}, {"repository": 7, "name": "stranger/shop"},
    {"branch": "x" * 300},
])
def test_everything_has_to_match(shop, other):
    assert shop.push(B, **other) == 200
    assert shop.commits() == ["a"] and one(CLAIMS) == 0


def test_tags_and_other_events_do_nothing(shop):
    repository = {"id": 1, "full_name": "acme/shop"}
    for event, payload in (
        ("push", {"ref": "refs/tags/v1", "after": B, "repository": repository}), ("push", {}), ("star", {}),
        ("push", {"ref": 7, "repository": 3}), ("installation", {"action": "created"}), ("ping", {}),
    ):
        assert shop.send(event, payload).status_code == 200
    shop.settle()
    assert shop.commits() == ["a"]


def test_the_same_one_twice_is_deployed_once(shop):
    assert [shop.push(B, delivery="one") for _ in range(2)] == [202, 200]
    assert shop.commits() == ["a", "b"]


def test_several_apps_of_one_repository(shop):
    shop.make(name="Second")
    shop.github.signed_in = "eve"
    connect_by(shop.client, shop.people.other, shop.github, "eve")
    assert shop.make(name="Theirs", who=shop.people.other).status_code == 201
    do(update(Tenant).where(Tenant.slug == "acme").values(status="suspended"))
    shop.push(B)
    assert (shop.commits(), shop.commits("second"), shop.commits("theirs")) == (["a"], ["a"], ["a", "b"])


def test_one_that_is_refused_can_be_sent_again(shop, monkeypatch):
    from app.services.docker_engine import DockerEngineError

    async def no(*_, **__):
        raise DockerEngineError(message="Not now.", code=409)

    with monkeypatch.context() as now:
        now.setattr("app.modules.deploys.service.DeploysService.redeploy_for_tenant", no)
        assert shop.push(B, delivery="one") == 202
    assert one(CLAIMS) == 0 and (shop.link().head_seen, shop.link().note) == (A, "Not now.")
    assert shop.push(B, delivery="one") == 202
    assert shop.commits() == ["a", "b"] and shop.link().note == ""


def test_a_push_mends_a_first_deployment_that_failed(shop):
    shop.host.unbuildable.add(C)
    shop.github.repos[2].branches["main"] = shop.host.next = C
    shop.make(2, "Docs")
    assert shop.rows("docs")[-1].status == "error"
    shop.push(B, repository=2, name="acme/docs")
    assert shop.commits("docs") == ["c", "b"] and shop.rows("docs")[-1].status == "ready"


def test_pushes_during_a_deployment(shop):
    """While one is built, the next one waits and will read the branch then, so a third adds nothing."""
    async def gate():
        shop.host.gate = asyncio.Event()

    shop.client.portal.call(gate)
    shop.push(B, settle=False)
    for _ in range(200):
        if shop.commits() == ["a", "b"]:
            break
        shop.client.get("/health")
    assert shop.commits() == ["a", "b"]
    for after in (C, "d" * 40):
        shop.push(after, settle=False)

        async def heard():
            from app.modules.github import hearing

            await hearing.done()

        shop.client.portal.call(heard)
    shop.client.portal.call(shop.host.gate.set)
    shop.settle()
    assert shop.commits() == ["a", "b", "d"] and shop.link().head_seen == "d" * 40


def test_previews_only_when_they_were_asked_for(shop):
    assert shop.push(B, "feature") == 200
    shop.change(previews=True)
    assert shop.push(B, "feature") == 202
    assert shop.commits("shop-git-feature") == ["b"] and shop.host.built[-1].token == "ghs_50_1"
    assert shop.push(B, "x" * 300) == 200 and "120" in shop.link().note
    assert shop.push("0" * 40, "feature", deleted=True) == 202
    assert one(select(PreviewEnv)) is None and shop.link().head_seen == A
    assert shop.push("0" * 40, "main", deleted=True) == 200 and "shop" in shop.host.images


def test_the_answer_doesnt_wait_for_docker(shop, monkeypatch):
    shop.change(previews=True)
    held = []

    async def slow(*_, **__):
        held.append(asyncio.Event())
        await held[0].wait()

    monkeypatch.setattr("app.modules.deploys.service.ensure_nothing_there", slow)
    assert shop.push(B, "feature", settle=False) == 202
    while not held:
        shop.client.get("/health")
    shop.client.portal.call(held[0].set)
    shop.settle()
    assert shop.commits("shop-git-feature") == ["b"]


def test_access_that_is_taken_away_stays_away(shop):
    gone = {"action": "removed", "repositories_removed": [{"id": 1, "full_name": "acme/shop"}]}
    shop.github.installed[50].repos = [2]
    assert shop.send("installation_repositories", gone).status_code == 200
    shop.settle()
    assert one(GIVEN) == 1
    shop.github.installed[50].repos = [1, 2]
    shop.send("installation_repositories", {"action": "added", "repositories_added": [{"id": 1}]})
    assert shop.push(B) == 200 and shop.commits() == ["a"]


def test_from_all_repositories_to_chosen_ones(shop):
    """GitHub sends an empty list then."""
    shop.github.installed[50].repos = [1]
    shop.send("installation_repositories", {"action": "removed", "repositories_removed": []})
    shop.settle()
    assert one(select(GitHubRepository.repository_id)) == 1 and one(GIVEN) == 1


def test_half_an_answer_takes_nothing_away(shop):
    shop.github.answers["/installation/repositories"] = (502, "bad gateway")
    shop.send("installation_repositories", {"action": "removed", "repositories_removed": []})
    shop.settle()
    assert one(GIVEN) == 2


def test_paused_and_removed_at_github(shop):
    shop.send("installation", {"action": "suspend"})
    assert shop.push(B) == 200 and "paused" in shop.call("GET", "/console/projects/shop/github").json()["problem"]
    shop.send("installation", {"action": "unsuspend"})
    assert shop.push(B) == 202
    shop.send("installation", {"action": "deleted"}, installation=51)
    assert one(GIVEN) == 2
    shop.send("installation", {"action": "deleted"})
    assert one(GIVEN) == 0 and one(select(GitHubConnection)) is None
    assert shop.push(C) == 200 and shop.commits() == ["a", "b"] and "shop" in shop.host.images


def test_a_new_name_is_shown(shop):
    shop.send("repository", {"action": "renamed", "repository": {"id": 1, "full_name": "acme/store"}})
    assert shop.call("GET", "/console/projects/shop/github").json()["repository"] == "acme/store"


def test_the_plugin_is_switched_off(shop):
    shop.call("PUT", "/admin/plugins/github", {"enabled": False, "confirm": True}, shop.people.platform)
    assert shop.push(B) == 200 and shop.commits() == ["a"]
    shop.call("PUT", "/admin/plugins/github", {"enabled": True}, shop.people.platform)
    assert shop.push(C) == 202 and shop.commits() == ["a", "c"]


def test_github_was_heard(shop):
    assert shop.call("GET", "/admin/github", who=shop.people.platform).json()["heardAt"] is None
    shop.send("ping", {})
    assert shop.call("GET", "/admin/github", who=shop.people.platform).json()["heardAt"]


def test_a_moved_panel_says_so_until_github_finds_it(shop):
    def moved() -> bool:
        return shop.call("GET", "/admin/github", who=shop.people.platform).json()["moved"]

    assert not moved()
    do(update(GitHubAppSetup).values(base_url="https://old.example", console_url="https://old.example"))
    shop.send("ping", {}, secret="wrong")
    assert moved()
    # Its addresses were changed at GitHub: messages arrive, and people come back.
    shop.send("ping", {})
    assert moved()
    assert connect_by(shop.client, shop.people.owner, shop.github).status_code == 200
    assert not moved()
