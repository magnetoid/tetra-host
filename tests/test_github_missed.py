"""Pushes from while the panel was down."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import Deployment, Tenant
from app.models.github import GitHubAppSetup, GitHubDelivery, GitHubRepository, GitHubTrip
from app.modules.deploys.recovery import INTERRUPTED
from app.modules.github import missed
from app.times import utc_now
from tests.deploy_fakes import host  # noqa: F401 (a fixture)
from tests.github_shop import A, B, C, Shop, do, one


@pytest.fixture
def shop(client, host, monkeypatch):  # noqa: F811
    made = Shop(client, host, monkeypatch)
    assert made.make().status_code == 201
    return made


def look(shop, head: str | None = None, times=1) -> None:
    if head:
        shop.github.repos[1].branches["main"] = shop.host.next = head
    for _ in range(times):
        shop.client.portal.call(missed.look)
        shop.settle()


def test_a_missed_push_is_deployed_once(shop):
    look(shop, times=2)
    assert shop.commits() == ["a"]
    look(shop, B, times=3)
    assert shop.commits() == ["a", "b"] and shop.link().head_seen == B
    assert shop.push(B) == 202 and shop.commits() == ["a", "b"]  # GitHub's own news of it came late.


def test_what_people_chose_stays(shop):
    """After going back to an older version, a restart must not bring the newer one again."""
    shop.push(B)
    first = shop.rows()[0].id
    assert shop.call("POST", f"/console/projects/shop/deployments/{first}/rollback").status_code in {200, 201, 202}
    shop.settle()
    count = len(shop.rows())
    look(shop, B, times=2)
    assert len(shop.rows()) == count and shop.commits() == ["a", "b"]


def test_one_that_failed_isnt_tried_again(shop):
    shop.host.unbuildable.add(B)
    shop.push(B)
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b"]


def test_one_that_was_deployed_by_hand_wasnt_missed(shop):
    shop.github.repos[1].branches["main"] = shop.host.next = B
    shop.call("POST", "/console/projects/shop/deploy", {})
    shop.settle()
    look(shop)
    assert shop.commits() == ["a", "b"] and shop.link().head_seen == B


def cut_off(**more) -> None:
    newest = one(select(Deployment.id).order_by(Deployment.created_at.desc()).limit(1))
    do(update(Deployment).where(Deployment.id == newest).values(status="error", error=INTERRUPTED, **more))


def test_one_that_was_cut_off_is_tried_once_more(shop):
    shop.push(B)
    cut_off()
    look(shop, B)
    assert shop.commits() == ["a", "b", "b"]
    cut_off()
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b", "b"]
    look(shop, C)
    assert shop.commits()[-1] == "c"


@pytest.mark.parametrize("more", [{"started_by": "Olive"}, {"kind": "made_live"}, {"kind": "rollback"}])
def test_what_somebody_started_is_theirs_to_start_again(shop, more):
    shop.push(B)
    cut_off(**more)
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b"]


def test_the_first_look_only_remembers(shop):
    shop.change(head_seen="")
    look(shop, B)
    assert shop.commits() == ["a"] and shop.link().head_seen == B


@pytest.mark.parametrize("how", ["pushes", "team", "access", "plugin", "paused"])
def test_who_is_passed_over(shop, how):
    if how == "pushes":
        shop.change(pushes=False)
    elif how == "team":
        do(update(Tenant).where(Tenant.slug == "acme").values(status="suspended"))
    elif how == "access":
        shop.github.installed[50].repos = [2]
    elif how == "plugin":
        shop.call("PUT", "/admin/plugins/github", {"enabled": False, "confirm": True}, shop.people.platform)
    else:
        shop.send("installation", {"action": "suspend"})
    look(shop, B)
    assert shop.commits() == ["a"]


def test_what_was_taken_away_in_the_meantime_stays_away(shop):
    shop.github.installed[50].repos = [2]
    look(shop)
    shop.github.installed[50].repos = [1, 2]
    look(shop, B)
    assert shop.commits() == ["a"]
    assert one(select(func.count()).select_from(GitHubRepository)) == 1


def test_trouble_with_one_app_doesnt_keep_the_next_back(shop):
    shop.make(2, "Docs")
    shop.github.answers["/repos/acme/shop"] = (500, "oops")
    shop.github.repos[2].branches["main"] = B
    look(shop, B)
    assert shop.commits() == ["a"] and shop.commits("docs") == ["a", "b"]
    assert shop.link().head_seen == A


def test_a_key_that_github_doesnt_know_any_more(shop):
    shop.github.answers["/app/"] = (401, "Bad credentials")
    look(shop, B)
    assert one(select(GitHubAppSetup)).broken is True and shop.commits() == ["a"]
    shop.github.answers.clear()
    look(shop)
    assert one(select(GitHubAppSetup)).broken is False and shop.commits() == ["a", "b"]


def test_a_branch_that_is_gone_says_so(shop):
    del shop.github.repos[1].branches["main"]
    look(shop)
    assert "no branch" in shop.link().note


def test_old_trips_and_pushes_are_deleted(shop):
    shop.push(B)
    now = utc_now()
    shop.client.portal.call(missed.tidy, now)
    assert one(select(GitHubDelivery)) is not None and one(select(GitHubTrip)) is not None
    shop.client.portal.call(missed.tidy, now + timedelta(days=5))
    assert one(select(GitHubDelivery)) is None and one(select(GitHubTrip)) is None
