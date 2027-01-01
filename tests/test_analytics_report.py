"""One report: what changed, and by page, source, country, device and robot."""

import asyncio
import csv
import io

import pytest

from app.db import session_scope
from app.models import AnalyticsSum, AppRequests, PageView
from app.modules.analytics import service, summing
from app.services import slow_answers
from tests.plugin_people import team_id
from tests.test_console_analytics import NOW, second_app
from tests.test_console_projects import host, shop  # noqa: F401

TEAM = "/console/analytics/report"
AT = int(NOW.timestamp())
HOUR, DAY = 3600, 86_400
MIDNIGHT = AT // DAY * DAY


@pytest.fixture(autouse=True)
def now(monkeypatch):
    monkeypatch.setattr(service, "time", lambda: AT)
    monkeypatch.setattr(summing, "time", lambda: AT)


def view(ago, visitor, path="/", referrer="", country="", device=""):
    """``ago`` in seconds; the visitor is known for that day only."""
    at = AT - ago
    return PageView(
        at=at, visitor=f"{visitor}{at // DAY}", path=path, referrer=referrer, country=country, device=device
    )


def add(app, *rows, team="acme", since=400) -> None:
    async def save():
        async with session_scope() as session:
            site = await service.site_of(session, await team_id(team), app)
            session.add(AppRequests(site_id=site, hour=AT // HOUR - since * 24, requests=0, robots=0, failed=0, bytes=0))
            for row in rows:
                row.site_id = site
                session.add(row)

    asyncio.run(save())


def served(ago, requests=10, **more):
    return AppRequests(**({"hour": (AT - ago) // HOUR, "requests": requests, "robots": 1, "failed": 0, "bytes": 5} | more))


VIEWS = (
    (HOUR, "ada", "/", "google.com", "RS", "phone"), (HOUR - 60, "ada", "/menu", "", "RS", "phone"),
    (DAY, "bo", "/menu", "", "DE", "computer"), (3 * DAY, "cy", "/", "google.com", "RS", "computer"),
    (4 * DAY, "di"),
)


def views():
    return [view(*v) for v in VIEWS]


def labels(rows) -> dict:
    return {r["label"]: r["count"] for r in rows}


def read(shop, path=TEAM, who=None, **query):  # noqa: F811
    params = "&".join(f"{k}={v}" for k, v in query.items())
    answer = shop.call_api("GET", f"{path}?{params}", **({"who": who} if who else {}))
    return answer.json() if answer.status_code == 200 else answer


def test_all_apps_together_by_everything(shop):  # noqa: F811
    add("shop", *views(), served(HOUR, robots=4, failed=2, ms_100=3, ms_300=4, ms_more=1))
    seen = read(shop)
    assert seen["totals"] == {
        "visitors": 4, "pageviews": 5, "visits": 4, "bounceRate": 75, "averageSeconds": 15,
        "requests": 10, "robots": 4, "failed": 2, "bytes": 5, "typical": "300",
    }
    assert labels(seen["pages"]) == {"/": 3, "/menu": 2}
    assert labels(seen["sources"]) == {"google.com": 2, "(direct)": 2}
    assert labels(seen["countries"]) == {"RS": 2, "DE": 1, "": 1}
    assert labels(seen["devices"]) == {"computer": 2, "phone": 1, "": 1}
    assert [d["visits"] for d in seen["days"]] == [0, 0, 1, 1, 0, 1, 1]


@pytest.mark.parametrize("period", ["7d", "30d", "90d"])
def test_sums_say_the_same_as_single_views(shop, period):  # noqa: F811
    add("shop", *views(), view(20 * DAY, "ed", "/old"), view(40 * DAY, "flo", "/older", "bing.com", "FR", "tablet"))
    before = read(shop, period=period)
    assert asyncio.run(summing.add_up_days()) == 5
    assert read(shop, period=period) == before


@pytest.mark.parametrize("team", ["acme", "other"])
def test_what_came_late_isnt_hidden_by_another_apps_sums(shop, team):  # noqa: F811
    add("blog", view(DAY, "ada"), team=team)
    asyncio.run(summing.add_up_days())
    add("shop", view(3 * DAY, "bo", "/late", "", "RS"), view(HOUR, "cy"))
    seen = read(shop, app="shop")
    assert (seen["totals"]["pageviews"], labels(seen["pages"]), labels(seen["countries"])) == (
        2, {"/late": 1, "/": 1}, {"RS": 1, "": 1}
    )


def test_a_year_comes_from_the_sums(shop):  # noqa: F811
    add("shop", *views(), view(200 * DAY, "ed", "/old", "", "FR"))
    asyncio.run(summing.add_up_days())
    asyncio.run(summing.delete_old())
    seen = read(shop, period="12m")
    assert (len(seen["days"]), seen["totals"]["visitors"], labels(seen["countries"])["FR"]) == (365, 5, 1)
    assert seen["daysBefore"] is None and set(seen["change"].values()) == {None}


def test_the_change_leaves_out_the_day_that_isnt_over(shop):  # noqa: F811
    # Three visitors on a day a week, against four; today nobody yet, and a week ago today ten.
    add("shop", *(view(2 * DAY, f"now{n}") for n in range(3)), *(view(9 * DAY, f"then{n}") for n in range(4)),
        *(view(7 * DAY, f"week{n}") for n in range(10)))
    seen = read(shop)
    assert seen["change"]["visitors"] == -25
    assert sum(d["visits"] for d in seen["daysBefore"]) == 14


def test_no_change_against_nothing_or_what_isnt_kept(shop):  # noqa: F811
    add("shop", *views(), since=8)
    assert read(shop, period="24h")["daysBefore"] is not None
    assert read(shop)["daysBefore"] is None
    assert read(shop)["change"]["visitors"] is None


def test_an_app_that_was_counted_but_had_nobody_before(shop):  # noqa: F811
    add("shop", *views())
    seen = read(shop)
    assert seen["daysBefore"] is not None and seen["change"]["visitors"] is None


@pytest.mark.parametrize("only, visitors, pages", [
    ({"country": "RS"}, 2, {"/": 2, "/menu": 1}), ({"device": "computer"}, 2, {"/": 1, "/menu": 1}),
    ({"source": "google.com"}, 2, {"/": 2, "/menu": 1}), ({"source": "(direct)"}, 2, {"/": 1, "/menu": 1}),
    ({"page": "/menu"}, 2, {"/": 1, "/menu": 2}), ({"country": "unknown"}, 1, {"/": 1}),
    ({"country": "RS", "device": "phone"}, 1, {"/": 1, "/menu": 1}), ({"country": "JP"}, 0, {}),
])
def test_narrowed_down_to_some_visitors(shop, only, visitors, pages):  # noqa: F811
    add("shop", *views(), served(HOUR))
    asyncio.run(summing.add_up_days())
    seen = read(shop, **only)
    assert (seen["totals"]["visitors"], labels(seen["pages"])) == (visitors, pages)
    assert [seen["totals"][k] for k in ("requests", "robots", "failed", "bytes", "typical")] == [None] * 5
    assert seen["days"][0]["requests"] is None and seen["robots"] == seen["failedAddresses"] == []


def test_a_year_cant_be_narrowed_down(shop):  # noqa: F811
    answer = read(shop, period="12m", country="RS")
    assert answer.status_code == 422
    assert answer.json()["detail"] == "Choose at most 90 days to narrow it down."


def test_from_before_speed_was_known(shop):  # noqa: F811
    add("shop", served(HOUR))
    assert read(shop)["totals"]["typical"] is None


def test_who_is_there_now(shop):  # noqa: F811
    add("shop", view(20, "ada"), view(100, "ada"), view(290, "bo"), view(310, "cy"))
    assert read(shop)["online"] == 2


def test_one_project_and_one_app(client, shop):  # noqa: F811
    second_app(shop)
    add("shop", *views())
    assert read(shop, project="shop")["totals"]["pageviews"] == 5
    app = shop.call("GET", "/analytics/report").json()
    assert (app["app"], app["totals"]["pageviews"], app["counted"]) == ("shop", 5, True)
    assert read(shop, project="nothing").status_code == 404
    assert read(shop, app="shop")["totals"]["pageviews"] == 5
    assert read(shop, app="blog")["totals"]["pageviews"] == 0
    assert read(shop, app="nothing").status_code == 404


def test_no_other_team(shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slow_answers, "SLOW", -1)
    monkeypatch.setattr(slow_answers, "_kept", {})
    add("shop", *views())
    add("shop", view(HOUR, "eve", "/secret"), team="other")
    assert read(shop)["totals"]["pageviews"] == 5
    theirs = read(shop, who=shop.people.other)
    assert (theirs["totals"]["pageviews"], theirs["pages"], theirs["counted"]) == (0, [], False)
    assert read(shop, who=shop.people.other, project="shop").status_code == 404
    assert read(shop, who=shop.people.other, app="shop").status_code == 404
    assert shop.call("GET", "/analytics/report", who=shop.people.other).status_code == 404


def test_robots_and_failed_addresses(shop):  # noqa: F811
    hour = AT // HOUR
    add("shop", AnalyticsSum(hour=hour, kind="robot", name="GPTBot", count=7),
        AnalyticsSum(hour=hour, kind="robot", name="Other", count=9),
        AnalyticsSum(hour=hour, kind="robot", name="curl", count=8),
        AnalyticsSum(hour=hour, kind="failed", name="404 /gone", count=2))
    for period in ("24h", "7d"):
        seen = read(shop, period=period)
        # What was put together comes last.
        assert [r["label"] for r in seen["robots"]] == ["curl", "GPTBot", "Other"]
        assert labels(seen["failedAddresses"]) == {"404 /gone": 2}


def test_as_a_table_for_a_spreadsheet(shop):  # noqa: F811
    add("shop", view(HOUR, "ada", "/", "=cmd"), served(HOUR))
    answer = shop.call_api("GET", f"{TEAM}.csv?period=7d")
    assert answer.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(answer.text)))
    assert rows[0] == ["part", "name", "count"]
    assert ["total", "visitors", "1"] in rows and ["pages", "/", "1"] in rows
    assert ["sources", "'=cmd", "1"] in rows and ["countries", "unknown", "1"] in rows


def test_more_apps_than_fit_in_one_question(shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "_SITES_AT_ONCE", 1)
    second_app(shop)
    add("shop", *views())
    assert read(shop)["totals"]["pageviews"] == 5


def test_what_isnt_listed_is_together(shop):  # noqa: F811
    add("shop", *(view(HOUR, "ada", f"/{n}") for n in range(60)))
    pages = read(shop)["pages"]
    assert (len(pages), pages[-1]) == (51, {"label": "Other", "count": 10})


def test_too_many_to_narrow_down_is_said(shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.modules.analytics.report.NARROWED_AT_MOST", 4)
    add("shop", *views())
    seen = read(shop, country="RS")
    assert seen["note"].startswith("There are too many page views") and seen["totals"]["visitors"] == 0
    assert shop.call("GET", "/analytics/report", country="RS").json()["note"] == seen["note"]
    assert shop.call_api("GET", f"{TEAM}.csv?country=RS").status_code == 422
    assert read(shop)["totals"]["pageviews"] == 5
    assert read(shop, country="RS", period="24h")["note"] == ""


def test_every_filter_fits_in_one_question_for_sqlite():
    from app.modules.analytics.service import _SITES_AT_ONCE

    assert _SITES_AT_ONCE * 5 + 40 < 999
