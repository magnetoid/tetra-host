"""Counting what the router served: what is read from its log, what is kept of it, and how often."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.models import AnalyticsSecret, AnalyticsSite, AppRequests, Domain, PageView, PluginSwitch
from app.modules.analytics import counting, summing
from app.services.docker_engine import DockerEngine, DockerEngineError
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401

FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0"
NOON = datetime(2026, 12, 23, 12, tzinfo=UTC).timestamp()
HTML = "text/html; charset=utf-8"


def run(work):
    async def inside():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(inside())


class Router:
    """The router's log, as Docker gives it."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.asked: list[str] = []
        self.down = False
        self.now = NOON

    def write(self, text: str) -> None:
        at = datetime.fromtimestamp(self.now, UTC).strftime("%Y-%m-%dT%H:%M:%S")
        self.lines.append(f"{at}.{len(self.lines):09d}Z {text}")

    def serves(self, uri="/", *, site="shop.apps.example", status=200, kind=HTML, method="GET", size=1000,
               agent=FIREFOX, address="203.0.113.7", duration=None, **headers) -> None:
        sent = {"User-Agent": [agent], "X-Forwarded-For": [address]}
        sent |= {name.replace("_", "-"): [value] for name, value in headers.items()}
        self.write(json.dumps({
            "level": "info", "ts": self.now + 0.25, "logger": "http.log.access.log0", "msg": "handled request",
            "request": {"remote_ip": "172.18.0.1", "method": method, "host": site, "uri": uri, "headers": sent},
            "status": status, "size": size, "resp_headers": {"Content-Type": [kind]} if kind else {},
        } | ({} if duration is None else {"duration": duration})))

    async def container_log(self, container, *, since=""):
        self.asked.append(since)
        if self.down:
            raise DockerEngineError(message="no such container", code=502)
        # Docker gives the line of that very moment again.
        return "\n".join(line for line in self.lines if line.split(" ")[0] >= since)


@pytest.fixture
def router(shop, monkeypatch) -> Router:  # noqa: F811
    made = Router()
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    monkeypatch.setattr(counting, "time", lambda: made.now)
    return made


def count(router) -> int:
    return asyncio.run(counting.count_new(router))


def kept() -> list[PageView]:
    async def all_of_them(session):
        return list(await session.scalars(select(PageView).order_by(PageView.id)))

    return run(all_of_them)


def sums() -> list[tuple]:
    async def all_of_them(session):
        rows = await session.scalars(select(AppRequests).order_by(AppRequests.hour))
        return [(r.hour * 3600 - int(NOON), r.requests, r.robots, r.failed, r.bytes) for r in rows]

    return run(all_of_them)


def test_everything_counts_and_only_pages_are_kept_by_themselves(router):
    router.serves("/menu")
    router.serves("/logo.png", kind="image/png", size=5000)
    router.serves("/api/orders", method="POST", status=500, kind="application/json", size=20)
    router.serves("/menu", agent="Googlebot/2.1")
    router.now += 3600
    router.serves("/")
    assert count(router) == 5
    assert sums() == [(0, 4, 1, 1, 7020), (3600, 1, 0, 0, 1000)]
    assert [v.path for v in kept()] == ["/menu", "/"]


def test_a_page_is_kept_without_what_leads_to_a_person(router):
    router.serves("/menu?email=zoe@new.example", Referer="https://www.google.com/search?q=zoe")
    count(router)
    (view,) = kept()
    assert (view.at, view.path, view.referrer) == (int(NOON), "/menu", "google.com")
    everything = " ".join(str(v) for v in vars(view).values())
    # No word made only of the letters a to f: the visitor's mark holds one by chance now and then.
    assert not any(word in everything for word in ("203.0.113", "Firefox", "zoe", "172.18"))


@pytest.mark.parametrize("hit", [
    {"status": 404}, {"status": 301, "kind": ""}, {"method": "POST"}, {"kind": "application/json"},
    {"agent": ""}, {"agent": "curl/8.7"}, {"DNT": "1"}, {"Sec_GPC": "1"},
    # A part of a page, a page in a frame, and one that the browser only fetched ahead.
    {"Sec_Fetch_Dest": "empty"}, {"Sec_Fetch_Dest": "iframe"}, {"Sec_Purpose": "prefetch;prerender"},
])
def test_what_is_a_request_but_no_page(router, hit):
    router.serves(**hit)
    count(router)
    assert (sums()[0][1], kept()) == (1, [])


def test_a_page_the_browser_had_already_counts(router):
    router.serves(status=304, kind="", Accept="text/html,*/*")
    router.serves("/logo.png", status=304, kind="", Accept="image/*")
    count(router)
    assert [v.path for v in kept()] == ["/"]


def test_nothing_counts_twice_and_nothing_is_skipped(router):
    router.serves("/one")
    assert (count(router), count(router)) == (1, 0)
    router.serves("/two")
    router.down = True
    assert count(router) == 0
    router.down = False
    assert count(router) == 1
    assert [v.path for v in kept()] == ["/one", "/two"]
    assert (router.asked[0], router.asked[1]) == ("", router.lines[0].split(" ")[0])
    assert sums()[0][1] == 2


def test_when_saving_fails_it_is_counted_the_next_time(router, monkeypatch):
    router.serves()
    broken = counting._secret_of

    async def fails(session, day):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(counting, "_secret_of", fails)
    with pytest.raises(RuntimeError):
        count(router)
    assert sums() == []
    monkeypatch.setattr(counting, "_secret_of", broken)
    assert count(router) == 1
    assert (sums()[0][1], len(kept())) == (1, 1)


def test_a_visitor_is_the_same_all_day_and_nobody_the_next(router):
    router.serves("/")
    router.serves("/menu")
    router.serves("/", address="203.0.113.8")
    count(router)
    first, again, other = (v.visitor for v in kept())
    assert first == again != other
    secret = run(lambda s: s.scalar(select(AnalyticsSecret.secret)))
    router.now += counting.DAY
    router.serves("/")
    count(router)
    assert kept()[-1].visitor != first
    assert run(lambda s: s.scalar(select(AnalyticsSecret.secret))) != secret


def test_whose_request_it_was(router):
    """Cloudflare says it. Else what the nearest web server added counts, and not what a visitor wrote."""
    router.serves(address="198.51.100.1", Cf_Connecting_Ip="203.0.113.9")
    router.serves(address="198.51.100.2", Cf_Connecting_Ip="203.0.113.9")
    router.serves(address="1.1.1.1, 203.0.113.7")
    router.serves(address="2.2.2.2, 203.0.113.7")
    count(router)
    a, b, c, d = (v.visitor for v in kept())
    assert a == b != c == d


def test_a_page_of_the_site_itself_is_not_where_somebody_came_from(router):
    router.serves(Referer="https://shop.apps.example/menu")
    count(router)
    assert kept()[0].referrer == ""


def test_own_addresses_count_once_they_are_proven(router):
    async def add(status, hostname):
        async with session_scope() as session:
            session.add(Domain(
                tenant_id=await team_id("acme"), project="shop", hostname=hostname, status=status, token="t",
            ))

    asyncio.run(add("verified", "www.acme.example"))
    asyncio.run(add("pending", "acme.example"))
    router.serves(site="www.acme.example:80", Referer="https://shop.apps.example/")
    router.serves(site="acme.example")
    router.serves(site="somebody.example")
    router.serves(site="nobody.apps.example")
    count(router)
    (view,) = kept()
    assert view.referrer == ""
    assert run(lambda s: s.scalar(select(func.count()).select_from(AnalyticsSite))) == 1


@pytest.mark.parametrize("everywhere", [True, False])
def test_nothing_is_counted_when_analytics_is_off(router, everywhere):
    async def switch(session):
        session.add(PluginSwitch(tenant_id="" if everywhere else await team_id("acme"), plugin_key="analytics", enabled=False))

    run(switch)
    router.serves()
    count(router)
    assert (sums(), kept()) == ([], [])


def test_other_lines_of_the_router_are_passed_over(router):
    router.write('{"level":"info","ts":1.5,"logger":"docker-proxy","msg":"Process Caddyfile"}')
    router.write("not json")
    router.write('{"logger":"http.log.access.log0","ts":"?"}')
    router.write("[]")
    router.serves("/\u0000menu")
    assert count(router) == 1
    assert kept()[0].path == "/menu"


def test_one_site_cant_fill_the_disk(router, monkeypatch):
    monkeypatch.setattr(counting, "PER_DAY", 3)
    for _ in range(2):
        for _ in range(2):
            router.serves()
        count(router)
    assert (sums()[0][1], len(kept())) == (4, 3)


def test_without_a_router_nothing_is_asked(router, monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "")
    assert (count(router), router.asked) == (0, [])


def test_single_visits_go_after_ninety_days_and_sums_after_a_year(router, monkeypatch):
    monkeypatch.setattr(summing, "time", lambda: NOON)
    for days in (0, 89, 91, 200, 366):
        router.now = NOON - days * counting.DAY
        router.serves(f"/{days}")
    router.now = NOON
    count(router)
    assert asyncio.run(summing.delete_old()) == 3
    assert [v.path for v in kept()] == ["/0", "/89"]
    assert len(sums()) == 4


def test_an_app_that_is_removed_takes_its_numbers_with_it(router, shop):  # noqa: F811
    router.serves()
    count(router)
    detail = shop.call("GET").json()
    gone = shop.call("DELETE", f"/services/{detail['services'][0]['id']}", confirm="shop")
    assert gone.status_code in (200, 204), gone.text
    assert (kept(), sums()) == ([], [])
    assert run(lambda s: s.scalar(select(func.count()).select_from(AnalyticsSite))) == 0


def test_the_log_is_asked_for_with_its_times():
    asked = []

    async def docker(argv, stdin, env):
        asked.append(argv)
        return (0, "", "2026-12-23T12:00:00.000000001Z {}") if len(asked) < 3 else (1, "", "No such container")

    engine = DockerEngine(runner=docker)
    assert asyncio.run(engine.container_log("tetra-caddy")).endswith("Z {}")
    asyncio.run(engine.container_log("tetra-caddy", since="2026-12-23T12:00:00Z"))
    assert asked == [
        ["docker", "logs", "--timestamps", "tetra-caddy"],
        ["docker", "logs", "--timestamps", "--since", "2026-12-23T12:00:00Z", "tetra-caddy"],
    ]
    with pytest.raises(DockerEngineError):
        asyncio.run(engine.container_log("tetra-caddy"))


def test_the_count_js_of_before_is_gone(client):
    assert client.get("/static/count.js").status_code == 404
    assert client.post("/api/count", content="{}").status_code in (404, 405)
