"""Finished days as sums, and how long what is kept."""

import asyncio

import pytest
from sqlalchemy import delete, func, select

from app.db import session_scope
from app.models import AnalyticsDay, AnalyticsSum, AppRequests, PageView
from app.modules.analytics import counting, summing
from tests.plugin_people import set_plugin
from tests.test_analytics_counting import (  # noqa: F401
    FIREFOX,
    NOON,
    count,
    host,
    kept,
    router,
    run,
    shop,
)

DAY = counting.DAY
TODAY = int(NOON) // DAY
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E148 Safari/604.1"


@pytest.fixture(autouse=True)
def now(router, monkeypatch):  # noqa: F811
    monkeypatch.setattr(summing, "time", lambda: router.now)


def add_up() -> int:
    return asyncio.run(summing.add_up_days())


def delete_old() -> int:
    return asyncio.run(summing.delete_old())


def days() -> dict[int, tuple]:
    async def read(session):
        rows = await session.scalars(select(AnalyticsDay).order_by(AnalyticsDay.day))
        return {r.day - TODAY: (r.pageviews, r.visitors, r.visits, r.bounces, r.seconds) for r in rows}

    return run(read)


def named(kind: str) -> dict[str, int]:
    async def read(session):
        rows = select(AnalyticsSum.name, func.sum(AnalyticsSum.count)).where(AnalyticsSum.kind == kind)
        return {name: int(n) for name, n in await session.execute(rows.group_by(AnalyticsSum.name))}

    return run(read)


def yesterday_and_today(router) -> None:  # noqa: F811
    router.now = NOON - DAY
    router.serves("/", Referer="https://www.google.com/", address="8.8.8.8")
    router.now += 60
    router.serves("/menu", address="8.8.8.8")
    router.serves("/menu", agent=PHONE, address="10.0.0.1")
    router.now = NOON
    router.serves("/today")
    count(router)


def test_a_finished_day_is_added_up(router):  # noqa: F811
    yesterday_and_today(router)
    assert add_up() == 1
    assert days() == {-1: (3, 2, 2, 1, 60)}
    assert named("page") == {"/menu": 2, "/": 1}
    # Where each visit came from, and the country and device of each visitor.
    assert named("source") == {"google.com": 1, "": 1}
    assert named("country") == {"US": 1, "": 1}
    assert named("device") == {"computer": 1, "phone": 1}


def test_adding_up_twice_changes_nothing(router):  # noqa: F811
    yesterday_and_today(router)
    assert (add_up(), add_up()) == (1, 0)
    assert named("page") == {"/menu": 2, "/": 1}


def test_a_page_that_came_late_is_added(router):  # noqa: F811
    """The panel was off for a while, and read yesterday's log after the night."""
    yesterday_and_today(router)
    add_up()
    router.now = NOON + 1
    line = router.lines[0].partition(" ")[2]
    router.write(line)
    count(router)
    assert add_up() == 1
    assert days()[-1][0] == 4
    assert named("page") == {"/menu": 2, "/": 2}


def test_a_day_goes_whole_and_is_never_added_up_from_what_is_left(router):  # noqa: F811
    for day in (TODAY - 91, TODAY - 90):
        for hours in (1, 11, 13, 23):
            router.now = day * DAY + hours * 3600
            router.serves("/")
    router.now = (TODAY - 1) * DAY
    count(router)
    add_up()
    router.now = NOON
    before = days()
    delete_old()
    add_up()
    assert days() == before == {-91: (4, 1, 4, 4, 0), -90: (4, 1, 4, 4, 0)}
    assert len(kept()) == 4


def test_only_the_largest_names_stay(router):  # noqa: F811
    for n in range(1200):
        router.serves(f"/{n}", status=404)
    for _ in range(3):
        router.serves("/gone", status=404)
    count(router)
    written = named("failed")
    assert len(written) == counting.NAMES_AN_HOUR + 1
    assert sum(written.values()) == 1203
    router.now = NOON + 9 * DAY
    add_up()
    after = named("failed")
    assert len(after) == summing.NAMES + 1
    assert sum(after.values()) == 1203


def test_failed_addresses_are_those_people_asked_for(router):  # noqa: F811
    router.serves("/menu?email=zoe@new.example", status=404)
    router.serves("/pay", status=502, method="POST")
    router.serves("/wp-login.php", status=404, agent="curl/8.7")
    router.serves("/fine")
    router.serves("/moved", status=301)
    count(router)
    assert named("failed") == {"404 /menu": 1, "502 /pay": 1}


def test_robots_by_name_over_two_hours(router):  # noqa: F811
    router.serves(agent="Googlebot/2.1")
    router.serves(agent="ClaudeBot/1.0")
    count(router)
    router.serves(agent="Googlebot/2.1")
    router.now += 3600
    router.serves(agent="Googlebot/2.1")
    count(router)
    assert named("robot") == {"Googlebot": 3, "ClaudeBot": 1}


def test_speed_goes_into_steps(router):  # noqa: F811
    for milliseconds in (99, 100, 299, 2999, 3000):
        router.serves(duration=milliseconds / 1000)
    router.serves()
    count(router)
    steps = run(lambda s: s.execute(select(
        AppRequests.ms_100, AppRequests.ms_300, AppRequests.ms_1000, AppRequests.ms_3000, AppRequests.ms_more,
    )))
    assert steps.all() == [(1, 2, 0, 1, 1)]


def old_sums() -> None:
    async def add(session):
        site = (await session.scalars(select(PageView.site_id))).first()
        for ago in (20, 40, 364, 366):
            session.add(AnalyticsDay(
                site_id=site, day=TODAY - ago, pageviews=1, visitors=1, visits=1, bounces=1, seconds=0,
            ))
            session.add(AnalyticsSum(site_id=site, hour=(TODAY - ago) * 24, kind="page", name=f"/{ago}", count=1))

    run(add)


def test_sums_stay_for_a_year(router):  # noqa: F811
    router.serves()
    count(router)
    old_sums()
    delete_old()
    assert list(days()) == [-364, -40, -20]
    assert set(named("page")) == {"/20", "/40", "/364"}


def test_a_team_can_keep_less(router, client):  # noqa: F811
    router.serves()
    count(router)
    old_sums()
    set_plugin("acme", "analytics", keep_days="30")
    delete_old()
    assert list(days()) == [-20]
    assert set(named("page")) == {"/20"}


def test_an_app_that_is_removed_takes_its_sums_with_it(router, shop):  # noqa: F811
    router.serves(agent="Googlebot/2.1")
    yesterday_and_today(router)
    add_up()
    detail = shop.call("GET").json()
    gone = shop.call("DELETE", f"/services/{detail['services'][0]['id']}", confirm="shop")
    assert gone.status_code in (200, 204), gone.text
    assert (days(), named("page"), named("robot")) == ({}, {}, {})


def test_when_the_views_are_gone_the_sums_stay(router):  # noqa: F811
    yesterday_and_today(router)
    add_up()

    async def forget():
        async with session_scope() as session:
            await session.execute(delete(PageView))

    asyncio.run(forget())
    assert add_up() == 0
    assert days()[-1][0] == 3


def test_the_migration_keeps_what_was_counted(tmp_path):
    import sqlalchemy as sa

    from alembic import command
    from tests.test_alembic import _alembic_config

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    config = _alembic_config()

    def go(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    for table in (PageView, AppRequests):
        table.__table__.create(engine)
    go(command.stamp, "0033_variables_seen")
    go(command.upgrade, "0034_analytics_sums")
    go(command.downgrade, "0033_variables_seen")
    assert "analytics_sums" not in sa.inspect(engine).get_table_names()
    assert "country" not in {c["name"] for c in sa.inspect(engine).get_columns("page_views")}
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO page_views (site_id, at, path, referrer, visitor) VALUES ('s', 1, '/', '', 'v')"
        ))
        connection.execute(sa.text("INSERT INTO app_requests (site_id, hour, requests, robots, failed, bytes) "
                                   "VALUES ('s', 1, 5, 1, 0, 9)"))
    go(command.upgrade, "0034_analytics_sums")
    with engine.connect() as connection:
        assert connection.execute(sa.select(PageView.path, PageView.country, PageView.device)).all() == [("/", "", "")]
        assert connection.execute(sa.select(AppRequests.requests, AppRequests.ms_100, AppRequests.ms_more)).all() == [(5, 0, 0)]
