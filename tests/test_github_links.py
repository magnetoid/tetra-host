"""An app from a repository that the team picked, and an app that moves over."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.models import DeployHook, DeployKey
from app.models.github import GitHubAppSetup, GitHubConnection, GitHubRepository
from app.services import github_app
from app.services.secrets import encrypt
from app.times import utc_now
from tests.deploy_fakes import GIT, host  # noqa: F401 (a fixture)
from tests.github_fakes import connect_by, set_up_by
from tests.github_shop import B, Shop, add, do, one
from tests.plugin_people import team_id
from tests.test_audit_sign_in import events
from tests.test_private_deploys import a_key

ON_GITHUB = "/console/projects/shop/github"


@pytest.fixture
def shop(client, host, monkeypatch):  # noqa: F811
    return Shop(client, host, monkeypatch)


def test_an_app_from_the_list_is_read_with_a_token_of_its_own(shop):
    made = shop.make()
    assert made.status_code == 201, made.text
    assert made.json()["app"] == made.json()["slug"] == "shop"
    (built,) = shop.host.built
    assert (built.url, built.ref, built.token, built.access) == ("https://github.com/acme/shop", "main", "ghs_50_1", None)
    link = shop.link()
    assert (link.repository_id, link.pushes, link.previews, link.head_seen) == (1, True, False, "a" * 40)
    shown = shop.call("GET", ON_GITHUB, who=shop.people.member).json()
    assert (shown["linked"], shown["repository"], shown["problem"]) == (True, "acme/shop", "")
    assert shop.call("GET", "/console/projects/shop/settings/git").json()["pushes"] == "connected"
    assert [e[2:] for e in events("github_app.link")] == [("shop", "acme/shop, pushes on, previews off")]


def test_into_a_project_that_is_there(shop):
    shop.make()
    made = shop.make(2, "Docs", project="shop")
    assert (made.json()["slug"], made.json()["app"]) == ("shop", "docs")


def test_another_teams_repository_isnt_there(shop):
    shop.github.asked.clear()
    answers = [shop.make(number, who=shop.people.other).status_code for number in (1, 999)]
    assert answers == [404, 404] and shop.github.asked == [] and shop.host.built == []


def test_members_dont_make_apps_from_private_code(shop):
    assert shop.make(who=shop.people.member).status_code == 403
    shop.make()
    for method in ("PUT", "DELETE"):
        assert shop.call(method, ON_GITHUB, {} if method == "PUT" else None, shop.people.member).status_code == 403


def test_what_it_needs_first(shop):
    assert shop.make(branch="gone").status_code == 409
    assert shop.make(branch="-x").status_code == 422
    shop.github.installed[50].repos = [2]
    assert shop.make().status_code == 409
    shop.github.installed[50].repos = [1, 2]
    do(update(GitHubRepository).values(proven_at=utc_now() - timedelta(days=8)))
    old = shop.make()
    assert old.status_code == 409 and "refresh" in old.json()["detail"]
    assert shop.host.built == [] and shop.link() is None
    # No project stays behind, and the name is free.
    assert shop.call("GET", "/console/projects").json() == []


def test_an_old_proof_goes_on_for_apps_that_are_there(shop):
    shop.make()
    do(update(GitHubRepository).values(proven_at=utc_now() - timedelta(days=400)))
    assert shop.push(B) == 202 and shop.commits() == ["a", "b"]


def test_a_renamed_repository_is_followed_and_not_the_one_with_its_old_name(shop):
    shop.make()
    shop.github.repos[1].name = "acme/store"
    shop.github.repo(9, "acme/shop", people={"mallory": "admin"})
    shop.push(B, name="acme/store")
    assert shop.host.built[-1].url == "https://github.com/acme/store"


@pytest.mark.parametrize("how", ["taken away", "disconnected", "plugin", "key", "suspended"])
def test_without_access_a_deployment_says_why_and_what_is_live_stays(shop, how):
    shop.make()
    if how == "taken away":
        shop.github.installed[50].repos = [2]
    elif how == "disconnected":
        (connection,) = shop.call("GET", "/github").json()["connections"]
        assert connection["apps"] == ["shop"]
        shop.call("DELETE", f"/github/connections/{connection['id']}")
    elif how == "plugin":
        shop.call("PUT", "/admin/plugins/github", {"enabled": False, "confirm": True}, shop.people.platform)
    elif how == "key":
        do(update(GitHubAppSetup).values(private_key_enc="nonsense"))
    else:
        shop.github.installed[50].suspended = True
    built = len(shop.host.built)
    shop.call("POST", "/console/projects/shop/deploy", {})
    shop.settle()
    last = shop.rows()[-1]
    assert last.status == "error" and "GitHub" in last.error, last.error
    assert len(shop.host.built) == built and "shop" in shop.host.images


def test_connecting_again_makes_it_work_again(shop):
    shop.make()
    (connection,) = shop.call("GET", "/github").json()["connections"]
    shop.call("DELETE", f"/github/connections/{connection['id']}")
    assert "Connect GitHub again" in shop.call("GET", ON_GITHUB).json()["problem"]
    connect_by(shop.client, shop.people.owner, shop.github)
    assert shop.call("GET", ON_GITHUB).json()["problem"] == ""
    assert shop.push(B) == 202 and shop.commits() == ["a", "b"]


# ── Moving over ────────────────────────────────────────────────────────────


@pytest.fixture
def by_address(shop):
    """An app of the same repository that was made from its address, with a webhook of its own."""
    answer = shop.call(
        "POST", "/console/projects", {"name": "Shop", "repository": "https://github.com/Acme/shop.git", "branch": "main"}
    )
    assert answer.status_code == 201, answer.text
    shop.settle()
    shop.call("POST", "/console/projects/shop/settings/git/pushes", {"previews": True})
    return shop


def test_an_app_moves_over_and_its_webhook_ends(by_address):
    shop = by_address
    hook = one(select(DeployHook))
    before = shop.call("GET", ON_GITHUB).json()
    assert (before["linked"], before["repository"], before["canLink"]) == (False, "acme/shop", {"fresh": True})
    built = len(shop.host.built)
    moved = shop.call("PUT", ON_GITHUB, {}).json()
    shop.settle()
    assert moved["linked"] and moved["previews"] is False
    assert moved["oldWebhooks"] == [f"https://panel.example/api/v1/webhooks/github/{hook.id}"]
    assert one(select(DeployHook)) is None and len(shop.host.built) == built
    assert shop.client.post(f"/api/v1/webhooks/github/{hook.id}", content=b"{}").status_code == 404
    assert shop.push(B) == 202 and shop.host.built[-1].token == "ghs_50_1"


def test_an_old_key_that_cant_be_read_isnt_in_the_way(by_address):
    shop = by_address
    asyncio.run(a_key(asyncio.run(team_id("acme")), "https://github.com/Acme/shop.git"))
    shop.call("PUT", ON_GITHUB, {})
    do(update(DeployKey).values(private_key="of another secret"))
    assert shop.push(B) == 202
    built = shop.host.built[-1]
    assert (built.token, built.access) == ("ghs_50_1", None)


def test_only_a_repository_of_the_team_can_be_moved_to(by_address):
    do(update(GitHubRepository).values(tenant_id=asyncio.run(team_id("other"))))
    assert by_address.call("GET", ON_GITHUB).json()["canLink"] is None
    assert by_address.call("PUT", ON_GITHUB, {}).status_code == 404
    assert one(select(DeployHook)) is not None


def test_turning_pushes_off_and_on(shop):
    shop.make()
    assert shop.call("PUT", ON_GITHUB, {"pushes": False, "previews": False}).json()["pushes"] is False
    assert shop.push(B) == 200 and shop.commits() == ["a"]
    shop.call("PUT", ON_GITHUB, {"pushes": True, "previews": True})
    assert shop.link().head_seen == "" and shop.commits() == ["a"]
    assert [e[3] for e in events("github_app.change")][-1] == "acme/shop, pushes on, previews on"


def test_ending_the_connection_of_an_app(shop):
    shop.make()
    assert shop.call("DELETE", ON_GITHUB).json()["linked"] is False
    assert shop.link() is None and "shop" in shop.host.images
    assert shop.push(B) == 200 and shop.commits() == ["a"]


def test_other_git_settings_move_or_end_it(shop):
    shop.make()
    settings = "/console/projects/shop/settings/git"
    do(update(GitHubRepository).where(GitHubRepository.repository_id == 1).values(full_name="acme/store"))
    # The address that the app was made with still means the same repository.
    shop.call("PATCH", settings, {"branch": "next", "repository": "https://github.com/acme/shop"})
    assert (shop.link().repository_id, shop.link().head_seen) == (1, "")
    shop.call("PATCH", settings, {"repository": "https://github.com/acme/docs"})
    assert shop.link().repository_id == 2
    shop.call("PATCH", settings, {"repository": "https://github.com/somebody/else"})
    assert shop.link() is None


@pytest.mark.parametrize("why", ["old", "paused"])
def test_another_repository_needs_a_proof_as_good_as_a_new_app_does(shop, why):
    shop.make()
    if why == "old":
        do(update(GitHubRepository).where(GitHubRepository.repository_id == 2).values(proven_at=utc_now() - timedelta(days=400)))
    else:
        do(update(GitHubConnection).values(suspended=True))
    settings = "/console/projects/shop/settings/git"
    answer = shop.call("PATCH", settings, {"repository": "https://github.com/acme/docs"})
    assert answer.status_code == 409 and shop.link().repository_id == 1
    assert shop.call("GET", settings).json()["repository"] == "https://github.com/acme/shop"
    # Its own branch has nothing to do with that.
    assert shop.call("PATCH", settings, {"branch": "next"}).status_code == 200


@pytest.mark.parametrize("how", ["end", "set up again"])
def test_without_the_connection_the_newest_name_counts(shop, how):
    """Somebody else may have taken the old one."""
    shop.make()
    do(update(GitHubRepository).where(GitHubRepository.repository_id == 1).values(full_name="new-acme/shop"))
    if how == "end":
        shop.call("DELETE", ON_GITHUB)
    else:
        set_up_by(shop.client, shop.people.platform, replace=True)
    assert shop.link() is None
    assert shop.call("GET", "/console/projects/shop/settings/git").json()["repository"] == "https://github.com/new-acme/shop"


@pytest.mark.parametrize(("times", "works"), [(1, True), (9, False)])
def test_github_is_away_for_a_moment(shop, monkeypatch, times, works):
    left = [times]
    real = github_app.GitHubApp.token

    async def token(self, *args):
        if left[0]:
            left[0] -= 1
            raise github_app.NotNow(github_app.AWAY)
        return await real(self, *args)

    shop.make()
    monkeypatch.setattr(github_app.GitHubApp, "token", token)
    shop.push(B)
    assert (shop.commits() == ["a", "b"]) is works


def test_an_app_that_is_removed_takes_its_link_along(shop):
    shop.make()
    add(DeployHook(tenant_id=asyncio.run(team_id("other")), project="x", git_url=GIT, ref="main", port=1, secret=encrypt("s")))
    service = shop.call("GET", "/console/projects/shop").json()["services"][0]["id"]
    assert shop.call("DELETE", f"/console/projects/shop/services/{service}", confirm="shop").status_code == 204
    shop.settle()
    assert shop.link() is None


def test_an_app_that_isnt_at_github(shop, monkeypatch):
    shop.call("POST", "/console/projects", {"name": "Lab", "repository": "https://gitlab.com/acme/lab", "branch": "main"})
    shop.settle()
    shown = shop.call("GET", "/console/projects/lab/github").json()
    assert (shown["linked"], shown["repository"], shown["canLink"]) == (False, "", None)
    assert get_settings().base_url == "https://panel.example"
