"""Pushes from while the panel was down."""

import asyncio
from datetime import timedelta
from functools import partial

import pytest
from sqlalchemy import func, select, update

from app.models import Deployment, Tenant
from app.models.github import GitHubAppSetup, GitHubDelivery, GitHubRepository, GitHubTrip
from app.modules.deploys.recovery import INTERRUPTED
from app.modules.github import hearing, missed
from app.services.refusals import Refused
from app.times import utc_now
from tests.deploy_fakes import host  # noqa: F401 (a fixture)
from tests.github_shop import A, B, C, Shop, do, one
from tests.plugin_people import team_id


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


def test_what_somebody_started_is_theirs_to_start_again(shop):
    shop.push(B)
    shop.call("POST", "/console/projects/shop/deploy", {})
    shop.settle()
    cut_off()
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b", "b"]


def waiting(shop, **then) -> None:
    """Somebody's deployment waits for its turn while a push comes, and then something ends it."""
    shop.call("POST", "/console/projects/shop/deploy", {})
    shop.settle()
    newest = one(select(Deployment.id).order_by(Deployment.created_at.desc()).limit(1))
    this = update(Deployment).where(Deployment.id == newest)
    do(this.values(status="queued", commit="", started_by="Olive"))
    assert shop.push(B) == 202 and len(shop.rows()) == 2
    do(this.values(**then))


def test_a_push_that_leaned_on_a_waiting_one_isnt_lost(shop):
    waiting(shop, status="error", error=INTERRUPTED)
    look(shop, B, times=2)
    assert shop.commits() == ["a", "a", "b"]


def test_who_cancels_a_waiting_one_cancels_the_push_too(shop):
    waiting(shop, status="cancelled")
    look(shop, B, times=2)
    assert shop.commits() == ["a", "a"]


def test_a_push_isnt_lost_when_the_panel_stops_before_it_started(shop, monkeypatch):
    async def stops(*_):
        raise asyncio.CancelledError

    with monkeypatch.context() as patched:
        patched.setattr(hearing, "start", stops)
        shop.push(B)
    assert shop.commits() == ["a"]
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b"]


@pytest.mark.parametrize("before", [A, ""])
def test_a_push_that_was_refused_is_tried_again(shop, monkeypatch, before):
    async def refuses(*_):
        raise Refused("Not now.", 409)

    shop.change(head_seen=before)
    with monkeypatch.context() as patched:
        patched.setattr(hearing, "start", refuses)
        shop.push(B)
        look(shop, B)
    assert shop.commits() == ["a"] and shop.link().note == "Not now."
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b"] and shop.link().note == ""


def test_github_was_away_when_it_was_to_be_built(shop):
    shop.github.answers["/app/installations"] = (502, "bad gateway")
    shop.push(B)
    assert shop.commits() == ["a"] and shop.rows()[-1].status == "error"
    shop.github.answers.clear()
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b"]


def test_an_older_commit_was_built(shop):
    """GitHub told of the push before it gave it out."""
    shop.push(B)
    newest = one(select(Deployment.id).order_by(Deployment.created_at.desc()).limit(1))
    do(update(Deployment).where(Deployment.id == newest).values(commit=A))
    look(shop, B, times=2)
    assert shop.commits() == ["a", "b", "b"]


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
    look(shop, A)
    assert shop.link().note == ""
    shop.change(note="Not now.")  # Of a push, and not of a look.
    look(shop)
    assert shop.link().note == "Not now."


def test_a_push_comes_between_the_look_and_what_it_does(shop):
    shop.push(B)
    late = partial(hearing.deploy_newest, asyncio.run(team_id("acme")), "shop", C, since=A)
    shop.client.portal.call(late)
    shop.settle()
    assert shop.commits() == ["a", "b"] and shop.link().head_seen == B


def test_a_list_that_isnt_whole_takes_nothing_away(shop, monkeypatch):
    """GitHub counts two and names one."""
    shop.github.installed[50].repos = [1]
    monkeypatch.setattr(shop.github, "missing", 1)
    look(shop)
    assert one(select(func.count()).select_from(GitHubRepository)) == 2


def test_old_trips_and_pushes_are_deleted(shop):
    shop.push(B)
    now = utc_now()
    shop.client.portal.call(missed.tidy, now)
    assert one(select(GitHubDelivery)) is not None and one(select(GitHubTrip)) is not None
    shop.client.portal.call(missed.tidy, now + timedelta(days=5))
    assert one(select(GitHubDelivery)) is None and one(select(GitHubTrip)) is None
