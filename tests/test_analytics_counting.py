"""Counting visitors: what a site's line sends, what is kept of it, and what is refused."""

import asyncio
import json
import logging
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.db import session_scope
from app.models import AnalyticsSecret, AnalyticsSite, Domain, PageView, PluginSwitch
from app.modules.analytics import counting
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0"
NOON = datetime(2026, 12, 23, 12, tzinfo=UTC).timestamp()


def run(work):
    async def inside():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(inside())


@pytest.fixture
def clock(monkeypatch):
    """A counter of its own that saves only when told to, and a time that stands still."""
    now = [NOON]
    monkeypatch.setattr(counting, "counter", counting.Counter())
    monkeypatch.setattr(counting.Counter, "_save_soon", lambda self: None)
    monkeypatch.setattr(counting, "time", lambda: now[0])
    return now


@pytest.fixture
def site(shop, clock) -> str:  # noqa: F811
    """The id in the line for the app "shop", which opens at shop.apps.example."""
    async def add(session):
        made = AnalyticsSite(tenant_id=await team_id("acme"), project="shop")
        session.add(made)
        await session.flush()
        return made.id

    return run(add)


def send(client, site, path="/", came_from="", *, origin="https://shop.apps.example", agent=FIREFOX, **headers):
    body = json.dumps({"app": site, "path": path, "from": came_from})
    given = {"Origin": origin, "User-Agent": agent, "Content-Type": "text/plain", **headers}
    # Without a User-Agent the test client would send its own.
    answer = client.post("/api/count", content=body, headers={k: v for k, v in given.items() if v or k == "User-Agent"})
    assert (answer.status_code, answer.content) == (204, b"")
    return answer


def kept() -> list[PageView]:
    asyncio.run(counting.counter.save())

    async def all_of_them(session):
        return list(await session.scalars(select(PageView).order_by(PageView.id)))

    return run(all_of_them)


def test_an_opened_page_is_kept_without_what_leads_to_a_person(client, site):
    send(client, site, "/menu?email=ada@new.example#top", "https://www.google.com/search?q=ada")
    (view,) = kept()
    assert (view.site_id, view.at, view.path, view.referrer) == (site, int(NOON), "/menu", "google.com")
    everything = " ".join(str(v) for v in vars(view).values())
    assert "testclient" not in everything and "Firefox" not in everything and "ada" not in everything


def test_a_visitor_is_the_same_all_day_and_nobody_the_next(client, site, clock):
    send(client, site, "/")
    send(client, site, "/menu")
    send(client, site, "/", agent=FIREFOX.replace("140", "141"))
    first, second, other = [v.visitor for v in kept()]
    assert first == second != other
    # After a restart too.
    counting.counter = counting.Counter()
    send(client, site, "/again")
    assert kept()[-1].visitor == first

    clock[0] += 86_400
    send(client, site, "/")
    assert kept()[-1].visitor not in {first, other}
    secrets = run(lambda s: s.scalar(select(func.count()).select_from(AnalyticsSecret)))
    assert secrets == 1


def test_a_page_of_the_site_itself_is_not_where_somebody_came_from(client, site):
    send(client, site, "/menu", "https://shop.apps.example/")
    send(client, site, "/", "nonsense")
    assert [v.referrer for v in kept()] == ["", ""]


def test_an_own_address_counts_once_it_is_proven(client, site, clock):
    async def add(session):
        tenant = await team_id("acme")
        for name, status in (("shop.example", "verified"), ("bank.example", "pending")):
            session.add(Domain(tenant_id=tenant, project="shop", hostname=name, status=status))

    run(add)
    send(client, site, "/mine", origin="https://shop.example")
    send(client, site, "/not-proven", origin="https://bank.example")
    # The address it was given still opens it.
    send(client, site, "/given", origin="https://shop.apps.example")
    assert [v.path for v in kept()] == ["/mine", "/given"]


@pytest.mark.parametrize("change", [
    {"origin": "https://elsewhere.example"},
    {"origin": "null"},
    {"origin": ""},
    {"agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"},
    {"agent": "curl/8.7.1"},
    {"agent": ""},
    {"DNT": "1"},
    {"Sec-GPC": "1"},
    {"path": "menu"},
    {"path": ""},
    {"path": 7},
    {"path": "/" + "a" * 3000},
])
def test_what_is_not_counted(client, site, change):
    send(client, site, **change)
    assert kept() == []


@pytest.mark.parametrize("body", [b"", b"no json", b"[]", b"7", b'{"app": 1, "path": "/"}', b'{"path": "/"}', b"\xff\xfe"])
def test_nonsense_gets_the_same_empty_answer(client, site, body):
    answer = client.post("/api/count", content=body, headers={"Origin": "https://shop.apps.example", "User-Agent": FIREFOX})
    assert (answer.status_code, answer.content) == (204, b"")
    assert kept() == []


def test_an_unknown_id_gets_the_same_empty_answer(client, site):
    send(client, "0" * 32)
    assert kept() == []


def test_characters_a_database_refuses_do_not_hold_up_the_rest(client, site):
    send(client, site, "/a\ud800\x00b")
    send(client, site, "/fine")
    assert [v.path for v in kept()] == ["/ab", "/fine"]


def test_one_address_may_send_sixty_a_minute(client, site, clock):
    for i in range(70):
        send(client, site, f"/{i}")
    assert len(kept()) == 60
    clock[0] += 60
    send(client, site, "/later")
    assert len(kept()) == 61


@pytest.mark.parametrize("everywhere", [True, False])
def test_nothing_is_counted_when_analytics_is_off(client, site, everywhere):
    async def off(session):
        tenant = "" if everywhere else await team_id("acme")
        session.add(PluginSwitch(plugin_key="analytics", tenant_id=tenant, enabled=False))

    run(off)
    send(client, site)
    assert kept() == []


def test_a_thousand_views_are_one_write(client, site, monkeypatch):
    monkeypatch.setattr(counting, "PER_MINUTE", 10_000)
    commits = []
    real = counting.session_scope

    def counted():
        commits.append(1)
        return real()

    for i in range(1000):
        send(client, site, f"/{i}")
    monkeypatch.setattr(counting, "session_scope", counted)
    assert len(kept()) == 1000 and len(commits) == 1


def test_views_wait_while_the_database_is_busy(client, site, monkeypatch):
    send(client, site, "/kept")
    real = counting.session_scope

    def locked():
        raise OperationalError("insert", {}, Exception("database is locked"))

    monkeypatch.setattr(counting, "session_scope", locked)
    asyncio.run(counting.counter.save())
    monkeypatch.setattr(counting, "session_scope", real)
    assert [v.path for v in kept()] == ["/kept"]


def test_a_database_that_fails_changes_nothing_in_the_answer(client, site, monkeypatch):
    def broken():
        raise OperationalError("select", {}, Exception("database is locked"))

    monkeypatch.setattr(counting, "session_scope", broken)
    send(client, site)


def test_a_view_is_saved_by_itself_after_a_moment(client, shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr(counting, "counter", counting.Counter())
    monkeypatch.setattr(counting, "EVERY", 0.01)

    async def add(session):
        made = AnalyticsSite(tenant_id=await team_id("acme"), project="shop")
        session.add(made)
        await session.flush()
        return made.id

    send(client, run(add), "/")
    for _ in range(100):
        client.get("/health")
        if run(lambda s: s.scalar(select(func.count()).select_from(PageView))):
            break
    else:
        pytest.fail("never saved")


def test_views_older_than_ninety_days_go(client, site, clock):
    async def add(session):
        for days in (0, 89, 91, 400):
            session.add(PageView(site_id=site, at=int(NOON - days * 86_400), path=f"/{days}", referrer="", visitor="v"))

    run(add)
    assert asyncio.run(counting.delete_old_views()) == 2
    assert [v.path for v in kept()] == ["/0", "/89"]


def test_an_app_that_is_removed_takes_its_numbers_with_it(client, shop, site):  # noqa: F811
    send(client, site)
    assert len(kept()) == 1
    detail = shop.call("GET").json()
    gone = shop.call("DELETE", f"/services/{detail['services'][0]['id']}", confirm="shop")
    assert gone.status_code in (200, 204), gone.text
    assert kept() == []
    assert run(lambda s: s.scalar(select(func.count()).select_from(AnalyticsSite))) == 0


def test_the_panels_log_does_not_name_visitors():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.7:0", "POST", "/api/count", "1.1", 204), None,
    )
    other = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.7:0", "GET", "/health", "1.1", 200), None,
    )
    logger = logging.getLogger("uvicorn.access")
    assert not logger.filter(record)
    assert logger.filter(other)
