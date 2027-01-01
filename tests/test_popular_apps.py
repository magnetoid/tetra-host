"""What is popular on GitHub: counted once a day, and shown in the marketplace."""

import asyncio
import re
import zlib
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import PopularRepo
from app.modules.apps import popular
from app.services.http import ProviderAPIError
from app.services.shelf import shelf
from tests.plugin_people import seed_people
from tests.test_audit_sign_in import events

URL = "/api/v1/marketplace/popular"
DAY = datetime(2027, 1, 2, 5, 47, tzinfo=UTC)
OLD = "2020-01-01T00:00:00Z"


def repo(name: str, stars: int, **more) -> dict:
    return {
        "id": zlib.crc32(name.lower().encode()), "full_name": name, "stargazers_count": stars, "description": f"{name} does things.", "archived": False,
        "created_at": OLD, "topics": ["self-hosted"], **more,
    }


class GitHub:
    """Answers a search by topic with everything that has the topic, and a search by names with those."""

    def __init__(self, *repos: dict) -> None:
        self.repos = list(repos)
        self.asked: list[httpx.Request] = []
        self.incomplete = 0  # How many answers come back cut short.

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if self.incomplete:
            self.incomplete -= 1
            return httpx.Response(200, json={"incomplete_results": True, "items": []})
        query, page = request.url.params["q"], int(request.url.params.get("page", 1))
        names = {name.lower() for name in re.findall(r"repo:(\S+)", query)}
        topic = re.search(r"topic:(\S+)", query)
        found = [r for r in self.repos if r["full_name"].lower() in names or (topic and topic[1] in r["topics"])]
        found.sort(key=lambda r: -r["stargazers_count"])
        return httpx.Response(
            200, json={"items": found[(page - 1) * 100 : page * 100]}
        )


def count(github: GitHub, now: datetime = DAY) -> bool:
    async def run() -> bool:
        async with github.client() as http:
            return await popular.count_when_due(http, now)

    return asyncio.run(run())


def rows() -> dict[str, PopularRepo]:
    async def read():
        async with session_scope() as session:
            return {row.repo: row for row in await session.scalars(select(PopularRepo))}

    return asyncio.run(read())


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(popular, "PAUSE", 0)


def test_the_most_starred_apps_come_first_and_ours_can_be_installed(client):
    people = seed_people(client)
    assert client.get(URL, headers=people.member).json() == {"counted_at": None, "today": [], "top": [], "hidden": []}
    # Ours has no such topic on GitHub, and is found by its name.
    assert count(GitHub(repo("some/thing", 900), repo("N8N-io/n8n", 5000, topics=[])))
    answer = client.get(URL, headers=people.member).json()
    assert [(r["repo"], r["name"], r["stars"], r["app"]) for r in answer["top"]] == [
        ("N8N-io/n8n", "n8n", 5000, "n8n"), ("some/thing", "thing", 900, None),
    ]
    assert answer["top"][0]["category"] == "Automation" and answer["top"][0]["logo"]
    assert answer["top"][1]["description"] == "some/thing does things."
    assert answer["counted_at"] == "2027-01-02T05:47:00Z"


def test_todays_list_is_who_got_the_most_stars_since_yesterday(client):
    people = seed_people(client)
    count(GitHub(repo("a/big", 9000), repo("b/fast", 100), repo("c/falls", 500)))
    assert client.get(URL, headers=people.owner).json()["today"] == []  # There is nothing to compare with yet.
    assert count(
        GitHub(repo("a/big", 9010), repo("b/fast", 160), repo("c/falls", 490), repo("d/new", 50)), DAY + timedelta(days=1)
    )
    answer = client.get(URL, headers=people.owner).json()
    assert [(r["repo"], r["gained"]) for r in answer["today"]] == [("b/fast", 60), ("a/big", 10)]
    assert {r["repo"]: r["gained"] for r in answer["top"]} == {"a/big": 10, "b/fast": 60, "c/falls": -10, "d/new": None}


def test_it_counts_once_a_day(client):
    github = GitHub(repo("a/b", 10))
    assert count(github)
    asked = len(github.asked)
    assert not count(github, DAY + timedelta(hours=23))
    assert len(github.asked) == asked
    assert count(github, DAY + timedelta(hours=23, minutes=58))


def test_after_a_day_without_an_answer_the_stars_are_still_those_of_one_day(client):
    count(GitHub(repo("a/b", 100)))
    count(GitHub(repo("a/b", 160)), DAY + timedelta(days=2))
    assert rows()["a/b"].gained == 30
    count(GitHub(repo("a/b", 900)), DAY + timedelta(days=9))
    assert rows()["a/b"].gained is None  # Too long ago to say anything about today.


@pytest.mark.parametrize(
    "more",
    [
        {"full_name": "x/awesome-selfhosted"}, {"topics": ["self-hosted", "awesome-list"]}, {"archived": True},
        {"created_at": (DAY - timedelta(days=29)).isoformat()}, {"full_name": "Coollabsio/Coolify"},
        {"full_name": "../admin"}, {"full_name": "x/y?z"},
    ],
)
def test_what_isnt_an_app_to_host_stays_out(client, more):
    count(GitHub(repo("fine/app", 1), {**repo("x/y", 50), **more}))
    assert set(rows()) == {"fine/app"}


def test_an_app_of_ours_stays_though_its_makers_stopped(client):
    count(GitHub(repo("FlowiseAI/Flowise", 50, archived=True, topics=[])))
    assert set(rows()) == {"FlowiseAI/Flowise"}


def test_when_github_fails_yesterdays_list_stays(client):
    people = seed_people(client)
    count(GitHub(repo("a/b", 10)))
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403, json={"message": "rate limit"})))
    with pytest.raises(ProviderAPIError):
        asyncio.run(popular.count_when_due(down, DAY + timedelta(days=1)))
    assert [r["repo"] for r in client.get(URL, headers=people.owner).json()["top"]] == ["a/b"]


def test_one_that_github_left_out_once_stays_for_a_few_days(client):
    people = seed_people(client)
    count(GitHub(repo("a/b", 10), repo("c/d", 20)))
    count(GitHub(repo("a/b", 11)), DAY + timedelta(days=1))
    answer = client.get(URL, headers=people.owner).json()
    assert [r["repo"] for r in answer["top"]] == ["c/d", "a/b"] and [r["repo"] for r in answer["today"]] == ["a/b"]
    count(GitHub(repo("a/b", 12)), DAY + timedelta(days=5))
    assert set(rows()) == {"a/b"}


def test_an_empty_answer_isnt_a_count(client):
    count(GitHub(repo("a/b", 10)))
    with pytest.raises(ProviderAPIError):
        count(GitHub(), DAY + timedelta(days=1))
    assert rows()["a/b"].stars == 10


def test_nothing_of_ours_is_told_to_github(client):
    github = GitHub(repo("a/b", 10))
    count(github)
    assert len(github.asked) <= 9  # It allows ten a minute without a key.
    for request in github.asked:
        assert request.url.host == "api.github.com" and "authorization" not in request.headers
        assert "tetra" not in str(request.headers).lower()


def test_platform_admins_hide_one_for_everybody_and_show_it_again(client):
    people = seed_people(client)
    count(GitHub(repo("a/b", 10), repo("c/d", 20)))
    for other in (people.owner, people.member):
        assert client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": True}, headers=other).status_code == 403
    assert client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": True}, headers=people.platform).status_code == 200
    answer = client.get(URL, headers=people.platform).json()
    assert [r["repo"] for r in answer["top"]] == ["c/d"] and answer["hidden"] == ["a/b"]
    assert client.get(URL, headers=people.owner).json()["hidden"] == []
    count(GitHub(repo("a/b", 99), repo("c/d", 20)), DAY + timedelta(days=1))
    assert [r["repo"] for r in client.get(URL, headers=people.owner).json()["top"]] == ["c/d"]
    count(GitHub(repo("c/d", 20)), DAY + timedelta(days=30))
    assert client.get(URL, headers=people.platform).json()["hidden"] == ["a/b"]
    client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": False}, headers=people.platform)
    assert client.get(URL, headers=people.platform).json()["hidden"] == []
    gone = client.put(f"{URL}/hidden", json={"repo": "no/such", "hidden": True}, headers=people.platform)
    assert gone.status_code == 404 and gone.json()["detail"] == "This project isn't in the list."
    actions = [(action, target) for _, action, target, _ in events("marketplace.hide", "marketplace.unhide")]
    assert actions == [("marketplace.hide", "a/b"), ("marketplace.unhide", "a/b")]


def test_hiding_what_is_hidden_leaves_no_second_event(client):
    people = seed_people(client)
    count(GitHub(repo("a/b", 10)))
    for _ in range(2):
        assert client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": True}, headers=people.platform).status_code == 200
    assert len(events("marketplace.hide")) == 1


def test_nothing_is_counted_while_the_marketplace_is_off(client):
    people = seed_people(client)
    client.put("/api/v1/admin/plugins/templates", json={"enabled": False}, headers=people.platform)
    github = GitHub(repo("a/b", 10))
    assert not count(github) and not github.asked


def test_no_two_apps_of_ours_have_the_same_repository():
    repos = [app.repo.lower() for app in shelf() if app.repo]
    assert len(repos) == len(set(repos)) > 150 and all(popular.REPO.fullmatch(r) for r in repos)


def test_an_answer_cut_short_is_asked_for_again(client):
    github = GitHub(repo("a/b", 10))
    github.incomplete = 1
    assert count(github) and set(rows()) == {"a/b"}
    github.incomplete = 2
    with pytest.raises(ProviderAPIError):
        count(github, DAY + timedelta(days=1))


def test_a_project_with_a_new_name_is_the_same_one(client):
    people = seed_people(client)
    count(GitHub(repo("a/old", 10, id=7), repo("c/old", 10, id=8)))
    client.put(f"{URL}/hidden", json={"repo": "A/Old", "hidden": True}, headers=people.platform)
    count(GitHub(repo("a/new", 15, id=7), repo("c/new", 15, id=8)), DAY + timedelta(days=1))
    answer = client.get(URL, headers=people.platform).json()
    assert [(r["repo"], r["gained"]) for r in answer["top"]] == [("c/new", 5)] and answer["hidden"] == ["a/new"]


def test_one_that_should_stay_out_now_goes_at_once(client):
    count(GitHub(repo("a/b", 10), repo("c/d", 20)))
    count(GitHub(repo("a/b", 10), repo("c/d", 20, archived=True)), DAY + timedelta(days=1))
    assert set(rows()) == {"a/b"}


def test_one_that_github_forgot_long_ago_doesnt_come_back_with_old_stars(client):
    people = seed_people(client)
    count(GitHub(repo("a/b", 10), repo("c/d", 20)))
    client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": True}, headers=people.platform)
    count(GitHub(repo("c/d", 20)), DAY + timedelta(days=30))
    client.put(f"{URL}/hidden", json={"repo": "a/b", "hidden": False}, headers=people.platform)
    assert [r["repo"] for r in client.get(URL, headers=people.owner).json()["top"]] == ["c/d"]


def test_hidden_while_a_count_waits_for_github_stays_hidden(client, monkeypatch):
    count(GitHub(repo("a/b", 10)))
    ask = popular._ask

    async def ask_slowly(http, now):
        found = await ask(http, now)
        async with session_scope() as session:
            await popular.hide(session, "a/b", True)
        return found

    monkeypatch.setattr(popular, "_ask", ask_slowly)
    count(GitHub(repo("a/b", 12)), DAY + timedelta(days=1))
    assert rows()["a/b"].hidden and rows()["a/b"].stars == 12


def test_one_of_ours_that_github_doesnt_know_is_named_in_the_log(client, caplog):
    with caplog.at_level("INFO", logger="tetra.popular"):
        count(GitHub(repo("n8n-io/n8n", 10)))
    said = " ".join(r.getMessage() for r in caplog.records if r.name == "tetra.popular")
    assert "TryGhost/Ghost" in said and "n8n-io/n8n" not in said
